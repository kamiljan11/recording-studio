#!/usr/bin/env python3
"""2K YouTube-ready recorder for a USB webcam (written for the Razer Kiyo Pro Ultra).

Usage: recorder.py start | stop | toggle | status [--json] | preview

- Video: 2560x1440 MJPG @30 -> H.264 High (VAAPI, GPU), 16 Mbps, closed GOP 15, 2 B-frames, 4:2:0 tv range.
  Camera, size, fps and encoder (vaapi | x264) come from studio.conf (../studio_config.py).
- Audio: microphone picked by camera/pick_mic.py (hand choice in the camera panel, else mic.conf: RODE, then Razer, then system input) -> AAC-LC 384 kbps 48 kHz stereo.
  (YouTube recommended upload settings for 1440p30, checked 2026-10-20.)
- Records to a crash-safe .mkv; on stop remuxes to .mp4 (+faststart) in ~/Videos/Nagrania, verifies it and
  only then deletes the .mkv. A recording that dies on its own (disk full, camera unplugged, reboot) is
  recovered to .mp4 on the next run and the user is notified.
- Live preview is a mirrored ffplay window on a local UDP copy of the stream: open/close any time,
  closing it never affects the recording.
- One operation at a time (flock), so double clicks / icon + teleprompter cannot race.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import traceback
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

PREVIEW_URL = "udp://127.0.0.1:23000"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import studio_config  # after sys.path.insert: repo root, shared settings

PICK_MIC = HERE.parent / "camera" / "pick_mic.py"  # reads camera/mic.conf; shared with the voice teleprompter
STATE_DIR = Path.home() / ".local" / "state" / "recorder"
STATE = STATE_DIR / "recording.json"
LOCK = STATE_DIR / "lock"
LOG = STATE_DIR / "recorder.log"
SAVING = STATE_DIR / "saving"  # pid of the process finalizing a recording
OWN_MKV = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]_[0-9][0-9]-[0-9][0-9]-[0-9][0-9].mkv"  # name from start()
MIN_FREE_GB = 2.0          # refuse to start below this
TARGET_LUFS = -14      # YouTube plays back at about -14 LUFS
TARGET_TP = -1.5       # true-peak ceiling (dBTP)
MIN_SPEECH_LUFS = -50  # quieter than this = mic off / out of range, not quiet speech
GB_PER_MINUTE = 0.125      # ~16.4 Mbit/s video+audio


class Busy(Exception):
    """Another recorder operation holds the lock."""


# ---------- small helpers ----------

def now() -> datetime:
    return datetime.now().astimezone()


def log(msg: str) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{now().isoformat(timespec='seconds')} {msg}\n")


def notify(title: str, body: str) -> None:
    log(f"notify: {title}: {body}")
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "Nagrywanie", title, body], check=False, timeout=10)


def videos_dir() -> Path:
    try:
        base = subprocess.run(["xdg-user-dir", "VIDEOS"], capture_output=True, text=True, check=True,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        base = str(Path.home() / "Videos")
    out = Path(base) / "Nagrania"
    out.mkdir(parents=True, exist_ok=True)
    return out


def mic_source() -> str:
    """Microphone picked by camera/pick_mic.py (panel choice, else mic.conf: RODE, Razer), or the default input."""
    try:
        r = subprocess.run([str(PICK_MIC)], capture_output=True, text=True, timeout=15, check=True)
    except (OSError, subprocess.SubprocessError):
        return "default"
    return r.stdout.strip() or "default"


def mic_label(mic: str) -> str:
    low = mic.lower()
    if "rode" in low or "r__de" in low or "wireless_me" in low:  # PipeWire writes RØDE as R__DE
        return "RODE"
    if "razer" in low:
        return "Razer (kamera)"
    if mic == "default":
        return "domyślny systemu"
    return "laptopa" if ".pci-" in low else mic  # chosen by hand in the camera panel


@contextlib.contextmanager
def locked() -> Iterator[None]:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with LOCK.open("w") as fd:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise Busy from e
        yield


def fsync_path(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# ---------- state ----------

def write_state(state: dict) -> None:
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    os.replace(tmp, STATE)


def load_state() -> dict | None:
    try:
        state = json.loads(STATE.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict) or not isinstance(state.get("pid"), int) or not isinstance(state.get("mkv"), str):
        log(f"invalid state file removed: {state!r}")
        STATE.unlink(missing_ok=True)
        return None
    return state


def is_our_ffmpeg(pid: int, mkv: str) -> bool:
    """True only for a live ffmpeg writing `mkv` (protects against pid reuse after a reboot)."""
    try:
        args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return False
    return bool(args) and args[0].endswith(b"ffmpeg") and any(mkv.encode() in a for a in args)


def active() -> dict | None:
    state = load_state()
    return state if state and is_our_ffmpeg(state["pid"], state["mkv"]) else None


# ---------- finalize / recover ----------

def probe(path: Path, count: bool = True) -> tuple[float, dict[str, int]]:
    """(duration, {codec_type: packets}); duration is 0 for an mkv cut off by a crash.

    count=True reads every packet (needed for mkv: no index); count=False takes the sample
    counts from the mp4 header (instant).
    """
    field = "nb_read_packets" if count else "nb_frames"
    try:
        r = subprocess.run(["ffprobe", "-v", "error", *(["-count_packets"] if count else []),
                            "-show_entries", f"format=duration:stream=codec_type,{field}",
                            "-of", "json", str(path)], capture_output=True, text=True, check=False, timeout=900)
        data = json.loads(r.stdout)
    except (subprocess.TimeoutExpired, ValueError):
        return 0.0, {}
    if not isinstance(data, dict):
        return 0.0, {}
    packets: dict[str, int] = {}
    for s in data.get("streams") or []:
        try:
            packets[str(s["codec_type"])] = packets.get(str(s["codec_type"]), 0) + int(s[field])
        except (KeyError, TypeError, ValueError):
            continue
    try:
        duration = float((data.get("format") or {}).get("duration", 0))
    except (AttributeError, TypeError, ValueError):
        duration = 0.0
    return duration, packets


@contextlib.contextmanager
def saving() -> Iterator[None]:
    """Marks 'saving' for status() while remux/normalize run (minutes for a long take)."""
    SAVING.parent.mkdir(parents=True, exist_ok=True)
    SAVING.write_text(str(os.getpid()))
    try:
        yield
    finally:
        SAVING.unlink(missing_ok=True)


def is_saving() -> bool:
    try:
        return Path(f"/proc/{int(SAVING.read_text())}").exists()
    except (OSError, ValueError):
        return False


def finalize(mkv: Path) -> Path | None:
    with saving():
        return _finalize(mkv)


def _finalize(mkv: Path) -> Path | None:
    """mkv -> mp4 in ONE pass (video copied, audio level-corrected), verify, fsync, delete the mkv.

    Never deletes on doubt. Verified by packet counts per stream, which also works for an mkv
    cut off by a crash (no duration in its header, but every written packet is readable).
    One pass instead of remux + re-mux: a 30 min take saves ~2x faster and needs 2x, not 3x, its size free.
    """
    note = judder_note(mkv)  # first: every way out of here consumes the counters file
    src_dur, src_packets = probe(mkv)
    if not src_packets.get("video") or not src_packets.get("audio"):
        notify("Nagranie nieudane", f"Plik {mkv.name} jest pusty albo uszkodzony (zostawiony). Log: {LOG}")
        return None
    mp4 = mkv.with_suffix(".mp4")
    part = mkv.with_suffix(".mp4.part")
    audio = loudness_args(mkv, mp4.name)
    ok, dst_dur, dst_packets = remux(mkv, part, audio, src_dur, src_packets)
    if not ok and audio:  # level correction failed: keep the sound exactly as recorded instead
        log(f"loudness: normalize failed for {mkv.name}, saving the sound as recorded")
        audio = None
        ok, dst_dur, dst_packets = remux(mkv, part, audio, src_dur, src_packets)
    if not ok:
        notify("Zapisano jako MKV", f"Konwersja do MP4 nie wyszła; nagranie jest bezpieczne w {mkv}")
        return None
    fsync_path(part)
    os.replace(part, mp4)
    fsync_path(mp4.parent)
    mkv.unlink()
    minutes, seconds = divmod(int(dst_dur), 60)
    log(f"recording saved {mp4} ({dst_dur:.1f}s, {mp4.stat().st_size / 1e6:.0f} MB, packets {dst_packets}, "
        f"audio {'normalized' if audio else 'as recorded'})")
    notify("Zapisano nagranie", f"{mp4.name} ({minutes}:{seconds:02d}) w {mp4.parent}." + note)
    return mp4


def remux(mkv: Path, part: Path, audio: list[str] | None, src_dur: float,
          src_packets: dict[str, int]) -> tuple[bool, float, dict[str, int]]:
    """Write `part` (mp4, +faststart) from `mkv`: video copied, audio copied or re-encoded with `audio`."""
    audio_args = audio or ["-c:a", "copy"]
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(mkv),
                        "-map", "0:v", "-map", "0:a", "-c:v", "copy", *audio_args,
                        "-movflags", "+faststart", "-f", "mp4", str(part)],
                       capture_output=True, text=True, check=False, timeout=7200)
    dst_dur, dst_packets = probe(part, count=False) if part.exists() else (0.0, {})
    src_audio = src_packets.get("audio", 0)
    min_audio = src_audio * 0.99 - 2 if audio else src_audio - 2  # re-encoding may shift a frame or two
    ok = (r.returncode == 0 and dst_packets.get("video", 0) >= src_packets.get("video", 0) - 2
          and dst_packets.get("audio", 0) >= min_audio
          and (abs(src_dur - dst_dur) <= 1.0 if src_dur > 0 else dst_dur > 0))
    if not ok:
        log(f"remux failed rc={r.returncode} audio={'normalize' if audio else 'copy'} mkv={src_dur:.1f}s "
            f"{src_packets} part={dst_dur:.1f}s {dst_packets} err={r.stderr.strip()[:300]}")
        part.unlink(missing_ok=True)
    return ok, dst_dur, dst_packets


def measure_loudness(path: Path) -> tuple[float, float] | None:
    """(integrated LUFS, sample peak dBFS) via ebur128: ~1 s for 30 min (loudnorm's pass takes ~25 s)."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-i", str(path), "-vn",
                        "-af", "ebur128=peak=sample", "-f", "null", "-"],
                       capture_output=True, text=True, check=False, timeout=900)
    summary = r.stderr[r.stderr.rfind("Summary:"):] if "Summary:" in r.stderr else ""
    level = re.search(r"\bI:\s+(-?(?:inf|[\d.]+)) LUFS", summary)
    peak = re.search(r"\bPeak:\s+(-?(?:inf|[\d.]+)) dBFS", summary)
    if not level or not peak:
        return None
    return float(level.group(1)), float(peak.group(1))


