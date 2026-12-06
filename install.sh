#!/usr/bin/env bash
# Install the parts of recording-studio that live inside this folder (no sudo, nothing outside it except
# the optional desktop entries and ~/.config/recording-studio/studio.conf), then run ./doctor.py.
#
#   ./install.sh                     teleprompter venv (vosk) + Polish speech model (SHA-256 checked)
#   ./install.sh --with-read-aloud   also edge-tts for "Czytaj" (T): SENDS THE SCRIPT TEXT TO MICROSOFT
#   ./install.sh --desktop           also app menu entries "Teleprompter" and "Kamera"
#
# System packages (ffmpeg, pipewire, flatpak + cameractrls, python3-gi) are NOT installed here:
# ./doctor.py lists what is missing with the exact command.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
VP="$DIR/voice-prompter"
MODEL_NAME=vosk-model-small-pl-0.22
MODEL_URL="https://alphacephei.com/vosk/models/$MODEL_NAME.zip"
MODEL_SHA256=c4cd16498ea544f446f9e9a55cbd602b71cfe5a2b6f2b0834d81e1b6fce15f0d
READ_ALOUD=0
DESKTOP=0
for arg in "$@"; do
  case "$arg" in
    --with-read-aloud) READ_ALOUD=1 ;;
    --desktop) DESKTOP=1 ;;
    *) echo "unknown option: $arg (see the top of install.sh)" >&2; exit 2 ;;
  esac
done
step() { printf '\n== %s\n' "$*"; }

step "1/4 Python venv for the teleprompter"
if [ ! -x "$VP/.venv/bin/python" ]; then
  python3 -m venv "$VP/.venv" || { echo "python3 -m venv failed: sudo apt install python3-venv" >&2; exit 1; }
fi
"$VP/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$VP/requirements.txt"
if [ "$READ_ALOUD" = 1 ]; then
  "$VP/.venv/bin/pip" install --quiet --disable-pip-version-check -r "$VP/requirements-read-aloud.txt"
fi

step "2/4 Speech model $MODEL_NAME"
if [ -f "$VP/models/$MODEL_NAME/am/final.mdl" ]; then
  echo "already there"
else
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  echo "downloading about 50 MB from alphacephei.com"
  curl -fsSL --proto '=https' --tlsv1.2 --connect-timeout 20 --max-time 900 --retry 3 -o "$tmp/model.zip" "$MODEL_URL"
  echo "$MODEL_SHA256  $tmp/model.zip" | sha256sum -c - || { echo "model checksum mismatch: not installed" >&2; exit 1; }
  "$VP/.venv/bin/python" -m zipfile -e "$tmp/model.zip" "$VP/models/"
fi

step "3/4 Settings"
if [ "$READ_ALOUD" = 1 ]; then
  echo "read aloud ON: the text you read with T / Czytaj is sent to Microsoft's online voice service"
  "$DIR/studio_config.py" set read_aloud edge
fi
"$DIR/studio_config.py" show
if [ -z "$("$DIR/studio_config.py" get camera)" ]; then
  echo "camera not chosen yet. Cameras found:"
  "$DIR/studio_config.py" cameras || true
  echo "choose one: ./studio_config.py set camera NAME"
fi

if [ "$DESKTOP" = 1 ]; then
  apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  mkdir -p "$apps"
  printf '[Desktop Entry]\nType=Application\nName=Teleprompter\nExec="%s"\nIcon=accessories-text-editor\nCategories=AudioVideo;\n' \
    "$VP/run.sh" > "$apps/recording-studio-teleprompter.desktop"
  printf '[Desktop Entry]\nType=Application\nName=Kamera\nExec="%s"\nIcon=camera-web\nCategories=AudioVideo;\n' \
    "$DIR/camera/kamera-ustawienia.sh" > "$apps/recording-studio-camera.desktop"
  echo "menu entries: $apps/recording-studio-{teleprompter,camera}.desktop"
fi

step "4/4 Check (./doctor.py)"
"$DIR/doctor.py"
