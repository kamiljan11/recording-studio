# recording-studio

A one-person YouTube recording setup on a Linux laptop: a voice teleprompter that scrolls as you speak, a camera panel
with measured settings, and a crash-safe 1440p recorder. The three parts talk to each other: the teleprompter starts and
stops the recording and shows whether the camera is still on its saved profile.

Built for the author's own channel and hardware (Razer Kiyo Pro Ultra camera, Elgato Prompter screen, RODE Wireless ME
microphone, Ubuntu 26.04) and shared so anyone can run it on their own machine. Code under the [MIT licence](LICENSE).

| Part | What it does | Docs |
|---|---|---|
| `voice-prompter/` | Offline Polish speech recognition (Vosk). The text moves word by word while you read, stops when you improvise, finds its place again when you come back, steps back when you repeat a sentence. Script list, editor, optional read-aloud mode. | [voice-prompter/README.md](voice-prompter/README.md) (Polish) |
| `camera/` | A panel built on the open-source [cameractrls](https://github.com/soyersoyer/cameractrls): only the chosen camera, a mirrored preview with guide lines, a microphone list and a record button. Settings presets are saved by cameractrls and shown in the teleprompter. | comments in `panel.py`, `apply-profile.sh` |
| `recorder/` | H.264 at YouTube's recommended settings (GPU via VAAPI, or CPU via x264). Records to a crash-safe .mkv and keeps it until the .mp4 is verified, recovers orphaned takes on the next start, flags dropped camera frames, and brings every take to -14 LUFS. | docstring in `recorder.py` |

How they connect: the teleprompter (`voice-prompter`) calls `recorder/recorder.py status|toggle|preview` and
`camera/active_profile.py --json`; the recorder and the teleprompter both take the microphone from
`camera/pick_mic.py`. All three read one settings file, `~/.config/recording-studio/studio.conf`, through
`studio_config.py`.

## What you need

- **Linux whose sound runs on PipeWire** (the default on current Ubuntu and Fedora), with a desktop session.
  Tested only on Ubuntu 26.04. Does **not** run on macOS or Windows (no PipeWire, no V4L2 cameras, no VAAPI), and not
  under WSL (no USB camera access).
- A **USB webcam that delivers MJPG**. Default capture is 2560x1440 at 30 fps; set a size your camera supports.
- **GPU encoding** needs VAAPI (most Intel and AMD GPUs). Without it (for example NVIDIA) use the CPU encoder.
- Speech recognition and the teleprompter interface are **Polish only**.
- Python 3.10 or newer.

## Install (Linux)

The quickest route is to let Claude Code guide you: see [Guided install with Claude Code](#guided-install-with-claude-code).
By hand:

```bash
git clone https://github.com/kamiljan11/recording-studio.git
cd recording-studio

# 1. system packages (Ubuntu/Debian names; doctor.py prints any that are still missing)
sudo apt install ffmpeg pipewire-bin flatpak curl python3-venv python3-gi gir1.2-gtk-3.0 libnotify-bin
#    GPU encoding: Intel -> intel-media-va-driver-non-free, AMD -> mesa-va-drivers

# 2. cameractrls (camera settings app the panel is built on), per-user Flathub install
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user -y flathub hu.irl.cameractrls

# 3. teleprompter venv + Polish speech model (SHA-256 checked); runs ./doctor.py at the end
./install.sh                 # add --desktop for app menu entries

# 4. choose your camera
./studio_config.py cameras                     # lists /dev/v4l/by-id/...-video-index0 names
./studio_config.py set camera <NAME FROM THE LIST>
./studio_config.py set video_size 1920x1080    # only if your camera cannot do 2560x1440
./studio_config.py set encoder x264            # only if doctor.py says h264_vaapi is missing

# 5. check
./doctor.py                  # exit code 0 = ready
```

Run:

| What | Command |
|---|---|
| Camera panel (settings, preview, record button) | `camera/kamera-ustawienia.sh` (run again to close) |
| Teleprompter | `voice-prompter/run.sh` |
| Record without the panel | `recorder/recorder.py toggle` (status: `recorder/recorder.py status`) |

Recordings land in `~/Videos/Nagrania` (your XDG videos folder). First teleprompter run: press `L`, choose `przyklad`,
press `Space` and read aloud. All keys are in [voice-prompter/README.md](voice-prompter/README.md).

### Settings

`./studio_config.py show` lists every setting and where its value comes from. Environment variables
`STUDIO_<KEY>` override the file for one run.

| Key | Default | Meaning |
|---|---|---|
| `camera` | (none) | `/dev/v4l/by-id` name of the camera (`studio_config.py cameras`) |
| `video_size` | `2560x1440` | capture size, MJPG |
| `fps` | `30` | frames per second |
| `encoder` | `vaapi` | `vaapi` = GPU, `x264` = CPU (works everywhere, needs a fast CPU at 1440p) |
| `render_node` | `/dev/dri/renderD128` | VAAPI device |
| `read_aloud` | `off` | `edge` = computer voice for the teleprompter's read-aloud mode (see Privacy) |

The microphone order is in `camera/mic.conf` (the author's microphones); with none of them plugged in the system's
default input is used, and the camera panel's microphone list overrides it. `camera/profile.conf` is the author's
measured profile for the Razer Kiyo Pro Ultra: for another camera save your own settings as a preset in the camera
panel instead of applying it.
Words used here: a **preset** is a set of camera settings saved inside cameractrls (Preset 1-4, shown in the
teleprompter as "profil N"); a **profile file** (`profile.conf`) is the same kind of settings written as text.
Design decisions: [docs/adr/](docs/adr/).

## Privacy and cost

- Everything runs locally: speech recognition (Vosk) is offline, the teleprompter listens on `127.0.0.1` only and
  refuses commands sent by other web pages. Nothing is sent anywhere, there are no accounts and no fees.
- Downloads happen only during install: Python packages from PyPI, the speech model from alphacephei.com (checksum
  verified), cameractrls from Flathub.
- **Optional read-aloud mode** (`T` / "Czytaj" in the teleprompter) uses [edge-tts](https://github.com/rany2/edge-tts),
  which **sends the text being read to Microsoft's online speech service**. It is off by default; turning it on is a
  separate step: `./install.sh --with-read-aloud`. Turn it off again with `./studio_config.py set read_aloud off`.

## Guided install with Claude Code

[Claude Code](https://claude.com/claude-code) can walk you through install, camera choice, settings and the first
teleprompter run. It follows [AGENTS.md](AGENTS.md), which limits it to the commands documented here. In the cloned
folder start `claude` and paste:

```text
Set up recording-studio on this computer for me, following AGENTS.md step by step.
Explain each step before you run it, ask me before any sudo command, and use only
the commands from AGENTS.md, README.md and the fix lines printed by ./doctor.py.
Do not turn on the read-aloud mode unless I ask for it.
Finish with the first teleprompter run and tell me what to do next.
```

## Tests

```bash
python3 -m unittest test_studio_config test_doctor
cd voice-prompter && .venv/bin/python -m unittest discover -s tests -t .
cd ../camera && python3 -m unittest test_active_profile test_pick_mic test_panel   # test_panel needs cameractrls
cd ../recorder && python3 -m unittest test_recorder
```

## Uninstall

Delete this folder, `~/.config/recording-studio/`, `~/.local/share/voice-prompter/`, `~/.local/state/recorder/`,
`~/.local/state/voice-prompter.log`, the menu entries `~/.local/share/applications/recording-studio-*.desktop` (if you
used `--desktop`) and, if you no longer want it, `flatpak uninstall --user hu.irl.cameractrls`.
