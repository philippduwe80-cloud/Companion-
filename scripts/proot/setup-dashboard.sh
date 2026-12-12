#!/bin/sh
# Einrichtung des Dashboards (M1.6) in Debian (proot-distro) auf nord2-01.
# Verwendung (in Debian, nicht in Termux), als derselbe Benutzer, mit dem der
# Server das Dashboard startet ([dashboard] launcher; Standard root):
#   sh /data/data/com.termux/files/home/Companion/scripts/proot/setup-dashboard.sh
#
# Was das Skript ändert (nur innerhalb von Debian-proot):
#   1. legt die virtuelle Umgebung an, falls sie fehlt (Standard
#      ~/.venvs/companion; braucht python3-venv aus apt)
#   2. installiert Companion mit dem Extra dashboard (FastAPI, uvicorn,
#      ca. 15 MB); vorhandene Sensor-Pakete bleiben unverändert
#   3. legt ~/Companion als Verweis auf den Termux-Checkout an (falls fehlt)
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VENV="${COMPANION_VENV:-$HOME/.venvs/companion}"

if [ -n "${PREFIX:-}" ] && echo "$PREFIX" | grep -q com.termux; then
    echo "Bitte in Debian ausführen (proot-distro login debian), nicht in Termux." >&2
    exit 1
fi

echo "1/3 Virtuelle Umgebung: $VENV"
if [ ! -x "$VENV/bin/python" ]; then
    python3 -m venv "$VENV" || {
        echo "venv fehlgeschlagen. Als root in Debian: apt-get install -y python3-venv" >&2
        exit 1
    }
    "$VENV/bin/pip" install --upgrade pip
fi

echo "2/3 Companion mit Dashboard-Paketen …"
"$VENV/bin/pip" install -e "$ROOT[dashboard]"

echo "3/3 Verweis ~/Companion …"
if [ "$ROOT" = "$HOME/Companion" ] || [ -e "$HOME/Companion" ]; then
    echo "~/Companion existiert bereits, unverändert."
else
    ln -s "$ROOT" "$HOME/Companion"
    echo "~/Companion -> $ROOT"
fi

"$VENV/bin/python" -c "import fastapi, uvicorn; print('FastAPI', fastapi.__version__, '| uvicorn', uvicorn.__version__)"
echo
echo "Fertig. Probe ohne Server:  $VENV/bin/python -m companion.dashboard --demo --host 0.0.0.0"
echo "Betrieb: in config/local.toml [dashboard] enabled = true, Server neu starten."
