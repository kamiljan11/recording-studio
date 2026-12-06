#!/usr/bin/env bash
# Toggle the camera panel (camera/panel.py): settings of the camera chosen in studio.conf + mirrored preview + record button.
# Click once = open, click again = close. In the panel: preview button = show/hide preview (with guide lines),
# "● Nagrywaj" (or Ctrl+R) = start/stop recording. Preview keys: f = fullscreen, q = close.
DIR="$(cd "$(dirname "$0")" && pwd)"
CONF="$DIR/../studio_config.py"
NAME="$("$CONF" get camera)" || exit 1
case "$NAME" in /*) DEV="$NAME" ;; *) DEV="/dev/v4l/by-id/$NAME" ;; esac
LOG="$HOME/.local/state/recorder/panel.log"
PREVIEW='^ffplay .*-window_title Podgląd kamery'  # camera/panel.py PREVIEW_TITLE; anchored = only that program

if pkill -f "^python3 $DIR/panel.py"; then
  pkill -f "$PREVIEW"  # SIGTERM skips the panel's own cleanup
  pkill -f '^ffmpeg .*comment=kamera-panel-preview'  # its camera feed (recorder.py PANEL_PREVIEW_TAG)
  exit 0  # panel was open -> closed
fi
if [ -z "$NAME" ]; then
  notify-send "Kamera" "Nie wybrano kamery (studio_config.py cameras, potem set camera NAZWA)" 2>/dev/null
  echo "no camera chosen: $CONF cameras; $CONF set camera NAME" >&2
  exit 1
fi
if [ ! -e "$DEV" ]; then
  notify-send "Kamera" "Kamera $NAME nie jest podłączona" 2>/dev/null
  echo "camera not found: $DEV" >&2
  exit 1
fi
if ! "$DIR/../recorder/recorder.py" status | grep -q '^nagrywam'; then
  # only the stream format; image settings stay as the active preset (cameractrlsd loads Preset 1 on connect)
  flatpak run --command=cameractrls.py hu.irl.cameractrls -d "$DEV" -c "pixelformat=MJPG,resolution=$("$CONF" get video_size),fps=$("$CONF" get fps)" \
    || echo "could not set camera format" >&2
fi
# active preset in a notification (background, so the panel is not delayed); cameractrls cannot highlight it
( notify-send "Kamera" "Ustawienia: $("$DIR/active_profile.py" | sed 's/[<&]/ /g')" 2>/dev/null ) &

mkdir -p "$(dirname "$LOG")"
started=$(date +%s)
python3 "$DIR/panel.py" 2>>"$LOG"
rc=$?
# 0 = window closed, 143 = closed by a second click on this icon (SIGTERM): both are not failures
if [ "$rc" -ne 0 ] && [ "$rc" -ne 143 ] && [ $(( $(date +%s) - started )) -lt 5 ]; then
  # panel uses cameractrls internals; after a Flathub update they may change -> plain app still works
  notify-send "Kamera" "Panel nie wystartował (log: $LOG). Otwieram zwykłe Cameractrls - wybierz w nim swoją kamerę." 2>/dev/null
  exec flatpak run hu.irl.cameractrls
fi
