#!/usr/bin/env bash
# Start the voice teleprompter server (if not running) and open it in a Chrome app window.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
PORT=8765
LOG="$HOME/.local/state/voice-prompter.log"
mkdir -p "$(dirname "$LOG")"
if ! curl -sf "http://127.0.0.1:$PORT/state" >/dev/null; then
  (cd "$DIR" && setsid .venv/bin/python -m voice_prompter.server --port "$PORT" >>"$LOG" 2>&1 < /dev/null &)
  for _ in $(seq 1 50); do curl -sf "http://127.0.0.1:$PORT/state" >/dev/null && break; sleep 0.2; done
fi
if ! curl -sf "http://127.0.0.1:$PORT/state" >/dev/null; then
  notify-send "Teleprompter" "Serwer nie wystartował, log: $LOG" 2>/dev/null || true
  tail -20 "$LOG" >&2
  exit 1
fi
exec google-chrome --app="http://127.0.0.1:$PORT" --class=voice-prompter --user-data-dir="$HOME/.local/share/voice-prompter/chrome" >/dev/null 2>&1
