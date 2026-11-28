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

METHODES_ARRET = ("sequence_noire", "niveaux_a_zero", "pause")
FINS = ("terminer", "heure")

REGLAGES_DEFAUT = {
    "nom_installation": "Un oiseau de passage",
    "minimads": [{"nom": "MiniMad", "ip": "192.168.0.200"}],
    "port_osc": 1111,
    "pixlites": [
        {"nom": "PixLite A à H", "ip": "192.168.0.50"},
        {"nom": "PixLite I à P", "ip": "192.168.0.51"},
    ],
    "sequences": [
        {"index": 1, "nom": "Séquence principale", "duree": 418.1, "volume": 0.8, "luminosite": None},
    ],
    # Arrêt manuel : le MiniMad n'a pas de commande OSC « stop » documentée.
    # sequence_noire : charge la séquence noire (index ci-dessous).
    # niveaux_a_zero : luminosité et volume à 0 (2 écritures sur la carte SD du MiniMad).
    # pause : met en pause (attention : l'image peut rester figée allumée).
    "methode_arret": "sequence_noire",
    "sequence_noire": 0,
    "pause_entre_boucles": 0.5,
    "attente_demarrage_minimad": 90,
    "envoyer_niveaux": True,
    "charger_a_chaque_boucle": False,
    "commandes": {
        "charger": [["/media_index", "{index}"]],
        "lancer": [["/replay"]],
        "volume": [["/master_audio_level", "{valeur}"]],
        "luminosite": [["/master_luminosity", "{valeur}"]],
        "pause": [["/pause"]],
        "eteindre": [["/shutdown", 1]],
    },
    "ssh_minimad": "pi",
    "plages": [
        {
            "id": "exemple",
            "nom": "Soirée",
            "jours": [0, 1, 2, 3, 4, 5, 6],
            "date": None,
            "debut": "17:30",
            "fin": "23:00",
            "sequence": 1,
            "fin_mode": "terminer",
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
        s["luminosite"] = _nombre(s.get("luminosite"), "La luminosité", 0, 1, vide_ok=True)
        s.setdefault("nom", f"Séquence {s['index']}")
    if r["methode_arret"] not in METHODES_ARRET:
        raise ErreurReglages("Méthode d'arrêt inconnue.")
    if r["methode_arret"] == "sequence_noire":
        _nombre(r["sequence_noire"], "L'index de la séquence noire", 0, 999)
    _nombre(r["pause_entre_boucles"], "La pause entre boucles", 0, 3600)
    _nombre(r["attente_demarrage_minimad"], "L'attente au démarrage", 0, 600)
    for p in r["plages"]:
        if not p.get("eteint"):
            for cle in ("debut", "fin"):
                if not HEURE.match(str(p.get(cle, ""))):
                    raise ErreurReglages(f"Heure invalide : {p.get(cle)!r} (format 17:30).")
            if p["debut"] == p["fin"]:
                raise ErreurReglages("L'heure de début et l'heure de fin sont identiques.")
            if p.get("sequence") not in index_vus:
                raise ErreurReglages(f"La plage « {p.get('nom')} » utilise une séquence qui n'existe pas.")
        if p.get("date"):
            if not DATE.match(str(p["date"])):
                raise ErreurReglages(f"Date invalide : {p['date']!r}.")
        elif not p.get("jours"):
            raise ErreurReglages(f"La plage « {p.get('nom')} » n'a ni jour ni date.")
        if p.get("fin_mode", "terminer") not in FINS:
            raise ErreurReglages("Mode de fin inconnu.")
        p.setdefault("fin_mode", "terminer")
        p.setdefault("active", True)
        p.setdefault("id", os.urandom(4).hex())
    return r
