"""Passage de relais entre le Mac et le Raspberry : un seul des deux pilote le MiniMad.

Le Mac qui pilote envoie toutes les 5 s au Raspberry un « relais » avec son état (boucle en cours,
plage, niveaux). Le Raspberry se tait tant qu'il en reçoit, garde cet état, et reprend seul
20 s après le dernier relais (Mac quitté, endormi, hors du wifi), sans couper la boucle en cours.
"""
import copy
import json
import urllib.request

# Champs d'état échangés. Les horodatages sont recalés sur l'horloge de celui qui reçoit.
CHAMPS = ("boucle", "manuel", "plage_en_cours", "pause_depuis", "suspendu_jusqua", "sequence_chargee",
          "stoppe", "niveaux")

_ouvrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open  # réseau local : jamais de proxy


def lire_etat(ip, delai=2.5):
    """État du LumiCalendar à cette adresse, ou None s'il ne répond pas."""
    try:
        with _ouvrir(f"http://{ip}/api/etat", timeout=delai) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


def envoyer_ordre(ip, ordre, delai=2.5):
    requete = urllib.request.Request(f"http://{ip}/api/commande", data=json.dumps(ordre).encode("utf-8"),
                                     method="POST", headers={"Content-Type": "application/json"})
    try:
        with _ouvrir(requete, timeout=delai) as r:
            r.read()
        return True
    except OSError:
        return False


def recaler(etat, decalage):
    """Copie de l'état avec ses horodatages décalés de `decalage` secondes (horloge de l'autre -> la nôtre)."""
    e = copy.deepcopy({k: etat.get(k) for k in CHAMPS})
    b = e.get("boucle")
    if b:
        b.pop("en_cours", None)
        b.pop("ecoule", None)
        for k in ("debut", "fin"):
            if b.get(k) is not None:
                b[k] += decalage
    pc = e.get("plage_en_cours")
    if pc:
        for k in ("origine", "depart_prevu"):
            if pc.get(k) is not None:
                pc[k] += decalage
    for k in ("pause_depuis", "suspendu_jusqua"):
        if e.get(k) is not None:
            e[k] += decalage
    return e
