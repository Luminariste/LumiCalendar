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
    p = {"nom": "P", "jours": list(range(7)), "debut": "17:30", "boucles": 10, "pause": 0, "sequence": 0}
    p.update(k)
    return p


class TestPlanning(unittest.TestCase):
    # séquence par défaut : index 0, 418,1 s ; 10 boucles = 69 min 41 s
    def test_plage_simple(self):
        r = reglages(plage(jours=[0]))  # lundi
        self.assertIsNotNone(planning.fenetre_active(r, datetime(2026, 11, 30, 18, 0)))
        self.assertIsNone(planning.fenetre_active(r, datetime(2026, 11, 30, 18, 40)))
        self.assertIsNone(planning.fenetre_active(r, datetime(2026, 12, 1, 18, 0)))  # mardi

    def test_fin_prevue_avec_pause(self):
        r = reglages(plage(boucles=3, pause=10))
        f = planning.fenetres_du_jour(r, date(2026, 11, 30))[0]
        self.assertAlmostEqual((f["fin"] - f["debut"]).total_seconds(), 3 * 418.1 + 2 * 10, places=3)

    def test_passe_minuit(self):
        r = reglages(plage(jours=[4], debut="23:30", boucles=10))  # vendredi soir, fin 00:39
        self.assertIsNotNone(planning.fenetre_active(r, datetime(2026, 12, 5, 0, 30)))
        self.assertIsNone(planning.fenetre_active(r, datetime(2026, 12, 5, 0, 45)))

    def test_date_remplace_semaine(self):
        r = reglages(plage(), plage(date="2026-12-24", jours=[], eteint=True),
                     plage(date="2026-12-31", jours=[], debut="20:00"))
        self.assertIsNone(planning.fenetre_active(r, datetime(2026, 12, 24, 18, 0)))
        self.assertIsNone(planning.fenetre_active(r, datetime(2026, 12, 31, 18, 0)))
        self.assertIsNotNone(planning.fenetre_active(r, datetime(2026, 12, 31, 20, 30)))

    def test_prochaine(self):
        r = reglages(plage(jours=[2]))
        f = planning.prochaine_fenetre(r, datetime(2026, 11, 30, 12, 0))
        self.assertEqual(f["debut"].date(), date(2026, 12, 2))

    def test_validation(self):
        with self.assertRaises(commun.ErreurReglages):
            reglages(plage(debut="25:00"))
        with self.assertRaises(commun.ErreurReglages):
            reglages(plage(sequence=9))
        with self.assertRaises(commun.ErreurReglages):
            reglages(plage(mode_lecture=7))

    def test_mode_liste_compte_toute_la_liste(self):
        r = reglages(plage(boucles=2, mode_lecture=1), sequences=[
            {"index": 0, "nom": "A", "duree": 100}, {"index": 1, "nom": "B", "duree": 50}])
        f = planning.fenetres_du_jour(r, date(2026, 11, 30))[0]
        self.assertEqual((f["fin"] - f["debut"]).total_seconds(), 300)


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

    def test_play_continu_pause_stop(self):
        self.m.ordre({"action": "play", "sequence": 1})
        self.tourner(2.4)
        self.m.ordre({"action": "pause"})
        self.tourner(1.2)  # en pause : pas de relance
        self.m.ordre({"action": "play"})
        self.m.ordre({"action": "stop"})
        msgs = self.recus()
        adresses = [a for a, _ in msgs]
        self.assertEqual(adresses.count("/replay"), 3 + 1)  # 3 boucles + le replay du stop
        self.assertEqual(adresses[-2:], ["/replay", "/pause"])  # stop = début (noir) puis pause
        self.assertIn("/play", adresses)
        self.assertEqual(adresses.count("/master_audio_level"), 1)
        self.assertIsNone(self.m.manuel)

    def test_volume_par_sequence(self):
        self.m.ordre({"action": "play", "sequence": 1})
        self.m.ordre({"action": "play", "sequence": 2})
        msgs = self.recus()
        self.assertIn(("/master_audio_level", [0.6]), msgs)
        self.assertIn(("/master_audio_level", [0.3]), msgs)
        self.assertIn(("/media_index", [2]), msgs)
        self.assertFalse(any(a == "/master_luminosity" for a, _ in msgs))

    def test_boutons(self):
        self.m.appuyer({"appuis": ["yellow", "red"], "duree": 0.1})
        self.assertEqual(self.recus(), [("/yellow_button", [1.0]), ("/red_button", [1.0]),
                                        ("/red_button", [0.0]), ("/yellow_button", [0.0])])

    def test_play_apres_stop(self):
        self.m.ordre({"action": "play", "sequence": 1})
        self.m.ordre({"action": "stop"})
        self.recus()
        self.m.ordre({"action": "play", "sequence": 1})
        self.assertEqual([a for a, _ in self.recus()], ["/replay", "/play"])

    def ecrire_plage(self, **k):
        maintenant = datetime.now()
        r = commun.lire_reglages()
        r["plages"] = [plage(debut=maintenant.strftime("%H:%M"), sequence=1, **k)]
        commun.ecrire_json_sur(commun.FICHIER_REGLAGES, commun.valider(r))
        if maintenant.second > 55:
            self.skipTest("trop près d'un changement de minute")

    def test_plage_compte_les_boucles_puis_stop(self):
        # la plage a commencé en début de minute : on calcule combien de boucles d'1 s restent
        self.ecrire_plage(boucles=200, pause=0)
        self.tourner(0.3)
        pc = self.m.plage_en_cours
        self.assertEqual(self.m.boucle["origine"], "planning")
        self.assertEqual(pc["boucles"], 200)
        self.assertGreaterEqual(pc["jouees"], 1)
        self.assertIn(("/media_index", [1]), self.recus())

    def test_mode_boucle_seul(self):
        self.ecrire_plage(boucles=500, mode_lecture=0)
        self.tourner(2.5)
        adresses = [a for a, _ in self.recus()]
        self.assertIn("/playback_mode/0", adresses)
        self.assertEqual(adresses.count("/replay"), 1)  # le MiniMad boucle seul ensuite
        self.assertGreaterEqual(self.m.plage_en_cours["jouees"] - 1, 2 - 1)


if __name__ == "__main__":
    unittest.main()
