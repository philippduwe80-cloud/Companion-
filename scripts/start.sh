#!/usr/bin/env sh
# Startet Companion mit der Rolle aus der Konfiguration (ohne Installation).
# Verwendung: scripts/start.sh [--config PFAD] [--console]
# Ohne --config wird COMPANION_CONFIG bzw. config/local.toml verwendet.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PYTHON="${PYTHON:-python3}"
command -v "$PYTHON" >/dev/null 2>&1 || PYTHON=python

CONFIG_ARGS=""
if [ "${1:-}" = "--config" ]; then
    CONFIG_ARGS="--config $2"
    shift 2
fi

# shellcheck disable=SC2086
PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" exec "$PYTHON" -m companion $CONFIG_ARGS run "$@"
