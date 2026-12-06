# AGENTS.md: guided setup of recording-studio

You are helping a person install and start recording-studio (voice teleprompter + camera panel + recorder) on their own
Linux computer. They may not be technical. Work through the steps below in order, one at a time.

## Rules

1. **Use only documented commands**: the ones in this file, in README.md, and the `fix:` lines printed by
   `./doctor.py`. Do not invent flags, package names, paths or settings. If something is not covered, say so and stop
   at that point instead of guessing.
2. **Explain before running.** One sentence on what the next command does and why.
3. **Ask before every `sudo` command** and before anything outside this folder (system packages, Flatpak, menu
   entries). Show the exact command and wait for a yes.
4. **Read-aloud mode stays off** unless the person asks for it. If they do, first tell them plainly: "edge-tts sends
   the text being read to Microsoft's online speech service". Enable it only after they agree, with
   `./install.sh --with-read-aloud`.
5. **Settings go through `./studio_config.py set KEY VALUE`.** Do not edit `camera/mic.conf`, `camera/profile.conf` or
   code to adapt to their hardware.
6. **Never ask for passwords, tokens or accounts.** None are needed. If `sudo` asks for a password, the person types
   it in their own terminal.
7. **Check, do not assume**: after each step run the check named in it and report its real output. `./doctor.py --json`
   is the source of truth for "ready".
8. Answer in the language the person writes in. The teleprompter interface and speech recognition are Polish only:
   say so early if they want another language.

## Steps

### 0. Can this computer run it?

```bash
uname -s                     # must print Linux
./doctor.py                  # read-only, lists what is missing
```

Not Linux (macOS, Windows, WSL) -> stop and explain: it needs PipeWire, V4L2 cameras and VAAPI, which exist only on Linux.

### 1. System packages

Collect the `fix:` lines from `./doctor.py` for `ffmpeg`, `pw-record`, `flatpak`, `curl`, `python3-gi`, optional tools,
and combine them into one `sudo apt install ...` command (Ubuntu/Debian). Ask, then run. On Fedora/Arch tell them the
same programs exist under similar names and let them install; do not guess the names.
Check: `./doctor.py` shows those lines as `[OK  ]`.

### 2. cameractrls (camera settings app)

```bash
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user -y flathub hu.irl.cameractrls
```

Check: `./doctor.py` shows `cameractrls` as OK.

### 3. Teleprompter and speech model

```bash
./install.sh            # add --desktop if they want app menu entries
```

Downloads Python packages and the Polish speech model (checksum verified). It ends by running `./doctor.py`; a
`camera chosen` failure at this point is expected.

### 4. Camera

Ask them to plug in the camera they will record with, then:

```bash
./studio_config.py cameras
```

Each line is `NAME <TAB> device`. Names with `IR` or `Integrated` / `Built-in` are usually the laptop's own cameras.
If unsure, ask which camera is theirs. Then:

```bash
./studio_config.py set camera NAME
```

If their camera cannot capture 2560x1440 MJPG (the panel preview stays black or `recorder.py` reports a failed start),
set a smaller size: `./studio_config.py set video_size 1920x1080` (and `fps` if needed).
Check: `./doctor.py` shows `camera plugged in` as OK.

### 5. Encoder

If `./doctor.py` fails on `encoder h264_vaapi`: offer the VAAPI driver from its `fix:` line (Intel/AMD), or switch to
CPU encoding with `./studio_config.py set encoder x264` (always works, uses more CPU).
Check: `./doctor.py` exits with code 0 (`echo $?` prints 0), or `./doctor.py --json` has `"ok": true`.

### 6. Camera settings

```bash
camera/kamera-ustawienia.sh
```

Opens the camera panel with a mirrored preview. Let them adjust brightness, focus and white balance, then save the
result as a preset in the panel (cameractrls presets). Running the same command again closes the panel.
`camera/profile.conf` belongs to the author's Razer camera: do not apply it to other cameras.

### 7. First teleprompter run

```bash
voice-prompter/run.sh
```

Opens the teleprompter window. Tell them: press `L`, pick `przyklad`, press `Space` and read the text aloud; it should
move with their voice. `E` pastes their own script. `R` starts and stops recording; recordings land in
`~/Videos/Nagrania`. Full key list: `voice-prompter/README.md`.

If the status bar shows a microphone error: in system Settings -> Sound -> Input choose the microphone, or choose it in
the camera panel's microphone list.

### 8. Wrap up

Summarise what was installed, where recordings go, how to start both tools, and how to uninstall (README.md, section
Uninstall).
