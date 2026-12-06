"""Where the rest of recording-studio lives (camera/, recorder/, studio_config.py) and its shared settings.

Default: this checkout (voice-prompter/ sits next to camera/ and recorder/). STUDIO_ROOT overrides it,
e.g. when the teleprompter is installed somewhere else than the other parts.
"""
from __future__ import annotations

import importlib.util
import logging
import os
from pathlib import Path
from types import ModuleType

log = logging.getLogger("voice_prompter.studio")


def root() -> Path:
    return Path(os.environ.get("STUDIO_ROOT") or Path(__file__).resolve().parents[2])


def part(*relative: str) -> Path:
    """A file of another part, e.g. part("camera", "pick_mic.py")."""
    return root().joinpath(*relative)


def _config_module() -> ModuleType | None:
    path = part("studio_config.py")
    spec = importlib.util.spec_from_file_location("studio_config", path)
    if spec is None or spec.loader is None or not path.exists():
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def setting(key: str, default: str) -> str:
    """One shared setting; `default` when studio_config.py is missing or studio.conf is broken (logged)."""
    try:
        module = _config_module()
        if module is None:
            return default
        return module.load()[key]
    except (OSError, ValueError, KeyError, SyntaxError, ImportError) as e:
        log.warning("studio.conf unreadable, using %s=%s: %s", key, default, e)
        return default