def loudness_args(src: Path, name: str) -> list[str] | None:
    """ffmpeg audio args bringing speech to the YouTube level; None = keep the sound as recorded.

    Constant gain to TARGET_LUFS plus a peak limiter at TARGET_TP (no level riding, no pumping),
    AAC 'fast' coder: at 384 kbit/s transparent for speech and ~1.7x quicker than the default.
    A 30 min take thus saves in about a minute.
    """
    try:
        measured = measure_loudness(src)
    except (OSError, subprocess.SubprocessError) as e:
        log(f"loudness: not measured ({e}) for {name}")
        return None
    if measured is None:
        log(f"loudness: not measurable, kept as recorded: {name}")
        return None
    level, peak = measured
    if level < MIN_SPEECH_LUFS:  # boosting near-silence only turns hiss into noise
        log(f"loudness: {level} LUFS is below {MIN_SPEECH_LUFS}, kept as recorded: {name}")
        quiet = "cisza" if level == float("-inf") else f"prawie cisza ({level:.0f} LUFS)"
        notify("Bardzo cichy dźwięk", f"{name}: {quiet}. Sprawdź, czy nadajnik mikrofonu jest włączony i w zasięgu.")
        return None
    gain = TARGET_LUFS - level
    if abs(gain) < 1.0:
        return None
    log(f"loudness: {level:.1f} LUFS (peak {peak:.1f} dBFS) -> {TARGET_LUFS} LUFS, gain {gain:+.1f} dB ({name})")
    limit = 10 ** (TARGET_TP / 20)
    return ["-af", f"volume={gain:.2f}dB,alimiter=limit={limit:.4f}:level=0:latency=1",
            "-c:a", "aac", "-aac_coder", "fast", "-b:a", "384k", "-ar", "48000"]


