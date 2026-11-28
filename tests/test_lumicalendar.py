"""Tests : python3 -m unittest discover tests"""
import os
import socket
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta

DOSSIER = tempfile.mkdtemp()
os.environ["LUMI_DONNEES"] = os.path.join(DOSSIER, "d")
os.environ["LUMI_RUN"] = os.path.join(DOSSIER, "r")
os.environ["LUMI_PORT_COMMANDES"] = "9177"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lumicalendar import commun, moteur, osc, planning  # noqa: E402


def reglages(*plages, **autres):
    r = commun.completer({"plages": list(plages), **autres})
    return commun.valider(r)


def plage(**k):
    p = {"nom": "P", "jours": list(range(7)), "debut": "17:30", "fin": "23:00", "sequence": 1}
    p.update(k)
    return p


class TestPlanning(unittest.TestCase):
    def test_plage_simple(self):
        r = reglages(plage(jours=[0]))  # lundi
        lundi = datetime(2026, 11, 30, 18, 0)
        self.assertIsNotNone(planning.fenetre_active(r, lundi))
        self.assertIsNone(planning.fenetre_active(r, datetime(2026, 11, 30, 23, 0)))
        self.assertIsNone(planning.fenetre_active(r, datetime(2026, 12, 1, 18, 0)))  # mardi

    def test_passe_minuit(self):
        r = reglages(plage(jours=[4], debut="20:00", fin="01:30"))  # vendredi soir
        self.assertIsNotNone(planning.fenetre_active(r, datetime(2026, 12, 5, 1, 0)))  # samedi 1h
        self.assertIsNone(planning.fenetre_active(r, datetime(2026, 12, 5, 2, 0)))

    def test_date_remplace_semaine(self):
        r = reglages(plage(), plage(date="2026-12-24", jours=[], eteint=True),
                     plage(date="2026-12-31", jours=[], debut="20:00", fin="02:00"))
        self.assertIsNone(planning.fenetre_active(r, datetime(2026, 12, 24, 18, 0)))
        self.assertIsNone(planning.fenetre_active(r, datetime(2026, 12, 31, 18, 0)))
        self.assertIsNotNone(planning.fenetre_active(r, datetime(2026, 12, 31, 21, 0)))
        self.assertIsNotNone(planning.fenetre_active(r, datetime(2027, 1, 1, 1, 0)))

    def test_prochaine(self):
        r = reglages(plage(jours=[2]))
        f = planning.prochaine_fenetre(r, datetime(2026, 11, 30, 12, 0))
        self.assertEqual(f["debut"].date(), date(2026, 12, 2))

    def test_validation(self):
        with self.assertRaises(commun.ErreurReglages):
            reglages(plage(debut="25:00"))
        with self.assertRaises(commun.ErreurReglages):
            reglages(plage(sequence=9))


class TestOSC(unittest.TestCase):
    def test_aller_retour(self):
        self.assertEqual(osc.decoder(osc.encoder("/media_index", 2)), ("/media_index", [2]))
        self.assertEqual(osc.decoder(osc.encoder("/master_audio_level", 0.25)), ("/master_audio_level", [0.25]))
        self.assertEqual(len(osc.encoder("/replay")) % 4, 0)


class TestMoteur(unittest.TestCase):
    def setUp(self):
        self.recepteur = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.recepteur.bind(("127.0.0.1", 0))
        self.recepteur.settimeout(0.2)
        r = commun.completer({"sequences": [
            {"index": 1, "nom": "Courte", "duree": 1, "volume": 0.6, "luminosite": None},
            {"index": 2, "nom": "Autre", "duree": 1, "volume": 0.3, "luminosite": None}],
            "plages": [], "pause_entre_boucles": 0})
        commun.ecrire_json_sur(commun.FICHIER_REGLAGES, commun.valider(r))
        if os.path.exists(commun.FICHIER_NIVEAUX):
            os.unlink(commun.FICHIER_NIVEAUX)
        self.m = moteur.Moteur(simulation=True, port_simulation=self.recepteur.getsockname()[1])

    def tearDown(self):
        self.recepteur.close()

    def recus(self):
        messages = []
        while True:
            try:
                messages.append(osc.decoder(self.recepteur.recvfrom(4096)[0]))
            except socket.timeout:
                return messages

    def tourner(self, secondes):
        fin = time.time() + secondes
        while time.time() < fin:
            self.m.tic()
            time.sleep(0.05)

    def test_manuel_deux_boucles_puis_planning(self):
        self.m.ordre({"action": "jouer", "sequence": 1, "boucles": 2})
        self.tourner(2.6)
        msgs = self.recus()
        adresses = [a for a, _ in msgs]
        self.assertIn(("/master_audio_level", [0.6]), msgs)
        self.assertEqual(adresses.count("/replay"), 2)          # deux boucles, pas une de plus
        self.assertEqual(adresses.count("/master_audio_level"), 1)  # niveau envoyé une seule fois
        self.assertIsNone(self.m.manuel)

    def test_volume_par_sequence(self):
        self.m.ordre({"action": "jouer", "sequence": 1, "boucles": 1})
        self.tourner(0.2)
        self.m.ordre({"action": "jouer", "sequence": 2, "boucles": 1})
        self.tourner(0.2)
        msgs = self.recus()
        self.assertIn(("/master_audio_level", [0.6]), msgs)
        self.assertIn(("/master_audio_level", [0.3]), msgs)
        self.assertIn(("/media_index", [2]), msgs)

    def test_arret_sequence_noire(self):
        self.m.ordre({"action": "jouer", "sequence": 1})
        self.tourner(0.2)
        self.recus()
        self.m.ordre({"action": "arret"})
        self.assertIn(("/media_index", [0]), self.recus())
        self.assertIsNone(self.m.manuel)

    def test_plage_en_cours_et_fin_propre(self):
        maintenant = datetime.now()
        if maintenant.hour == 23 and maintenant.minute >= 57:
            self.skipTest("trop près de minuit")
        r = commun.lire_reglages()
        fin = maintenant + timedelta(minutes=2)
        r["plages"] = [plage(debut=maintenant.strftime("%H:%M"), fin=fin.strftime("%H:%M"), sequence=1)]
        commun.ecrire_json_sur(commun.FICHIER_REGLAGES, commun.valider(r))
        self.tourner(0.3)
        self.assertEqual(self.m.boucle["origine"], "planning")
        self.assertIn(("/media_index", [1]), self.recus())


if __name__ == "__main__":
    unittest.main()
