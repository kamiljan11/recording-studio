#!/usr/bin/env bash
# Apply camera/profile.conf to the Razer Kiyo Pro Ultra. Usage: apply-profile.sh [--save]  (--save also stores it as cameractrls Preset 1)
set -euo pipefail
DEV=/dev/v4l/by-id/usb-Razer_Inc_Razer_Kiyo_Pro_Ultra-video-index0
PROFILE="$(dirname "$0")/profile.conf"
[ -e "$DEV" ] || { echo "camera not connected: $DEV" >&2; exit 1; }
CTRLS=$(grep -v '^#' "$PROFILE" | tr -d '[:space:]')
flatpak run --command=cameractrls.py hu.irl.cameractrls -d "$DEV" -c "$CTRLS"
if [ "${1:-}" = "--save" ]; then
  flatpak run --command=cameractrls.py hu.irl.cameractrls -d "$DEV" -c preset=save_1
fi
