#!/usr/bin/env sh
# Hält Companion dauerhaft am Laufen: startet den Prozess nach einem Absturz
# nach einer Pause neu. Verbindungsabbrüche behandelt der Worker selbst; dieses
# Skript fängt nur unerwartete Prozessenden ab.
# Beenden: Prozess mit SIGTERM stoppen (z. B. scripts/stop.sh).
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PAUSE="${COMPANION_RESTART_PAUSE:-10}"
PIDFILE="$ROOT/runtime/companion.pid"
mkdir -p "$ROOT/runtime" "$ROOT/logs"

echo $$ > "$PIDFILE"
STOP=0
trap 'STOP=1; [ -n "${CHILD:-}" ] && kill "$CHILD" 2>/dev/null' TERM INT

while [ "$STOP" -eq 0 ]; do
    "$ROOT/scripts/start.sh" "$@" &
    CHILD=$!
    wait "$CHILD"
    CODE=$?
    [ "$STOP" -eq 1 ] && break
    if [ "$CODE" -eq 2 ]; then
        echo "Konfigurationsfehler, kein Neustart." >&2
        break
    fi
    echo "$(date -Iseconds) Companion beendet (Code $CODE), Neustart in ${PAUSE}s" \
        >> "$ROOT/logs/supervisor.log"
    sleep "$PAUSE"
done
rm -f "$PIDFILE"
