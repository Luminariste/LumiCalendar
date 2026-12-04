"""Calcul des plages horaires. Heures locales (Europe/Paris sur le Raspberry)."""
from datetime import datetime, timedelta


def _heure(date, texte):
    h, m = (int(x) for x in texte.split(":"))
    return datetime(date.year, date.month, date.day, h, m)


def plages_du_jour(reglages, date):
    """Plages qui commencent ce jour-là. Une plage datée remplace les plages de la semaine."""
    plages = [p for p in reglages.get("plages", []) if p.get("active", True)]
    texte_date = date.isoformat()
    datees = [p for p in plages if p.get("date") == texte_date]
    if datees:
        retenues = datees
    else:
        retenues = [p for p in plages if not p.get("date") and date.weekday() in p.get("jours", [])]
    return [p for p in retenues if not p.get("eteint")]


def mode(index):
    from .commun import MODES_LECTURE
    return MODES_LECTURE.get(index, MODES_LECTURE[3])


def mode_memoire(reglages, ident_memoire):
    """Index du mode de lecture de la mémoire (3 : une fois puis noir, par défaut)."""
    m = memoire(reglages, ident_memoire) or {}
    return m.get("mode_lecture", 3)


def mode_plage(reglages, plage):
    return mode(mode_memoire(reglages, plage.get("memoire")))


def duree_boucle(reglages, ident_memoire, index_mode):
    """Une boucle = la séquence de la mémoire, ou toute la liste des séquences dans les modes « liste »."""
    if mode(index_mode)["liste"]:
        return sum(float(s["duree"]) for s in reglages.get("sequences", []))
    seq = sequence_de(reglages, ident_memoire)
    return float(seq["duree"]) if seq else 0.0


def duree_plage(reglages, plage):
    return duree_boucle(reglages, plage.get("memoire"), mode_memoire(reglages, plage.get("memoire")))


def fin_prevue(reglages, plage, debut):
    """Fin de la dernière boucle : début + boucles × durée + (boucles − 1) × pause."""
    duree = duree_plage(reglages, plage)
    n = int(plage.get("boucles", 1))
    return debut + timedelta(seconds=n * duree + (n - 1) * float(plage.get("pause", 0)))


def fenetres_du_jour(reglages, date):
    fenetres = []
    for p in plages_du_jour(reglages, date):
        debut = _heure(date, p["debut"])
        fenetres.append({"debut": debut, "fin": fin_prevue(reglages, p, debut), "plage": p})
    return sorted(fenetres, key=lambda f: f["debut"])


def fenetre_active(reglages, maintenant):
    for jour in (maintenant.date() - timedelta(days=2), maintenant.date() - timedelta(days=1), maintenant.date()):
        for f in fenetres_du_jour(reglages, jour):
            if f["debut"] <= maintenant < f["fin"]:
                return f
    return None


def prochaine_fenetre(reglages, maintenant, jours=14):
    for decalage in range(jours + 1):
        for f in fenetres_du_jour(reglages, maintenant.date() + timedelta(days=decalage)):
            if f["debut"] > maintenant:
                return f
    return None


def sequence(reglages, index):
    for s in reglages.get("sequences", []):
        if s.get("index") == index:
            return s
    return None


def memoire(reglages, ident):
    for m in reglages.get("memoires", []):
        if m.get("id") == ident:
            return m
    return None


def sequence_de(reglages, ident):
    """Séquence vers laquelle pointe une mémoire."""
    m = memoire(reglages, ident)
    return sequence(reglages, m["sequence"]) if m else None
