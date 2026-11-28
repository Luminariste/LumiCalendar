"""Chemins, réglages par défaut, validation et écriture sûre des fichiers."""
import copy
import json
import os
import re
import tempfile

DOSSIER_DONNEES = os.environ.get("LUMI_DONNEES", "/var/lib/lumicalendar")
DOSSIER_RUN = os.environ.get("LUMI_RUN", "/run/lumicalendar")
PORT_COMMANDES = int(os.environ.get("LUMI_PORT_COMMANDES", "9100"))

FICHIER_REGLAGES = os.path.join(DOSSIER_DONNEES, "reglages.json")
FICHIER_NIVEAUX = os.path.join(DOSSIER_DONNEES, "niveaux.json")
DOSSIER_MAJ = os.path.join(DOSSIER_DONNEES, "maj")
FICHIER_ETAT = os.path.join(DOSSIER_RUN, "etat.json")


REGLAGES_DEFAUT = {
    "nom_installation": "Un oiseau de passage",
    "minimads": [{"nom": "MiniMad", "ip": "192.168.0.200"}],
    "port_osc": 1111,
    # Port d'où partent les messages et où le MiniMad renvoie son état (comme TouchOSC).
    "port_retour": 9000,
    "pixlites": [
        {"nom": "PixLite A à H", "ip": "192.168.0.50"},
        {"nom": "PixLite I à P", "ip": "192.168.0.51"},
    ],
    # Les séquences commencent et finissent par du noir. Seul le volume est réglé par séquence :
    # la luminosité reste toujours à fond.
    "sequences": [
        {"index": 0, "nom": "Séquence principale", "duree": 418.1, "volume": 0.8},
    ],
    # Modes de lecture du MiniMad (/playback_mode/N). Les numéros sont ceux de la liste de la fenêtre
    # d'export MadMapper, en comptant à partir de 0. Seul le 1 est confirmé par la doc garageCube.
    # boucle_seul : le MiniMad enchaîne les boucles tout seul, LumiCalendar ne fait que compter et arrêter.
    "modes_lecture": [
        {"index": 1, "nom": "Répéter la liste des séquences", "boucle_seul": True},
    ],
    "attente_demarrage_minimad": 90,
    "envoyer_volume": True,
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
            "sequence": 0,
            "mode_lecture": None,
            "active": True,
            "eteint": False,
        }
    ],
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
    """Ajoute les clés manquantes (fichier ancien ou incomplet)."""
    resultat = copy.deepcopy(REGLAGES_DEFAUT)
    for cle, valeur in (reglages or {}).items():
        if cle == "commandes" and isinstance(valeur, dict):
            resultat["commandes"].update(valeur)
        elif cle == "plages":
            resultat["plages"] = valeur
        else:
            resultat[cle] = valeur
    return resultat


def lire_reglages():
    return completer(lire_json(FICHIER_REGLAGES, REGLAGES_DEFAUT))


class ErreurReglages(ValueError):
    pass


def _nombre(valeur, nom, mini=None, maxi=None, vide_ok=False):
    if valeur is None and vide_ok:
        return None
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
        raise ErreurReglages(f"{nom} doit être un nombre.")
    if (mini is not None and valeur < mini) or (maxi is not None and valeur > maxi):
        raise ErreurReglages(f"{nom} doit être entre {mini} et {maxi}.")
    return valeur


def valider(reglages):
    """Vérifie les réglages et renvoie une version complétée, ou lève ErreurReglages."""
    r = completer(reglages)
    for liste in ("minimads", "pixlites"):
        for appareil in r[liste]:
            if not IP.match(str(appareil.get("ip", ""))):
                raise ErreurReglages(f"Adresse IP invalide : {appareil.get('ip')!r}.")
    if not r["minimads"]:
        raise ErreurReglages("Il faut au moins un MiniMad.")
    _nombre(r["port_osc"], "Le port OSC", 1, 65535)
    index_vus = set()
    for s in r["sequences"]:
        _nombre(s.get("index"), "L'index de séquence", 0, 999)
        if s["index"] in index_vus:
            raise ErreurReglages(f"Deux séquences ont l'index {s['index']}.")
        index_vus.add(s["index"])
        _nombre(s.get("duree"), f"La durée de « {s.get('nom')} »", 1, 86400)
        s["volume"] = _nombre(s.get("volume"), "Le volume", 0, 1, vide_ok=True)
        s.pop("luminosite", None)
        s.setdefault("nom", f"Séquence {s['index']}")
    _nombre(r["attente_demarrage_minimad"], "L'attente au démarrage", 0, 600)
    for p in r["plages"]:
        if not p.get("eteint"):
            if not HEURE.match(str(p.get("debut", ""))):
                raise ErreurReglages(f"Heure invalide : {p.get('debut')!r} (format 17:30).")
            p["boucles"] = int(_nombre(p.get("boucles", 1), f"Le nombre de boucles de « {p.get('nom')} »", 1, 10000))
            p["pause"] = _nombre(p.get("pause", 0), f"La pause de « {p.get('nom')} »", 0, 3600)
            if p.get("sequence") not in index_vus:
                raise ErreurReglages(f"La plage « {p.get('nom')} » utilise une séquence qui n'existe pas.")
            modes = [m.get("index") for m in r.get("modes_lecture", [])]
            if p.get("mode_lecture") is not None and p["mode_lecture"] not in modes:
                raise ErreurReglages(f"La plage « {p.get('nom')} » utilise un mode de lecture qui n'existe pas.")
            p.setdefault("mode_lecture", None)
            p.pop("fin", None)
            p.pop("fin_mode", None)
        if p.get("date"):
            if not DATE.match(str(p["date"])):
                raise ErreurReglages(f"Date invalide : {p['date']!r}.")
        elif not p.get("jours"):
            raise ErreurReglages(f"La plage « {p.get('nom')} » n'a ni jour ni date.")
        p.setdefault("active", True)
        p.setdefault("id", os.urandom(4).hex())
    return r