def recover_orphans() -> None:
    """Called under the lock with no active recording: finish anything a crash left behind."""
    state = load_state()
    if state:
        log(f"recording ended without stop: {state}")
        STATE.unlink(missing_ok=True)
    for mkv in sorted(videos_dir().glob(OWN_MKV)):  # only our own recordings, never other files
        notify("Odzyskuję nagranie", f"{mkv.name} nie zostało zakończone normalnie, zapisuję jako MP4")
        finalize(mkv)
    for part in videos_dir().glob("*.mp4.part"):
        part.unlink(missing_ok=True)


# ---------- commands ----------

def keep_screen_on(ffmpeg_pid: int) -> None:
    """No screen blanking (also the Prompter's screen) or suspend while this ffmpeg records.

    GNOME blanks after 10 min without keyboard/mouse - mid-take while reading. The inhibitor's
    command is `tail --pid`, so it ends with ffmpeg however that ends (stop, crash, kill).
    """
    try:
        subprocess.Popen(["gnome-session-inhibit", "--app-id=recorder", "--reason=Nagrywanie 2K",
                          "--inhibit=idle", "--inhibit=suspend", "tail", f"--pid={ffmpeg_pid}", "-f", "/dev/null"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError as e:
        log(f"cannot inhibit screen blanking: {e}")


def progress_file(mkv: Path) -> Path:
    return STATE_DIR / f"{mkv.stem}.progress"


DUP_WARN = 0.02  # above 2 % repeated frames the judder is visible


def repeated_frames(progress: str) -> tuple[int, int]:
    """(frames, repeated) from ffmpeg -progress output: the last block wins. Repeated = frames the camera did not
    deliver in time (the Kiyo slows to ~25 fps in dim light), which ffmpeg filled with a copy to keep 30 fps."""
    values = dict(re.findall(r"^(frame|dup_frames)=(\d+)$", progress, re.MULTILINE))
    return int(values.get("frame", 0)), int(values.get("dup_frames", 0))


def judder_note(mkv: Path) -> str:
    """Text for the save notification ('' when fine); logs the counts either way."""
    try:
        frames, repeated = repeated_frames(progress_file(mkv).read_text(errors="replace"))
    except OSError as e:
        log(f"frame counters unknown for {mkv.name}: {e}")
        return ""
    progress_file(mkv).unlink(missing_ok=True)
    if not frames:
        return ""
    share = repeated / frames
    log(f"camera frames {mkv.name}: {frames} written, {repeated} repeated ({share:.1%})")
    if share <= DUP_WARN:
        return ""
    return (f" Kamera nie nadążyła: {share:.0%} klatek powtórzonych (za mało światła na twarzy?)."
            " Na przyszłość doświetl twarz.")


def video_codec_args(settings: dict[str, str]) -> list[str]:
    """Encoder options: VAAPI on the GPU, or libx264 on the CPU for machines without VAAPI encoding."""
    rate = ["-b:v", "16M", "-maxrate", "20M", "-bufsize", "32M", "-g", "15", "-bf", "2", "-flags:v", "+cgop+global_header"]
    if settings["encoder"] == "x264":
        return ["-vf", "scale=in_range=full:out_range=tv,format=yuv420p", "-color_range", "tv",
                "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", *rate]
    return ["-vaapi_device", settings["render_node"],
            "-vf", "scale=in_range=full:out_range=tv,format=nv12,hwupload", "-color_range", "tv",
            "-c:v", "h264_vaapi", "-profile:v", "high", *rate]


def ffmpeg_cmd(mkv: Path, mic: str, settings: dict[str, str] | None = None) -> list[str]:
    settings = settings or studio_config.load()
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin", "-y",
        "-progress", str(progress_file(mkv)), "-stats_period", "5",  # frame / dup_frames counters for the summary
        "-thread_queue_size", "1024", "-f", "v4l2", "-input_format", "mjpeg",
        "-video_size", settings["video_size"], "-framerate", settings["fps"],
        "-i", str(studio_config.camera_device(settings)),
        "-thread_queue_size", "1024", "-f", "pulse", "-sample_rate", "48000", "-channels", "2", "-i", mic,
        "-map", "0:v", "-map", "1:a",
        *video_codec_args(settings),
        "-af", "aresample=async=1000,alimiter=limit=0.95:level=0",
        "-c:a", "aac", "-b:a", "384k", "-ar", "48000", "-flags:a", "+global_header",
        # file output aborts ffmpeg on error (the watcher then notifies); preview output may fail freely
        "-f", "tee", f"[f=matroska]{mkv}|[f=mpegts:onfail=ignore:bsfs/v=dump_extra]{PREVIEW_URL}?pkt_size=1316",
    ]


def start() -> int:
    if active():
        notify("Już nagrywam", "Nagrywanie trwa. Kliknij Nagrywaj ponownie, żeby zakończyć.")
        return 1
    recover_orphans()
    settings = studio_config.load()
    device = studio_config.camera_device(settings)
    if device is None:
        notify("Brak kamery", "Nie wybrano kamery: studio_config.py cameras, potem studio_config.py set camera NAZWA.")
        return 1
    if not device.exists():
        notify("Brak kamery", f"Kamera {device.name} nie jest podłączona.")
        return 1
    out = videos_dir()
    free_gb = shutil.disk_usage(out).free / 1e9
    if free_gb < MIN_FREE_GB:
        notify("Za mało miejsca", f"Wolne {free_gb:.1f} GB w {out}. Zwolnij miejsce przed nagrywaniem.")
        return 1
    # the camera can be opened by one process only; the settings preview must close first
    subprocess.run(["pkill", "-f", "^python3 /app/bin/cameraview.py"], check=False)
    subprocess.run(["pkill", "-f", "^ffplay .*-window_title Podgląd kamery"], check=False)  # camera/panel.py preview
    subprocess.run(["pkill", "-f", f"^ffmpeg .*comment={PANEL_PREVIEW_TAG}"], check=False)  # ...and its camera feed
    time.sleep(1)
    name = now().strftime("%Y-%m-%d_%H-%M-%S")
    mkv = out / f"{name}.mkv"
    ff_log = STATE_DIR / f"{name}.ffmpeg.log"
    mic = mic_source()
    with ff_log.open("w") as err:
        proc = subprocess.Popen(ffmpeg_cmd(mkv, mic, settings), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=err, start_new_session=True)
    write_state({"pid": proc.pid, "mkv": str(mkv), "started": time.time(), "phase": "starting"})
    for _ in range(100):  # up to 10 s for camera + encoder to produce data
        if proc.poll() is not None or (mkv.exists() and mkv.stat().st_size >= 4096):
            break
        time.sleep(0.1)
    if proc.poll() is not None or not mkv.exists() or mkv.stat().st_size < 4096:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=10)
            if proc.poll() is None:
                proc.kill()
        STATE.unlink(missing_ok=True)
        mkv.unlink(missing_ok=True)
        progress_file(mkv).unlink(missing_ok=True)
        lines = [ln for ln in ff_log.read_text(errors="replace").splitlines() if ln.strip()]
        log(f"start failed rc={proc.returncode}: {' | '.join(lines[-5:])}")
        notify("Nie udało się nagrywać", lines[-1][:200] if lines else "Kamera albo koder nie dał obrazu.")
        return 1
    write_state({"pid": proc.pid, "mkv": str(mkv), "started": time.time(), "phase": "recording"})
    keep_screen_on(proc.pid)
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_watch", str(proc.pid), str(mkv)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    log(f"recording started pid={proc.pid} -> {mkv} mic={mic} (free {free_gb:.0f} GB)")
    minutes_left = int(free_gb / GB_PER_MINUTE)
    notify("Nagrywam", f"{settings['video_size']} {settings['fps']} fps, mikrofon: {mic_label(mic)} -> {mkv.with_suffix('.mp4').name}"
           + (f" (miejsca na ok. {minutes_left} min)" if minutes_left < 120 else ""))
    return 0


