"""Speech recognition: raw 16 kHz mono s16le PCM -> recognized words (Vosk)."""
from __future__ import annotations

import json
import logging
import subprocess
import time
from collections import deque
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO

from vosk import KaldiRecognizer, Model, SetLogLevel

from .align import normalize

RATE = 16000
CHUNK_BYTES = 3200  # 100 ms of audio
log = logging.getLogger("voice_prompter.asr")


PICK_MIC = Path.home() / "laptop-setup" / "camera" / "pick_mic.py"  # reads camera/mic.conf; shared with the 2K recorder


def mic_target() -> str | None:
    """Microphone picked by camera/pick_mic.py (panel choice, else mic.conf; same as the recorder); None = default input."""
    try:
        r = subprocess.run([str(PICK_MIC)], capture_output=True, text=True, timeout=15, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() or None


def mic_command(target: str | None) -> list[str]:
    cmd = ["pw-record", "--rate", str(RATE), "--channels", "1", "--format", "s16"]
    if target:
        cmd += ["--target", target]
    return [*cmd, "-"]


def file_chunks(stream: IO[bytes], realtime: bool) -> Iterator[bytes]:
    while chunk := stream.read(CHUNK_BYTES):
        yield chunk
        if realtime:
            time.sleep(len(chunk) / (RATE * 2))


def recognize(model: Model, chunks: Iterator[bytes], on_heard: Callable[[list[str]], None],
              is_active: Callable[[], bool] = lambda: True) -> None:
    """Feed audio to Vosk; call on_heard(recent_words) on every new partial/final result."""
    rec = KaldiRecognizer(model, RATE)
    finals: deque[str] = deque(maxlen=12)
    last_partial: list[str] = []
    for chunk in chunks:
        if not is_active():
            continue
        if rec.AcceptWaveform(chunk):
            words = [normalize(w) for w in json.loads(rec.Result()).get("text", "").split()]
            finals.extend(w for w in words if w)
            last_partial = []
            if words:
                on_heard(list(finals))
        else:
            partial = [normalize(w) for w in json.loads(rec.PartialResult()).get("partial", "").split()]
            partial = [w for w in partial if w]
            if partial and partial != last_partial:
                last_partial = partial
                on_heard(list(finals) + partial)
    words = [normalize(w) for w in json.loads(rec.FinalResult()).get("text", "").split()]
    if any(words):
        finals.extend(w for w in words if w)
        on_heard(list(finals))


def load_model(path: str) -> Model:
    SetLogLevel(-1)
    return Model(path)


def open_mic(target: str | None) -> subprocess.Popen:
    cmd = mic_command(target)
    log.info("starting microphone: %s", " ".join(cmd))
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
