#!/bin/bash
# Lancé par lumi-maj.service quand la page web a reçu un .zip de mise à jour.
DOSSIER=/var/lib/lumicalendar/maj
PAQUET="$DOSSIER/paquet.zip"
RESULTAT="$DOSSIER/resultat.json"
TMP="$(mktemp -d)"
ecrire() { printf '{"ok": %s, "message": "%s", "fin": %s}\n' "$1" "$2" "$(date +%s)" > "$RESULTAT"; chown lumicalendar:lumicalendar "$RESULTAT"; }
trap 'rm -rf "$TMP"; rm -f "$PAQUET"' EXIT

if ! unzip -q "$PAQUET" -d "$TMP"; then ecrire false "Le fichier .zip est abîmé."; exit 1; fi
INSTALLEUR="$(find "$TMP" -maxdepth 3 -name installer.sh | head -1)"
if [ -z "$INSTALLEUR" ] || [ ! -f "$(dirname "$INSTALLEUR")/lumicalendar/moteur.py" ]; then
  ecrire false "Ce .zip ne contient pas LumiCalendar."; exit 1
fi
if bash "$INSTALLEUR" --mise-a-jour > "$DOSSIER/journal.txt" 2>&1; then
  V="$(cd /opt/lumicalendar && python3 -c 'from lumicalendar import VERSION; print(VERSION)')"
  ecrire true "Mise à jour installée : version $V."
else
  ecrire false "La mise à jour a échoué, l'ancienne version reste en place si possible. Détails : $DOSSIER/journal.txt"
fi
