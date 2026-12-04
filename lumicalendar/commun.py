"""Chemins, réglages par défaut, validation et écriture sûre des fichiers."""
import copy
import hashlib
import hmac
import json
import os
import re
import sys
import tempfile

from .textes import t

# "pi" (Raspberry, services systemd) ou "mac" (application LumiCalendar.app, horloge du Mac).
PLATEFORME = os.environ.get("LUMI_PLATEFORME") or ("mac" if sys.platform == "darwin" else "pi")
MAC = PLATEFORME == "mac"

DOSSIER_DONNEES = os.environ.get("LUMI_DONNEES", "/var/lib/lumicalendar")
DOSSIER_RUN = os.environ.get("LUMI_RUN", "/run/lumicalendar")
PORT_COMMANDES = int(os.environ.get("LUMI_PORT_COMMANDES", "9100"))

FICHIER_REGLAGES = os.path.join(DOSSIER_DONNEES, "reglages.json")
FICHIER_NIVEAUX = os.path.join(DOSSIER_DONNEES, "niveaux.json")
# Boucle en cours, gardée sur la carte SD pour ne pas la couper si le Raspberry seul redémarre.
FICHIER_REPRISE = os.path.join(DOSSIER_DONNEES, "reprise.json")
# Mode Mac : Art-Net du MiniMad coupé pendant que MadMapper envoie depuis le Mac (gardé si le Raspberry redémarre).
FICHIER_MODE_MAC = os.path.join(DOSSIER_DONNEES, "mode_mac.json")
# Code du mode régisseur (empreinte seulement). Absent : tout est accessible, comme avant.
FICHIER_ACCES = os.path.join(DOSSIER_DONNEES, "acces.json")
DOSSIER_MAJ = os.path.join(DOSSIER_DONNEES, "maj")
FICHIER_ETAT = os.path.join(DOSSIER_RUN, "etat.json")


REGLAGES_DEFAUT = {
    "langue": "fr",
    "nom_installation": "Un oiseau de passage",
    "minimads": [{"nom": "MiniMad", "ip": "192.168.0.200"}],
    "port_osc": 1111,
    # Port d'où partent les messages et où le MiniMad renvoie son état (comme TouchOSC).
    "port_retour": 9000,
    # Mac : adresse du Raspberry, pour le relais (un seul des deux pilote le MiniMad).
    "raspberry_ip": "192.168.0.150",
    "pixlites": [
        {"nom": "PixLite A à H", "ip": "192.168.0.50"},
        {"nom": "PixLite I à P", "ip": "192.168.0.51"},
    ],
    # Séquences exportées par MadMapper sur le MiniMad (numéro = ordre de l'export, à partir de 0).
    # Elles commencent et finissent par du noir.
    "sequences": [
        {"index": 0, "nom": "Séquence principale", "duree": 418.1},
    ],
    # Mémoires : une séquence + un niveau audio. Les plages et le Play pointent vers une mémoire.
    # La luminosité n'est jamais envoyée (toujours à fond).
    "memoires": [
        {"id": "m0", "nom": "Soirée", "sequence": 0, "volume": 1.0, "mode_lecture": 3},
    ],
    "attente_demarrage_minimad": 90,
    "charger_a_chaque_boucle": False,
    "commandes": {
        "charger": [["/media_index", "{index}"]],
        "lancer": [["/replay"]],
        "play": [["/play"]],
        "pause": [["/pause"]],
        # Stop : retour au début de la séquence (noir) puis pause. Un Play repart proprement.
        "stop": [["/replay"], ["/pause"]],
        "volume": [["/master_audio_level", "{valeur}"]],
        "mode_lecture": [["/playback_mode/{index}"]],
        "eteindre": [["/shutdown", 1]],
        # Bouton SYNC du modèle TouchOSC officiel : demande au MiniMad de renvoyer son état.
        "etat_minimad": [["/refresh_feedback", 1.0]],
    },
    "ssh_minimad": "pi",
    "plages": [
        {
            "id": "exemple",
            "nom": "Soirée",
            "jours": [0, 1, 2, 3, 4, 5, 6],
            "date": None,
            "debut": "17:30",
            "boucles": 39,
            "pause": 0,
            "memoire": "m0",
            "active": True,
            "eteint": False,
        }
    ],
}

