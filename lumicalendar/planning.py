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


def fenetres_du_jour(reglages, date):
    fenetres = []
    for p in plages_du_jour(reglages, date):
        debut = _heure(date, p["debut"])
        fin = _heure(date, p["fin"])
        if fin <= debut:  # la plage passe minuit
            fin += timedelta(days=1)
        fenetres.append({"debut": debut, "fin": fin, "plage": p})
    return sorted(fenetres, key=lambda f: f["debut"])


def fenetre_active(reglages, maintenant):
    for jour in (maintenant.date() - timedelta(days=1), maintenant.date()):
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
