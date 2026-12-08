#!/bin/sh
# Einrichtung der Sensor-Pakete in Debian (proot-distro) für M1.
# Verwendung (in Debian, nicht in Termux):  sh scripts/proot/setup-sensors.sh
#
# Was das Skript ändert (nur innerhalb von Debian-proot, Android bleibt
# unberührt):
#   1. apt: python3, venv, pip, git, curl und die Grafikbibliotheken, die
#      MediaPipe zum Laden braucht (libegl1, libgles2, libgl1)
#   2. legt eine virtuelle Umgebung an (Standard ~/.venvs/companion)
#   3. installiert Companion mit den Extras perception und voice
#      (MediaPipe, OpenCV, numpy, faster-whisper) – ca. 500 MB
#   4. lädt die Pose-Modelle nach runtime/models/ (lite, full; je 5–10 MB)
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VENV="${COMPANION_VENV:-$HOME/.venvs/companion}"
MODELS="$ROOT/runtime/models"
SUDO=""
[ "$(id -u)" -eq 0 ] || SUDO="sudo"

if [ -n "${PREFIX:-}" ] && echo "$PREFIX" | grep -q com.termux; then
    echo "Bitte in Debian ausführen (proot-distro login debian), nicht in Termux." >&2
    exit 1
fi

echo "1/4 Systempakete (apt) …"
$SUDO apt-get update
$SUDO apt-get install -y python3 python3-venv python3-pip git curl \
    libegl1 libgles2 libgl1

python3 - <<'PY'
import sys
if sys.version_info < (3, 11):
    sys.exit(f"Python >= 3.11 nötig, gefunden {sys.version.split()[0]}")
PY

echo "2/4 Virtuelle Umgebung: $VENV"
[ -d "$VENV" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install --upgrade pip

echo "3/4 Companion mit Sensor-Paketen …"
"$VENV/bin/pip" install -e "$ROOT[perception,voice]"

echo "4/4 Pose-Modelle nach $MODELS …"
mkdir -p "$MODELS"
for variant in lite full; do
    file="$MODELS/pose_landmarker_$variant.task"
    [ -s "$file" ] || curl -fL -o "$file" \
        "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_$variant/float16/latest/pose_landmarker_$variant.task"
done

"$VENV/bin/python" -c "import mediapipe, cv2, faster_whisper; print('MediaPipe', mediapipe.__version__, '| OpenCV', cv2.__version__)"
echo
echo "Fertig. Aktivieren mit:  . $VENV/bin/activate"
echo "Messung z. B.:          python -m companion.bench pose --duration 60"
