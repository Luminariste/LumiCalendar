#!/usr/bin/env python3
"""Fabrique demo/lumicalendar-demo.html : la vraie interface + un MiniMad simulé dans le navigateur.

    python3 demo/construire_demo.py
"""
import os
import re

ICI = os.path.dirname(os.path.abspath(__file__))
page = open(os.path.join(ICI, "..", "lumicalendar", "static", "index.html"), encoding="utf-8").read()
simulateur = open(os.path.join(ICI, "simulateur.js"), encoding="utf-8").read()
marque = '<script>\n"use strict";'
assert marque in page, "Point d'insertion introuvable dans index.html"
page = page.replace(marque, f"<script>\n{simulateur}\n</script>\n{marque}", 1)
page = page.replace("<title>LumiCalendar</title>", "<title>LumiCalendar démo</title>")
# Dans la démo (page intégrée), pas de marge pour l'encoche : la page qui l'affiche s'en charge déjà.
page = page.replace(", viewport-fit=cover", "")
page = re.sub(r'<meta name="theme-color"[^>]*>\n', "", page)
page = page.replace("</style>", ":root{--marge-haut:0px}\n</style>", 1)
with open(os.path.join(ICI, "lumicalendar-demo.html"), "w", encoding="utf-8") as f:
    f.write(page)
print("demo/lumicalendar-demo.html créé")
