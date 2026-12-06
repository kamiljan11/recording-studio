"""Local teleprompter server: HTTP UI + Server-Sent Events + background speech thread.

Run:  python -m voice_prompter.server [--port 8765] [--audio-file test.raw]
Binds to 127.0.0.1 only.
"""
from __future__ import annotations

import argparse
import json
import logging
import queue
import subprocess
import threading
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import asr, camera, library, reader, recording, store, studio
from .align import Token, advance, tokenize

ROOT = Path(__file__).resolve().parent
DEFAULT_MODEL = ROOT.parent / "models" / "vosk-model-small-pl-0.22"
log = logging.getLogger("voice_prompter")


class Prompter:
    """Shared state: script, position, pause flag, mic status; notifies SSE subscribers."""

    def __init__(self, script: store.Script) -> None:
        self._lock = threading.Lock()
        self._subs: list[queue.Queue[str]] = []
        self.paused = True
        self.status = "starting"
        self.recording: dict = recording.OFF
        self.camera: dict = camera.UNKNOWN
        self.heard: list[str] = []
        self.reading = False
        self.reader: reader.Reader | None = None
        self.set_script(script)

    def set_script(self, script: store.Script) -> None:
        with self._lock:
            self.script = script.text
            self.script_info = {"name": script.name, "saved": script.saved}
            self.tokens: list[Token] = tokenize(script.text)
            self.norms = [t.norm for t in self.tokens]
            self.pos = 0
        self.publish(full=True)

    def on_heard(self, words: list[str]) -> None:
        with self._lock:
            if self.paused:
                return
            self.heard = words[-6:]
            new = advance(self.norms, self.pos, words)
            moved = new != self.pos
            self.pos = new
        self.publish(full=False)
        if moved:
            log.debug("pos=%d heard=%s", new, words[-6:])

    def control(self, action: str, value: int | None = None) -> None:
        with self._lock:
            if action == "pause":
                self.paused = True
            elif action == "resume":
                self.paused = False
            elif action == "toggle":
                self.paused = not self.paused
            elif action == "move" and value is not None:
                self.pos = min(max(self.pos + value, 0), len(self.tokens))
            elif action == "set" and value is not None:
                self.pos = min(max(value, 0), len(self.tokens))
            else:
                raise ValueError(f"unknown action {action!r}")
        self.publish(full=False)

    def set_reading(self, on: bool) -> None:
        if on != self.reading:
            self.reading = on
            self.publish(full=False)

    def stop_reading(self) -> None:
        if self.reader and self.reader.active:
            self.reader.stop()

    def set_status(self, status: str) -> None:
        self.status = status
        self.publish(full=False)

    def set_recording(self, data: dict) -> None:
        if data != self.recording:
            self.recording = data
            self.publish(full=False)

    def set_camera(self, data: dict) -> None:
        if data != self.camera:
            self.camera = data
            self.publish(full=False)

    def snapshot(self, full: bool) -> dict:
        with self._lock:
            data = {"pos": self.pos, "paused": self.paused, "status": self.status,
                    "heard": self.heard, "total": len(self.tokens),
                    "recording": self.recording, "camera": self.camera, "script_info": self.script_info,
                    "reading": self.reading}
            if full:
                data["script"] = self.script
                data["tokens"] = [asdict(t) for t in self.tokens]
            return data

    def publish(self, full: bool) -> None:
        msg = json.dumps(self.snapshot(full), ensure_ascii=False)
        for q in list(self._subs):
            q.put(msg)

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue()
        self._subs.append(q)
        q.put(json.dumps(self.snapshot(full=True), ensure_ascii=False))
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        if q in self._subs:
            self._subs.remove(q)