def wait_dead(pid: int, mkv: str, seconds: float) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if not is_our_ffmpeg(pid, mkv):
            return True
        time.sleep(0.1)
    return not is_our_ffmpeg(pid, mkv)


def stop() -> int:
    state = active()
    if not state:
        notify("Nie nagrywam", "Nic nie jest teraz nagrywane.")
        return 1
    pid, mkv = state["pid"], state["mkv"]
    write_state({**state, "phase": "stopping"})
    for sig, wait in ((signal.SIGINT, 15), (signal.SIGTERM, 5), (signal.SIGKILL, 3)):
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, sig)  # SIGINT lets ffmpeg finish the file cleanly
        if wait_dead(pid, mkv, wait):
            break
        log(f"ffmpeg pid={pid} still alive after {sig.name}")
    else:
        notify("Nie mogę zatrzymać nagrywania", f"ffmpeg (pid {pid}) nie reaguje. Plik zostaje: {mkv}")
        return 1
    STATE.unlink(missing_ok=True)
    close_preview()
    return 0 if finalize(Path(mkv)) else 1


def watch(pid: int, mkv: str) -> int:
    """Detached watcher: notifies and recovers if ffmpeg ends without a stop request."""
    while is_our_ffmpeg(pid, mkv):
        time.sleep(1)
    time.sleep(0.5)
    state = load_state()
    if not state or state["pid"] != pid or state.get("phase") == "stopping":
        return 0  # normal stop, handled by stop()
    for _ in range(60):  # another operation may hold the lock for a moment
        try:
            with locked():
                state = load_state()
                if not state or state["pid"] != pid or state.get("phase") == "stopping":
                    return 0
                notify("Nagrywanie przerwane", "Nagrywanie zatrzymało się samo (kamera, dysk albo mikrofon). "
                       "Zapisuję to, co się nagrało.")
                STATE.unlink(missing_ok=True)
                finalize(Path(mkv))
                return 0
        except Busy:
            time.sleep(1)
    return 1