# Les 5 modes « Playback mode » de MadMapper pour le MiniMad, dans l'ordre de la liste
# (/playback_mode/N). Le MiniMad garde le dernier mode reçu.
# seul et liste servent seulement au comptage des boucles :
# seul : le MiniMad enchaîne lui-même ; liste : une boucle = toute la liste des séquences.
MODES_LECTURE = {
    0: {"nom": "Play media in loop", "seul": True, "liste": False},
    1: {"nom": "Repeat media list", "seul": True, "liste": True},
    2: {"nom": "Repeat media list randomly", "seul": True, "liste": True},
    3: {"nom": "Play media once and blackout", "seul": False, "liste": False},
    4: {"nom": "Play media once and freeze", "seul": False, "liste": False},
}

HEURE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
IP = re.compile(r"^(\d{1,3}\.){3}\d{1,3}$|^[A-Za-z0-9.-]+$")


def ecrire_json_sur(chemin, donnees):
    """Écriture atomique : fichier temporaire, synchronisation, puis remplacement."""
    dossier = os.path.dirname(chemin)
    os.makedirs(dossier, exist_ok=True)
    fd, temporaire = tempfile.mkstemp(dir=dossier, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(donnees, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(temporaire, 0o664)
        os.replace(temporaire, chemin)
    except BaseException:
        if os.path.exists(temporaire):
            os.unlink(temporaire)
        raise


def lire_json(chemin, defaut=None):
    try:
        with open(chemin, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return copy.deepcopy(defaut)


def completer(reglages):
    """Ajoute les clés manquantes (fichier ancien ou incomplet) et convertit l'ancien format."""
    reglages = copy.deepcopy(reglages or {})
    if "memoires" not in reglages and reglages.get("sequences"):
        # v2.2 : le volume était sur la séquence. Une mémoire par séquence, les plages pointent dessus.
        reglages["memoires"] = [{"id": f"m{s['index']}", "nom": s.get("nom", f"Séquence {s['index']}"),
                                 "sequence": s["index"],
                                 "volume": 1.0 if s.get("volume") is None else s["volume"]}
                                for s in reglages["sequences"]]
        for p in reglages.get("plages", []):
            if not p.get("memoire") and "sequence" in p:
                p["memoire"] = f"m{p['sequence']}"
            if p.get("mode_lecture") is None:
                p["mode_lecture"] = reglages.get("mode_export", 3)
    # v2.6 : le mode de lecture est dans la mémoire (avant : dans la plage).
    for m in reglages.get("memoires", []):
        if m.get("mode_lecture") is None:
            modes = [p.get("mode_lecture") for p in reglages.get("plages", [])
                     if p.get("memoire") == m.get("id") and p.get("mode_lecture") is not None]
            m["mode_lecture"] = modes[0] if modes else 3
    resultat = copy.deepcopy(REGLAGES_DEFAUT)
    for cle, valeur in reglages.items():
        if cle == "commandes" and isinstance(valeur, dict):
            resultat["commandes"].update(valeur)
        else:
            resultat[cle] = valeur
    for cle in ("mode_export", "modes_lecture", "envoyer_volume", "pause_entre_boucles"):
        resultat.pop(cle, None)
    for s in resultat["sequences"]:
        s.pop("volume", None)
        s.pop("luminosite", None)
    return resultat


def lire_reglages():
    return completer(lire_json(FICHIER_REGLAGES, REGLAGES_DEFAUT))


class ErreurReglages(ValueError):
    pass


def _nombre(langue, valeur, nom, mini=None, maxi=None):
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
        raise ErreurReglages(t(langue, "err_nombre", nom=nom))
    if (mini is not None and valeur < mini) or (maxi is not None and valeur > maxi):
        raise ErreurReglages(t(langue, "err_borne", nom=nom, mini=mini, maxi=maxi))
    return valeur


def valider(reglages):
    """Vérifie les réglages et renvoie une version complétée, ou lève ErreurReglages."""
    r = completer(reglages)
    if r["langue"] not in ("fr", "en"):
        raise ErreurReglages(t("fr", "err_langue"))
    L = r["langue"]
    for liste in ("minimads", "pixlites"):
        for appareil in r[liste]:
            if not IP.match(str(appareil.get("ip", ""))):
                raise ErreurReglages(t(L, "err_ip", ip=repr(appareil.get("ip"))))
    if r.get("raspberry_ip") and not IP.match(str(r["raspberry_ip"]).split(":")[0]):
        raise ErreurReglages(t(L, "err_ip", ip=repr(r["raspberry_ip"])))
    if not r["minimads"]:
        raise ErreurReglages(t(L, "err_minimad"))
    _nombre(L, r["port_osc"], t(L, "champ_port"), 1, 65535)
    index_vus = set()
    for s in r["sequences"]:
        _nombre(L, s.get("index"), t(L, "champ_index"), 0, 999)
        if s["index"] in index_vus:
            raise ErreurReglages(t(L, "err_index_double", i=s["index"]))
        index_vus.add(s["index"])
        s.setdefault("nom", f"Séquence {s['index']}")
        _nombre(L, s.get("duree"), t(L, "champ_duree", nom=s["nom"]), 1, 86400)
    ids = set()
    for m in r["memoires"]:
        m.setdefault("id", os.urandom(4).hex())
        m.setdefault("nom", m["id"])
        ids.add(m["id"])
        if m.get("sequence") not in index_vus:
            raise ErreurReglages(t(L, "err_memoire_sequence", nom=m["nom"]))
        _nombre(L, m.get("volume"), t(L, "champ_volume", nom=m["nom"]), 0, 1)
        m.setdefault("mode_lecture", 3)
        if m["mode_lecture"] not in MODES_LECTURE:
            raise ErreurReglages(t(L, "err_memoire_mode", nom=m["nom"]))
    _nombre(L, r["attente_demarrage_minimad"], t(L, "champ_attente"), 0, 600)
    for p in r["plages"]:
        nom = p.get("nom")
        if not p.get("eteint"):
            if not HEURE.match(str(p.get("debut", ""))):
                raise ErreurReglages(t(L, "err_heure", h=repr(p.get("debut"))))
            p["boucles"] = int(_nombre(L, p.get("boucles", 1), t(L, "champ_boucles", nom=nom), 1, 10000))
            p["pause"] = _nombre(L, p.get("pause", 0), t(L, "champ_pause", nom=nom), 0, 3600)
            if p.get("memoire") not in ids:
                raise ErreurReglages(t(L, "err_plage_memoire", nom=nom))
        for cle in ("fin", "fin_mode", "sequence", "mode_lecture"):
            p.pop(cle, None)
        if p.get("date"):
            if not DATE.match(str(p["date"])):
                raise ErreurReglages(t(L, "err_date", d=repr(p["date"])))
        elif not p.get("jours"):
            raise ErreurReglages(t(L, "err_jours", nom=nom))
        p.setdefault("active", True)
        p.setdefault("id", os.urandom(4).hex())
    return r


# -- mode régisseur : code d'accès -------------------------------------------------------------
LONGUEUR_CODE_MIN = 4


def _empreinte(code, sel):
    return hashlib.pbkdf2_hmac("sha256", code.encode("utf-8"), bytes.fromhex(sel), 50000).hex()


def lire_acces():
    """{"sel", "empreinte", "planning_modifiable"} ou None si aucun code n'est défini."""
    acces = lire_json(FICHIER_ACCES)
    if not isinstance(acces, dict) or not acces.get("empreinte") or not acces.get("sel"):
        return None
    acces.setdefault("planning_modifiable", True)
    return acces


def definir_code(code, planning_modifiable=True):
    """Nouveau code. code vide ou None : le code est supprimé et tout redevient accessible."""
    if not code:
        if os.path.exists(FICHIER_ACCES):
            os.unlink(FICHIER_ACCES)
        return None
    sel = os.urandom(16).hex()
    acces = {"sel": sel, "empreinte": _empreinte(code, sel), "planning_modifiable": bool(planning_modifiable)}
    ecrire_json_sur(FICHIER_ACCES, acces)
    return acces


def code_correct(acces, code):
    if not acces or not isinstance(code, str) or not code:
        return False
    return hmac.compare_digest(_empreinte(code, acces["sel"]), acces["empreinte"])
