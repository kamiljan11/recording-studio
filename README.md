# recording-studio

A one-person YouTube recording setup on a Linux laptop: a voice teleprompter that scrolls as you speak, a camera panel
with measured settings, and a crash-safe 1440p recorder. The three parts talk to each other: the teleprompter starts and
stops the recording and shows whether the camera is still on its saved profile.

Built for the author's own channel and hardware (Razer Kiyo Pro Ultra camera, Elgato Prompter screen, RODE Wireless ME
microphone, Ubuntu 26.04). It is shared as a working example, not as a packaged product: paths assume the checkout lives
at `~/laptop-setup`. Code under the [MIT licence](LICENSE).

| Part | What it does | Docs |
|---|---|---|
| `voice-prompter/` | Offline Polish speech recognition (Vosk). The text moves word by word while you read, stops when you improvise, finds its place again when you come back, steps back when you repeat a sentence. Script list, editor, read-aloud mode. | [voice-prompter/README.md](voice-prompter/README.md) (Polish) |
| `camera/` | A panel built on the open-source [cameractrls](https://github.com/soyersoyer/cameractrls): only the chosen camera, a mirrored preview with guide lines, a microphone list and a record button. One settings profile (`profile.conf`) chosen by measurement with ffmpeg, loaded whenever the camera is plugged in. | comments in `panel.py`, `apply-profile.sh` |
| `recorder/` | H.264 1440p30 at YouTube's recommended settings (VAAPI). Records to a crash-safe .mkv and keeps it until the .mp4 is verified, recovers orphaned takes on the next start, flags dropped camera frames, and brings every take to -14 LUFS. | docstring in `recorder.py` |

## Tests

```bash
cd voice-prompter && python3 -m venv .venv && .venv/bin/pip install vosk==0.3.45
.venv/bin/python -m unittest discover -s tests -t .
cd ../camera && python3 -m unittest test_active_profile test_pick_mic test_panel
cd ../recorder && python3 -m unittest test_recorder
```

The speech model is not in the repository; `voice-prompter/README.md` says where to download it and its SHA-256.
