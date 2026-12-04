#!/usr/bin/env python3
"""LumiCalendar pour Mac : le Mac remplace le Raspberry.

Un seul programme : le moteur (planning, OSC vers le MiniMad), l'interface web (aussi
ouverte depuis un téléphone sur le même wifi) et une fenêtre qui l'affiche. Le Mac ne
se met pas en veille tant que l'application est ouverte (caffeinate). Quitter
l'application arrête le planning : la boucle en cours finit seule sur le MiniMad.
"""
import fcntl
import logging
import logging.handlers
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser

DOSSIER = os.path.expanduser("~/Library/Application Support/LumiCalendar")
os.environ["LUMI_PLATEFORME"] = "mac"
os.environ.setdefault("LUMI_DONNEES", DOSSIER)
os.environ.setdefault("LUMI_RUN", os.path.join(DOSSIER, "run"))
os.environ.setdefault("LUMI_PORT_COMMANDES", "9100")

if not getattr(sys, "frozen", False):  # lancé depuis le dépôt : python3 mac/lumicalendar_mac.py
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lumicalendar import VERSION, commun, moteur, web  # noqa: E402

PORTS_WEB = (8080, 8081, 8082, 8088)
journal = logging.getLogger("lumicalendar-mac")


def preparer_journal():
    os.makedirs(DOSSIER, exist_ok=True)
    fichier = logging.handlers.RotatingFileHandler(os.path.join(DOSSIER, "journal.log"),
                                                   maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fichier.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[fichier, logging.StreamHandler()])


def verrou_unique():
    """Une seule copie de LumiCalendar à la fois sur ce Mac (deux moteurs se disputeraient le MiniMad)."""
    f = open(os.path.join(DOSSIER, ".verrou"), "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return None
    return f


def empecher_veille():
    """caffeinate -i (pas de veille d'inactivité) -s (ni sur secteur) -m (disque), lié à notre processus."""
    try:
        p = subprocess.Popen(["caffeinate", "-i", "-s", "-m", "-w", str(os.getpid())])
        os.environ["LUMI_CAFFEINATE"] = str(p.pid)
        return p
    except OSError as erreur:
        journal.warning("Veille non bloquée : %s", erreur)
        return None


def lancer_serveur():
    from http.server import ThreadingHTTPServer
    for port in PORTS_WEB:
        try:
            serveur = ThreadingHTTPServer(("0.0.0.0", port), web.Gestionnaire)
        except OSError:
            continue
        serveur.daemon_threads = True
        threading.Thread(target=serveur.serve_forever, daemon=True).start()
        return port
    raise SystemExit("Aucun port libre pour l'interface (8080 à 8088).")


def adresse_locale():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.168.0.200", 1))  # pas d'envoi : choisit seulement l'interface du réseau local
            return s.getsockname()[0]
    except OSError:
        return None


def attendre(url, delai=10):
    import urllib.request
    fin = time.time() + delai
    while time.time() < fin:
        try:
            urllib.request.urlopen(url + "api/etat", timeout=1).read()
            return
        except OSError:
            time.sleep(0.2)


def langue_du_mac():
    try:
        r = subprocess.run(["defaults", "read", "-g", "AppleLocale"], capture_output=True, text=True, timeout=3)
        return r.stdout.strip().lower() or "fr"
    except (OSError, subprocess.SubprocessError):
        return "fr"


def main():
    preparer_journal()
    verrou = verrou_unique()
    if verrou is None:  # déjà ouvert : on montre l'interface existante
        webbrowser.open(f"http://localhost:{PORTS_WEB[0]}/")
        return
    if not os.path.exists(commun.FICHIER_REGLAGES):
        commun.ecrire_json_sur(commun.FICHIER_REGLAGES, commun.REGLAGES_DEFAUT)
    empecher_veille()
    m = moteur.Moteur()
    ip = adresse_locale()
    port = lancer_serveur()
    m.adresse = f"{ip}:{port}" if ip else None
    threading.Thread(target=m.tourner, daemon=True).start()
    url = f"http://localhost:{port}/"
    journal.info("LumiCalendar %s pour Mac : %s (téléphone : http://%s:%s)", VERSION, url, ip, port)
    attendre(url)
    if os.environ.get("LUMI_SANS_FENETRE"):
        threading.Event().wait()
    try:
        import webview
    except ImportError:  # sans fenêtre intégrée : le navigateur, et le programme tourne jusqu'à Ctrl+C
        webbrowser.open(url)
        threading.Event().wait()
        return
    titre = f"LumiCalendar · http://{ip}:{port}" if ip else "LumiCalendar"
    webview.create_window(titre, url, width=1180, height=860, min_size=(380, 500), confirm_close=True,
                          text_select=True)
    francais = not langue_du_mac().startswith("en")
    webview.start(localization={
        "global.quitConfirmation": ("Quitter LumiCalendar ? Le planning s'arrête sur ce Mac."
                                    if francais else "Quit LumiCalendar? The schedule stops on this Mac."),
        "global.ok": "OK",
        "global.quit": "Quitter" if francais else "Quit",
        "global.cancel": "Annuler" if francais else "Cancel",
    })
    m.rendre_main(attendre=True)  # fenêtre fermée : le Raspberry reprend tout de suite, sans couper la boucle


if __name__ == "__main__":
    main()
