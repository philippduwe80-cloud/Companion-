#!/bin/sh
# Einrichtung der Sensor-Pakete in Debian (proot-distro) für M1.
# Verwendung (in Debian, nicht in Termux), mit dem Checkout aus Termux:
#   sh /data/data/com.termux/files/home/Companion/scripts/proot/setup-sensors.sh
# Es gibt nur diesen einen Checkout; Debian sieht das Termux-Home, solange es
# nicht mit --isolated gestartet wird. Debian bekommt nur ein eigenes venv.
#
# Was das Skript ändert (nur innerhalb von Debian-proot, Android bleibt
# unberührt):
#   1. apt: python3, venv, pip, git, curl und die Grafikbibliotheken, die
#      MediaPipe und OpenCV zum Laden brauchen (EGL/GLES/GL, glib, X11-
#      Bibliotheken; kein Desktop) – nur fehlende;
#      ohne root/sudo nennt es stattdessen den apt-Befehl für root
#   2. legt eine virtuelle Umgebung an (Standard ~/.venvs/companion)
#   3. installiert Companion mit den Extras perception und voice
#      (MediaPipe, OpenCV, numpy, faster-whisper) – ca. 500 MB
#   4. lädt die Pose-Modelle nach runtime/models/ (lite, full; je 5–10 MB)
#   5. legt ~/Companion in Debian als Verweis auf den Termux-Checkout an
#      (nur wenn ~/Companion noch nicht existiert)
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VENV="${COMPANION_VENV:-$HOME/.venvs/companion}"
MODELS="$ROOT/runtime/models"
# MediaPipe braucht libEGL/GLES, das mitgelieferte OpenCV (Qt) zusätzlich
# GL, glib (libgthread), SM/ICE, X11/Xext und xcb.
APT_PACKAGES="python3 python3-venv python3-pip git curl libegl1 libgles2 libgl1
    libsm6 libice6 libx11-6 libxext6 libxcb1"
# Debian 13 (trixie) nennt glib libglib2.0-0t64, ältere libglib2.0-0.
if apt-cache show libglib2.0-0t64 >/dev/null 2>&1; then
    APT_PACKAGES="$APT_PACKAGES libglib2.0-0t64"
else
    APT_PACKAGES="$APT_PACKAGES libglib2.0-0"
fi

if [ -n "${PREFIX:-}" ] && echo "$PREFIX" | grep -q com.termux; then
    echo "Bitte in Debian ausführen (proot-distro login debian), nicht in Termux." >&2
    exit 1
fi

echo "1/5 Systempakete (apt) …"
# shellcheck disable=SC2086
MISSING="$(for pkg in $APT_PACKAGES; do
    dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "ok installed" \
        || printf '%s ' "$pkg"
done)"
if [ -z "$MISSING" ]; then
    echo "alle vorhanden."
elif [ "$(id -u)" -eq 0 ]; then
    apt-get update
    # shellcheck disable=SC2086
    apt-get install -y $MISSING
elif command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
    sudo apt-get update
    # shellcheck disable=SC2086
    sudo apt-get install -y $MISSING
else
    echo "Es fehlen Systempakete: $MISSING" >&2
    echo "Bitte einmal in Termux (als root in Debian) ausführen:" >&2
    echo "  proot-distro login debian -- sh -c 'apt-get update && apt-get install -y $MISSING'" >&2
    echo "Danach dieses Skript erneut als $(id -un) starten." >&2
    exit 1
fi

python3 - <<'PY'
import sys
if sys.version_info < (3, 11):
    sys.exit(f"Python >= 3.11 nötig, gefunden {sys.version.split()[0]}")
PY

echo "2/5 Virtuelle Umgebung: $VENV"
[ -d "$VENV" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install --upgrade pip

echo "3/5 Companion mit Sensor-Paketen …"
"$VENV/bin/pip" install -e "$ROOT[perception,voice]"

echo "4/5 Pose-Modelle nach $MODELS …"
mkdir -p "$MODELS"
for variant in lite full; do
    file="$MODELS/pose_landmarker_$variant.task"
    [ -s "$file" ] || curl -fL -o "$file" \
        "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_$variant/float16/latest/pose_landmarker_$variant.task"
done

echo "5/5 Verweis ~/Companion …"
if [ "$ROOT" = "$HOME/Companion" ] || [ -e "$HOME/Companion" ]; then
    echo "~/Companion existiert bereits, unverändert."
else
    ln -s "$ROOT" "$HOME/Companion"
    echo "~/Companion -> $ROOT"
fi

"$VENV/bin/python" -c "import mediapipe, cv2, faster_whisper; print('MediaPipe', mediapipe.__version__, '| OpenCV', cv2.__version__)"
echo
echo "Fertig. Je Sitzung:  cd ~/Companion && . $VENV/bin/activate"
echo "Messung z. B.:          python -m companion.bench pose --duration 60"
