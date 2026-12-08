#!/usr/bin/env sh
# Hält Companion dauerhaft am Laufen: startet den Prozess nach einem Absturz
# nach einer Pause neu. Verbindungsabbrüche behandelt der Worker selbst; dieses
# Skript fängt nur unerwartete Prozessenden ab.
#
# Ausgabe: nur eigene Start-/Neustart-/Absturzmeldungen (mit Zeitstempel) auf
# stdout. Beim Termux:Boot-Start landet stdout in logs/boot.log; die App selbst
# loggt dann nur rotierend nach logs/companion-<id>.log
# (COMPANION_LOG_STDOUT=false, siehe scripts/termux/boot/companion).
# Tracebacks, die vor der Logging-Einrichtung entstehen, gehen auf stderr.
#
# Beenden: Prozess mit SIGTERM stoppen (z. B. scripts/stop.sh).
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PAUSE="${COMPANION_RESTART_PAUSE:-10}"
PIDFILE="$ROOT/runtime/companion.pid"
mkdir -p "$ROOT/runtime" "$ROOT/logs"

say() {
    echo "$(date -Iseconds) run-forever[$$]: $*"
}

echo $$ > "$PIDFILE"
STOP=0
trap 'STOP=1; [ -n "${CHILD:-}" ] && kill "$CHILD" 2>/dev/null' TERM INT

say "gestartet (Neustartpause ${PAUSE}s)"
RUN=0
while [ "$STOP" -eq 0 ]; do
    RUN=$((RUN + 1))
    # Über sh aufrufen statt per Shebang: Unter Termux:Boot fehlt ggf.
    # termux-exec, dann scheitert "#!/usr/bin/env sh" mit "No such file".
    sh "$ROOT/scripts/start.sh" "$@" &
    CHILD=$!
    if [ "$RUN" -eq 1 ]; then
        say "Companion gestartet (PID $CHILD)"
    else
        say "Companion neu gestartet (PID $CHILD, Start Nr. $RUN)"
    fi
    wait "$CHILD"
    CODE=$?
    if [ "$STOP" -eq 1 ]; then
        say "Stopp angefordert, Companion beendet (Code $CODE)"
        break
    fi
    if [ "$CODE" -eq 2 ]; then
        say "Konfigurationsfehler (Code 2), kein Neustart"
        break
    fi
    say "Companion unerwartet beendet (Code $CODE), Neustart in ${PAUSE}s"
    sleep "$PAUSE"
done
rm -f "$PIDFILE"
say "beendet"
