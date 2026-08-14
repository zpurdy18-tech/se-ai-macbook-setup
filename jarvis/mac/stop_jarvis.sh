#!/bin/bash
# Stops the JARVIS server started by JARVIS.app (or `python3 agent/main.py`).
set -u
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PIDFILE="$DIR/.jarvis.pid"

if [ -f "$PIDFILE" ]; then
  PID="$(cat "$PIDFILE")"
  if kill "$PID" 2>/dev/null; then
    echo "Stopped JARVIS (pid $PID)."
    rm -f "$PIDFILE"
    exit 0
  fi
  rm -f "$PIDFILE"
fi

# Fallback: find whatever is listening on the configured port.
PORT="$(grep -E '^JARVIS_PORT=' "$DIR/.env" 2>/dev/null | tail -1 | cut -d= -f2 | tr -d '[:space:]')"
PORT="${PORT:-8420}"
PID="$(lsof -ti tcp:"$PORT" 2>/dev/null | head -1)"
if [ -n "$PID" ]; then
  kill "$PID" && echo "Stopped process on port $PORT (pid $PID)."
else
  echo "JARVIS doesn't appear to be running."
fi
