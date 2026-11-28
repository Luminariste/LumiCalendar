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

ACTIONS_OSC_LIBRES = ("/play", "/pause", "/replay", "/next_media", "/previous_media")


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
        self.osc = EmetteurOSC()
        self.verrou = threading.RLock()
        self.evenements = collections.deque(maxlen=100)
        self.reglages = commun.lire_reglages()
        self.mtime_reglages = self._mtime()
        self.niveaux = commun.lire_json(commun.FICHIER_NIVEAUX, {}) or {}
        self.boucle = None          # boucle en cours : sequence, debut, fin (horodatages)
        self.manuel = None          # lecture manuelle prioritaire
        self.suspendu_jusqua = None  # après un arrêt pendant une plage
        self.sequence_chargee = None
        self.fenetre_lancee = None  # début de la plage pour laquelle on a déjà joué
        self.refus_fin_heure = None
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
        self.evenements.extendleft(reversed(ancien.get("evenements", [])[-60:]))
        boucle = ancien.get("boucle")
        if boucle and boucle.get("fin", 0) > time.time():
            boucle.pop("en_cours", None)
            self.boucle = boucle
            self.sequence_chargee = boucle["sequence"]
            if boucle.get("origine") == "planning":
                f = planning.fenetre_active(self.reglages, datetime.now())
                self.fenetre_lancee = f["fin"] if f else datetime.now()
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

    def appliquer_niveaux(self, seq):
        """Un seul message par niveau, et seulement s'il change : chaque envoi écrit sur la SD du MiniMad."""
        if not self.reglages["envoyer_niveaux"]:
            return
        for nom, commande in (("volume", "volume"), ("luminosite", "luminosite")):
            valeur = seq.get(nom)
            if valeur is None:  # « inchangé » : on rétablit seulement un niveau coupé par un arrêt
                valeur = self.niveaux.get("avant_arret", {}).get(nom)
            if valeur is None or self.niveaux.get(nom) == valeur:
                continue
            self.envoyer(commande, valeur=float(valeur))
            self.enregistrer_niveau(nom, valeur)
            self.noter(f"{'Volume' if nom == 'volume' else 'Luminosité'} réglé à {round(valeur * 100)} % "
                       f"pour « {seq['nom']} ».")

    # -- lecture ----------------------------------------------------------
    def lancer(self, seq, origine):
        maintenant = time.time()
        self.appliquer_niveaux(seq)
        if self.sequence_chargee != seq["index"] or self.reglages["charger_a_chaque_boucle"]:
            self.envoyer("charger", index=seq["index"])
            self.sequence_chargee = seq["index"]
        self.envoyer("lancer", index=seq["index"])
        self.boucle = {"sequence": seq["index"], "nom": seq["nom"], "debut": maintenant,
                       "fin": maintenant + float(seq["duree"]), "origine": origine}
        if origine == "manuel" and self.manuel and self.manuel.get("boucles") is not None:
            self.manuel["boucles"] -= 1
        self.noter(f"Boucle lancée : « {seq['nom']} » ({'manuel' if origine == 'manuel' else 'planning'}).")

    def arreter(self, raison):
        methode = self.reglages["methode_arret"]
        if methode == "sequence_noire":
            self.envoyer("charger", index=self.reglages["sequence_noire"])
            self.envoyer("lancer", index=self.reglages["sequence_noire"])
            self.sequence_chargee = self.reglages["sequence_noire"]
        elif methode == "niveaux_a_zero":
            if self.niveaux.get("volume") != 0.0 or self.niveaux.get("luminosite") != 0.0:
                self.niveaux["avant_arret"] = {"volume": self.niveaux.get("volume", 1.0),
                                               "luminosite": self.niveaux.get("luminosite", 1.0)}
            self.envoyer("luminosite", valeur=0.0)
            self.envoyer("volume", valeur=0.0)
            self.enregistrer_niveau("luminosite", 0.0)
            self.enregistrer_niveau("volume", 0.0)
        else:
            self.envoyer("pause")
        self.boucle = None
        self.noter(f"Arrêt : {raison}.")

    def cible(self, maintenant):
        """Que doit-on jouer maintenant ? Renvoie (séquence, mode de fin, heure de fin, origine) ou None."""
        if self.manuel:
            fin = self.manuel.get("jusqua")
            fin = datetime.fromtimestamp(fin) if fin else None
            if self.manuel.get("boucles") == 0 or (fin and maintenant >= fin):
                self.manuel = None
                self.noter("Lecture manuelle terminée : retour au planning.")
            else:
                return self.manuel["sequence"], "terminer" if fin is None else self.manuel["fin_mode"], fin, "manuel"
        fenetre = planning.fenetre_active(self.reglages, maintenant)
        if not fenetre:
            return None
        if self.suspendu_jusqua and maintenant.timestamp() < self.suspendu_jusqua:
            return None
        p = fenetre["plage"]
        return p["sequence"], p.get("fin_mode", "terminer"), fenetre["fin"], "planning"

    def tic(self):
        with self.verrou:
            self.recharger_si_modifie()
            t = time.time()
            maintenant = datetime.now()
            if self.suspendu_jusqua and t >= self.suspendu_jusqua:
                self.suspendu_jusqua = None
            if t < self.pret_a:
                return
            if not self.arret_initial_fait:
                self.arret_initial_fait = True
                if (not planning.fenetre_active(self.reglages, maintenant) and not self.manuel
                        and self.reglages["methode_arret"] != "pause"):
                    self.arreter("hors plage au démarrage, par sécurité")
            if self.boucle and t < self.boucle["fin"] + self.reglages["pause_entre_boucles"]:
                return
            if self.boucle:
                self.boucle = None
            choix = self.cible(maintenant)
            if not choix:
                if self.fenetre_lancee:
                    self.fenetre_lancee = None
                    self.noter("Fin de plage : la dernière boucle est allée au bout.")
                return
            index, fin_mode, fin, origine = choix
            seq = planning.sequence(self.reglages, index)
            if not seq:
                self.noter(f"Séquence {index} introuvable dans les réglages.", logging.WARNING)
                return
            if fin_mode == "heure" and fin and maintenant + timedelta(seconds=seq["duree"]) > fin:
                if self.refus_fin_heure != fin:
                    self.refus_fin_heure = fin
                    self.noter(f"Pas de nouvelle boucle : elle dépasserait {fin:%H:%M}.")
                if origine == "manuel":
                    self.manuel = None
                return
            if origine == "planning" and self.fenetre_lancee is None:
                self.fenetre_lancee = fin
                self.sequence_chargee = None
            self.lancer(seq, origine)

    # -- ordres venant de la page web ----------------------------------------
    def ordre(self, o):
        action = o.get("action")
        with self.verrou:
            if action == "jouer":
                seq = planning.sequence(self.reglages, o.get("sequence"))
                if not seq:
                    return self.noter("Ordre ignoré : séquence inconnue.", logging.WARNING)
                jusqua = None
                if o.get("jusqua"):
                    h, m = (int(x) for x in o["jusqua"].split(":"))
                    fin = datetime.now().replace(hour=h, minute=m, second=0, microsecond=0)
                    if fin <= datetime.now():
                        fin += timedelta(days=1)
                    jusqua = fin.timestamp()
                boucles = int(o["boucles"]) if o.get("boucles") else None
                self.manuel = {"sequence": seq["index"], "boucles": boucles, "jusqua": jusqua,
                               "fin_mode": o.get("fin_mode", "terminer")}
                self.suspendu_jusqua = None
                self.pret_a = min(self.pret_a, time.time())
                self.sequence_chargee = None
                self.boucle = None  # le mode manuel démarre tout de suite
                self.noter("Lecture manuelle demandée : " + (
                    f"{boucles} boucle(s)" if boucles else f"jusqu'à {o['jusqua']}" if jusqua else "en continu"
                ) + ".")
            elif action == "arret":
                fenetre = planning.fenetre_active(self.reglages, datetime.now())
                self.manuel = None
                if fenetre:
                    self.suspendu_jusqua = fenetre["fin"].timestamp()
                self.arreter("demandé depuis l'interface" + (
                    f", planning suspendu jusqu'à {fenetre['fin']:%H:%M}" if fenetre else ""))
            elif action == "reprendre":
                self.suspendu_jusqua = None
                self.noter("Planning repris.")
            elif action in ("volume", "luminosite"):
                valeur = max(0.0, min(1.0, float(o.get("valeur", 0))))
                self.envoyer(action, valeur=valeur)
                self.enregistrer_niveau(action, valeur)
                self.noter(f"{'Volume' if action == 'volume' else 'Luminosité'} : {round(valeur * 100)} % (manuel).")
            elif action == "osc" and o.get("adresse") in ACTIONS_OSC_LIBRES:
                self.envoyer_brut(o["adresse"])
                self.noter(f"Commande manuelle {o['adresse']}.")
            elif action == "regler_heure":
                self.regler_heure(float(o["timestamp"]))
            elif action == "redemarrer_minimad":
                threading.Thread(target=self.redemarrer_minimads, daemon=True).start()
            elif action == "eteindre":
                self.eteindre()
            else:
                self.noter(f"Ordre inconnu ignoré : {action!r}.", logging.WARNING)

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
            if t < self.pret_a:
                mode = "attente_minimad"
            elif self.manuel:
                mode = "manuel"
            elif self.suspendu_jusqua:
                mode = "suspendu"
            elif self.boucle:
                mode = "planning"
            elif fenetre:
                mode = "planning"
            else:
                mode = "repos"

            def plage(f):
                if not f:
                    return None
                return {"debut": f["debut"].isoformat(), "fin": f["fin"].isoformat(),
                        "nom": f["plage"].get("nom"), "sequence": f["plage"]["sequence"]}

            return {
                "version": VERSION,
                "simulation": self.simulation,
                "horodatage": t,
                "maintenant": maintenant.isoformat(timespec="seconds"),
                "mode": mode,
                "pret_dans": max(0, int(self.pret_a - t)),
                "boucle": dict(self.boucle, en_cours=t < self.boucle["fin"]) if self.boucle else None,
                "manuel": self.manuel,
                "suspendu_jusqua": self.suspendu_jusqua,
                "fenetre": plage(fenetre),
                "prochaine": plage(prochaine),
                "appareils": list(self.appareils.values()),
                "systeme": self.systeme,
                "niveaux": self.niveaux,
                "evenements": list(self.evenements)[-40:],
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

    def tourner(self):
        threading.Thread(target=self.ecouter_ordres, daemon=True).start()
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
