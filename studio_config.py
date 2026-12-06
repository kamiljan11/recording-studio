#!/usr/bin/env python3
"""Settings shared by the camera panel, the recorder and the voice teleprompter: one file, one parser.

Every key is looked up in this order: environment variable STUDIO_<KEY> > config file > default.
Config file: $XDG_CONFIG_HOME/recording-studio/studio.conf (default ~/.config/...), `key = value` lines,
`#` comments. Unknown keys and bad values are errors, so a typo never silently falls back to a default.

  studio_config.py get KEY          -> the value (empty line when unset)
  studio_config.py set KEY VALUE    -> store it in the config file (atomic write)
  studio_config.py show             -> every key with its value and where it came from
  studio_config.py cameras          -> cameras in /dev/v4l/by-id (one line each: name <TAB> device)
  studio_config.py path             -> the config file path
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

REPO = Path(__file__).resolve().parent
BY_ID = Path("/dev/v4l/by-id")
CAMERACTRLS_APP = "hu.irl.cameractrls"

DEFAULTS: dict[str, str] = {
    "camera": "",                      # /dev/v4l/by-id name (…-video-index0) or a full /dev path; empty = not chosen yet
    "video_size": "2560x1440",         # camera capture size (MJPG) for preview and recording
    "fps": "30",
    "encoder": "vaapi",                # vaapi = GPU (Intel/AMD); x264 = CPU, works everywhere, needs a fast CPU at 1440p
    "render_node": "/dev/dri/renderD128",  # VAAPI device
    "read_aloud": "off",               # edge = computer voice via edge-tts: SENDS THE SCRIPT TEXT TO MICROSOFT
}
_VALID = {
    "camera": re.compile(r"[\w.:+-]+|/dev/[\w./:+-]+|"),
    "video_size": re.compile(r"[1-9]\d{2,4}x[1-9]\d{2,4}"),
    "fps": re.compile(r"[1-9]\d?"),
    "encoder": re.compile(r"vaapi|x264"),
    "render_node": re.compile(r"/dev/dri/[\w.-]+"),
    "read_aloud": re.compile(r"off|edge"),
}


def config_path(env: Mapping[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or Path.home()) / ".config")
    return Path(base) / "recording-studio" / "studio.conf"


def check(key: str, value: str) -> None:
    if key not in DEFAULTS:
        raise ValueError(f"unknown setting {key!r} (known: {', '.join(DEFAULTS)})")
    if not _VALID[key].fullmatch(value) or ".." in value.split("/"):
        raise ValueError(f"bad value for {key}: {value!r}")


def parse(text: str) -> dict[str, str]:
    """`key = value` lines -> {key: value}; raises ValueError naming the line on anything else."""
    values: dict[str, str] = {}
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = (part.strip() for part in line.partition("="))
        if not sep:
            raise ValueError(f"line {n}: expected key = value, got {line!r}")
        try:
            check(key, value)
        except ValueError as e:
            raise ValueError(f"line {n}: {e}") from None
        values[key] = value
    return values


def resolve(env: Mapping[str, str] | None = None, path: Path | None = None) -> dict[str, tuple[str, str]]:
    """{key: (value, source)} where source is 'env', 'file' or 'default'."""
    env = os.environ if env is None else env
    path = path or config_path(env)
    stored = parse(path.read_text(encoding="utf-8")) if path.exists() else {}
    out: dict[str, tuple[str, str]] = {}
    for key, default in DEFAULTS.items():
        env_value = env.get(f"STUDIO_{key.upper()}")
        if env_value is not None:
            check(key, env_value)
            out[key] = (env_value, "env")
        elif key in stored:
            out[key] = (stored[key], "file")
        else:
            out[key] = (default, "default")
    return out


def load(env: Mapping[str, str] | None = None, path: Path | None = None) -> dict[str, str]:
    return {k: v for k, (v, _) in resolve(env, path).items()}


def store(key: str, value: str, path: Path | None = None) -> Path:
    """Set one key in the config file, keeping the other lines and comments."""
    check(key, value)
    path = path or config_path()
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else [
        "# recording-studio settings; see studio_config.py for the keys"]
    pattern = re.compile(rf"\s*{re.escape(key)}\s*=")
    kept = [ln for ln in lines if not pattern.match(ln)]
    kept.append(f"{key} = {value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".studio-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(kept) + "\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


def camera_id(settings: Mapping[str, str]) -> str:
    """The by-id name (what cameractrls uses for its preset file); empty when not chosen."""
    return Path(settings["camera"]).name if settings["camera"] else ""


def camera_device(settings: Mapping[str, str], by_id: Path = BY_ID) -> Path | None:
    value = settings["camera"]
    if not value:
        return None
    return Path(value) if value.startswith("/") else by_id / value


def list_cameras(by_id: Path = BY_ID) -> list[tuple[str, Path]]:
    """Video capture nodes by stable name. Only -video-index0: index1+ are metadata nodes of the same camera."""
    try:
        names = sorted(p.name for p in by_id.iterdir() if p.name.endswith("-video-index0"))
    except OSError:
        return []
    return [(name, by_id / name) for name in names]


def cameractrls_bin(home: Path | None = None, system: Path = Path("/var/lib/flatpak")) -> Path | None:
    """Python files of the Flathub cameractrls app (user install first, then system install)."""
    home = home or Path.home()
    for base in (home / ".local/share/flatpak", system):
        candidate = base / "app" / CAMERACTRLS_APP / "current" / "active" / "files" / "bin"
        if (candidate / "cameractrls.py").exists():
            return candidate
    return None


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    try:
        if cmd == "get" and len(argv) == 2:
            if argv[1] not in DEFAULTS:
                raise ValueError(f"unknown setting {argv[1]!r}")
            print(load()[argv[1]])
        elif cmd == "set" and len(argv) == 3:
            print(f"saved {argv[1]} in {store(argv[1], argv[2])}")
        elif cmd == "show" and len(argv) == 1:
            for key, (value, source) in resolve().items():
                print(f"{key} = {value}\t({source})")
        elif cmd == "cameras" and len(argv) == 1:
            for name, dev in list_cameras():
                print(f"{name}\t{dev.resolve()}")
        elif cmd == "path" and len(argv) == 1:
            print(config_path())
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except (OSError, ValueError) as e:
        print(f"studio_config: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
