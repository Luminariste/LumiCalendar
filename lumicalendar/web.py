"""Interface web LumiCalendar.

Ne parle jamais au MiniMad : elle lit l'état écrit par le moteur, enregistre les
réglages et transmet les ordres au moteur. Si elle plante, le spectacle continue.
"""
import argparse
import json
import logging
import os
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import VERSION, commun
from .textes import t

DOSSIER_STATIQUE = os.path.join(os.path.dirname(__file__), "static")
TAILLE_MAX_MAJ = 30 * 1024 * 1024


# -- mode régisseur ---------------------------------------------------------------------------
# Sans le code : onglets État et Planning seulement. Ordres permis (ceux de l'onglet État, et le
# relais envoyé par le Mac au Raspberry).
ORDRES_REGISSEUR = {"play", "pause", "stop", "stop_fin_boucle", "reprendre", "volume", "etat_minimad",
                    "relais", "relais_reprendre", "prendre_main", "rendre_main"}
DUREE_JETON = 12 * 3600         # déverrouillé pendant 12 h sans activité, puis le code est redemandé
ESSAIS_MAX = 5                  # codes faux d'affilée avant une attente
ATTENTE_ESSAIS = 30
_jetons = {}                    # jeton -> expiration
_essais = {"faux": 0, "bloque_jusqua": 0.0}
_verrou_acces = threading.Lock()


def langue():
    return commun.lire_reglages().get("langue", "fr")


def verifier_code(code):
    """True si le code est bon. Lève PermissionError (message traduit) si trop d'essais."""
    with _verrou_acces:
        reste = _essais["bloque_jusqua"] - time.time()
        if reste > 0:
            raise PermissionError(t(langue(), "err_trop_essais", s=int(reste) + 1))
        if commun.code_correct(commun.lire_acces(), code):
            _essais["faux"] = 0
            return True
        _essais["faux"] += 1
        if _essais["faux"] >= ESSAIS_MAX:
            _essais["faux"] = 0
            _essais["bloque_jusqua"] = time.time() + ATTENTE_ESSAIS
        return False


def nouveau_jeton():
    jeton = secrets.token_urlsafe(24)
    with _verrou_acces:
        maintenant = time.time()
        for j in [j for j, fin in _jetons.items() if fin < maintenant]:
            del _jetons[j]
        _jetons[jeton] = maintenant + DUREE_JETON
    return jeton


def jeton_valide(jeton):
    with _verrou_acces:
        if jeton and _jetons.get(jeton, 0) > time.time():
            _jetons[jeton] = time.time() + DUREE_JETON
            return True
    return False


def oublier_jeton(jeton):
    with _verrou_acces:
        _jetons.pop(jeton, None)


def changement_regisseur_permis(nouveaux, planning_modifiable):
    """Sans le code, un enregistrement ne peut changer que les plages (si permis) et le volume des mémoires
    (« Garder ce volume dans la mémoire »)."""
    actuels = commun.valider(commun.lire_reglages())

    def sans_volumes(r):
        return [{k: v for k, v in m.items() if k != "volume"} for m in r.get("memoires", [])]

    if sans_volumes(nouveaux) != sans_volumes(actuels):
        return False
    if not planning_modifiable and nouveaux.get("plages") != actuels.get("plages"):
        return False
    return all(nouveaux.get(k) == v for k, v in actuels.items() if k not in ("plages", "memoires"))


def envoyer_ordre(ordre):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(json.dumps(ordre).encode("utf-8"), ("127.0.0.1", commun.PORT_COMMANDES))


def echanger_raspberry(sens, ip, code=None):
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
    entetes = {"Content-Type": "application/json"}
    if code:  # Raspberry verrouillé : son code, pour cet envoi seulement
        entetes["X-Lumi-Code"] = urllib.parse.quote(code)
    requete = urllib.request.Request(url, data=corps, method="PUT", headers=entetes)
    with ouvrir(requete, timeout=6) as r:
        return json.loads(r.read())


