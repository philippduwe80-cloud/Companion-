#!/bin/sh
# Holt nach, was autoinstall.yaml einrichten sollte (z. B. wenn die
# Installation mangels Internet abgebrochen ist). Darf mehrfach laufen;
# bereits Vorhandenes wird übersprungen.
# Verwendung (als normaler Benutzer, mit Internet – am besten LAN-Kabel):
#   sudo sh scripts/tower/finish-install.sh
#
# Was das Skript ändert:
#   1. prüft die Internetverbindung (bricht sonst ab) und stellt die
#      Paketquellen auf das Ubuntu-Archiv (cdrom-Einträge auskommentiert)
#   2. apt: Pakete aus autoinstall.yaml inkl. SSH-Server und schlankem Desktop
#   3. empfohlene Treiber (NVIDIA) per ubuntu-drivers
#   4. Hardware-Uhr als Ortszeit (Windows-kompatibel)
#   5. Windows im GRUB-Menü (os-prober) und update-grub
#   6. Netz künftig über NetworkManager (wirkt nach Neustart)
#   7. automatische Anmeldung für den aufrufenden Benutzer (gdm3)
# Danach: Neustart.
set -eu

if [ "$(id -u)" != "0" ]; then
    echo "Bitte mit sudo starten: sudo sh $0" >&2
    exit 1
fi
USER_NAME="${SUDO_USER:-}"

PACKAGES="openssh-server wpasupplicant git curl htop usbutils pciutils os-prober
    python3 python3-venv python3-pip build-essential cmake pkg-config
    libusb-1.0-0-dev libturbojpeg0-dev libglfw3-dev ubuntu-desktop-minimal"

echo "1/7 Internet …"
# Nur die Verbindung prüfen, nicht den HTTP-Status (Verzeichnisseite kann 403 liefern).
if ! curl -sS --max-time 15 -o /dev/null http://archive.ubuntu.com/ubuntu/dists/noble/Release; then
    echo "Kein Zugriff auf archive.ubuntu.com. LAN-Kabel prüfen, dann erneut." >&2
    echo "Netzstatus:" >&2
    ip -4 -br addr >&2 || true
    exit 1
fi

echo "   Paketquellen …"
# Nach einer Offline-Installation steht oft nur "file:///cdrom" als Quelle
# drin. cdrom-Einträge auskommentieren, Ubuntu-Archiv eintragen.
for f in /etc/apt/sources.list /etc/apt/sources.list.d/*.list; do
    if [ -f "$f" ]; then
        sed -i 's|^\(deb.*cdrom.*\)$|# \1|' "$f"
    fi
done
SRC=/etc/apt/sources.list.d/ubuntu.sources
if [ ! -f "$SRC" ] || grep -q 'cdrom' "$SRC" || ! grep -q 'archive.ubuntu.com' "$SRC"; then
    if [ -f "$SRC" ]; then cp "$SRC" /root/ubuntu.sources.bak; fi
    cat > "$SRC" <<'SOURCES'
Types: deb
URIs: http://archive.ubuntu.com/ubuntu/
Suites: noble noble-updates noble-backports
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg

Types: deb
URIs: http://security.ubuntu.com/ubuntu/
Suites: noble-security
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
SOURCES
    echo "   $SRC neu geschrieben"
fi

echo "2/7 Pakete (dauert, Desktop ca. 1–2 GB) …"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get -y full-upgrade
# shellcheck disable=SC2086
apt-get install -y $PACKAGES
systemctl enable --now ssh

echo "3/7 Treiber …"
ubuntu-drivers install || echo "   ubuntu-drivers fehlgeschlagen, später: sudo ubuntu-drivers install"

echo "4/7 Hardware-Uhr als Ortszeit …"
timedatectl set-local-rtc 1 --adjust-system-clock || true

echo "5/7 GRUB mit Windows-Eintrag …"
if ! grep -q '^GRUB_DISABLE_OS_PROBER=false' /etc/default/grub; then
    echo 'GRUB_DISABLE_OS_PROBER=false' >> /etc/default/grub
fi
update-grub

echo "6/7 NetworkManager …"
NP=/etc/netplan/01-network-manager-all.yaml
if [ ! -f "$NP" ]; then
    printf 'network:\n  version: 2\n  renderer: NetworkManager\n' > "$NP"
    chmod 600 "$NP"
fi

echo "7/7 Automatische Anmeldung …"
if [ -n "$USER_NAME" ] && [ "$USER_NAME" != "root" ]; then
    mkdir -p /etc/gdm3
    if [ -f /etc/gdm3/custom.conf ] && grep -q '^AutomaticLoginEnable=true' /etc/gdm3/custom.conf; then
        echo "   schon eingerichtet"
    else
        printf '[daemon]\nAutomaticLoginEnable=true\nAutomaticLogin=%s\n' "$USER_NAME" > /etc/gdm3/custom.conf
    fi
else
    echo "   übersprungen (kein Benutzer über sudo erkannt)"
fi

echo
echo "Fertig. Jetzt neu starten: sudo reboot"
echo "Danach prüfen: nvidia-smi, GRUB-Menü mit Windows, Desktop-Anmeldung."