def make_handler(state: Prompter, port: int, scripts: Path = library.DIR) -> type[BaseHTTPRequestHandler]:
    allowed_origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            log.debug("http %s", format % args)

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data: dict) -> None:
            self._send(code, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _host_allowed(self) -> bool:
            """Only requests addressed to this server by its loopback name: blocks DNS rebinding, where a web page
            makes its own domain resolve to 127.0.0.1 and reads the script through the browser (Host = its domain)."""
            bound = self.connection.getsockname()[1]  # the port this request arrived on
            host = self.headers.get("Host")
            if host in (f"127.0.0.1:{bound}", f"localhost:{bound}"):
                return True
            log.warning("rejected %s %s for Host %r", self.command, self.path, host)
            self._json(HTTPStatus.MISDIRECTED_REQUEST, {"error": "host not allowed"})
            return False

        def do_GET(self) -> None:
            if not self._host_allowed():
                return
            if self.path == "/":
                self._send(200, (ROOT / "ui" / "index.html").read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/state":
                self._json(200, state.snapshot(full=True))
            elif self.path == "/events":
                self._events()
            elif self.path == "/scripts":
                self._json(200, {"scripts": [asdict(e) for e in library.entries(scripts)],
                                 "current": state.script_info["name"]})
            else:
                self._json(404, {"error": "not found"})

        def _events(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            q = state.subscribe()
            try:
                while True:
                    try:
                        msg = q.get(timeout=15)
                        self.wfile.write(f"data: {msg}\n\n".encode())
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                state.unsubscribe(q)

        def do_POST(self) -> None:
            if not self._host_allowed():
                return
            origin = self.headers.get("Origin")
            if origin and origin not in allowed_origins:
                log.warning("rejected POST %s from origin %s", self.path, origin)
                self._json(HTTPStatus.FORBIDDEN, {"error": "origin not allowed"})
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length > 1_000_000:
                self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "script too large"})
                return
            body = self.rfile.read(length).decode("utf-8", errors="replace")
            url = urlsplit(self.path)
            try:
                if url.path == "/read":  # computer voice reads from the current position (button / T)
                    data = json.loads(body or "{}")
                    action = data.get("action", "toggle") if isinstance(data, dict) else None
                    if action not in ("toggle", "stop"):
                        raise ValueError(f"unknown read action {action!r}")
                    if state.reader is None:  # off unless studio.conf says read_aloud = edge (privacy, see reader.py)
                        self._json(HTTPStatus.CONFLICT, {"error": reader.DISABLED})
                        return
                    speed = data.get("speed")
                    speed = float(speed) if isinstance(speed, (int, float, str)) and str(speed).replace('.', '', 1).isdigit() else None
                    state.reader.toggle(speed) if action == "toggle" else state.reader.stop()
                elif url.path == "/script":  # pasted in the editor or sent by load.py: kept in the library too
                    name = parse_qs(url.query).get("name", [""])[0].strip()[:100] or store.UNNAMED
                    state.stop_reading()
                    saved = store.save(body, library.add(body, name, scripts)[:-4])
                    state.set_script(saved)
                    log.info("script loaded: %r, %d words", saved.name, len(state.tokens))
                elif url.path == "/script/select":  # picked from the list (L)
                    data = json.loads(body or "{}")
                    text, name = library.read(data.get("file") if isinstance(data, dict) else None, scripts)
                    state.stop_reading()
                    saved = store.save(text, name)
                    state.set_script(saved)
                    log.info("script picked: %r, %d words", saved.name, len(state.tokens))
                elif self.path == "/record":
                    data = json.loads(body or "{}")
                    action = data.get("action", "toggle") if isinstance(data, dict) else None
                    if action not in ("toggle", "preview"):
                        raise ValueError(f"unknown record action {action!r}")
                    if not recording.run_detached(action):
                        self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "nagrywarka niedostępna"})
                        return
                elif self.path == "/control":
                    data = json.loads(body)
                    if not isinstance(data, dict):
                        raise ValueError("expected a JSON object")
                    if data["action"] in ("toggle", "resume"):
                        state.stop_reading()  # listening and reading aloud never run together
                    state.control(data["action"], data.get("value"))
                else:
                    self._json(404, {"error": "not found"})
                    return
            except (ValueError, KeyError, OSError) as e:  # OSError: library file unreadable / disk full
                log.warning("bad request %s: %s", self.path, e)
                self._json(400, {"error": str(e)})
                return
            self._json(200, {"ok": True})

    return Handler


def speech_loop(state: Prompter, model_path: Path, audio_file: Path | None) -> None:
    try:
        model = asr.load_model(str(model_path))
    except Exception:
        log.exception("cannot load Vosk model from %s", model_path)
        state.set_status("error: brak modelu mowy")
        return
    def is_active() -> bool:
        return not state.paused

    if audio_file:
        state.set_status("listening")
        with audio_file.open("rb") as f:
            asr.recognize(model, asr.file_chunks(f, realtime=True), state.on_heard, is_active)
        state.set_status("audio file finished")
        return
    while True:
        target = asr.mic_target()
        proc = asr.open_mic(target)
        switched = threading.Event()
        threading.Thread(target=follow_mic_choice, args=(proc, target, switched), daemon=True).start()
        state.set_status("listening")
        assert proc.stdout is not None
        asr.recognize(model, asr.file_chunks(proc.stdout, realtime=False), state.on_heard, is_active)
        err = proc.stderr.read().decode(errors="replace").strip() if proc.stderr else ""
        code = proc.wait()
        if switched.is_set():
            continue
        log.error("microphone stopped (exit %s): %s", code, err[:300])
        state.set_status("error: mikrofon przestał działać, ponawiam")
        threading.Event().wait(2)


def follow_mic_choice(proc: subprocess.Popen, target: str | None, switched: threading.Event,
                      interval: float = 5.0) -> None:
    """Restart listening on another microphone when pick_mic picks a different one (RODE plugged in, panel choice)."""
    tick = threading.Event()
    while proc.poll() is None and not tick.wait(interval):
        new = asr.mic_target()
        # None = nothing matched or pw-dump hiccup: keep the current mic instead of flapping to the default
        if new is not None and new != target and proc.poll() is None:
            log.info("microphone changed %s -> %s", target, new)
            switched.set()
            proc.terminate()
            return


def main() -> None:
    p = argparse.ArgumentParser(description="Voice-following teleprompter")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    p.add_argument("--audio-file", type=Path, help="raw 16 kHz mono s16le instead of the microphone (testing)")
    p.add_argument("--verbose", action="store_true")
    args = p.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    state = Prompter(store.load())
    state.reader = reader.Reader(state) if reader.enabled(studio.setting("read_aloud", "off")) else None
    log.info("read aloud (edge-tts, online): %s", "on" if state.reader else "off")
    threading.Thread(target=speech_loop, args=(state, args.model, args.audio_file), daemon=True).start()
    threading.Thread(target=recording.poll, args=(state.set_recording,), daemon=True).start()
    def recording_now() -> bool:
        return bool(state.recording.get("recording"))

    threading.Thread(target=camera.poll, args=(state.set_camera, recording_now), daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(state, args.port))
    server.daemon_threads = True
    log.info("teleprompter on http://127.0.0.1:%d", args.port)
    server.serve_forever()


if __name__ == "__main__":
    main()
