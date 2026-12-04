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
    p = {"nom": "P", "jours": list(range(7)), "debut": "17:30", "boucles": 10, "pause": 0, "memoire": "m0",
         "mode_lecture": 3}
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
            reglages(plage(memoire="inconnue"))
        with self.assertRaises(commun.ErreurReglages):
            reglages(plage(), memoires=[{"id": "m0", "nom": "M", "sequence": 0, "volume": 1, "mode_lecture": 7}])

    def test_mode_liste_compte_toute_la_liste(self):
        r = reglages(plage(boucles=2), memoires=[{"id": "m0", "nom": "M", "sequence": 0, "volume": 1, "mode_lecture": 1}],
                     sequences=[
            {"index": 0, "nom": "A", "duree": 100}, {"index": 1, "nom": "B", "duree": 50}])
        f = planning.fenetres_du_jour(r, date(2026, 11, 30))[0]
        self.assertEqual((f["fin"] - f["debut"]).total_seconds(), 300)

    def test_conversion_ancien_format(self):
        # v2.2 : volume sur la séquence, plage.sequence, mode_export
        r = commun.valider({"sequences": [{"index": 0, "nom": "A", "duree": 100, "volume": 0.7},
                                          {"index": 1, "nom": "B", "duree": 50, "volume": None}],
                            "mode_export": 0, "plages": [plage(memoire=None, mode_lecture=None, sequence=1)]})
        self.assertEqual(r["memoires"][0], {"id": "m0", "nom": "A", "sequence": 0, "volume": 0.7, "mode_lecture": 3})
        self.assertEqual(r["memoires"][1]["volume"], 1.0)
        self.assertEqual(r["plages"][0]["memoire"], "m1")
        self.assertEqual(r["memoires"][1]["mode_lecture"], 0)  # v2.6 : le mode passe de la plage à la mémoire
        self.assertNotIn("mode_lecture", r["plages"][0])
        self.assertNotIn("mode_export", r)
        self.assertNotIn("volume", r["sequences"][0])

    def test_deux_memoires_une_sequence(self):
        r = reglages(plage(memoire="fort", debut="20:00", boucles=2), plage(memoire="doux", debut="21:00", boucles=2),
                     memoires=[{"id": "fort", "nom": "Fort", "sequence": 0, "volume": 1.0},
                               {"id": "doux", "nom": "Doux", "sequence": 0, "volume": 0.7}])
        f = planning.fenetre_active(r, datetime(2026, 11, 30, 21, 5))
        self.assertEqual(planning.memoire(r, f["plage"]["memoire"])["volume"], 0.7)

    def test_erreur_en_anglais(self):
        with self.assertRaisesRegex(commun.ErreurReglages, "Invalid time"):
            reglages(plage(debut="25:00"), langue="en")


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
            {"index": 1, "nom": "Courte", "duree": 1}, {"index": 2, "nom": "Autre", "duree": 1}],
            "memoires": [{"id": "a", "nom": "Courte 60", "sequence": 1, "volume": 0.6},
                         {"id": "b", "nom": "Autre 30", "sequence": 2, "volume": 0.3},
                         {"id": "c", "nom": "Courte 90", "sequence": 1, "volume": 0.9}],
            "plages": []})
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
        self.m.ordre({"action": "play", "memoire": "a", "mode": 0})
        self.tourner(2.4)
        self.m.ordre({"action": "pause"})
        self.tourner(1.2)  # en pause : pas de relance
        self.m.ordre({"action": "play"})
        self.m.ordre({"action": "stop"})
        msgs = self.recus()
        adresses = [a for a, _ in msgs]
        self.assertEqual(adresses.count("/replay"), 1 + 1)  # le MiniMad boucle seul + le replay du stop
        self.assertEqual(adresses[-2:], ["/replay", "/pause"])  # stop = début (noir) puis pause
        self.assertIn("/play", adresses)
        self.assertEqual(adresses.count("/master_audio_level"), 1)
        self.assertIsNone(self.m.manuel)

    def test_volume_par_memoire(self):
        self.m.ordre({"action": "play", "memoire": "a"})
        self.m.ordre({"action": "play", "memoire": "b"})
        self.m.ordre({"action": "play", "memoire": "c"})  # même séquence que « a », autre volume
        msgs = self.recus()
        self.assertEqual([v for a, v in msgs if a == "/master_audio_level"], [[0.6], [0.3], [0.9]])
        self.assertEqual([v for a, v in msgs if a == "/media_index"], [[1], [2], [1]])
        self.assertFalse(any(a.startswith("/master_luminosity") for a, _ in msgs))
        # le mode de la mémoire part avant chaque lancement
        self.assertEqual([a for a, _ in msgs if a.startswith("/playback_mode")], ["/playback_mode/3"] * 3)

    def test_journal_en_anglais(self):
        r = commun.lire_reglages()
        r["langue"] = "en"
        commun.ecrire_json_sur(commun.FICHIER_REGLAGES, commun.valider(r))
        self.m.recharger_si_modifie()
        self.m.ordre({"action": "play", "memoire": "a"})
        self.assertIn("Play: “Courte 60”", self.m.evenements[-1]["texte"])

    def test_boutons(self):
        self.m.appuyer({"appuis": ["yellow", "red"], "duree": 0.1})
        self.assertEqual(self.recus(), [("/yellow_button", [1.0]), ("/red_button", [1.0]),
                                        ("/red_button", [0.0]), ("/yellow_button", [0.0])])

    def test_play_apres_stop(self):
        self.m.ordre({"action": "play", "memoire": "a"})
        self.m.ordre({"action": "stop"})
        self.recus()
        self.m.ordre({"action": "play", "memoire": "a"})
        self.assertEqual([a for a, _ in self.recus()], ["/playback_mode/3", "/replay", "/play"])

    def test_stop_fin_de_boucle(self):
        self.m.ordre({"action": "play", "memoire": "a", "mode": 0})  # en boucle jusqu'au Stop
        self.m.ordre({"action": "stop_fin_boucle"})
        self.assertTrue(self.m.etat()["boucle"]["stop_apres"])
        fin = self.m.boucle["fin"]
        self.tourner(fin - time.time() - 0.15)
        self.assertIsNotNone(self.m.boucle)  # la boucle (1 s) n'est pas coupée avant sa fin
        self.tourner(0.4)
        self.assertIsNone(self.m.boucle)
        self.assertIsNone(self.m.manuel)
        self.assertTrue(self.m.stoppe)
        self.tourner(1.2)  # plus rien ne repart
        adresses = [a for a, _ in self.recus()]
        self.assertEqual(adresses.count("/replay"), 2)  # le lancement, puis le Stop
        self.assertEqual(adresses[-2:], ["/replay", "/pause"])

    def test_stop_fin_de_boucle_annule(self):
        self.m.ordre({"action": "play", "memoire": "a", "mode": 0})
        self.m.ordre({"action": "stop_fin_boucle"})
        self.m.ordre({"action": "stop_fin_boucle", "annuler": True})
        self.tourner(1.3)
        self.assertIsNotNone(self.m.manuel)
        self.assertNotIn("stop_apres", self.m.boucle)

    def ecrire_plage(self, mode_lecture=3, **k):
        maintenant = datetime.now()
        r = commun.lire_reglages()
        for m in r["memoires"]:
            m["mode_lecture"] = mode_lecture
        r["plages"] = [plage(debut=maintenant.strftime("%H:%M"), **dict({"memoire": "a"}, **k))]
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

    def test_stop_fin_de_boucle_dans_une_plage(self):
        self.ecrire_plage(boucles=500, mode_lecture=0)
        self.tourner(0.3)
        self.m.ordre({"action": "stop_fin_boucle"})
        fin = self.m.boucle["fin"]
        self.tourner(max(0.0, fin - time.time()) + 0.3)
        self.assertEqual(self.m.etat()["mode"], "suspendu")  # comme un Stop : la plage attend « Reprendre »
        self.assertIsNotNone(self.m.suspendu_jusqua)
        self.assertIn("plage suspendue", self.m.evenements[-1]["texte"])

    def test_mode_boucle_seul(self):
        self.ecrire_plage(boucles=500, mode_lecture=0)
        self.tourner(2.5)
        adresses = [a for a, _ in self.recus()]
        self.assertIn("/playback_mode/0", adresses)
        self.assertEqual(adresses[:2], ["/replay", "/pause"])  # Stop de sécurité au démarrage du moteur
        self.assertEqual(adresses.count("/replay"), 2)  # puis un seul lancement : le MiniMad boucle seul
        self.assertGreaterEqual(self.m.plage_en_cours["jouees"] - 1, 2 - 1)

    def test_mode_envoye_avant_chaque_lancement(self):
        self.ecrire_plage(boucles=500, mode_lecture=3)
        self.tourner(2.4)
        adresses = [a for a, _ in self.recus()]
        lancements = [i for i, a in enumerate(adresses) if a == "/replay" and adresses[i + 1:i + 2] != ["/pause"]]
        self.assertGreaterEqual(len(lancements), 2)
        for i in lancements:  # chaque lancement est précédé du mode « une fois puis noir »
            self.assertIn("/playback_mode/3", adresses[max(0, i - 3):i])

    def test_reprendre_attend_la_grille(self):
        # séquence de 2 s : les boucles partent à début + 0, 2, 4… s ; jamais entre deux
        r = commun.lire_reglages()
        r["sequences"].append({"index": 3, "nom": "Deux", "duree": 2})
        r["memoires"].append({"id": "d", "nom": "Deux", "sequence": 3, "volume": 0.6})
        commun.ecrire_json_sur(commun.FICHIER_REGLAGES, commun.valider(r))
        self.ecrire_plage(boucles=1000, memoire="d")
        self.m.TOLERANCE = 0.2
        self.tourner(0.3)
        self.m.ordre({"action": "stop"})
        self.tourner(0.9)  # suspendue : rien ne part
        self.recus()
        rp = self.m.etat()["reprise_prevue"]  # affiché sur « Reprendre à l'heure prévue »
        self.assertLess(abs(rp["depart"] - self.m.plage_en_cours["origine"]) % 2, 0.01)
        self.assertGreater(rp["depart"], time.time() - 0.3)
        self.m.ordre({"action": "reprendre"})
        origine = self.m.plage_en_cours["origine"]
        departs = []
        fin = time.time() + 2.6
        while time.time() < fin:
            self.m.tic()
            for a, _ in self.recus():
                if a == "/replay":
                    departs.append(time.time())
            time.sleep(0.02)
        self.assertTrue(departs)
        for d in departs:  # chaque départ tombe sur la grille (à la tolérance près)
            self.assertLess((d - origine) % 2, 0.5)

    def test_play_une_fois(self):
        self.m.ordre({"action": "play", "memoire": "a", "mode": 3})
        self.tourner(2.5)
        adresses = [a for a, _ in self.recus()]
        self.assertEqual(adresses[0], "/playback_mode/3")
        self.assertEqual(adresses[-2:], ["/replay", "/pause"])  # Stop après l'unique boucle
        self.assertEqual(adresses.count("/replay"), 2)  # un lancement + le replay du Stop
        self.assertIsNone(self.m.manuel)

    def test_play_en_boucle_mode_0(self):
        self.m.ordre({"action": "play", "memoire": "a", "mode": 0})
        self.tourner(2.5)
        adresses = [a for a, _ in self.recus()]
        self.assertEqual(adresses.count("/replay"), 1)  # le MiniMad boucle seul
        self.assertIsNotNone(self.m.manuel)

    def test_play_suit_le_mode_de_la_memoire(self):
        r = commun.lire_reglages()
        r["memoires"][0]["mode_lecture"] = 0  # mémoire « a » : le MiniMad boucle seul
        commun.ecrire_json_sur(commun.FICHIER_REGLAGES, commun.valider(r))
        self.m.recharger_si_modifie()
        self.recus()
        self.m.ordre({"action": "play", "memoire": "a"})
        self.tourner(2.5)
        self.assertEqual([a for a, _ in self.recus()].count("/replay"), 1)
        self.assertGreaterEqual(self.m.evenements[-1]["texte"].count("Courte 60"), 1)

    def reprise(self, uptime_minimad):
        t = time.time()
        commun.ecrire_json_sur(commun.FICHIER_REPRISE, {
            "boucle": {"memoire": "a", "sequence": 1, "nom": "Courte 60", "debut": t - 60, "fin": t + 1.5,
                       "pause": 0, "origine": "manuel"},
            "manuel": {"memoire": "a", "lance": True, "mode_lance": 3}, "sequence_chargee": 1})
        self.m.appliquer_mode(3)
        self.recus()
        self.m.uptime_minimad = lambda: uptime_minimad
        self.m.arret_initial_fait = False
        self.m.preparer_reprise_apres_coupure()
        for _ in range(40):
            if not self.m.verif_reprise_jusqua:
                break
            time.sleep(0.05)

    def test_raspberry_seul_redemarre_ne_coupe_pas(self):
        self.reprise(uptime_minimad=3600)  # MiniMad allumé depuis 1 h : il joue encore la boucle
        self.tourner(0.5)
        self.assertEqual(self.recus(), [])  # ni Stop ni relance
        self.assertEqual(self.m.boucle["nom"], "Courte 60")
        self.tourner(1.5)  # fin de l'unique boucle (mode 3) : Stop au noir
        self.assertEqual([a for a, _ in self.recus()], ["/replay", "/pause"])

    def test_coupure_generale_stop(self):
        self.reprise(uptime_minimad=20)  # le MiniMad vient de redémarrer aussi
        self.tourner(0.3)
        self.assertEqual([a for a, _ in self.recus()], ["/replay", "/pause"])
        self.assertIsNone(self.m.boucle)


    def test_raspberry_seul_redemarre_pendant_une_plage(self):
        self.ecrire_plage(boucles=1000, memoire="a")
        self.m.TOLERANCE = 0.2
        fin = time.time() + 3
        while time.time() < fin and not (self.m.boucle and self.m.boucle["origine"] == "planning"):
            self.m.tic()
            time.sleep(0.02)
        self.assertIsNotNone(self.m.boucle)
        numero = self.m.boucle["numero"]
        self.m.simulation = False
        self.m.sauver_reprise()  # ce que le Raspberry a noté sur la carte SD avant d'être débranché
        self.m.simulation = True
        # Le Raspberry redémarre : nouveau moteur, le MiniMad allumé depuis 1 h joue toujours la boucle
        self.m = moteur.Moteur(simulation=True, port_simulation=self.recepteur.getsockname()[1])
        self.m.TOLERANCE = 0.2
        self.m.uptime_minimad = lambda: 3600
        self.m.arret_initial_fait = False
        self.m.preparer_reprise_apres_coupure()
        time.sleep(0.2)
        self.recus()
        self.assertEqual(self.m.boucle["numero"], numero)
        departs = []
        fin = time.time() + 1.5
        while time.time() < fin:
            self.m.tic()
            departs += [a for a, _ in self.recus()]
            time.sleep(0.02)
        self.assertNotIn("/pause", departs)  # aucun Stop
        self.assertIn("/replay", departs)  # la boucle suivante part sur la grille
        self.assertGreater(self.m.boucle["numero"], numero)


    def test_reprendre_maintenant_avance_la_grille(self):
        r = commun.lire_reglages()
        r["sequences"].append({"index": 3, "nom": "Trois", "duree": 3})
        r["memoires"].append({"id": "d", "nom": "Trois", "sequence": 3, "volume": 0.6})
        commun.ecrire_json_sur(commun.FICHIER_REGLAGES, commun.valider(r))
        self.ecrire_plage(boucles=1000, memoire="d")
        self.m.TOLERANCE = 0.2
        self.tourner(0.3)
        self.m.ordre({"action": "stop"})
        self.tourner(0.3)
        origine = self.m.plage_en_cours["origine"]
        self.recus()
        self.m.ordre({"action": "reprendre", "maintenant": True})
        self.tourner(0.3)
        self.assertIn("/replay", [a for a, _ in self.recus()])  # part tout de suite
        self.assertLess(self.m.plage_en_cours["origine"], origine)  # grille avancée : la plage finira plus tôt
        self.assertFalse(self.m.lancer_tout_de_suite)

    def test_mode_mac(self):
        # plage en cours, séquence de 1 s : le mode Mac met en Stop, plus rien ne part, puis la grille reprend
        self.ecrire_plage(boucles=1000)
        self.m.TOLERANCE = 0.3
        self.tourner(0.3)
        self.recus()
        self.m.ordre({"action": "mode_mac"})
        self.assertEqual([a for a, _ in self.recus()], ["/replay", "/pause"])
        self.m.couper_artnet()
        self.assertEqual(self.m.etat()["mode"], "mode_mac")
        self.assertTrue(self.m.etat()["mode_mac"]["minimads"][0]["ok"])
        self.m.ordre({"action": "play", "memoire": "a"})  # ignoré pendant le mode Mac
        self.m.ordre({"action": "stop"})
        self.tourner(2.2)
        self.assertEqual(self.recus(), [])
        self.m.ordre({"action": "mode_mac_fin"})
        time.sleep(0.2)
        self.assertIsNone(self.m.mode_mac)
        departs = []
        origine = self.m.plage_en_cours["origine"]
        fin = time.time() + 1.5
        while time.time() < fin:
            self.m.tic()
            for a, _ in self.recus():
                if a == "/replay":
                    departs.append(time.time())
            time.sleep(0.02)
        self.assertTrue(departs)  # Stop (noir) puis départs sur la grille seulement
        for d in departs[1:]:
            self.assertLess((d - origine) % 1, 0.5)

    def test_mode_mac_fin_automatique(self):
        self.m.ordre({"action": "mode_mac"})
        self.m.mode_mac["jusqua"] = time.time() - 1
        self.m.tic()
        time.sleep(0.2)
        self.assertIsNone(self.m.mode_mac)


