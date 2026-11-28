"""Moteur de planning LumiCalendar.

Seul programme qui parle au MiniMad. Il tourne seul, sans dépendre de la page web :
il relit les réglages quand ils changent, relance chaque boucle par OSC, ne coupe
jamais une boucle en cours et écrit son état dans /run (mémoire, pas la carte SD).
"""
import argparse
import collections
import json
import logging
import os
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from . import VERSION, commun, planning
from .osc import EmetteurOSC

journal = logging.getLogger("lumi-moteur")



def uptime_systeme():
    try:
        with open("/proc/uptime") as f:
            return float(f.read().split()[0])
    except OSError:
        return 10_000.0


def lire_systeme():
    info = {}
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            info["temperature"] = round(int(f.read()) / 1000, 1)
    except (OSError, ValueError):
        info["temperature"] = None
    try:
        sortie = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=2)
        info["alimentation"] = sortie.stdout.strip().split("=")[-1] or None
    except (OSError, subprocess.SubprocessError):
        info["alimentation"] = None
    info["uptime"] = int(uptime_systeme())
    return info


def ping(ip):
    try:
        return subprocess.run(["ping", "-c", "1", "-W", "1", ip], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=3).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class Moteur:
    def __init__(self, simulation=False, port_simulation=None):
        self.simulation = simulation
        self.port_simulation = port_simulation
        self.retour = {}  # derniers messages reçus du MiniMad (adresse -> valeurs, heure)
        self.verrou = threading.RLock()
        self.evenements = collections.deque(maxlen=100)
        self.reglages = commun.lire_reglages()
        self.mtime_reglages = self._mtime()
        self.osc = EmetteurOSC(self.reglages.get("port_retour"))
        self.niveaux = commun.lire_json(commun.FICHIER_NIVEAUX, {}) or {}
        self.boucle = None           # boucle en cours : sequence, debut, fin (horodatages), pause
        self.pause_depuis = None     # bouton Pause : horodatage du début de la pause
        self.manuel = None           # bouton Play : lecture en continu jusqu'au Stop
        self.suspendu_jusqua = None  # Stop pendant une plage : la plage ne reprend pas avant sa fin
        self.plage_en_cours = None   # cle (début), boucles, jouees, terminee
        self.sequence_chargee = None
        self.stoppe = False          # le MiniMad attend en pause au début de la séquence (noir)
        self.appareils = {}
        self.systeme = {}
        self.derniere_synchro_rtc = 0.0
        attente = self.reglages["attente_demarrage_minimad"]
        reste = max(0.0, attente - uptime_systeme()) if not simulation else 0.0
        self.pret_a = time.time() + reste
        if reste:
            self.noter(f"Démarrage du Raspberry : attente de {int(reste)} s que le MiniMad soit prêt.")
        self.noter(f"Moteur LumiCalendar {VERSION} démarré" + (" (simulation)." if simulation else "."))
        self.arret_initial_fait = False
        self.reprendre_etat_precedent()

    def reprendre_etat_precedent(self):
        """Après un redémarrage du moteur seul (mise à jour, plantage), ne pas couper la boucle en cours."""
        ancien = commun.lire_json(commun.FICHIER_ETAT)
        if not ancien or time.time() - ancien.get("horodatage", 0) > 120 or uptime_systeme() < 120:
            return
        self.manuel = ancien.get("manuel")
        self.suspendu_jusqua = ancien.get("suspendu_jusqua")
        self.pause_depuis = ancien.get("pause_depuis")
        self.plage_en_cours = ancien.get("plage_en_cours")
        self.stoppe = bool(ancien.get("stoppe"))
        self.sequence_chargee = ancien.get("sequence_chargee")
        self.evenements.extendleft(reversed(ancien.get("evenements", [])[-60:]))
        boucle = ancien.get("boucle")
        if boucle and (boucle.get("fin", 0) > time.time() or self.pause_depuis):
            boucle.pop("en_cours", None)
            self.boucle = boucle
        self.arret_initial_fait = True
        self.noter("État précédent repris : la boucle en cours n'est pas coupée.")

    # -- utilitaires ------------------------------------------------------
    def _mtime(self):
        try:
            return os.stat(commun.FICHIER_REGLAGES).st_mtime
        except OSError:
            return None

    def noter(self, texte, niveau=logging.INFO):
        journal.log(niveau, texte)
        self.evenements.append({"t": datetime.now().isoformat(timespec="seconds"), "texte": texte,
                                "alerte": niveau >= logging.WARNING})

    def envoyer(self, commande, **valeurs):
        """Envoie une commande de la liste « commandes » des réglages à chaque MiniMad."""
        for message in self.reglages["commandes"].get(commande, []):
            adresse, *arguments = message
            for cle, valeur in valeurs.items():
                adresse = adresse.replace("{" + cle + "}", str(valeur))
            args = []
            for a in arguments:
                if isinstance(a, str) and a.startswith("{") and a.endswith("}"):
                    a = valeurs[a[1:-1]]
                args.append(a)
            self.envoyer_brut(adresse, *args)

    def envoyer_brut(self, adresse, *args):
        for m in self.reglages["minimads"]:
            hote, port = m["ip"], self.reglages["port_osc"]
            if self.simulation:
                hote, port = "127.0.0.1", self.port_simulation
            try:
                self.osc.envoyer(hote, port, adresse, *args)
            except OSError as erreur:
                self.noter(f"Envoi OSC impossible vers {m['ip']} : {erreur}", logging.WARNING)
        texte_args = " ".join(str(a) for a in args)
        journal.info("OSC %s %s", adresse, texte_args)

    def recharger_si_modifie(self):
        mtime = self._mtime()
        if mtime != self.mtime_reglages:
            self.mtime_reglages = mtime
            self.reglages = commun.lire_reglages()
            self.noter("Réglages rechargés. Une boucle en cours n'est pas coupée.")

    def enregistrer_niveau(self, nom, valeur):
        self.niveaux[nom] = valeur
        try:
            commun.ecrire_json_sur(commun.FICHIER_NIVEAUX, self.niveaux)
        except OSError as erreur:
            self.noter(f"Impossible d'enregistrer les niveaux : {erreur}", logging.WARNING)

    def appliquer_volume(self, seq):
        """Un seul message, et seulement si le volume change : chaque envoi écrit sur la SD du MiniMad."""
        valeur = seq.get("volume")
        if not self.reglages["envoyer_volume"] or valeur is None or self.niveaux.get("volume") == valeur:
            return
        self.envoyer("volume", valeur=float(valeur))
        self.enregistrer_niveau("volume", valeur)
        self.noter(f"Volume réglé à {round(valeur * 100)} % pour « {seq['nom']} ».")

    # -- lecture ----------------------------------------------------------
    def appliquer_mode(self, index):
        if index is None or self.niveaux.get("mode_lecture") == index:
            return
        self.envoyer("mode_lecture", index=index)
        self.enregistrer_niveau("mode_lecture", index)
        self.noter(f"Mode de lecture du MiniMad : {commun.MODES_LECTURE[index]['nom']}.")

    def lancer(self, seq, origine, pause=0.0, numero=None, total=None, relance_auto=False, duree=None):
        maintenant = time.time()
        if not relance_auto:  # en mode « le MiniMad boucle seul », on ne fait que compter
            self.appliquer_volume(seq)
            if self.sequence_chargee != seq["index"] or self.reglages["charger_a_chaque_boucle"]:
                self.envoyer("charger", index=seq["index"])
                self.sequence_chargee = seq["index"]
            self.envoyer("lancer", index=seq["index"])
            if self.stoppe:  # le MiniMad était en pause sur le noir du début
                self.envoyer("play")
                self.stoppe = False
        self.pause_depuis = None
        self.boucle = {"sequence": seq["index"], "nom": seq["nom"], "debut": maintenant,
                       "fin": maintenant + float(duree or seq["duree"]), "pause": float(pause),
                       "origine": origine, "numero": numero, "total": total}
        if origine == "manuel":
            self.noter(f"Boucle lancée : « {seq['nom']} » (manuel, en continu).")
        else:
            self.noter(f"Boucle {numero} sur {total} : « {seq['nom']} ».")

    def arreter(self, raison):
        """Stop : retour au début de la séquence puis pause. Les séquences commencent par du noir."""
        self.envoyer("stop")
        if self.plage_en_cours:
            self.plage_en_cours["lancee"] = False
        self.boucle = None
        self.pause_depuis = None
        self.stoppe = True
        self.noter(f"Stop : {raison}.")

    def tic(self):
        with self.verrou:
            self.recharger_si_modifie()
            t = time.time()
            maintenant = datetime.now()
            if self.suspendu_jusqua and t >= self.suspendu_jusqua:
                self.suspendu_jusqua = None
            if t < self.pret_a:
                return
            fenetre = planning.fenetre_active(self.reglages, maintenant)
            if not self.arret_initial_fait:
                self.arret_initial_fait = True
                if not fenetre and not self.manuel:
                    self.arreter("hors plage au démarrage, par sécurité")
            if self.pause_depuis:
                return
            if self.boucle and t < self.boucle["fin"] + self.boucle.get("pause", 0):
                return
            self.boucle = None

            if self.manuel:
                seq = planning.sequence(self.reglages, self.manuel["sequence"])
                if seq:
                    return self.lancer(seq, "manuel")
                self.manuel = None

            if fenetre and self.suspendu_jusqua:
                return  # Stop pendant la plage : on attend sa fin ou « Reprendre »
            pc = self.plage_en_cours
            if fenetre:
                p = fenetre["plage"]
                cle = fenetre["debut"].isoformat()
                seq = planning.sequence(self.reglages, p["sequence"])
                if not seq:
                    return
                if not pc or pc["cle"] != cle:
                    # Démarrage de plage, ou reprise après coupure : on estime les boucles déjà passées.
                    cycle = planning.duree_boucle(self.reglages, p) + float(p.get("pause", 0))
                    deja = int((maintenant - fenetre["debut"]).total_seconds() // cycle) if cycle > 0 else 0
                    pc = self.plage_en_cours = {"cle": cle, "boucles": p["boucles"],
                                                "jouees": min(deja, p["boucles"]), "terminee": False}
                    self.sequence_chargee = None
                    self.appliquer_mode(p.get("mode_lecture"))
                    if deja:
                        self.noter(f"Reprise de la plage « {p.get('nom')} » en cours.")
                pc["boucles"] = p["boucles"]  # nombre modifié pendant la plage
                if pc["terminee"]:
                    return
                if pc["jouees"] < pc["boucles"] and maintenant < fenetre["fin"]:
                    auto = planning.mode_plage(self.reglages, p)["seul"] and pc.get("lancee", False)
                    pc["jouees"] += 1
                    pc["lancee"] = True
                    return self.lancer(seq, "planning", p.get("pause", 0), pc["jouees"], pc["boucles"], auto,
                                       planning.duree_boucle(self.reglages, p))
                pc["terminee"] = True
                return self.arreter(f"fin de la plage « {p.get('nom')} », dernière boucle terminée")
            if pc:
                self.plage_en_cours = None
                if not pc["terminee"]:
                    self.arreter("fin de plage, dernière boucle terminée")

    # -- ordres venant de la page web ----------------------------------------
    def ordre(self, o):
        action = o.get("action")
        t = time.time()
        with self.verrou:
            if action == "play":
                if self.pause_depuis and self.boucle and o.get("sequence") in (None, self.boucle["sequence"]):
                    self.envoyer("play")
                    self.boucle["fin"] += t - self.pause_depuis
                    self.pause_depuis = None
                    return self.noter("Play : reprise après la pause.")
                seq = planning.sequence(self.reglages, o.get("sequence"))
                if not seq:
                    return self.noter("Ordre ignoré : séquence inconnue.", logging.WARNING)
                if self.boucle and self.boucle["sequence"] == seq["index"] and not self.pause_depuis:
                    if self.boucle["origine"] == "planning":
                        self.manuel = {"sequence": seq["index"]}
                        self.boucle["origine"] = "manuel"
                        return self.noter("Play : la lecture continue en manuel, jusqu'au Stop.")
                    return
                self.manuel = {"sequence": seq["index"]}
                self.suspendu_jusqua = None
                self.pret_a = min(self.pret_a, t)
                self.lancer(seq, "manuel")
            elif action == "pause":
                if self.boucle and not self.pause_depuis:
                    self.envoyer("pause")
                    self.pause_depuis = t
                    self.noter("Pause.")
            elif action == "stop":
                fenetre = planning.fenetre_active(self.reglages, datetime.now())
                self.manuel = None
                if fenetre:
                    self.suspendu_jusqua = fenetre["fin"].timestamp()
                self.arreter("demandé depuis l'interface" + (
                    f", plage suspendue jusqu'à {fenetre['fin']:%H:%M}" if fenetre else ""))
            elif action == "reprendre":
                self.suspendu_jusqua = None
                self.noter("Planning repris.")
            elif action == "volume":
                valeur = max(0.0, min(1.0, float(o.get("valeur", 0))))
                self.envoyer("volume", valeur=valeur)
                self.enregistrer_niveau("volume", valeur)
                self.noter(f"Volume : {round(valeur * 100)} % (manuel).")
            elif action == "boutons":
                threading.Thread(target=self.appuyer, args=(o,), daemon=True).start()
            elif action == "etat_minimad":
                self.envoyer("etat_minimad")
                self.noter("Demande d'état envoyée au MiniMad (SYNC).")
            elif action == "regler_heure":
                self.regler_heure(float(o["timestamp"]))
            elif action == "redemarrer_minimad":
                threading.Thread(target=self.redemarrer_minimads, daemon=True).start()
            elif action == "eteindre":
                self.eteindre()
            else:
                self.noter(f"Ordre inconnu ignoré : {action!r}.", logging.WARNING)

    BOUTONS = ("red", "yellow", "blue", "up", "down", "left", "right")

    def appuyer(self, o):
        """Émule les boutons physiques du MiniMad (adresses du modèle TouchOSC officiel).
        appuis : boutons tenus ensemble, dans l'ordre ; duree : temps d'appui en secondes."""
        appuis = [b for b in o.get("appuis", []) if b in self.BOUTONS][:3]
        if not appuis:
            return
        duree = max(0.05, min(5.0, float(o.get("duree", 0.15))))
        for b in appuis:
            self.envoyer_brut(f"/{b}_button", 1.0)
            time.sleep(0.08)
        time.sleep(duree)
        for b in reversed(appuis):
            self.envoyer_brut(f"/{b}_button", 0.0)
            time.sleep(0.05)
        noms = {"red": "Rouge", "yellow": "Jaune", "blue": "Bleu", "up": "Haut", "down": "Bas",
                "left": "Gauche", "right": "Droite"}
        with self.verrou:
            self.noter("Bouton MiniMad : " + " + ".join(noms[b] for b in appuis) + (" (long)" if duree >= 1 else "") + ".")

    def regler_heure(self, horodatage):
        texte = datetime.fromtimestamp(horodatage).strftime("%d/%m/%Y %H:%M:%S")
        if self.simulation:
            return self.noter(f"(simulation) Heure réglée sur {texte}.")
        try:
            subprocess.run(["timedatectl", "set-ntp", "false"], timeout=5)
            subprocess.run(["date", "-s", f"@{int(horodatage)}"], check=True, timeout=5)
            subprocess.run(["hwclock", "-w"], timeout=10)
            self.noter(f"Heure réglée depuis le téléphone : {texte} (module RTC mis à jour).")
        except (OSError, subprocess.SubprocessError) as erreur:
            self.noter(f"Réglage de l'heure impossible : {erreur}", logging.WARNING)

    def redemarrer_minimads(self):
        for m in self.reglages["minimads"]:
            if self.simulation:
                self.noter(f"(simulation) Redémarrage de {m['nom']}.")
                continue
            cible = f"{self.reglages['ssh_minimad']}@{m['ip']}"
            r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                                "-o", "StrictHostKeyChecking=accept-new", cible, "sudo", "reboot"],
                               capture_output=True, text=True, timeout=20)
            if r.returncode in (0, 255) and "denied" not in r.stderr.lower():
                self.noter(f"{m['nom']} redémarre.")
            else:
                self.noter(f"Redémarrage de {m['nom']} impossible : {r.stderr.strip()[:200]}", logging.WARNING)
        with self.verrou:
            self.boucle = None
            self.sequence_chargee = None
            self.pret_a = time.time() + self.reglages["attente_demarrage_minimad"]

    def eteindre(self):
        self.manuel = None
        self.envoyer("eteindre")
        self.noter("Extinction : MiniMad éteint proprement, puis le Raspberry dans 5 s.")
        if not self.simulation:
            threading.Timer(5, lambda: subprocess.run(["systemctl", "poweroff"])).start()

    # -- surveillance et état -----------------------------------------------
    def surveiller(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            while True:
                appareils = [("MiniMad", a) for a in self.reglages["minimads"]] + \
                            [("PixLite", a) for a in self.reglages["pixlites"]]
                resultats = pool.map(lambda a: True if self.simulation else ping(a[1]["ip"]), appareils)
                for (genre, a), ok in zip(appareils, resultats):
                    precedent = self.appareils.get(a["ip"])
                    if precedent is None or precedent["joignable"] != ok:
                        if precedent is not None:
                            self.noter(f"{a['nom']} ({a['ip']}) {'de nouveau joignable' if ok else 'injoignable'}.",
                                       logging.INFO if ok else logging.WARNING)
                        if genre == "MiniMad" and ok and precedent is not None and not precedent["joignable"]:
                            with self.verrou:  # il a redémarré : on attend qu'il soit prêt puis on relance
                                self.boucle = None
                                self.sequence_chargee = None
                                self.pret_a = time.time() + self.reglages["attente_demarrage_minimad"]
                        precedent = {"joignable": ok, "depuis": datetime.now().isoformat(timespec="seconds")}
                    self.appareils[a["ip"]] = dict(precedent, nom=a["nom"], ip=a["ip"], genre=genre)
                self.systeme = lire_systeme()
                if not self.simulation and time.time() - self.derniere_synchro_rtc > 3600:
                    self.derniere_synchro_rtc = time.time()
                    synchroniser_rtc()
                time.sleep(20)

    def etat(self):
        with self.verrou:
            maintenant = datetime.now()
            t = time.time()
            fenetre = planning.fenetre_active(self.reglages, maintenant)
            prochaine = planning.prochaine_fenetre(self.reglages, maintenant)
            pc = self.plage_en_cours
            if t < self.pret_a:
                mode = "attente_minimad"
            elif self.pause_depuis:
                mode = "pause"
            elif self.manuel:
                mode = "manuel"
            elif self.suspendu_jusqua:
                mode = "suspendu"
            elif self.boucle or (pc and not pc["terminee"] and fenetre):
                mode = "planning"
            else:
                mode = "repos"

            def plage(f):
                if not f:
                    return None
                return {"debut": f["debut"].isoformat(), "fin": f["fin"].isoformat(),
                        "nom": f["plage"].get("nom"), "sequence": f["plage"]["sequence"],
                        "boucles": f["plage"].get("boucles")}

            boucle = None
            if self.boucle:
                reference = self.pause_depuis or t
                boucle = dict(self.boucle, en_cours=reference < self.boucle["fin"], ecoule=reference - self.boucle["debut"])
            return {
                "version": VERSION,
                "simulation": self.simulation,
                "horodatage": t,
                "maintenant": maintenant.isoformat(timespec="seconds"),
                "mode": mode,
                "pret_dans": max(0, int(self.pret_a - t)),
                "boucle": boucle,
                "pause_depuis": self.pause_depuis,
                "manuel": self.manuel,
                "suspendu_jusqua": self.suspendu_jusqua,
                "plage_en_cours": pc,
                "boucles_restantes": max(0, pc["boucles"] - pc["jouees"]) if pc and not pc["terminee"] else None,
                "stoppe": self.stoppe,
                "sequence_chargee": self.sequence_chargee,
                "fenetre": plage(fenetre),
                "prochaine": plage(prochaine),
                "appareils": list(self.appareils.values()),
                "systeme": self.systeme,
                "niveaux": {"volume": self.niveaux.get("volume"), "mode_lecture": self.niveaux.get("mode_lecture")},
                "evenements": list(self.evenements)[-40:],
                "retour_minimad": [dict(adresse=a, **v) for a, v in sorted(self.retour.items())][:40],
            }

    def ecrire_etat(self):
        try:
            commun.ecrire_json_sur(commun.FICHIER_ETAT, self.etat())
        except OSError as erreur:
            journal.warning("État non écrit : %s", erreur)

    def ecouter_ordres(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", commun.PORT_COMMANDES))
        while True:
            donnees, _ = s.recvfrom(65536)
            try:
                self.ordre(json.loads(donnees.decode("utf-8")))
                self.ecrire_etat()
            except Exception as erreur:  # un ordre mal formé ne doit jamais arrêter le moteur
                self.noter(f"Ordre refusé : {erreur}", logging.WARNING)

    def ecouter_minimad(self):
        """Retour d'état du MiniMad (ce que TouchOSC affiche après SYNC). Lu et affiché, pas encore utilisé."""
        while True:
            try:
                hote, (adresse, valeurs) = self.osc.recevoir()
            except (OSError, ValueError, IndexError):
                time.sleep(1)
                continue
            with self.verrou:
                if not self.retour:
                    self.noter(f"Premier retour d'état reçu du MiniMad ({hote}).")
                self.retour[adresse] = {"valeurs": valeurs, "t": datetime.now().isoformat(timespec="seconds")}

    def tourner(self):
        threading.Thread(target=self.ecouter_ordres, daemon=True).start()
        threading.Thread(target=self.ecouter_minimad, daemon=True).start()
        threading.Thread(target=self.surveiller, daemon=True).start()
        while True:
            try:
                self.tic()
            except Exception:
                journal.exception("Erreur dans le moteur (il continue)")
            self.ecrire_etat()
            notifier_systemd()
            time.sleep(0.5)


def synchroniser_rtc():
    """Quand le Raspberry a l'heure d'internet (chez toi, ou partage 4G), on la recopie dans le module RTC."""
    try:
        r = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                           capture_output=True, text=True, timeout=5)
        if r.stdout.strip() == "yes" and os.path.exists("/dev/rtc0"):
            subprocess.run(["hwclock", "-w"], timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


def notifier_systemd():
    """Chien de garde systemd : si le moteur se fige, systemd le relance."""
    adresse = os.environ.get("NOTIFY_SOCKET")
    if not adresse:
        return
    if adresse.startswith("@"):
        adresse = "\0" + adresse[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.sendto(b"READY=1\nWATCHDOG=1", adresse)
    except OSError:
        pass


def main():
    parser = argparse.ArgumentParser(description="Moteur de planning LumiCalendar")
    parser.add_argument("--simulation", action="store_true", help="MiniMad simulé, rien n'est envoyé au réseau")
    parser.add_argument("--port-simulation", type=int, default=11111)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    Moteur(simulation=args.simulation, port_simulation=args.port_simulation).tourner()


if __name__ == "__main__":
    main()
