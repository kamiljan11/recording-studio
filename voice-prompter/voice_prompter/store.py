"""The saved script: its text plus which script it is (name, when loaded), kept across restarts.

script.txt = the text, script.json = {"name": ..., "saved": ISO time}. The name is what the
teleprompter shows in its bar, so you can tell which version is loaded before you start reading.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

DIR = Path.home() / ".local" / "share" / "voice-prompter"
DEFAULT_SCRIPT = "Wklej tutaj swój tekst.\nNaciśnij E, żeby edytować, i Start, żeby zacząć czytać."
UNNAMED = "wklejony w oknie"
log = logging.getLogger("voice_prompter.store")


@dataclass(frozen=True)
class Script:
    text: str
    name: str
    saved: str  # ISO 8601 local time, "" when unknown


def load(directory: Path = DIR) -> Script:
    text_file, meta_file = directory / "script.txt", directory / "script.json"
    if not text_file.exists():
        return Script(DEFAULT_SCRIPT, "przykład", "")
    text = text_file.read_text(encoding="utf-8")
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        meta = {}
    except (OSError, ValueError) as e:
        log.warning("unreadable %s: %s", meta_file, e)
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    return Script(text, str(meta.get("name") or "bez nazwy"), str(meta.get("saved") or ""))


def save(text: str, name: str | None, directory: Path = DIR) -> Script:
    script = Script(text, (name or "").strip()[:120] or UNNAMED, datetime.now().astimezone().isoformat(timespec="seconds"))
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "script.txt").write_text(text, encoding="utf-8")
    (directory / "script.json").write_text(json.dumps({"name": script.name, "saved": script.saved},
                                                      ensure_ascii=False), encoding="utf-8")
    return script