def status(as_json: bool) -> int:
    state = active()
    data = {"recording": bool(state), "seconds": int(time.time() - state["started"]) if state else 0,
            "file": str(Path(state["mkv"]).with_suffix(".mp4")) if state else None,
            "phase": state.get("phase") if state else None, "saving": is_saving()}
    text = f"nagrywam {data['seconds']} s" if state else "zapisuję nagranie" if data["saving"] else "nie nagrywam"
    print(json.dumps(data) if as_json else text)
    return 0


def meter_font() -> str:
    r = subprocess.run(["fc-match", "-f", "%{file}", "DejaVu Sans:bold"], capture_output=True, text=True, check=False)
    return r.stdout.strip()


# marks the camera panel's settings preview feed (camera/panel.py); start() frees the camera by it, never hitting its own ffmpeg
PANEL_PREVIEW_TAG = "kamera-panel-preview"

# horizon line + rule-of-thirds grid for keeping the frame straight (preview windows only)
GUIDES = "drawgrid=w=iw/3:h=ih/3:t=1:c=white@0.25,drawbox=x=0:y=ih/2:w=iw:h=1:c=yellow@0.55:t=fill"


def preview_filter(font: str, video: str = "0:v", audio: str = "0:a") -> str:
    """Mirrored picture + microphone level bar over zones (white bar = level, thin line = max of last 2 s).

    showvolume (log, 600 px) maps RMS linearly at 6.25 px/dB: -32 dBFS = 398 px, -8 dBFS = 549 px
    (measured with exact sines). Zones: quiet < -38 dBFS (360 px) < good < -8 dBFS < loud; -38 because
    the RODE's noise floor is ~-85 dBFS, so normalizing speech from there stays clean (measured
    on real takes). Its colour expression does not follow the level in ffmpeg 8, hence a white bar
    over coloured fields. Guides (horizon + thirds) help keep the frame straight. Preview only:
    the recording itself never passes through these filters. video/audio = input streams (the camera
    panel's settings preview reads the camera and the microphone as two inputs).
    """
    face = f"fontfile={font}:" if font else "font=Sans:"
    x0, y0 = 180, 478
    zones = [(0, 360, "0xff9800@0.45"), (360, 190, "0x40d040@0.6"), (550, 50, "0xff3030@0.6")]
    boxes = "".join(f",drawbox=x={x0 + x}:y={y0}:w={w}:h=22:color={c}:t=fill" for x, w, c in zones)
    labels = [("MIKROFON", 0, -18, 13, "white"), ("za cicho", 140, 28, 16, "0xffb74d"),
              ("dobrze", 425, 28, 16, "0x66ee66"), ("za głośno", 532, 28, 12, "0xff6060")]
    texts = "".join(f",drawtext={face}text='{t}':x={x0 + x}:y={y0 + y}:fontsize={size}:fontcolor={c}"
                    for t, x, y, size, c in labels)
    return (f"[{video}]scale=960:-2,hflip,{GUIDES},drawbox=x={x0 - 10}:y={y0 - 22}:w=620:h=78:color=black@0.6:t=fill"
            f"{boxes}{texts}[pic];"
            f"[{audio}]aformat=channel_layouts=mono,showvolume=r=15:w=600:h=14:b=0:t=0:v=0:m=r:ds=log:f=0"
            ":dm=2:dmc=white:p=0:c=0xe6ffffff[bar];"
            f"[pic][bar]overlay={x0}:{y0 + 4}:repeatlast=1[out]")


