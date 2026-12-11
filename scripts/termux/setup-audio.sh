#!/data/data/com.termux/files/usr/bin/sh
# Mikrofon unter Termux für Companion bereitstellen (M1).
# Verwendung:  sh scripts/termux/setup-audio.sh
#
# Was das Skript ändert (nur im Termux-Benutzerbereich, kein Root):
#   1. installiert pulseaudio über pkg, falls nicht vorhanden
#   2. startet den PulseAudio-Dienst mit der Android-Mikrofonquelle
#      (module-sles-source) und ohne automatisches Beenden
# Android fragt beim ersten Zugriff nach der Mikrofon-Berechtigung für Termux.
# Bleibt der Pegel bei -120 dBFS: Einstellungen → Apps → Termux →
# Berechtigungen → Mikrofon erlauben.
set -eu

command -v pulseaudio >/dev/null 2>&1 || pkg install -y pulseaudio

if pactl info >/dev/null 2>&1; then
    echo "PulseAudio läuft bereits."
else
    pulseaudio --start --exit-idle-time=-1
fi

# Mikrofonquelle nur laden, wenn sie fehlt (sonst doppelt). Nicht nach
# "sles" suchen: das trifft auch den Lautsprecher-Monitor (module-sles-sink).
if ! pactl list short sources | grep -q module-sles-source; then
    pactl load-module module-sles-source >/dev/null
fi

# Kein Ruhezustand: Nach dem Aufwachen liefert die Android-Quelle teils nur
# Stille (beobachtet auf dem Nord2, 2026-12-11).
if pactl list short modules | grep -q module-suspend-on-idle; then
    pactl unload-module module-suspend-on-idle
fi

# Mikrofon als Standardquelle, sonst nimmt parec ggf. den stillen Monitor.
MIC=$(pactl list short sources | awk '/module-sles-source/ {print $2; exit}')
if [ -n "$MIC" ]; then
    pactl set-default-source "$MIC"
    echo "Standardquelle: $MIC"
else
    echo "Mikrofonquelle fehlt: module-sles-source ließ sich nicht laden." >&2
    exit 1
fi

echo "Quellen:"
pactl list short sources
echo
echo "Test:  PYTHONPATH=src python -m companion.bench mic --duration 30"
echo "Live:  PYTHONPATH=src python -m companion.bench listen --duration 180 --protocol"
