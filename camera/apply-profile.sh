#!/usr/bin/env bash
# Apply a camera settings profile to the camera chosen in studio.conf.
# Usage: apply-profile.sh [--save] [PROFILE]   (--save also stores it as cameractrls Preset 1)
# PROFILE defaults to camera/profile.conf, measured for the author's Razer Kiyo Pro Ultra: other cameras
# have other controls, so write your own (control names: flatpak run --command=cameractrls.py hu.irl.cameractrls -d DEVICE -l).
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
SAVE=0
if [ "${1:-}" = "--save" ]; then SAVE=1; shift; fi
PROFILE="${1:-$DIR/profile.conf}"
NAME="$("$DIR/../studio_config.py" get camera)"
[ -n "$NAME" ] || { echo "no camera chosen: studio_config.py cameras; studio_config.py set camera NAME" >&2; exit 1; }
case "$NAME" in /*) DEV="$NAME" ;; *) DEV="/dev/v4l/by-id/$NAME" ;; esac
[ -e "$DEV" ] || { echo "camera not connected: $DEV" >&2; exit 1; }
[ -r "$PROFILE" ] || { echo "profile not readable: $PROFILE" >&2; exit 1; }
if [ "$#" -eq 0 ] && [[ "$NAME" != *Razer_Kiyo_Pro_Ultra* ]]; then
  echo "camera/profile.conf is measured for the Razer Kiyo Pro Ultra; pass your own profile file for $NAME" >&2
  exit 1
fi
CTRLS=$(grep -v '^#' "$PROFILE" | tr -d '[:space:]')
flatpak run --command=cameractrls.py hu.irl.cameractrls -d "$DEV" -c "$CTRLS"
if [ "$SAVE" = 1 ]; then
  flatpak run --command=cameractrls.py hu.irl.cameractrls -d "$DEV" -c preset=save_1
fi
