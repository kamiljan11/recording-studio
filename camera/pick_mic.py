#!/usr/bin/env python3
"""Pick the microphone shared by the recorder and the voice teleprompter.

A microphone chosen by hand in the camera panel (saved in CHOICE) wins while it is plugged in. Otherwise
mic.conf lists PipeWire node-name patterns in order of preference (shell-style, case-insensitive) and the
first one matching a microphone plugged in right now wins. Prints the node name, or nothing when none
matches (callers then use the system default input).

  pick_mic.py                 -> alsa_input.usb-RODE_...   (or empty line)
  pick_mic.py --list          -> all microphones PipeWire sees now: node name <TAB> description
  pick_mic.py --set NAME      -> use this microphone (camera panel list); --set auto = back to mic.conf
"""
from __future__ import annotations

import fnmatch
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MIC_CONF = Path(__file__).resolve().parent / "mic.conf"
# the hand choice is a setting, not code: outside the scripts, survives their update
CHOICE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "kamera-panel" / "mic"


def patterns(conf: str) -> list[str]:
    return [ln.strip() for ln in conf.splitlines() if ln.strip() and not ln.strip().startswith("#")]


def pick(prefs: list[str], sources: list[str], choice: str | None = None) -> str | None:
    if choice and choice in sources:  # unplugged choice -> mic.conf order, until it is plugged in again
        return choice
    for pattern in prefs:
        for name in sources:
            if fnmatch.fnmatch(name.lower(), pattern.lower()):
                return name
    return None


def microphones_from_dump(dump: str) -> list[tuple[str, str]]:
    """Hardware microphones (alsa_input.* Audio/Source nodes) from `pw-dump` JSON: (node name, description)."""
    try:
        objects = json.loads(dump)
    except ValueError:
        return []
    mics = []
    for o in objects if isinstance(objects, list) else []:
        props = ((o.get("info") or {}).get("props") or {}) if isinstance(o, dict) else {}
        name = str(props.get("node.name", ""))
        if props.get("media.class") == "Audio/Source" and name.startswith("alsa_input."):
            mics.append((name, str(props.get("node.description") or name)))
    return mics


last_failure: str | None = None  # a long-lived caller (the panel, every 3 s) logs a failure once, not every call


def live_microphones(timeout: float = 10) -> list[tuple[str, str]]:
    global last_failure
    try:
        r = subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=timeout, check=True)
    except (OSError, subprocess.SubprocessError) as e:
        if type(e).__name__ != last_failure:
            last_failure = type(e).__name__
            print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} pick_mic: pw-dump failed ({last_failure}): microphone list unknown",
                  file=sys.stderr)
        return []
    last_failure = None
    return microphones_from_dump(r.stdout)


def read_choice(path: Path | None = None) -> str | None:
    path = path or CHOICE  # looked up at call time: tests patch CHOICE, never the real file
    try:
        return path.read_text(encoding="utf-8").strip() or None
    except (OSError, UnicodeDecodeError):
        return None


def write_choice(name: str | None, path: Path | None = None) -> None:
    """name None = automatic (mic.conf order). Written atomically: the teleprompter reads it every 5 s."""
    path = path or CHOICE
    if name is None:
        path.unlink(missing_ok=True)
        return
    if not name.startswith("alsa_input.") or any(c in name for c in "\n\r\t"):
        raise ValueError(f"not a microphone node name: {name!r}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".mic-")  # own temp name: two writers never share one
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(name + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def current(mics: list[tuple[str, str]] | None = None, timeout: float = 10) -> str | None:
    """The microphone the recorder and the teleprompter use right now (None = system default input)."""
    sources = [name for name, _ in (live_microphones(timeout) if mics is None else mics)]
    try:
        prefs = patterns(MIC_CONF.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        prefs = []
    return pick(prefs, sources, read_choice())


def main(argv: list[str]) -> int:
    if "--set" in argv:
        i = argv.index("--set")
        if i + 1 >= len(argv):
            print("--set NAME | --set auto", file=sys.stderr)
            return 2
        try:
            write_choice(None if argv[i + 1] == "auto" else argv[i + 1])
        except (OSError, ValueError) as e:
            print(f"pick_mic: {e}", file=sys.stderr)
            return 1
        return 0
    mics = live_microphones()
    if "--list" in argv:
        print("\n".join(f"{name}\t{desc}" for name, desc in mics))
        return 0
    print(current(mics) or "")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
