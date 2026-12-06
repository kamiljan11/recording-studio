"""Read the script aloud with a computer voice (edge-tts) and move the prompter position word by word.

Chunks = one sentence or line (max MAX_WORDS) from the current position. Each chunk is synthesized with word
timings (WordBoundary), played with ffplay, and the position follows the timings. The next chunk is
synthesized while the current one plays, so there is no gap. Needs network (Microsoft voices); on error the
status bar says so and reading stops. Listening (microphone) is paused while reading.

Privacy: edge-tts sends the text being read to Microsoft's online speech service. Off by default; the server
creates a Reader only when studio.conf says `read_aloud = edge` (install.sh --with-read-aloud sets it).
"""
from __future__ import annotations

import asyncio
import logging
import subprocess
import tempfile
import threading
import time
from pathlib import Path

log = logging.getLogger("voice_prompter.reader")
VOICE = "pl-PL-MarekNeural"
MAX_WORDS = 70          # one line of the script, split only when longer (fewer gaps between chunks)
MIN_WORDS = 30          # a sentence end splits only after this many words
TAIL = 0.12             # seconds kept after the last word; the rest of the clip (silence) is cut
SENT_END = (".", "?", "!", "…", ":")
DISABLED = ("czytanie głosem jest wyłączone: wysyła tekst do Microsoftu (edge-tts). "
            "Włączenie: ./install.sh --with-read-aloud")


def enabled(setting: str) -> bool:
    """studio.conf read_aloud value -> whether the online voice may be used."""
    return setting == "edge"


def rate_str(speed: float) -> str:
    speed = min(max(speed, 0.8), 2.0)
    return f"{round((speed - 1) * 100):+d}%"


def chunks(tokens, start: int):
    """Yield (first, last_exclusive, text) from `start`: a sentence, a line, or MAX_WORDS tokens."""
    i, n = start, len(tokens)
    while i < n:
        j = i
        while j < n:
            j += 1
            if j < n and (tokens[j].newline or tokens[j].paragraph):
                break
            if (tokens[j - 1].text.endswith(SENT_END) and j - i >= MIN_WORDS) or j - i >= MAX_WORDS:
                break
        text = " ".join(t.text for t in tokens[i:j]).strip()
        if text:
            yield i, j, text
        i = j


def synth(text: str, out: Path, rate: str = "+0%") -> list[tuple[float, float]]:
    """Write mp3 to `out`; return (start, duration) in seconds of every spoken word."""
    import edge_tts

    async def run() -> list[tuple[float, float]]:
        times: list[tuple[float, float]] = []
        com = edge_tts.Communicate(text, VOICE, rate=rate, boundary="WordBoundary")
        with out.open("wb") as f:
            async for c in com.stream():
                if c["type"] == "audio":
                    f.write(c.get("data", b""))
                elif c["type"] == "WordBoundary":
                    times.append((c.get("offset", 0) / 10_000_000, c.get("duration", 0) / 10_000_000))
        return times

    return asyncio.run(run())


class Reader:
    def __init__(self, state) -> None:
        self.state = state
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None
        self.rate = "+0%"

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def toggle(self, speed: float | None = None) -> None:
        self.stop() if self.active else self.start(speed)

    def start(self, speed: float | None = None) -> None:
        if self.active:
            return
        if speed:
            self.rate = rate_str(speed)
        self._stop.clear()
        self.state.control("pause")
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self.state.set_reading(True)

    def stop(self) -> None:
        self._stop.set()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
        if self._proc:
            try:
                self._proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=3)
        self.state.set_reading(False)

    def _prepare(self, item, tmp: Path, k: int) -> tuple[int, int, Path, list[tuple[float, float]]]:
        first, last, text = item
        f = tmp / f"c{k}.mp3"
        return first, last, f, synth(text, f, self.rate)

    def _run(self) -> None:
        tokens = self.state.tokens
        try:
            with tempfile.TemporaryDirectory(prefix="vp-read-") as d:
                tmp = Path(d)
                it = chunks(tokens, self.state.pos)
                nxt = next(it, None)
                cur = self._prepare(nxt, tmp, 0) if nxt else None
                k = 1
                while cur and not self._stop.is_set():
                    item = next(it, None)
                    box: dict = {}
                    pre = None
                    if item:
                        pre = threading.Thread(target=lambda i=item, kk=k, bx=box: bx.setdefault("v", self._prepare(i, tmp, kk)), daemon=True)
                        pre.start()
                    first, last, audio, times = cur
                    self._play(first, last, audio, times, tokens)
                    if pre:
                        pre.join()
                    cur = box.get("v")
                    k += 1
        except Exception as e:  # network, voice service, ffplay missing
            log.exception("reading failed")
            self.state.set_status(f"error: czytanie nie działa ({type(e).__name__})")
        finally:
            self.state.set_reading(False)

    def _play(self, first: int, last: int, audio: Path, times: list[tuple[float, float]], tokens) -> None:
        if self._stop.is_set():
            return
        words = [i for i in range(first, last) if tokens[i].norm] or list(range(first, last))
        self._proc = subprocess.Popen(["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(audio)],
                                      stdin=subprocess.DEVNULL)
        t0 = time.monotonic()
        nb = len(times)
        for b, (at, _dur) in enumerate(times):
            while not self._stop.is_set() and time.monotonic() - t0 < at:
                time.sleep(0.02)
            if self._stop.is_set():
                break
            w = words[min(round(b * len(words) / nb), len(words) - 1)] if nb else words[0]
            self.state.control("set", w)
        end = times[-1][0] + times[-1][1] + TAIL if times else None
        while self._proc.poll() is None and not self._stop.is_set():
            if end is not None and time.monotonic() - t0 >= end:
                self._proc.terminate()  # trailing silence of the clip: go straight to the next one
                break
            time.sleep(0.02)
        if self._stop.is_set() and self._proc.poll() is None:
            self._proc.terminate()
        self._proc.wait()  # reap ffplay (no zombie)
        if not self._stop.is_set():
            self.state.control("set", last)
