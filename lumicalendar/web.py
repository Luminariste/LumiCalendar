"""Interface web LumiCalendar.

Ne parle jamais au MiniMad : elle lit l'état écrit par le moteur, enregistre les
réglages et transmet les ordres au moteur. Si elle plante, le spectacle continue.
"""
import argparse
import json
import logging
import os
import socket
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import VERSION, commun

DOSSIER_STATIQUE = os.path.join(os.path.dirname(__file__), "static")
TAILLE_MAX_MAJ = 30 * 1024 * 1024


def envoyer_ordre(ordre):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(json.dumps(ordre).encode("utf-8"), ("127.0.0.1", commun.PORT_COMMANDES))


def echanger_raspberry(sens, ip):
    """Mac : récupère le planning du Raspberry, ou lui envoie celui du Mac (mêmes réglages, même format)."""
    hote, _, port = (ip or "").partition(":")
    if not commun.IP.match(hote) or (port and not port.isdigit()):
        raise commun.ErreurReglages("Adresse IP invalide.")
    url = f"http://{ip}/api/reglages"
    ouvrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open  # réseau local : jamais de proxy
    if sens == "recuperer":
        with ouvrir(url, timeout=6) as r:
            reglages = commun.valider(json.loads(r.read()))
        commun.ecrire_json_sur(commun.FICHIER_REGLAGES, reglages)
        return reglages
    corps = json.dumps(commun.lire_reglages(), ensure_ascii=False).encode("utf-8")
    requete = urllib.request.Request(url, data=corps, method="PUT", headers={"Content-Type": "application/json"})
    with ouvrir(requete, timeout=6) as r:
        return json.loads(r.read())


def lire_etat():
    etat = commun.lire_json(commun.FICHIER_ETAT)
    if not etat:
        return {"moteur_actif": False, "version_web": VERSION}
    etat["moteur_actif"] = time.time() - etat.get("horodatage", 0) < 10
    etat["version_web"] = VERSION
    return etat


class Gestionnaire(BaseHTTPRequestHandler):
    server_version = "LumiCalendar"
    timeout = 30

    def log_message(self, format, *args):  # journal discret
        logging.debug("%s %s", self.address_string(), format % args)

    def repondre(self, code, corps, type_contenu="application/json; charset=utf-8"):
        if not isinstance(corps, bytes):
            corps = json.dumps(corps, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", type_contenu)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corps)

    def lire_corps(self, maxi=1024 * 1024):
        longueur = int(self.headers.get("Content-Length", 0))
        if longueur > maxi:
            raise ValueError("Fichier trop gros.")
        return self.rfile.read(longueur)

    def do_GET(self):
        chemin = self.path.split("?")[0]
        if chemin in ("/", "/index.html"):
            with open(os.path.join(DOSSIER_STATIQUE, "index.html"), "rb") as f:
                return self.repondre(200, f.read(), "text/html; charset=utf-8")
        if chemin == "/api/etat":
            return self.repondre(200, lire_etat())
        if chemin == "/api/reglages":
            return self.repondre(200, commun.lire_reglages())
        if chemin == "/api/maj":
            resultat = commun.lire_json(os.path.join(commun.DOSSIER_MAJ, "resultat.json"), {})
            return self.repondre(200, resultat or {})
        self.repondre(404, {"erreur": "Page introuvable."})

    def do_PUT(self):
        if self.path != "/api/reglages":
            return self.repondre(404, {"erreur": "Page introuvable."})
        try:
            reglages = commun.valider(json.loads(self.lire_corps()))
        except commun.ErreurReglages as erreur:
            return self.repondre(400, {"erreur": str(erreur)})
        except ValueError:
            return self.repondre(400, {"erreur": "Réglages illisibles."})
        commun.ecrire_json_sur(commun.FICHIER_REGLAGES, reglages)
        self.repondre(200, reglages)

    def do_POST(self):
        try:
            if self.path == "/api/commande":
                envoyer_ordre(json.loads(self.lire_corps()))
                return self.repondre(200, {"ok": True})
            if self.path == "/api/raspberry":
                o = json.loads(self.lire_corps())
                try:
                    return self.repondre(200, echanger_raspberry(o.get("sens"), str(o.get("ip", ""))))
                except commun.ErreurReglages as erreur:
                    return self.repondre(400, {"erreur": str(erreur)})
                except urllib.error.HTTPError as erreur:
                    try:
                        message = json.loads(erreur.read()).get("erreur")
                    except ValueError:
                        message = None
                    return self.repondre(502, {"erreur": message or f"Raspberry : erreur {erreur.code}"})
                except (OSError, ValueError):
                    return self.repondre(502, {"erreur": "Raspberry injoignable."})
            if self.path == "/api/maj":
                donnees = self.lire_corps(TAILLE_MAX_MAJ)
                if not donnees.startswith(b"PK"):
                    return self.repondre(400, {"erreur": "Ce n'est pas un fichier .zip."})
                os.makedirs(commun.DOSSIER_MAJ, exist_ok=True)
                temporaire = os.path.join(commun.DOSSIER_MAJ, ".paquet.zip")
                with open(temporaire, "wb") as f:
                    f.write(donnees)
                    os.fsync(f.fileno())
                # Le service lumi-maj (administrateur) surveille ce fichier et installe la mise à jour.
                os.replace(temporaire, os.path.join(commun.DOSSIER_MAJ, "paquet.zip"))
                return self.repondre(200, {"ok": True})
        except ValueError as erreur:
            return self.repondre(400, {"erreur": str(erreur)})
        self.repondre(404, {"erreur": "Page introuvable."})


def main():
    parser = argparse.ArgumentParser(description="Interface web LumiCalendar")
    parser.add_argument("--port", type=int, default=int(os.environ.get("LUMI_PORT_WEB", "80")))
    parser.add_argument("--hote", default="0.0.0.0")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    serveur = ThreadingHTTPServer((args.hote, args.port), Gestionnaire)
    serveur.daemon_threads = True
    logging.info("Interface LumiCalendar %s sur le port %s", VERSION, args.port)
    serveur.serve_forever()


if __name__ == "__main__":
    main()
