#!/data/data/com.termux/files/usr/bin/sh
# Einrichtung eines Companion-Knotens unter Termux.
# Verwendung: scripts/termux/setup.sh <konfig>   z. B. nord2-01 oder nord2-02
#
# Was das Skript ändert (nur im Termux-Benutzerbereich, kein Root):
#   1. installiert Python und Git über pkg, falls nicht vorhanden
#   2. kopiert config/<konfig>.toml nach config/local.toml (falls noch nicht da)
#   3. legt ~/.termux/boot/companion an (Autostart über Termux:Boot)
set -eu
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
NAME="${1:?Bitte Konfiguration angeben, z. B. nord2-01}"
SOURCE="$ROOT/config/$NAME.toml"

[ -f "$SOURCE" ] || { echo "Nicht gefunden: $SOURCE" >&2; exit 1; }

command -v python >/dev/null 2>&1 || pkg install -y python
command -v git >/dev/null 2>&1 || pkg install -y git

python - <<'PY'
import sys
if sys.version_info < (3, 11):
    sys.exit(f"Python >= 3.11 nötig, gefunden {sys.version.split()[0]}")
PY

if [ -f "$ROOT/config/local.toml" ]; then
    echo "config/local.toml existiert bereits, wird nicht überschrieben."
else
    cp "$SOURCE" "$ROOT/config/local.toml"
    echo "config/local.toml aus $NAME.toml erstellt."
fi

mkdir -p "$HOME/.termux/boot"
sed "s|@ROOT@|$ROOT|g" "$ROOT/scripts/termux/boot/companion" \
    > "$HOME/.termux/boot/companion"
chmod +x "$HOME/.termux/boot/companion" "$ROOT"/scripts/*.sh

PYTHONPATH="$ROOT/src" python -m companion --config "$ROOT/config/local.toml" status

echo
echo "Fertig. Autostart: ~/.termux/boot/companion (Termux:Boot-App einmal öffnen)."
echo "Manuell starten:   $ROOT/scripts/run-forever.sh"
