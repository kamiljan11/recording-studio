"""Bridge to the 2K recorder (recorder/recorder.py at the repo root, see studio.py) via its CLI contract.

Only `status --json`, `toggle` and `preview` are used, so the recorder can change internally.
"""
from __future__ import annotations

import json
import logging
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from . import studio

OFF = {"recording": False, "seconds": 0, "file": None, "available": False}
log = logging.getLogger("voice_prompter.recording")
_children: list[subprocess.Popen] = []  # reaped in poll() so they do not linger as zombies


def recorder() -> Path:
    return studio.part("recorder", "recorder.py")


def available() -> bool:
    return recorder().exists()


def status() -> dict:
    if not available():
        return OFF
    try:
        r = subprocess.run([str(recorder()), "status", "--json"], capture_output=True, text=True, timeout=5, check=True)
        data = json.loads(r.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        log.warning("recorder status failed: %s", e)
        return OFF
    return {**data, "available": True}


def run_detached(command: str) -> bool:
    """Start `recorder.py <command>` as an independent process (never killed by the server).

    The recorder serializes its own operations (flock) and reports results via desktop
    notifications; the UI learns the new state from `poll`.
    """
    if not available():
        return False
    try:
        _children.append(subprocess.Popen([str(recorder()), command], stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                          start_new_session=True))
    except OSError as e:
        log.error("cannot start recorder %s: %s", command, e)
        return False
    return True


def poll(publish: Callable[[dict], None], interval: float = 1.0) -> None:
    """Publish recorder status every `interval` seconds (runs forever in a daemon thread)."""
    stop = threading.Event()
    while not stop.wait(interval):
        _children[:] = [c for c in _children if c.poll() is None]
        publish(status())
