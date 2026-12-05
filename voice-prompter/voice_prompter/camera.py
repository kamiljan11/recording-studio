"""Bridge to ~/laptop-setup/camera/active_profile.py: which camera preset is active right now.

Only its `--json` CLI contract is used, so the preset format stays the camera module's business.
"""
from __future__ import annotations

import json
import logging
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

ACTIVE_PROFILE = Path.home() / "laptop-setup" / "camera" / "active_profile.py"
UNKNOWN = {"camera": None, "profile": None, "nearest": None, "diff": {}, "error": "nie sprawdzono"}
log = logging.getLogger("voice_prompter.camera")


def status() -> dict:
    if not ACTIVE_PROFILE.exists():
        return UNKNOWN
    try:
        r = subprocess.run([str(ACTIVE_PROFILE), "--json"], capture_output=True, text=True, timeout=15, check=True)
        data = json.loads(r.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        log.warning("camera profile check failed: %s", e)
        return {**UNKNOWN, "error": str(e)[:200]}
    return data if isinstance(data, dict) else UNKNOWN


def poll(publish: Callable[[dict], None], paused: Callable[[], bool], interval: float = 3.0) -> None:
    """Publish the active camera profile every `interval` seconds (runs forever in a daemon thread).

    While `paused()` is true (a recording is running) the camera is left alone and the last
    value stays on screen: no extra sandbox start or USB control queries during 2K encoding.
    """
    stop = threading.Event()
    while True:
        if not paused():
            publish(status())
        if stop.wait(interval):
            return
