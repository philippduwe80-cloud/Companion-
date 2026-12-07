#!/usr/bin/env sh
# Stoppt einen mit run-forever.sh gestarteten Companion-Prozess.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PIDFILE="$ROOT/runtime/companion.pid"
if [ -f "$PIDFILE" ]; then
    kill "$(cat "$PIDFILE")" && echo "Companion wird beendet."
else
    echo "Kein laufender Companion gefunden ($PIDFILE fehlt)."
fi
