#!/bin/bash
# Construit LumiCalendar.app et LumiCalendar-mac.zip (à lancer sur un Mac, depuis le dossier mac/).
# Il faut le Python de python.org (universal2) pour une app qui marche sur Mac Intel et Apple Silicon.
set -euo pipefail
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
"$PY" -m venv .venv
. .venv/bin/activate
pip install -q -r exigences-mac.txt
# Icône : icone.png (1024 px) vers LumiCalendar.icns
rm -rf icone.iconset && mkdir icone.iconset
for t in 16 32 128 256 512; do
  sips -z $t $t icone.png --out icone.iconset/icon_${t}x${t}.png >/dev/null
  sips -z $((t*2)) $((t*2)) icone.png --out icone.iconset/icon_${t}x${t}@2x.png >/dev/null
done
iconutil -c icns icone.iconset -o LumiCalendar.icns
rm -rf build dist
pyinstaller --noconfirm --clean LumiCalendar.spec
codesign --force --deep --sign - dist/LumiCalendar.app
ditto -c -k --sequesterRsrc --keepParent dist/LumiCalendar.app dist/LumiCalendar-mac.zip
echo "Fait : mac/dist/LumiCalendar.app et mac/dist/LumiCalendar-mac.zip"