def lire_etat(acces=None):
    etat = commun.lire_json(commun.FICHIER_ETAT)
    if not etat:
        etat = {"moteur_actif": False}
    else:
        etat["moteur_actif"] = time.time() - etat.get("horodatage", 0) < 10
    etat["version_web"] = VERSION
    if acces is not None:
        etat["acces"] = acces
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

    # -- mode régisseur -----------------------------------------------------------------------
    def jeton(self):
        return self.headers.get("X-Lumi-Jeton") or ""

    def deverrouille(self, acces):
        """Accès complet : pas de code défini, jeton valide, ou code joint à la requête."""
        if not acces:
            return True
        if jeton_valide(self.jeton()):
            return True
        code = self.headers.get("X-Lumi-Code")
        if code:
            try:
                return verifier_code(urllib.parse.unquote(code))
            except PermissionError:
                return False
        return False

    def etat_acces(self):
        acces = commun.lire_acces()
        return {"verrou": bool(acces), "ouvert": self.deverrouille(acces),
                "planning_modifiable": acces["planning_modifiable"] if acces else True}

    def refuser(self, cle="err_verrouille"):
        return self.repondre(403, {"erreur": t(langue(), cle), "verrouille": True})

    def do_GET(self):
        chemin = self.path.split("?")[0]
        if chemin in ("/", "/index.html"):
            with open(os.path.join(DOSSIER_STATIQUE, "index.html"), "rb") as f:
                return self.repondre(200, f.read(), "text/html; charset=utf-8")
        if chemin == "/api/etat":
            return self.repondre(200, lire_etat(self.etat_acces()))
        if chemin == "/api/acces":
            return self.repondre(200, self.etat_acces())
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
        acces = commun.lire_acces()
        if not self.deverrouille(acces) and not changement_regisseur_permis(reglages, acces["planning_modifiable"]):
            return self.refuser("err_verrouille" if acces["planning_modifiable"] else "err_planning_verrouille")
        commun.ecrire_json_sur(commun.FICHIER_REGLAGES, reglages)
        self.repondre(200, reglages)

    def do_POST(self):
        try:
            if self.path == "/api/deverrouiller":
                o = json.loads(self.lire_corps())
                acces = commun.lire_acces()
                if not acces:
                    return self.repondre(200, {"jeton": nouveau_jeton()})
                try:
                    if verifier_code(str(o.get("code") or "")):
                        return self.repondre(200, {"jeton": nouveau_jeton()})
                except PermissionError as erreur:
                    return self.repondre(429, {"erreur": str(erreur)})
                return self.repondre(403, {"erreur": t(langue(), "err_code_faux")})
            if self.path == "/api/verrouiller":
                oublier_jeton(self.jeton())
                return self.repondre(200, {"ok": True})
            acces = commun.lire_acces()
            ouvert = self.deverrouille(acces)
            if self.path == "/api/code":
                if not ouvert:
                    return self.refuser()
                o = json.loads(self.lire_corps())
                code = o.get("code")
                if code is None:  # garder le code, changer seulement le droit de modifier le planning
                    if acces:
                        commun.ecrire_json_sur(commun.FICHIER_ACCES,
                                               dict(acces, planning_modifiable=bool(o.get("planning_modifiable", True))))
                    return self.repondre(200, {"ok": True})
                code = str(code)
                if code and len(code) < commun.LONGUEUR_CODE_MIN:
                    return self.repondre(400, {"erreur": t(langue(), "err_code_court", n=commun.LONGUEUR_CODE_MIN)})
                commun.definir_code(code, o.get("planning_modifiable", True))
                with _verrou_acces:
                    _jetons.clear()  # nouveau code : les autres appareils doivent l'entrer
                return self.repondre(200, {"ok": True, "jeton": nouveau_jeton() if code else None})
            if self.path == "/api/commande":
                o = json.loads(self.lire_corps())
                if not ouvert and o.get("action") not in ORDRES_REGISSEUR:
                    return self.refuser()
                envoyer_ordre(o)
                return self.repondre(200, {"ok": True})
            if not ouvert:
                return self.refuser()
            if self.path == "/api/raspberry":
                o = json.loads(self.lire_corps())
                try:
                    return self.repondre(200, echanger_raspberry(o.get("sens"), str(o.get("ip", "")),
                                                                 str(o.get("code") or "")))
                except commun.ErreurReglages as erreur:
                    return self.repondre(400, {"erreur": str(erreur)})
                except urllib.error.HTTPError as erreur:
                    try:
                        message = json.loads(erreur.read()).get("erreur")
                    except ValueError:
                        message = None
                    message = message or f"Raspberry : erreur {erreur.code}"
                    return self.repondre(502, {"erreur": f"Raspberry : {message}" if erreur.code == 403 else message})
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
