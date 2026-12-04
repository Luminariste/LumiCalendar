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

from . import VERSION, commun, planning, relais, textes
from .osc import EmetteurOSC

journal = logging.getLogger("lumi-moteur")



def uptime_systeme():
    if commun.MAC:  # depuis le démarrage du Mac (kern.boottime : { sec = 1701600000, usec = 0 } ...)
        try:
            r = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=2)
            return max(0.0, time.time() - int(r.stdout.split("sec =")[1].split(",")[0]))
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            return 10_000.0
    try:
        with open("/proc/uptime") as f:
            return float(f.read().split()[0])
    except OSError:
        return 10_000.0


def lire_systeme():
    if commun.MAC:
        return {"uptime": int(uptime_systeme()), "veille_bloquee": veille_bloquee()}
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


# Mode Mac : le MiniMad continue de tourner (joignable pour l'export MadMapper), seuls ses paquets
# Art-Net sortants (UDP 6454) sont bloqués par son pare-feu. La règle n'est pas gardée au redémarrage
# du MiniMad : débrancher puis rebrancher le MiniMad rétablit toujours l'Art-Net.
REGLE_ARTNET = "OUTPUT -p udp --dport 6454 -j DROP"
SCRIPT_COUPER = ("sudo -n sh -c 'command -v iptables >/dev/null || exit 3; "
                 f"iptables -C {REGLE_ARTNET} 2>/dev/null && exit 0; iptables -I {REGLE_ARTNET} && echo nouveau'")
SCRIPT_RENDRE = ("sudo -n sh -c 'command -v iptables >/dev/null || exit 3; "
                 f"while iptables -D {REGLE_ARTNET} 2>/dev/null; do :; done'")
DUREE_MODE_MAC = 4 * 3600  # fin automatique, au cas où on oublie de rendre la main
# Relais Mac / Raspberry : un seul pilote le MiniMad (voir relais.py).
DUREE_RELAIS = 20      # Raspberry : sans nouvelles du Mac pendant ce temps, il reprend la main
ATTENTE_REPRISE = 8    # Raspberry : « Reprendre la main » laisse le temps au Mac de se taire
PERIODE_RELAIS = 5     # Mac : relais envoyé au Raspberry toutes les 5 s
VERIF_RELAIS_MAX = 15  # Mac : sans vérification récente (veille du Mac), rien n'est envoyé au MiniMad
ORDRES_MINIMAD = ("play", "pause", "stop", "stop_fin_boucle", "reprendre", "boutons", "redemarrer_minimad",
                  "volume", "etat_minimad", "eteindre", "mode_mac")


