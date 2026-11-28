#!/bin/bash
# Installation ou mise à jour de LumiCalendar v2 sur un Raspberry Pi.
# Avec internet :  curl -sSL https://raw.githubusercontent.com/Luminariste/LumiCalendar/main/installer.sh | sudo bash
# Sans internet, la page web utilise ce même script (option --mise-a-jour) avec le .zip envoyé.
set -euo pipefail

DEPOT="Luminariste/LumiCalendar"
BRANCHE="${LUMI_BRANCHE:-main}"
CODE=/opt/lumicalendar
DONNEES=/var/lib/lumicalendar
UTILISATEUR=lumicalendar
MISE_A_JOUR=0
[ "${1:-}" = "--mise-a-jour" ] && MISE_A_JOUR=1

dire() { printf '\n\033[1;33m==> %s\033[0m\n' "$*"; }

if [ "$(id -u)" -ne 0 ]; then
  echo "Lance ce script avec sudo :  sudo bash installer.sh"; exit 1
fi

# 1. Récupérer le code (dossier local si le script est lancé depuis le dépôt, sinon GitHub)
SOURCE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
if [ -z "$SOURCE" ] || [ ! -f "$SOURCE/lumicalendar/moteur.py" ]; then
  dire "Téléchargement de LumiCalendar ($BRANCHE) depuis GitHub"
  TMP="$(mktemp -d)"
  curl -fsSL "https://github.com/$DEPOT/archive/refs/heads/$BRANCHE.tar.gz" | tar -xz -C "$TMP"
  SOURCE="$(find "$TMP" -mindepth 1 -maxdepth 1 -type d | head -1)"
fi

# 2. Outils système (seulement à la première installation, il faut internet)
if [ "$MISE_A_JOUR" -eq 0 ]; then
  dire "Installation des outils système"
  apt-get update -q
  apt-get install -y -q python3 i2c-tools unzip curl || true
  apt-get install -y -q liblo-tools || true          # oscsend / oscdump pour les tests à la main
  command -v hwclock >/dev/null || apt-get install -y -q util-linux-extra || true
fi

# 3. Utilisateur et dossiers
id "$UTILISATEUR" >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin "$UTILISATEUR"
install -d -o "$UTILISATEUR" -g "$UTILISATEUR" -m 2775 "$DONNEES" "$DONNEES/maj"

# 4. Copie du code
dire "Copie du programme dans $CODE"
install -d "$CODE"
rm -rf "$CODE/lumicalendar.nouveau"
cp -r "$SOURCE/lumicalendar" "$CODE/lumicalendar.nouveau"
find "$CODE/lumicalendar.nouveau" -name '__pycache__' -prune -exec rm -rf {} +
rm -rf "$CODE/lumicalendar.ancien"
[ -d "$CODE/lumicalendar" ] && mv "$CODE/lumicalendar" "$CODE/lumicalendar.ancien"
mv "$CODE/lumicalendar.nouveau" "$CODE/lumicalendar"
install -d "$CODE/outils"
install -m 755 "$SOURCE/outils/lumi" /usr/local/bin/lumi
install -m 755 "$SOURCE/outils/appliquer_maj.sh" "$CODE/outils/appliquer_maj.sh"
install -m 644 "$SOURCE/installer.sh" "$CODE/installer.sh"
cp "$SOURCE/systemd/"*.service "$SOURCE/systemd/"*.path /etc/systemd/system/

# 5. Réglages : on ne touche jamais à un planning existant
if [ ! -f "$DONNEES/reglages.json" ]; then
  (cd "$CODE" && LUMI_DONNEES="$DONNEES" python3 -c "from lumicalendar import commun; commun.ecrire_json_sur(commun.FICHIER_REGLAGES, commun.REGLAGES_DEFAUT)")
fi
chown -R "$UTILISATEUR:$UTILISATEUR" "$DONNEES"

# 6. Système robuste (première installation)
if [ "$MISE_A_JOUR" -eq 0 ]; then
  dire "Module RTC, chien de garde et journaux"
  CONFIG=/boot/firmware/config.txt; [ -f "$CONFIG" ] || CONFIG=/boot/config.txt
  if [ -f "$CONFIG" ] && ! grep -q "i2c-rtc" "$CONFIG"; then
    printf '\n# LumiCalendar : module RTC DS3231 (ARCELI)\ndtparam=i2c_arm=on\ndtoverlay=i2c-rtc,ds3231\n' >> "$CONFIG"
  fi
  if dpkg -l fake-hwclock 2>/dev/null | grep -q '^ii'; then
    apt-get purge -y -q fake-hwclock || true          # fausse horloge : ferait repartir à l'heure de la dernière extinction
  fi
  install -d /etc/systemd/system.conf.d /etc/systemd/journald.conf.d
  printf '[Manager]\nRuntimeWatchdogSec=15\n' > /etc/systemd/system.conf.d/lumi-chien-de-garde.conf
  printf '[Journal]\nStorage=persistent\nSystemMaxUse=50M\n' > /etc/systemd/journald.conf.d/lumi.conf
  timedatectl set-timezone Europe/Paris || true
  # Clé SSH pour que le moteur puisse redémarrer le MiniMad (à copier ensuite : sudo lumi cle-minimad)
  command -v ssh-keygen >/dev/null && [ ! -f /root/.ssh/id_ed25519 ] && { install -d -m 700 /root/.ssh; ssh-keygen -q -t ed25519 -N "" -f /root/.ssh/id_ed25519; } || true
  systemctl restart systemd-journald || true
fi

# 7. Services
dire "Démarrage des services"
systemctl daemon-reload
systemctl enable lumi-rtc.service lumi-moteur.service lumi-web.service lumi-maj.path >/dev/null
systemctl restart lumi-moteur.service lumi-web.service
systemctl start lumi-maj.path

VERSION="$(cd "$CODE" && python3 -c 'from lumicalendar import VERSION; print(VERSION)')"
IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
dire "LumiCalendar $VERSION est installé."
echo "Interface : http://${IP:-192.168.0.150}  (ou http://$(hostname).local)"
if [ "$MISE_A_JOUR" -eq 0 ]; then
  echo "Redémarre une fois le Raspberry pour activer le module RTC :  sudo reboot"
fi
