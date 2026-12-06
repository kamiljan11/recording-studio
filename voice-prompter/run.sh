#!/usr/bin/env bash
# Start the voice teleprompter server (if not running) and open it in a browser app window.
# Browser: STUDIO_BROWSER if set, else the first Chromium-family browser found (app window without tabs),
# else the default browser (xdg-open).
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
PORT="${STUDIO_PROMPTER_PORT:-8765}"
LOG="${XDG_STATE_HOME:-$HOME/.local/state}/voice-prompter.log"
URL="http://127.0.0.1:$PORT"
mkdir -p "$(dirname "$LOG")"
if [ ! -x "$DIR/.venv/bin/python" ]; then
  echo "teleprompter not installed: run ./install.sh in the repository root" >&2
  exit 1
fi
if ! curl -sf "$URL/state" >/dev/null; then
  (cd "$DIR" && setsid .venv/bin/python -m voice_prompter.server --port "$PORT" >>"$LOG" 2>&1 < /dev/null &)
  for _ in $(seq 1 50); do curl -sf "$URL/state" >/dev/null && break; sleep 0.2; done
fi
if ! curl -sf "$URL/state" >/dev/null; then
  notify-send "Teleprompter" "Serwer nie wystartował, log: $LOG" 2>/dev/null || true
  tail -20 "$LOG" >&2
  exit 1
fi
[ "${1:-}" = "--server-only" ] && { echo "teleprompter running: $URL"; exit 0; }
BROWSER_CMD="${STUDIO_BROWSER:-}"
if [ -z "$BROWSER_CMD" ]; then
  for b in google-chrome google-chrome-stable chromium chromium-browser brave-browser microsoft-edge; do
    if command -v "$b" >/dev/null; then BROWSER_CMD="$b"; break; fi
  done
fi
if [ -n "$BROWSER_CMD" ]; then
  exec "$BROWSER_CMD" --app="$URL" --class=voice-prompter \
    --user-data-dir="${XDG_DATA_HOME:-$HOME/.local/share}/voice-prompter/chrome" >/dev/null 2>&1
fi
exec xdg-open "$URL"
