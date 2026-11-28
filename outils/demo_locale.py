#!/usr/bin/env python3
"""Essayer LumiCalendar sur un ordinateur, sans Raspberry ni MiniMad.

    python3 outils/demo_locale.py        puis ouvrir http://localhost:8080

Le MiniMad est simulé : les messages OSC qu'il recevrait s'affichent dans le terminal.
"""
import os
import socket
import sys
import tempfile
import threading

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)
DOSSIER = os.path.join(tempfile.gettempdir(), "lumicalendar-demo")
os.environ.setdefault("LUMI_DONNEES", os.path.join(DOSSIER, "donnees"))
os.environ.setdefault("LUMI_RUN", os.path.join(DOSSIER, "run"))
os.environ.setdefault("LUMI_PORT_COMMANDES", "9101")

from lumicalendar import commun, moteur, osc, web  # noqa: E402

PORT_MINIMAD = 11111


def minimad_simule():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", PORT_MINIMAD))
    while True:
        donnees, source = s.recvfrom(4096)
        adresse, args = osc.decoder(donnees)
        print("  MiniMad simulé reçoit :", adresse, *args, flush=True)
        if adresse == "/refresh_feedback":  # répond comme le ferait le MiniMad (adresses de TouchOSC)
            for message in (osc.encoder("/playing", 1.0), osc.encoder("/master_audio_level", 0.8),
                            osc.encoder("/master_luminosity/all", 1.0), osc.encoder("/media_index/0", 1.0)):
                s.sendto(message, source)


def main():
    import logging
    from http.server import ThreadingHTTPServer
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    if not os.path.exists(commun.FICHIER_REGLAGES):
        commun.ecrire_json_sur(commun.FICHIER_REGLAGES, commun.REGLAGES_DEFAUT)
    threading.Thread(target=minimad_simule, daemon=True).start()
    m = moteur.Moteur(simulation=True, port_simulation=PORT_MINIMAD)
    threading.Thread(target=m.tourner, daemon=True).start()
    serveur = ThreadingHTTPServer(("0.0.0.0", port), web.Gestionnaire)
    print(f"\nLumiCalendar en démonstration : ouvre http://localhost:{port}\n"
          f"(depuis ton téléphone sur le même wifi : http://<adresse-de-ce-mac>:{port})\n"
          f"Réglages de démonstration dans {DOSSIER}. Ctrl+C pour arrêter.\n")
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
