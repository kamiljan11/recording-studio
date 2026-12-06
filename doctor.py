#!/usr/bin/env python3
"""Check that this machine can run recording-studio; print what is missing and how to fix it.

  ./doctor.py          -> one line per check, exit 0 when every required check passes, else 1
  ./doctor.py --json   -> the same as JSON (for scripts and for Claude Code during onboarding)

Read-only: installs nothing, changes no settings. Fix hints are for Ubuntu/Debian (apt); other
distributions have the same programs under similar package names.
"""
from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import studio_config

REPO = Path(__file__).resolve().parent
VENV_PY = REPO / "voice-prompter" / ".venv" / "bin" / "python"
MODEL = REPO / "voice-prompter" / "models" / "vosk-model-small-pl-0.22"
BROWSERS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "microsoft-edge")

# command -> apt package that provides it
COMMANDS = {
    "ffmpeg": "ffmpeg", "ffplay": "ffmpeg", "ffprobe": "ffmpeg",
    "pw-record": "pipewire-bin", "pw-dump": "pipewire-bin",
    "flatpak": "flatpak", "curl": "curl", "pkill": "procps", "pgrep": "procps",
}
OPTIONAL_COMMANDS = {
    "notify-send": "libnotify-bin", "xdg-user-dir": "xdg-user-dirs", "fc-match": "fontconfig",
    "systemd-inhibit": "systemd",
}


@dataclass(frozen=True)
class Facts:
    system: str
    python: tuple[int, int]
    commands: dict[str, bool]
    browser: str | None
    cameractrls: bool
    gtk3: bool
    venv_vosk: bool
    venv_edge_tts: bool
    model: bool
    cameras: list[str]
    settings: dict[str, str] = field(default_factory=dict)
    config_error: str | None = None
    camera_present: bool = False
    render_node: bool = False
    encoders: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    required: bool
    detail: str
    fix: str = ""


def evaluate(f: Facts) -> list[Check]:
    """Facts about the machine -> checks with fix hints. Pure: tests feed it made-up facts."""
    out = [Check("linux", f.system == "Linux", True, f.system,
                 "Linux only: PipeWire, V4L2 cameras and VAAPI do not exist on macOS/Windows")]
    out.append(Check("python>=3.10", f.python >= (3, 10), True, ".".join(map(str, f.python)), "sudo apt install python3"))
    for cmd, pkg in COMMANDS.items():
        out.append(Check(cmd, f.commands.get(cmd, False), True, "", f"sudo apt install {pkg}"))
    for cmd, pkg in OPTIONAL_COMMANDS.items():
        out.append(Check(cmd, f.commands.get(cmd, False), False, "", f"sudo apt install {pkg}"))
    out.append(Check("browser", f.browser is not None, False, f.browser or "none (falls back to xdg-open)",
                     "any Chromium-family browser gives a clean app window, e.g. sudo apt install chromium"))
    out.append(Check("cameractrls", f.cameractrls, True, "Flathub app hu.irl.cameractrls",
                     "flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo"
                     " && flatpak install --user -y flathub hu.irl.cameractrls"))
    out.append(Check("python3-gi (GTK 3)", f.gtk3, True, "camera panel runs cameractrls' GTK code with system python3",
                     "sudo apt install python3-gi gir1.2-gtk-3.0"))
    out.append(Check("teleprompter venv (vosk)", f.venv_vosk, True, str(VENV_PY), "./install.sh"))
    out.append(Check("speech model", f.model, True, MODEL.name, "./install.sh (downloads and verifies it)"))
    if f.config_error:
        out.append(Check("studio.conf", False, True, f.config_error, f"edit {studio_config.config_path()}"))
        return out
    s = f.settings
    if not s.get("camera"):
        found = ", ".join(f.cameras) or "none plugged in"
        out.append(Check("camera chosen", False, True, f"cameras: {found}",
                         "./studio_config.py cameras, then ./studio_config.py set camera NAME"))
    else:
        out.append(Check("camera plugged in", f.camera_present, True, s["camera"], "plug the camera in or choose another"))
    if s.get("encoder") == "x264":
        out.append(Check("encoder libx264", "libx264" in f.encoders, True, "CPU encoding", "sudo apt install ffmpeg"))
    else:
        ok = f.render_node and "h264_vaapi" in f.encoders
        out.append(Check("encoder h264_vaapi", ok, True, f"GPU encoding via {s.get('render_node')}",
                         "Intel: sudo apt install intel-media-va-driver-non-free; AMD: mesa-va-drivers; "
                         "no VAAPI (e.g. NVIDIA): ./studio_config.py set encoder x264"))
    if s.get("read_aloud") == "edge":
        out.append(Check("edge-tts (read aloud)", f.venv_edge_tts, True, "online: sends script text to Microsoft",
                         "./install.sh --with-read-aloud, or turn it off: ./studio_config.py set read_aloud off"))
    return out


def _quiet(cmd: list[str], timeout: float = 15) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return None


def _imports(python: Path | str, module: str) -> bool:
    r = _quiet([str(python), "-c", f"import {module}"])
    return r is not None and r.returncode == 0


def _encoders() -> frozenset[str]:
    r = _quiet(["ffmpeg", "-hide_banner", "-encoders"]) if shutil.which("ffmpeg") else None
    if r is None or r.returncode != 0:
        return frozenset()
    return frozenset(parts[1] for line in r.stdout.splitlines() if len(parts := line.split()) > 1)


def gather() -> Facts:
    """Look at this machine (read-only)."""
    settings: dict[str, str] = {}
    error = None
    try:
        settings = studio_config.load()
    except (OSError, ValueError) as e:
        error = str(e)
    device = studio_config.camera_device(settings) if settings else None
    gtk = "gi; gi.require_version('Gtk', '3.0'); from gi.repository import Gtk"
    return Facts(
        system=platform.system(),
        python=sys.version_info[:2],
        commands={c: shutil.which(c) is not None for c in (*COMMANDS, *OPTIONAL_COMMANDS)},
        browser=next((b for b in BROWSERS if shutil.which(b)), None),
        cameractrls=studio_config.cameractrls_bin() is not None,
        gtk3=_imports("/usr/bin/python3" if Path("/usr/bin/python3").exists() else "python3", gtk),
        venv_vosk=VENV_PY.exists() and _imports(VENV_PY, "vosk"),
        venv_edge_tts=VENV_PY.exists() and _imports(VENV_PY, "edge_tts"),
        model=(MODEL / "am" / "final.mdl").exists(),
        cameras=[name for name, _ in studio_config.list_cameras()],
        settings=settings,
        config_error=error,
        camera_present=device is not None and device.exists(),
        render_node=bool(settings) and Path(settings["render_node"]).exists(),
        encoders=_encoders(),
    )


def main(argv: list[str]) -> int:
    checks = evaluate(gather())
    failed = [c for c in checks if c.required and not c.ok]
    if "--json" in argv:
        print(json.dumps({"ok": not failed, "checks": [asdict(c) for c in checks]}, indent=2))
    else:
        for c in checks:
            mark = "OK  " if c.ok else ("FAIL" if c.required else "warn")
            line = f"[{mark}] {c.name}" + (f" - {c.detail}" if c.detail else "")
            print(line + ("" if c.ok else f"\n       fix: {c.fix}"))
        print(f"\n{'ready' if not failed else f'{len(failed)} required check(s) failed'}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
