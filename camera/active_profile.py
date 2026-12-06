#!/usr/bin/env python3
"""Which cameractrls preset (Preset 1-4) the camera chosen in studio.conf is set to right now.

cameractrls cannot highlight the active preset, so this compares the live controls
(`cameractrls.py -l`) with the saved [preset_N] sections.

  active_profile.py           -> "profil 1" / "zmienione względem profilu 1: ..." / "brak kamery"
  active_profile.py --json    -> {"camera": true, "profile": 1, "nearest": 1, "diff": {...}}
"""
from __future__ import annotations

import configparser
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import studio_config  # after sys.path.insert: repo root, shared settings

PRESETS_DIR = Path.home() / ".var/app/hu.irl.cameractrls/config/hu.irl.cameractrls"
_CONTROL = re.compile(r"^ (\w+) = (.+?)(?:\t|$)")


def parse_controls(listing: str) -> dict[str, str]:
    """`cameractrls.py -l` output -> {control: value}; buttons and info lines are skipped."""
    controls = {}
    for line in listing.splitlines():
        m = _CONTROL.match(line)
        if m:
            controls[m.group(1)] = m.group(2)
    return controls


def parse_presets(ini: str) -> dict[int, dict[str, str]]:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(ini)
    presets = {}
    for section in parser.sections():
        m = re.fullmatch(r"preset_(\d+)", section)
        if m:
            presets[int(m.group(1))] = dict(parser[section])
    return presets


def diff(current: dict[str, str], preset: dict[str, str]) -> dict[str, tuple[str, str]]:
    """Controls whose live value differs from the preset: {name: (now, in_preset)}; missing = '?'."""
    return {k: (current.get(k, "?"), v) for k, v in preset.items() if current.get(k) != v}


def match(current: dict[str, str], presets: dict[int, dict[str, str]]) -> dict:
    if not presets:
        return {"profile": None, "nearest": None, "diff": {}}
    if not current:  # unreadable listing must never look like an exact match
        return {"profile": None, "nearest": None, "diff": {}, "error": "brak odczytu kontrolek"}
    diffs = {n: diff(current, p) for n, p in sorted(presets.items())}
    exact = [n for n, d in diffs.items() if not d]
    if exact:
        return {"profile": exact[0], "nearest": exact[0], "diff": {}}
    nearest = min(diffs, key=lambda n: len(diffs[n]))
    return {"profile": None, "nearest": nearest, "diff": diffs[nearest]}


def list_cmd(device: Path) -> list[str]:
    return ["flatpak", "run", "--command=cameractrls.py", studio_config.CAMERACTRLS_APP, "-d", str(device), "-l"]


def status(settings: dict[str, str] | None = None) -> dict:
    try:
        settings = settings or studio_config.load()
    except (OSError, ValueError) as e:  # broken studio.conf: say so instead of "no camera"
        return {"camera": False, "profile": None, "nearest": None, "diff": {}, "error": str(e)[:200]}
    device = studio_config.camera_device(settings)
    if device is None or not device.exists():
        return {"camera": False, "profile": None, "nearest": None, "diff": {}}
    presets_file = PRESETS_DIR / f"{studio_config.camera_id(settings)}.ini"
    try:
        r = subprocess.run(list_cmd(device), capture_output=True, text=True, timeout=10, check=True)
        ini = presets_file.read_text(encoding="utf-8") if presets_file.exists() else ""
        presets = parse_presets(ini)
    except (OSError, subprocess.SubprocessError, configparser.Error, UnicodeDecodeError) as e:
        return {"camera": True, "profile": None, "nearest": None, "diff": {}, "error": str(e)[:200]}
    return {"camera": True, **match(parse_controls(r.stdout), presets)}


def describe(s: dict) -> str:
    if not s["camera"]:
        return f"błąd ustawień: {s['error']}" if s.get("error") else "brak kamery"
    if s.get("error"):
        return "nie mogę odczytać ustawień kamery"
    if s["profile"] is not None:
        return f"profil {s['profile']}"
    if s["nearest"] is None:
        return "brak zapisanych profili"
    changes = ", ".join(f"{k} {now} (w profilu {saved})" for k, (now, saved) in s["diff"].items())
    return f"zmienione względem profilu {s['nearest']}: {changes}"


def main(argv: list[str]) -> int:
    s = status()
    print(json.dumps(s, ensure_ascii=False) if "--json" in argv else describe(s))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
