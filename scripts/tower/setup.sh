#!/bin/sh
# Einrichtung von Companion auf dem Tower (Ubuntu 24.04), nach der
# Installation. Darf mehrfach laufen (idempotent).
# Verwendung, im geklonten Repo:
#   sh scripts/tower/setup.sh
#
# Was das Skript ändert:
#   1. apt: fehlende Grundpakete (dieselben wie in autoinstall.yaml, ohne
#      Desktop) – nur mit sudo, fragt dabei nach dem Passwort
#   2. legt eine virtuelle Umgebung an (Standard ~/.venvs/companion)
#   3. installiert Companion mit den Entwicklungswerkzeugen (pytest, ruff)
#   4. führt pytest und ruff aus
#   5. zeigt GPU- und USB-Infos (für M1b.3: Kinect am Intel-xHCI)
# Systemeinstellungen (BIOS, Partitionen, Dienste) ändert es nicht.
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VENV="${COMPANION_VENV:-$HOME/.venvs/companion}"
if [ "$(id -u)" = "0" ]; then
    echo "Bitte als normaler Benutzer ausführen (ohne sudo); das Skript fragt" >&2
    echo "selbst nach dem Passwort, wo nötig." >&2
    exit 1
fi
APT_PACKAGES="git curl htop usbutils pciutils python3 python3-venv python3-pip
    build-essential cmake pkg-config libusb-1.0-0-dev libturbojpeg0-dev
    libglfw3-dev"

missing=""
for p in $APT_PACKAGES; do
    dpkg -s "$p" >/dev/null 2>&1 || missing="$missing $p"
done
echo "1/5 Systempakete (apt) …"
if [ -n "$missing" ]; then
    echo "   fehlen:$missing"
    # shellcheck disable=SC2086
    sudo apt-get update && sudo apt-get install -y $missing
else
    echo "   alle vorhanden"
fi

echo "2/5 Virtuelle Umgebung $VENV …"
[ -d "$VENV" ] || python3 -m venv "$VENV"

echo "3/5 Companion installieren …"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q -e "$ROOT[dev]"

echo "4/5 Tests …"
cd "$ROOT"
"$VENV/bin/pytest" -q
"$VENV/bin/ruff" check . && "$VENV/bin/ruff" format --check .

echo "5/5 Hardware-Infos (bitte in den Thread kopieren) …"
command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv \
    || echo "   nvidia-smi fehlt: sudo ubuntu-drivers install"
lspci | grep -i usb || true
lsusb -t || true
echo "Fertig. Aktivieren: . $VENV/bin/activate"