def veille_bloquee():
    """Mac : l'application lance « caffeinate » et note son numéro de processus."""
    try:
        pid = int(os.environ.get("LUMI_CAFFEINATE", "0"))
        if pid <= 0:
            return False
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def ping(ip):
    # Sur Mac, -W est en millisecondes : on utilise -t (délai total en secondes).
    options = ["-t", "2"] if commun.MAC else ["-W", "1"]
    try:
        return subprocess.run(["ping", "-c", "1", *options, ip], stdout=subprocess.DEVNULL,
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
        self.manuel = None           # bouton Play : mémoire jouée en continu jusqu'au Stop
        self.suspendu_jusqua = None  # Stop pendant une plage : la plage ne reprend pas avant sa fin
        self.plage_en_cours = None   # cle (début), boucles, jouees, terminee
        self.lancer_tout_de_suite = False  # « Reprendre maintenant » : la grille est avancée, la plage finit plus tôt
        self.sequence_chargee = None
        self.stoppe = False          # le MiniMad attend en pause au début de la séquence (noir)
        self.appareils = {}
        self.systeme = {}
        self.derniere_synchro_rtc = 0.0
        attente = self.reglages["attente_demarrage_minimad"]
        reste = max(0.0, attente - uptime_systeme()) if not simulation and not commun.MAC else 0.0
        self.pret_a = time.time() + reste
        if reste:
            self.noter("attente_demarrage", s=int(reste))
        self.noter("demarre_sim" if simulation else "demarre", v=VERSION)
        self.arret_initial_fait = False
        self.signature_reprise = None
        self.verif_reprise_jusqua = 0.0
        self.mode_mac = commun.lire_json(commun.FICHIER_MODE_MAC)  # depuis, jusqua, minimads (ok / erreur)
        if self.mode_mac:
            self.mode_mac.setdefault("minimads", {})
            self.arret_initial_fait = True  # la surveillance remet le MiniMad en Stop s'il a redémarré
        # passif : ce LumiCalendar n'envoie rien au MiniMad.
        #   Raspberry : {"raison": "mac", "ip", "depuis", "jusqua", "reprise"} (le Mac pilote)
        #   Mac : {"raison": "raspberry", "ip", "depuis"} (le Raspberry pilote)
        self.passif = None
        self.raspberry = None          # Mac : dernier état lu du Raspberry
        self.verif_raspberry = 0.0     # Mac : heure de la dernière vérification (réussie ou non)
        self.adresse = None            # Mac : son adresse sur le réseau, montrée par le Raspberry
        self.reprendre_etat_precedent()
        if commun.MAC and not simulation:
            self.verifier_raspberry_au_demarrage()
        if not self.arret_initial_fait and not simulation and not self.mode_mac and not self.passif:
            self.preparer_reprise_apres_coupure()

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
        passif = ancien.get("passif")
        if passif and passif.get("raison") == "mac" and passif.get("jusqua", 0) > time.time():
            self.passif = passif
        boucle = ancien.get("boucle")
        if boucle and (boucle.get("fin", 0) > time.time() or self.pause_depuis):
            boucle.pop("en_cours", None)
            self.boucle = boucle
        self.arret_initial_fait = True
        self.noter("etat_repris")

    # -- Raspberry seul redémarré (débranché, plantage) pendant que le MiniMad joue ---------------
    def donnees_reprise(self):
        return {"boucle": self.boucle, "manuel": self.manuel, "plage_en_cours": self.plage_en_cours,
                "pause_depuis": self.pause_depuis, "suspendu_jusqua": self.suspendu_jusqua,
                "sequence_chargee": self.sequence_chargee}

    def sauver_reprise(self):
        """Écrit la boucle en cours sur la carte SD, seulement quand elle change (une fois par boucle)."""
        donnees = self.donnees_reprise()
        signature = json.dumps(donnees, sort_keys=True, default=str)
        if signature == self.signature_reprise or self.simulation:
            return
        self.signature_reprise = signature
        try:
            commun.ecrire_json_sur(commun.FICHIER_REPRISE, dict(donnees, horodatage=time.time()))
        except OSError as erreur:
            journal.warning("Reprise non écrite : %s", erreur)

    def preparer_reprise_apres_coupure(self):
        ancien = commun.lire_json(commun.FICHIER_REPRISE)
        if not ancien or not ancien.get("boucle") or ancien.get("pause_depuis"):
            return
        # Le Stop de démarrage attend le résultat (au plus 45 s).
        self.verif_reprise_jusqua = time.time() + 45
        threading.Thread(target=self.reprendre_apres_coupure, args=(ancien,), daemon=True).start()

    def uptime_minimad(self):
        m = self.reglages["minimads"][0]
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=4",
                            "-o", "StrictHostKeyChecking=accept-new",
                            f"{self.reglages['ssh_minimad']}@{m['ip']}", "cat", "/proc/uptime"],
                           capture_output=True, text=True, timeout=10)
        return float(r.stdout.split()[0]) if r.returncode == 0 and r.stdout.strip() else None

    def reprendre_apres_coupure(self, ancien):
        """Si le MiniMad n'a pas redémarré, il joue encore la boucle notée : on la laisse finir et on
        reprend le compte. S'il a redémarré (coupure générale) ou s'il ne répond pas : Stop habituel."""
        uptime = None
        try:
            while uptime is None and time.time() < self.verif_reprise_jusqua - 10:
                try:
                    uptime = self.uptime_minimad()
                except (OSError, subprocess.SubprocessError, ValueError):
                    uptime = None
                if uptime is None:
                    time.sleep(3)
            with self.verrou:
                b = dict(ancien["boucle"])
                t = time.time()
                if uptime is None or uptime < t - b["debut"] + 5 or self.arret_initial_fait:
                    return
                mode = self.mode_actuel()
                if mode and mode["seul"] and not b.get("pause"):
                    # Le MiniMad enchaîne seul : on retrouve la boucle qu'il joue maintenant.
                    longueur = b["fin"] - b["debut"]
                    if longueur > 0 and t >= b["fin"]:
                        k = int((t - b["debut"]) // longueur)
                        b["debut"] += k * longueur
                        b["fin"] += k * longueur
                elif t >= b["fin"]:
                    return  # boucle finie pendant la coupure : le MiniMad est au noir, Stop sans risque
                self.boucle = b
                self.manuel = ancien.get("manuel")
                self.plage_en_cours = ancien.get("plage_en_cours")
                self.suspendu_jusqua = ancien.get("suspendu_jusqua")
                self.sequence_chargee = ancien.get("sequence_chargee")
                self.stoppe = False
                self.arret_initial_fait = True
                self.pret_a = min(self.pret_a, t)
                self.noter("reprise_coupure", nom=b.get("nom"))
        finally:
            self.verif_reprise_jusqua = 0.0

    # -- utilitaires ------------------------------------------------------
    def _mtime(self):
        try:
            return os.stat(commun.FICHIER_REGLAGES).st_mtime
        except OSError:
            return None

    @property
    def langue(self):
        return self.reglages.get("langue", "fr")

    def noter(self, cle, niveau=logging.INFO, **valeurs):
        """Journal : le texte est écrit dans la langue des réglages."""
        texte = textes.t(self.langue, cle, **valeurs)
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
        if self.passif:  # l'autre LumiCalendar pilote : rien ne part vers le MiniMad
            journal.info("OSC non envoyé (relais) %s", adresse)
            return
        for m in self.reglages["minimads"]:
            hote, port = m["ip"], self.reglages["port_osc"]
            if self.simulation:
                hote, port = "127.0.0.1", self.port_simulation
            try:
                self.osc.envoyer(hote, port, adresse, *args)
            except OSError as erreur:
                self.noter("osc_impossible", logging.WARNING, ip=m["ip"], err=erreur)
        texte_args = " ".join(str(a) for a in args)
        journal.info("OSC %s %s", adresse, texte_args)

    def recharger_si_modifie(self):
        mtime = self._mtime()
        if mtime != self.mtime_reglages:
            self.mtime_reglages = mtime
            self.reglages = commun.lire_reglages()
            self.noter("reglages_recharges")

    def enregistrer_niveau(self, nom, valeur):
        self.niveaux[nom] = valeur
        try:
            commun.ecrire_json_sur(commun.FICHIER_NIVEAUX, self.niveaux)
        except OSError as erreur:
            self.noter("niveaux_impossible", logging.WARNING, err=erreur)

    def appliquer_volume(self, mem):
        """Un seul message, et seulement si le volume change : chaque envoi écrit sur la SD du MiniMad."""
        valeur = mem.get("volume")
        if valeur is None or self.niveaux.get("volume") == valeur:
            return
        self.envoyer("volume", valeur=float(valeur))
        self.enregistrer_niveau("volume", valeur)
        self.noter("volume_memoire", pct=round(valeur * 100), nom=mem["nom"])

    # -- lecture ----------------------------------------------------------
    def appliquer_mode(self, index):
        """Envoyé avant chaque lancement, même s'il n'a pas changé : le MiniMad peut être revenu au mode
        de son export (redémarrage, nouvel export depuis MadMapper)."""
        if index is None:
            return
        self.envoyer("mode_lecture", index=index)
        if self.niveaux.get("mode_lecture") != index:
            self.enregistrer_niveau("mode_lecture", index)
            self.noter("mode_envoye", mode=f"{index} · {commun.MODES_LECTURE[index]['nom']}")

    def mode_actuel(self):
        """Dernier mode envoyé au MiniMad (None si inconnu)."""
        index = self.niveaux.get("mode_lecture")
        return commun.MODES_LECTURE.get(index) if index is not None else None

    def lancer(self, mem, origine, pause=0.0, numero=None, total=None, relance_auto=False, duree=None, debut=None,
               mode=None):
        # debut : heure prévue sur la grille de la plage. La boucle suivante se cale dessus, sinon le
        # petit retard de chaque départ (jusqu'à 0,5 s) s'additionnerait et finirait par faire sauter une boucle.
        # Au plus 1 s rattrapée : la fin de la séquence (noir) n'est jamais raccourcie davantage.
        maintenant = time.time()
        if debut:
            maintenant = max(min(maintenant, debut), maintenant - 1.0)
        seq = planning.sequence(self.reglages, mem["sequence"])
        if not relance_auto:  # quand le MiniMad boucle seul, on ne fait que compter
            self.appliquer_mode(mode)
            self.appliquer_volume(mem)
            if self.sequence_chargee != seq["index"] or self.reglages["charger_a_chaque_boucle"]:
                self.envoyer("charger", index=seq["index"])
                self.sequence_chargee = seq["index"]
            self.envoyer("lancer", index=seq["index"])
            if self.stoppe:  # le MiniMad était en pause sur le noir du début
                self.envoyer("play")
                self.stoppe = False
        self.pause_depuis = None
        self.boucle = {"memoire": mem["id"], "sequence": seq["index"], "nom": mem["nom"],
                       "nom_sequence": seq["nom"], "debut": maintenant,
                       "fin": maintenant + float(duree or seq["duree"]), "pause": float(pause),
                       "origine": origine, "numero": numero, "total": total}
        if origine == "manuel":
            self.noter("boucle_manuel", nom=mem["nom"])
        else:
            self.noter("boucle_n", n=numero, total=total, nom=mem["nom"])

    def arreter(self, cle, **valeurs):
        """Stop : retour au début de la séquence puis pause. Les séquences commencent par du noir."""
        self.envoyer("stop")
        if self.plage_en_cours:
            self.plage_en_cours["lancee"] = False
        self.boucle = None
        self.pause_depuis = None
        self.stoppe = True
        self.noter(cle, **valeurs)

    def stop_complet(self, cle, **valeurs):
        """Stop de l'interface : la lecture s'arrête. Pendant une plage, elle est suspendue jusqu'à sa fin."""
        fenetre = planning.fenetre_active(self.reglages, datetime.now())
        self.manuel = None
        if fenetre:
            self.suspendu_jusqua = fenetre["fin"].timestamp()
            return self.arreter(cle + "_suspendu", h=f"{fenetre['fin']:%H:%M}", **valeurs)
        self.arreter(cle, **valeurs)

    def tic(self):
        with self.verrou:
            self.recharger_si_modifie()
            t = time.time()
            maintenant = datetime.now()
            if self.passif:
                if self.passif["raison"] != "mac" or t < self.passif["jusqua"]:
                    return
                self.reprendre_main_raspberry()
            if commun.MAC and self.reglages.get("raspberry_ip") and not self.simulation \
                    and t - self.verif_raspberry > VERIF_RELAIS_MAX:
                return  # le Mac sort de veille : on vérifie d'abord que le Raspberry n'a pas repris la main
            if self.mode_mac:
                if t >= self.mode_mac.get("jusqua", t + 1) and not self.mode_mac.get("fin_en_cours"):
                    self.mode_mac["fin_en_cours"] = True
                    self.noter("mac_fin_auto", h=DUREE_MODE_MAC // 3600)
                    threading.Thread(target=self.quitter_mode_mac, daemon=True).start()
                return  # le planning attend : rien n'est envoyé au MiniMad
            if self.suspendu_jusqua and t >= self.suspendu_jusqua:
                self.suspendu_jusqua = None
            if t < self.pret_a:
                return
            fenetre = planning.fenetre_active(self.reglages, maintenant)
            if not self.arret_initial_fait and t < self.verif_reprise_jusqua:
                return  # on demande encore au MiniMad s'il a redémarré
            if not self.arret_initial_fait:
                self.arret_initial_fait = True
                if not self.manuel and not self.boucle:
                    # Après un démarrage (Raspberry ou MiniMad), on ne sait pas ce que joue le MiniMad :
                    # Stop (noir), puis la plage reprend à sa prochaine boucle prévue.
                    self.arreter("stop_securite" if not fenetre else "stop_demarrage")
            if self.pause_depuis:
                return
            if self.boucle and self.boucle.get("stop_apres") and t >= self.boucle["fin"]:
                # « Arrêter à la fin de la boucle » : la séquence est allée jusqu'au bout (noir), puis Stop.
                return self.stop_complet("stop_fin_boucle", nom=self.boucle.get("nom"))
            if self.boucle and t < self.boucle["fin"] + self.boucle.get("pause", 0):
                return
            self.boucle = None

            if self.manuel:
                mem = planning.memoire(self.reglages, self.manuel.get("memoire"))
                if mem and planning.sequence(self.reglages, mem["sequence"]):
                    # Mode du MiniMad = dernier envoyé. Modes 3 et 4 : une seule fois, puis Stop.
                    # Modes 0, 1 et 2 : le MiniMad boucle seul, on compte sans relancer.
                    index_mode = self.manuel.get("mode")
                    if index_mode not in commun.MODES_LECTURE:
                        index_mode = mem.get("mode_lecture", 3)
                    m = commun.MODES_LECTURE[index_mode]
                    if self.manuel.get("lance") and not m["seul"]:
                        self.manuel = None
                        return self.arreter("fin_une_fois", nom=mem["nom"])
                    precedent = commun.MODES_LECTURE.get(self.manuel.get("mode_lance"))
                    auto = bool(m["seul"] and self.manuel.get("lance") and precedent and precedent["seul"])
                    self.manuel["lance"] = True
                    self.manuel["mode_lance"] = index_mode
                    return self.lancer(mem, "manuel", relance_auto=auto, mode=index_mode,
                                       duree=planning.duree_boucle(self.reglages, mem["id"], index_mode))
                self.manuel = None

            if fenetre and self.suspendu_jusqua:
                return  # Stop pendant la plage : on attend sa fin ou « Reprendre »
            pc = self.plage_en_cours
            if fenetre:
                return self.suivre_plage(fenetre, t)
            self.lancer_tout_de_suite = False
            if pc:
                self.plage_en_cours = None
                if not pc["terminee"]:
                    self.arreter("stop_fin")

    # Retard toléré pour lancer une boucle à son heure prévue. Au-delà, on attend la suivante.
    TOLERANCE = 5.0

    def suivre_plage(self, fenetre, t):
        """Les boucles d'une plage partent sur une grille fixe : début + n × (durée + pause).
        Après un Stop puis « Reprendre », un redémarrage ou une coupure, on n'improvise pas :
        le MiniMad reste en Stop (noir, début de séquence) jusqu'à la prochaine heure prévue."""
        p = fenetre["plage"]
        cle = fenetre["debut"].isoformat()
        mem = planning.memoire(self.reglages, p["memoire"])
        if not mem or not planning.sequence(self.reglages, mem["sequence"]):
            return
        pc = self.plage_en_cours
        if not pc or pc["cle"] != cle:
            pc = self.plage_en_cours = {"cle": cle, "boucles": p["boucles"], "jouees": 0, "terminee": False,
                                        "lancee": False, "origine": fenetre["debut"].timestamp()}
            self.sequence_chargee = None
            if t - pc["origine"] > self.TOLERANCE:
                self.noter("reprise_plage", nom=p.get("nom"))
        pc["boucles"] = p["boucles"]  # nombre modifié pendant la plage
        pc.setdefault("origine", fenetre["debut"].timestamp())
        if pc["terminee"]:
            return
        duree = planning.duree_plage(self.reglages, p)
        cycle = duree + float(p.get("pause", 0))
        ecoule = t - pc["origine"]
        n = int(ecoule // cycle) if cycle > 0 else 0
        if ecoule - n * cycle > self.TOLERANCE:
            n += 1  # trop tard pour celle-ci : on attend la suivante
        if n >= pc["boucles"]:
            pc["terminee"] = True
            pc["attente"] = None
            if self.stoppe:
                return self.noter("fin_plage_stop", nom=p.get("nom"))
            return self.arreter("stop_fin_plage", nom=p.get("nom"))
        depart = pc["origine"] + n * cycle
        if self.lancer_tout_de_suite:
            self.lancer_tout_de_suite = False
            if t < depart:  # la grille avance : même nombre de boucles, fin plus tôt
                pc["origine"] -= depart - t
                depart = t
        if t < depart:
            if pc.get("attente") != n:
                pc["attente"] = n
                if not self.stoppe:  # état du MiniMad inconnu : on le met au noir avant d'attendre
                    self.arreter("stop_attente")
                self.noter("attente_grille", h=datetime.fromtimestamp(depart).strftime("%H:%M:%S"),
                           n=n + 1, total=pc["boucles"])
            pc["depart_prevu"] = depart
            return
        # Le MiniMad enchaîne seul seulement si la boucle précédente vient de se finir sans interruption.
        auto = (planning.mode_plage(self.reglages, p)["seul"] and pc.get("lancee", False)
                and pc.get("derniere") == n - 1)
        pc.update(jouees=n + 1, lancee=True, derniere=n, attente=None, depart_prevu=None)
        return self.lancer(mem, "planning", p.get("pause", 0), n + 1, pc["boucles"], auto, duree, debut=depart,
                           mode=mem.get("mode_lecture", 3))

    def prochain_depart(self, fenetre, t):
        """Heure de la prochaine boucle sur la grille de la plage (ce que ferait « Reprendre à l'heure prévue »)."""
        p = fenetre["plage"]
        cle = fenetre["debut"].isoformat()
        pc = self.plage_en_cours if self.plage_en_cours and self.plage_en_cours.get("cle") == cle else {}
        origine = pc.get("origine", fenetre["debut"].timestamp())
        cycle = planning.duree_plage(self.reglages, p) + float(p.get("pause", 0))
        if cycle <= 0:
            return None
        ecoule = t - origine
        n = int(ecoule // cycle)
        if ecoule - n * cycle > self.TOLERANCE:
            n += 1
        if n >= p["boucles"]:
            return None
        return {"n": n + 1, "total": p["boucles"], "depart": origine + n * cycle}

    # -- ordres venant de la page web ----------------------------------------
    def ordre(self, o):
        action = o.get("action")
        t = time.time()
        with self.verrou:
            if action == "relais":
                return self.recevoir_relais(o, t)
            if action == "relais_reprendre":  # Raspberry : « Reprendre la main »
                if self.passif and self.passif["raison"] == "mac" and not self.passif.get("reprise"):
                    self.passif.update(reprise=True, jusqua=t + ATTENTE_REPRISE)
                    self.noter("relais_reprise_demandee")
                return
            if action == "prendre_main":  # Mac
                return threading.Thread(target=self.prendre_main, daemon=True).start()
            if action == "rendre_main":  # Mac
                return threading.Thread(target=self.rendre_main, daemon=True).start()
            if self.passif and action in ORDRES_MINIMAD:
                return self.noter("passif_ignore", logging.WARNING)
            if action == "mode_mac":
                return self.entrer_mode_mac()
            if action == "mode_mac_prolonger":
                if self.mode_mac:
                    self.mode_mac["jusqua"] = t + DUREE_MODE_MAC
                    self.sauver_mode_mac()
                    self.noter("mac_prolonge", h=datetime.fromtimestamp(self.mode_mac["jusqua"]).strftime("%H:%M"))
                return
            if action == "mode_mac_fin":
                if self.mode_mac and not self.mode_mac.get("fin_en_cours"):
                    self.mode_mac["fin_en_cours"] = True
                    threading.Thread(target=self.quitter_mode_mac, daemon=True).start()
                return
            if self.mode_mac and action in ("play", "pause", "stop", "stop_fin_boucle", "reprendre", "boutons",
                                            "redemarrer_minimad"):
                return self.noter("mac_ignore", logging.WARNING)
            if action == "play":
                if self.boucle:
                    self.boucle.pop("stop_apres", None)  # Play : on continue, l'arrêt prévu est annulé
                if self.pause_depuis and self.boucle and o.get("memoire") in (None, self.boucle.get("memoire")):
                    self.envoyer("play")
                    self.boucle["fin"] += t - self.pause_depuis
                    if self.plage_en_cours and self.boucle.get("origine") == "planning":
                        # la grille de la plage est décalée de la durée de la pause
                        self.plage_en_cours["origine"] = self.plage_en_cours.get("origine", t) + t - self.pause_depuis
                    self.pause_depuis = None
                    return self.noter("reprise_pause")
                mem = planning.memoire(self.reglages, o.get("memoire"))
                if not mem or not planning.sequence(self.reglages, mem["sequence"]):
                    return self.noter("memoire_inconnue", logging.WARNING)
                mode = o.get("mode")
                if mode not in commun.MODES_LECTURE:
                    mode = None
                if self.boucle and self.boucle.get("memoire") == mem["id"] and not self.pause_depuis:
                    # Même mémoire déjà en cours : on ne la coupe pas. Le mode choisi vaut dès la fin de cette boucle.
                    if self.boucle["origine"] == "planning":
                        self.manuel = {"memoire": mem["id"], "lance": True, "mode": mode,
                                       "mode_lance": self.niveaux.get("mode_lecture")}
                        self.boucle["origine"] = "manuel"
                        return self.noter("continue_manuel")
                    if self.manuel:
                        self.manuel["mode"] = mode
                    return
                self.manuel = {"memoire": mem["id"], "lance": False, "mode": mode}
                self.suspendu_jusqua = None
                self.pret_a = min(self.pret_a, t)
                self.boucle = None
                self.pause_depuis = None
                self.tic()
            elif action == "pause":
                if self.boucle and not self.pause_depuis:
                    self.envoyer("pause")
                    self.pause_depuis = t
                    self.noter("pause")
            elif action == "stop":
                self.stop_complet("stop_interface")
            elif action == "stop_fin_boucle":
                if not self.boucle:
                    return
                if o.get("annuler"):
                    if self.boucle.pop("stop_apres", None):
                        self.noter("stop_fin_boucle_annule")
                    return
                if not self.boucle.get("stop_apres"):
                    self.boucle["stop_apres"] = True
                    self.noter("stop_fin_boucle_prevu", nom=self.boucle.get("nom"),
                               h=datetime.fromtimestamp(self.boucle["fin"]).strftime("%H:%M:%S"))
            elif action == "reprendre":
                self.suspendu_jusqua = None
                self.lancer_tout_de_suite = bool(o.get("maintenant"))
                self.noter("planning_repris_maintenant" if self.lancer_tout_de_suite else "planning_repris")
            elif action == "volume":
                valeur = max(0.0, min(1.0, float(o.get("valeur", 0))))
                self.envoyer("volume", valeur=valeur)
                self.enregistrer_niveau("volume", valeur)
                self.noter("volume_manuel", pct=round(valeur * 100))
            elif action == "boutons":
                threading.Thread(target=self.appuyer, args=(o,), daemon=True).start()
            elif action == "etat_minimad":
                self.envoyer("etat_minimad")
                self.noter("sync")
            elif action == "regler_heure":
                self.regler_heure(float(o["timestamp"]))
            elif action == "redemarrer_minimad":
                threading.Thread(target=self.redemarrer_minimads, daemon=True).start()
            elif action == "eteindre":
                self.eteindre()
            elif action == "cle_minimad":
                threading.Thread(target=self.installer_cle, args=(str(o.get("mot_de_passe") or "raspberry"),),
                                 daemon=True).start()
            else:
                self.noter("ordre_inconnu", logging.WARNING, a=repr(action))

    # -- mode Mac : MadMapper pilote les lumières depuis le Mac ------------------------------------
    def sauver_mode_mac(self):
        if self.simulation:
            return
        try:
            if self.mode_mac:
                donnees = {k: v for k, v in self.mode_mac.items() if k in ("depuis", "jusqua")}
                commun.ecrire_json_sur(commun.FICHIER_MODE_MAC, donnees)
            elif os.path.exists(commun.FICHIER_MODE_MAC):
                os.remove(commun.FICHIER_MODE_MAC)
        except OSError as erreur:
            journal.warning("Mode Mac non enregistré : %s", erreur)

    def ssh(self, m, script, delai=15):
        """Lance un script sur le MiniMad. Renvoie (ok, sortie, message d'erreur lisible)."""
        try:
            r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                                "-o", "StrictHostKeyChecking=accept-new",
                                f"{self.reglages['ssh_minimad']}@{m['ip']}", script],
                               capture_output=True, text=True, timeout=delai)
        except (OSError, subprocess.SubprocessError):
            return False, "", textes.t(self.langue, "ssh_injoignable_mac" if commun.MAC else "ssh_injoignable")
        if r.returncode == 0:
            return True, r.stdout, None
        erreur = r.stderr.strip()
        if r.returncode == 255:
            return False, "", textes.t(self.langue, "ssh_injoignable_mac" if commun.MAC else "ssh_injoignable")
        if r.returncode == 3:
            return False, "", textes.t(self.langue, "ssh_iptables")
        if "password" in erreur.lower() or "mot de passe" in erreur.lower():
            return False, "", textes.t(self.langue, "ssh_sudo")
        return False, "", (erreur or f"code {r.returncode}")[:200]

    def entrer_mode_mac(self):
        """Stop (noir), planning suspendu, puis Art-Net du MiniMad coupé. Action volontaire : une boucle
        en cours est coupée (l'interface demande confirmation)."""
        if self.mode_mac:
            return
        t = time.time()
        self.manuel = None
        self.arreter("mac_debut")
        self.mode_mac = {"depuis": t, "jusqua": t + DUREE_MODE_MAC, "minimads": {}}
        self.sauver_mode_mac()
        threading.Thread(target=self.couper_artnet, daemon=True).start()

    def couper_artnet(self, surveillance=False):
        for m in list(self.reglages["minimads"]):
            if self.simulation:
                ok, sortie, erreur = True, "" if surveillance else "nouveau", None
            else:
                ok, sortie, erreur = self.ssh(m, SCRIPT_COUPER)
            with self.verrou:
                if not self.mode_mac or self.mode_mac.get("fin_en_cours"):
                    return
                avant = self.mode_mac["minimads"].get(m["ip"], {})
                self.mode_mac["minimads"][m["ip"]] = {"nom": m["nom"], "ok": ok, "erreur": erreur}
                if ok and "nouveau" in sortie:
                    if surveillance:  # règle perdue : le MiniMad a redémarré et rejoue sa séquence
                        self.envoyer("stop")
                        self.stoppe = True
                        self.noter("mac_recoupe", nom=m["nom"])
                    else:
                        self.noter("mac_coupe", nom=m["nom"])
                elif ok and not avant.get("ok"):
                    self.noter("mac_coupe", nom=m["nom"])
                elif not ok and avant.get("erreur") != erreur:
                    self.noter("mac_coupe_ko", logging.WARNING, nom=m["nom"], err=erreur)

    def quitter_mode_mac(self):
        """Art-Net rétabli, puis comme après un démarrage : Stop (noir) et la plage reprend à sa
        prochaine boucle prévue. Jamais de séquence lancée au milieu."""
        for m in list(self.reglages["minimads"]):
            ok, _, erreur = (True, "", None) if self.simulation else self.ssh(m, SCRIPT_RENDRE)
            with self.verrou:
                if ok:
                    self.noter("mac_rendu", nom=m["nom"])
                else:
                    self.noter("mac_rendu_ko", logging.WARNING, nom=m["nom"], err=erreur)
        with self.verrou:
            self.mode_mac = None
            self.sauver_mode_mac()
            self.manuel = None
            self.suspendu_jusqua = None
            self.boucle = None
            self.pause_depuis = None
            self.sequence_chargee = None  # un export a pu changer la liste des séquences
            self.arret_initial_fait = False  # tic() : Stop, puis attente de la prochaine boucle prévue
            self.noter("mac_fin")

    # -- relais Mac / Raspberry -------------------------------------------------
    def etat_a_transmettre(self):
        return dict(self.donnees_reprise(), stoppe=self.stoppe,
                    niveaux={"volume": self.niveaux.get("volume"), "mode_lecture": self.niveaux.get("mode_lecture")})

    def adopter(self, etat, decalage):
        """Reprend l'état de l'autre LumiCalendar : la boucle en cours n'est pas coupée, la grille continue."""
        e = relais.recaler(etat, decalage)
        self.boucle = e["boucle"]
        self.manuel = e["manuel"]
        self.plage_en_cours = e["plage_en_cours"]
        self.pause_depuis = e["pause_depuis"]
        self.suspendu_jusqua = e["suspendu_jusqua"]
        self.sequence_chargee = e["sequence_chargee"]
        self.stoppe = bool(e["stoppe"])
        for nom, valeur in (e.get("niveaux") or {}).items():
            if valeur is not None and self.niveaux.get(nom) != valeur:
                self.enregistrer_niveau(nom, valeur)
        self.arret_initial_fait = True
        self.verif_reprise_jusqua = 0.0
        self.pret_a = min(self.pret_a, time.time())

    def recevoir_relais(self, o, t):
        """Raspberry : relais du Mac. Accepté si le Mac pilote déjà, s'il demande la main, ou si le
        Raspberry vient de démarrer et n'a encore rien envoyé."""
        if commun.MAC or self.mode_mac:
            return
        deja = bool(self.passif and self.passif["raison"] == "mac")
        if not (deja or o.get("prendre") or not self.arret_initial_fait):
            return  # le Raspberry a repris la main : le Mac le voit dans l'état et se tait
        if o.get("etat"):
            self.adopter(o["etat"], t - float(o.get("horodatage", t)))
        if o.get("fin"):
            if deja:
                self.passif = None
                self.noter("relais_rendu", ip=o.get("ip") or "?")
            return
        if deja and self.passif.get("reprise"):
            return  # « Reprendre la main » en cours : le Mac va se taire
        if not deja:
            self.noter("relais_mac", ip=o.get("ip") or "?")
        self.passif = {"raison": "mac", "ip": o.get("ip"), "depuis": self.passif["depuis"] if deja else t,
                       "jusqua": t + DUREE_RELAIS}

    def reprendre_main_raspberry(self):
        reprise = self.passif.get("reprise")
        self.passif = None
        self.noter("relais_repris" if reprise else "relais_expire")
        if not self.arret_initial_fait:
            return
        if self.boucle and time.time() >= self.boucle["fin"] + self.boucle.get("pause", 0):
            self.boucle = None

    def verifier_raspberry_au_demarrage(self):
        """Mac : si le Raspberry pilote déjà, le Mac attend « Prendre la main » au lieu d'envoyer un Stop."""
        ip = self.reglages.get("raspberry_ip")
        if not ip:
            return
        e = relais.lire_etat(ip)
        self.verif_raspberry = time.time()
        self.raspberry = self.resume_raspberry(e)
        if not e or not e.get("moteur_actif"):
            return
        p = e.get("passif") or {}
        if p.get("raison") == "mac" and not p.get("reprise"):  # le Mac redémarre : il garde la main
            self.adopter(e, time.time() - e["horodatage"])
            self.noter("relais_garde")
        else:
            self.passif = {"raison": "raspberry", "ip": ip, "depuis": time.time()}
            self.noter("raspberry_pilote", ip=ip)

    @staticmethod
    def resume_raspberry(e):
        if not e:
            return {"joignable": False}
        p = e.get("passif") or {}
        return {"joignable": True, "actif": bool(e.get("moteur_actif")), "version": e.get("version"),
                "mode": e.get("mode"), "attend": p.get("raison") == "mac" and not p.get("reprise")}

    def suivre_raspberry(self):
        """Mac : toutes les 5 s, relais au Raspberry (si le Mac pilote) puis lecture de son état."""
        while True:
            try:
                self.un_relais()
            except Exception:
                journal.exception("Relais vers le Raspberry")
            time.sleep(1 if self.passif else PERIODE_RELAIS)

    def un_relais(self):
        ip = self.reglages.get("raspberry_ip")
        if not ip:
            self.raspberry = None
            self.verif_raspberry = time.time()
            return
        with self.verrou:
            actif = not self.passif
            ordre = {"action": "relais", "ip": self.adresse, "horodatage": time.time(),
                     "etat": self.etat_a_transmettre()}
        if actif:
            relais.envoyer_ordre(ip, ordre)
        e = relais.lire_etat(ip)
        with self.verrou:
            self.raspberry = self.resume_raspberry(e)
            self.verif_raspberry = time.time()
            if actif and not self.passif and e and e.get("moteur_actif") and not self.raspberry["attend"]:
                # Le Raspberry a repris la main (bouton, ou Mac resté muet 45 s) : le Mac se tait.
                self.passif = {"raison": "raspberry", "ip": ip, "depuis": time.time()}
                self.noter("raspberry_repris", ip=ip)
                fin = dict(ordre, fin=True, horodatage=time.time(), etat=self.etat_a_transmettre())
            else:
                fin = None
        if fin:
            relais.envoyer_ordre(ip, fin)

    def prendre_main(self):
        """Mac : « Prendre la main ». Le Raspberry se tait, le Mac reprend son état sans rien couper."""
        ip = self.reglages.get("raspberry_ip")
        if not ip or not self.passif:
            return
        e = relais.lire_etat(ip)
        if not e or not e.get("moteur_actif"):
            with self.verrou:  # Raspberry absent ou arrêté : le Mac pilote (Stop puis grille, comme au démarrage)
                self.passif = None
                self.arret_initial_fait = False
                self.boucle = None
                self.noter("main_prise_seul")
            return
        relais.envoyer_ordre(ip, {"action": "relais", "prendre": True, "ip": self.adresse, "horodatage": time.time()})
        fin = time.time() + 6
        while time.time() < fin:
            time.sleep(0.7)
            e = relais.lire_etat(ip)
            if e and (e.get("passif") or {}).get("raison") == "mac":
                with self.verrou:
                    self.adopter(e, time.time() - e["horodatage"])
                    self.passif = None
                    self.verif_raspberry = time.time()
                    self.raspberry = self.resume_raspberry(e)
                    self.noter("main_prise", ip=ip)
                return
        with self.verrou:
            version = (e or {}).get("version") or "?"
            self.noter("main_refusee", logging.WARNING, v=version)

    def rendre_main(self, attendre=False):
        """Mac : rend la main au Raspberry avec l'état en cours (aussi quand l'application se ferme)."""
        ip = self.reglages.get("raspberry_ip")
        with self.verrou:
            if not ip or self.passif or self.simulation:
                return
            self.passif = {"raison": "raspberry", "ip": ip, "depuis": time.time()}
            ordre = {"action": "relais", "fin": True, "ip": self.adresse, "horodatage": time.time(),
                     "etat": self.etat_a_transmettre()}
            self.noter("main_rendue", ip=ip)
        relais.envoyer_ordre(ip, ordre, delai=2 if attendre else 2.5)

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
        noms = textes.BOUTONS.get(self.langue, textes.BOUTONS["fr"])
        with self.verrou:
            self.noter("bouton_long" if duree >= 1 else "bouton", noms=" + ".join(noms[b] for b in appuis))

    def regler_heure(self, horodatage):
        texte = datetime.fromtimestamp(horodatage).strftime("%d/%m/%Y %H:%M:%S")
        if self.simulation or commun.MAC:  # le Mac garde sa propre heure (réglée par macOS)
            return self.noter("heure_sim", t=texte)
        try:
            subprocess.run(["timedatectl", "set-ntp", "false"], timeout=5)
            subprocess.run(["date", "-s", f"@{int(horodatage)}"], check=True, timeout=5)
            subprocess.run(["hwclock", "-w"], timeout=10)
            self.noter("heure_ok", t=texte)
        except (OSError, subprocess.SubprocessError) as erreur:
            self.noter("heure_ko", logging.WARNING, err=erreur)

    def redemarrer_minimads(self):
        for m in self.reglages["minimads"]:
            if self.simulation:
                self.noter("redemarrage_sim", nom=m["nom"])
                continue
            cible = f"{self.reglages['ssh_minimad']}@{m['ip']}"
            r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                                "-o", "StrictHostKeyChecking=accept-new", cible, "sudo", "reboot"],
                               capture_output=True, text=True, timeout=20)
            if r.returncode in (0, 255) and "denied" not in r.stderr.lower():
                self.noter("redemarre", nom=m["nom"])
            else:
                self.noter("redemarrage_ko", logging.WARNING, nom=m["nom"], err=r.stderr.strip()[:200])
        with self.verrou:
            self.boucle = None
            self.sequence_chargee = None
            self.arret_initial_fait = False
            self.pret_a = time.time() + self.reglages["attente_demarrage_minimad"]

    def installer_cle(self, mot_de_passe):
        """Mac : autorise ce Mac sur le MiniMad (clé SSH), comme « sudo lumi cle-minimad » sur le Raspberry.
        Le mot de passe sert une seule fois et n'est jamais enregistré."""
        cle = os.path.expanduser("~/.ssh/id_ed25519")
        try:
            if not os.path.exists(cle):
                os.makedirs(os.path.dirname(cle), mode=0o700, exist_ok=True)
                subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", cle, "-C", "lumicalendar-mac"],
                               check=True, capture_output=True, timeout=20)
            with open(cle + ".pub", encoding="utf-8") as f:
                publique = f.read().strip()
        except (OSError, subprocess.SubprocessError) as erreur:
            with self.verrou:
                return self.noter("cle_ko", logging.WARNING, nom="SSH", err=erreur)
        import tempfile
        with tempfile.TemporaryDirectory() as dossier:
            demande = os.path.join(dossier, "mdp.sh")
            with open(demande, "w", encoding="utf-8") as f:
                f.write('#!/bin/sh\nprintf "%s\\n" "$LUMI_MDP"\n')
            os.chmod(demande, 0o700)
            env = dict(os.environ, SSH_ASKPASS=demande, SSH_ASKPASS_REQUIRE="force", DISPLAY=":0", LUMI_MDP=mot_de_passe)
            script = ("mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch ~/.ssh/authorized_keys && "
                      f"(grep -qF '{publique}' ~/.ssh/authorized_keys || echo '{publique}' >> ~/.ssh/authorized_keys) "
                      "&& chmod 600 ~/.ssh/authorized_keys")
            for m in list(self.reglages["minimads"]):
                try:
                    r = subprocess.run(["ssh", "-o", "ConnectTimeout=5", "-o", "StrictHostKeyChecking=accept-new",
                                        "-o", "PreferredAuthentications=password,keyboard-interactive",
                                        "-o", "NumberOfPasswordPrompts=1",
                                        f"{self.reglages['ssh_minimad']}@{m['ip']}", script],
                                       env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
                    ok, err = r.returncode == 0, r.stderr.strip()[-200:]
                except (OSError, subprocess.SubprocessError) as erreur:
                    ok, err = False, str(erreur)
                if ok:
                    ok, _, err = self.ssh(m, "true")
                with self.verrou:
                    self.noter("cle_ok" if ok else "cle_ko", logging.INFO if ok else logging.WARNING, nom=m["nom"], err=err)

    def eteindre(self):
        self.manuel = None
        self.envoyer("eteindre")
        self.noter("extinction_mac" if commun.MAC else "extinction")
        if not self.simulation and not commun.MAC:  # sur Mac, seul le MiniMad s'éteint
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
                            self.noter("joignable" if ok else "injoignable",
                                       logging.INFO if ok else logging.WARNING, nom=a["nom"], ip=a["ip"])
                        if genre == "MiniMad" and ok and precedent is not None and not precedent["joignable"]:
                            with self.verrou:  # il a redémarré : on attend qu'il soit prêt puis on relance
                                self.boucle = None
                                self.sequence_chargee = None
                                self.arret_initial_fait = False
                                self.pret_a = time.time() + self.reglages["attente_demarrage_minimad"]
                        precedent = {"joignable": ok, "depuis": datetime.now().isoformat(timespec="seconds")}
                    self.appareils[a["ip"]] = dict(precedent, nom=a["nom"], ip=a["ip"], genre=genre)
                if self.mode_mac and not self.mode_mac.get("fin_en_cours"):
                    self.couper_artnet(surveillance=True)
                self.systeme = lire_systeme()
                if not self.simulation and not commun.MAC and time.time() - self.derniere_synchro_rtc > 3600:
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
            if self.passif:
                mode = "relais_mac" if self.passif["raison"] == "mac" else "relais_raspberry"
            elif self.mode_mac:
                mode = "mode_mac"
            elif t < self.pret_a:
                mode = "attente_minimad"
            elif self.pause_depuis:
                mode = "pause"
            elif self.manuel:
                mode = "manuel"
            elif self.suspendu_jusqua:
                mode = "suspendu"
            elif not self.boucle and pc and not pc["terminee"] and fenetre and pc.get("attente") is not None:
                mode = "attente_boucle"
            elif self.boucle or (pc and not pc["terminee"] and fenetre):
                mode = "planning"
            else:
                mode = "repos"

            def plage(f):
                if not f:
                    return None
                mem = planning.memoire(self.reglages, f["plage"].get("memoire")) or {}
                return {"debut": f["debut"].isoformat(), "fin": f["fin"].isoformat(),
                        "nom": f["plage"].get("nom"), "memoire": f["plage"].get("memoire"),
                        "nom_memoire": mem.get("nom"), "mode_lecture": mem.get("mode_lecture"),
                        "boucles": f["plage"].get("boucles")}

            boucle = None
            if self.boucle:
                reference = self.pause_depuis or t
                boucle = dict(self.boucle, en_cours=reference < self.boucle["fin"], ecoule=reference - self.boucle["debut"])
            return {
                "version": VERSION,
                "simulation": self.simulation,
                "plateforme": commun.PLATEFORME,
                "passif": self.passif,
                "raspberry": self.raspberry,
                "horodatage": t,
                "maintenant": maintenant.isoformat(timespec="seconds"),
                "mode": mode,
                "pret_dans": max(0, int(self.pret_a - t)),
                "boucle": boucle,
                "pause_depuis": self.pause_depuis,
                "manuel": self.manuel,
                "suspendu_jusqua": self.suspendu_jusqua,
                "plage_en_cours": pc,
                "reprise_prevue": self.prochain_depart(fenetre, t) if fenetre and mode == "suspendu" else None,
                "boucles_restantes": max(0, pc["boucles"] - pc["jouees"]) if pc and not pc["terminee"] else None,
                "stoppe": self.stoppe,
                "mode_mac": {"depuis": self.mode_mac["depuis"], "jusqua": self.mode_mac["jusqua"],
                             "fin_en_cours": bool(self.mode_mac.get("fin_en_cours")),
                             "minimads": list(self.mode_mac["minimads"].values())} if self.mode_mac else None,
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
        with self.verrou:
            if self.arret_initial_fait:  # avant, la boucle notée attend encore la vérification
                self.sauver_reprise()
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
                self.noter("ordre_refuse", logging.WARNING, err=erreur)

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
                    self.noter("premier_retour", hote=hote)
                self.retour[adresse] = {"valeurs": valeurs, "t": datetime.now().isoformat(timespec="seconds")}

    def tourner(self):
        threading.Thread(target=self.ecouter_ordres, daemon=True).start()
        threading.Thread(target=self.ecouter_minimad, daemon=True).start()
        threading.Thread(target=self.surveiller, daemon=True).start()
        if commun.MAC and not self.simulation:
            threading.Thread(target=self.suivre_raspberry, daemon=True).start()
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