def close_preview() -> bool:
    """Close the preview window and its feed; True if a window was open.

    Patterns are anchored to the program name: unanchored, they also hit any shell or editor
    whose command line merely mentions these words. The feed must be killed too: it blocks on the UDP socket, never notices the closed pipe,
    and would keep port 23000 bound so the next preview could not open.
    """
    closed = subprocess.run(["pkill", "-f", "^ffplay .*-window_title Podgląd nagrania"], check=False).returncode == 0
    subprocess.run(["pkill", "-f", f"^ffmpeg .*-i {PREVIEW_URL}"], check=False)
    return closed


def preview() -> int:
    """Toggle the mirrored live preview window with a microphone level bar (only while recording)."""
    if close_preview():
        return 0
    if not active():
        notify("Podgląd", "Podgląd nagrania działa w trakcie nagrywania. Do ustawień użyj ikony Kamera.")
        return 1
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with (STATE_DIR / "preview.log").open("w") as err:
        feed = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
                                 "-fflags", "nobuffer", "-flags", "low_delay", "-i", f"{PREVIEW_URL}?timeout=3000000",
                                 "-filter_complex", preview_filter(meter_font()), "-map", "[out]",
                                 "-c:v", "rawvideo", "-pix_fmt", "yuv420p", "-f", "nut", "-"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err, start_new_session=True)
        subprocess.Popen(["ffplay", "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer",
                          "-probesize", "32", "-framedrop", "-window_title", "Podgląd nagrania", "-f", "nut", "-"],
                         stdin=feed.stdout, stdout=subprocess.DEVNULL, stderr=err, start_new_session=True)
        if feed.stdout:
            feed.stdout.close()  # ffplay owns the read end now
    return 0


def run(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "toggle"
    if cmd == "status":
        return status("--json" in argv)
    if cmd == "preview":
        return preview()
    if cmd == "_watch" and len(argv) == 4:
        return watch(int(argv[2]), argv[3])
    if cmd not in ("start", "stop", "toggle"):
        print(__doc__)
        return 2
    try:
        with locked():
            if cmd == "toggle":
                cmd = "stop" if active() else "start"
            return start() if cmd == "start" else stop()
    except Busy:
        notify("Chwileczkę", "Poprzednie polecenie nagrywania jeszcze trwa.")
        return 3


def main(argv: list[str]) -> int:
    try:
        return run(argv)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, RuntimeError) as e:
        # last resort: the user must always learn that something failed
        log(f"crash in {argv[1:]}: {traceback.format_exc()}")
        notify("Błąd nagrywania", f"{type(e).__name__}: {e}. Szczegóły: {LOG}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