if __name__ == "__main__":
    unittest.main()


class TestRegisseur(unittest.TestCase):
    """Mode régisseur : sans le code, État et Planning seulement (contrôlé par le serveur web)."""

    @classmethod
    def setUpClass(cls):
        import threading
        from http.server import ThreadingHTTPServer
        from lumicalendar import web
        cls.web = web
        cls.serveur = ThreadingHTTPServer(("127.0.0.1", 0), web.Gestionnaire)
        cls.url = f"http://127.0.0.1:{cls.serveur.server_address[1]}"
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()

    def setUp(self):
        commun.ecrire_json_sur(commun.FICHIER_REGLAGES, commun.valider(commun.completer({})))
        commun.definir_code(None)
        self.web._jetons.clear()
        self.web._essais.update(faux=0, bloque_jusqua=0.0)

    def req(self, methode, chemin, corps=None, **entetes):
        import json
        import urllib.error
        import urllib.request
        donnees = None if corps is None else json.dumps(corps).encode()
        r = urllib.request.Request(self.url + chemin, data=donnees, method=methode,
                                   headers=dict({"Content-Type": "application/json"}, **entetes))
        ouvrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        try:
            with ouvrir(r, timeout=5) as rep:
                return rep.status, json.loads(rep.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_sans_code_tout_est_ouvert(self):
        self.assertEqual(self.req("GET", "/api/acces")[1], {"verrou": False, "ouvert": True, "planning_modifiable": True})
        self.assertEqual(self.req("POST", "/api/commande", {"action": "boutons", "appuis": ["red"], "duree": 0.1})[0], 200)

    def test_code(self):
        code, r = self.req("POST", "/api/code", {"code": "12"})
        self.assertEqual(code, 400)
        code, r = self.req("POST", "/api/code", {"code": "1234"})
        self.assertEqual(code, 200)
        jeton = r["jeton"]
        self.assertTrue(self.req("GET", "/api/etat", **{"X-Lumi-Jeton": jeton})[1]["acces"]["ouvert"])
        # régisseur (sans jeton)
        self.assertEqual(self.req("GET", "/api/acces")[1]["ouvert"], False)
        self.assertEqual(self.req("POST", "/api/commande", {"action": "stop_fin_boucle"})[0], 200)
        self.assertEqual(self.req("POST", "/api/commande", {"action": "volume", "valeur": 0.5})[0], 200)
        self.assertEqual(self.req("POST", "/api/commande", {"action": "eteindre"})[0], 403)
        self.assertEqual(self.req("POST", "/api/maj", {})[0], 403)
        self.assertEqual(self.req("POST", "/api/code", {"code": ""})[0], 403)
        r = self.req("GET", "/api/reglages")[1]
        r["plages"] = [plage()]
        self.assertEqual(self.req("PUT", "/api/reglages", r)[0], 200)  # le planning, oui
        r["memoires"][0]["volume"] = 0.4
        self.assertEqual(self.req("PUT", "/api/reglages", r)[0], 200)  # « Garder ce volume », oui
        r["memoires"][0]["nom"] = "Renommée"
        self.assertEqual(self.req("PUT", "/api/reglages", r)[0], 403)  # le reste des mémoires, non
        r["memoires"][0]["nom"] = self.req("GET", "/api/reglages")[1]["memoires"][0]["nom"]
        r["nom_installation"] = "Autre"
        self.assertEqual(self.req("PUT", "/api/reglages", r)[0], 403)  # le reste, non
        self.assertEqual(self.req("PUT", "/api/reglages", r, **{"X-Lumi-Code": "1234"})[0], 200)  # Mac -> Raspberry
        # déverrouiller
        self.assertEqual(self.req("POST", "/api/deverrouiller", {"code": "0000"})[0], 403)
        code, r = self.req("POST", "/api/deverrouiller", {"code": "1234"})
        self.assertEqual(code, 200)
        j2 = r["jeton"]
        self.assertEqual(self.req("POST", "/api/commande", {"action": "etat_minimad"}, **{"X-Lumi-Jeton": j2})[0], 200)
        self.assertEqual(self.req("POST", "/api/commande", {"action": "eteindre"}, **{"X-Lumi-Jeton": "faux"})[0], 403)
        # planning en lecture seule
        self.req("POST", "/api/code", {"code": None, "planning_modifiable": False}, **{"X-Lumi-Jeton": j2})
        r = self.req("GET", "/api/reglages")[1]
        r["memoires"][0]["volume"] = 0.8
        self.assertEqual(self.req("PUT", "/api/reglages", r)[0], 200)  # le volume reste permis
        r["plages"] = []
        self.assertEqual(self.req("PUT", "/api/reglages", r)[0], 403)
        # verrouiller puis supprimer le code
        self.req("POST", "/api/verrouiller", {}, **{"X-Lumi-Jeton": j2})
        self.assertEqual(self.req("POST", "/api/code", {"code": ""}, **{"X-Lumi-Jeton": j2})[0], 403)
        self.assertTrue(self.web.verifier_code("1234"))
        commun.definir_code(None)
        self.assertEqual(self.req("GET", "/api/acces")[1]["verrou"], False)

    def test_trop_d_essais(self):
        commun.definir_code("abcd")
        for _ in range(5):
            self.assertEqual(self.req("POST", "/api/deverrouiller", {"code": "x"})[0], 403)
        self.assertEqual(self.req("POST", "/api/deverrouiller", {"code": "abcd"})[0], 429)


class TestRelais(unittest.TestCase):
    """Un seul LumiCalendar pilote : le Raspberry se tait pendant le relais du Mac et reprend sans couper."""

    def test_recaler(self):
        from lumicalendar import relais
        e = relais.recaler({"boucle": {"debut": 100.0, "fin": 500.0, "en_cours": True},
                            "plage_en_cours": {"origine": 50.0}, "pause_depuis": None}, 2.0)
        self.assertEqual((e["boucle"]["debut"], e["boucle"]["fin"], e["plage_en_cours"]["origine"]), (102, 502, 52))
        self.assertNotIn("en_cours", e["boucle"])

    def test_raspberry_se_tait_puis_reprend(self):
        m = moteur.Moteur(simulation=True, port_simulation=1)
        envoyes = []
        m.osc.envoyer = lambda *a: envoyes.append(a)
        m.arret_initial_fait = True
        t = time.time()
        boucle = {"memoire": "m0", "sequence": 0, "nom": "x", "debut": t - 10, "fin": t + 400, "pause": 0,
                  "origine": "manuel"}
        m.ordre({"action": "relais", "ip": "mac", "horodatage": t})  # Raspberry déjà actif : refusé
        self.assertIsNone(m.passif)
        m.ordre({"action": "relais", "prendre": True, "ip": "mac", "horodatage": t})
        self.assertEqual(m.passif["raison"], "mac")
        m.ordre({"action": "relais", "ip": "mac", "horodatage": t, "etat": {"boucle": boucle, "manuel": {"memoire": "m0"}}})
        m.ordre({"action": "stop"})
        m.envoyer("stop")
        self.assertEqual(envoyes, [])  # rien ne part vers le MiniMad
        m.passif["jusqua"] = t - 1
        m.tic()
        self.assertIsNone(m.passif)
        self.assertAlmostEqual(m.boucle["fin"], boucle["fin"], places=2)  # la boucle du Mac continue, pas de Stop
        self.assertEqual(envoyes, [])
