#!/usr/bin/env python3
"""Camera panel: the cameractrls window, limited to the camera chosen in studio.conf, plus recording.

Runs the cameractrls GTK code from the installed Flathub app (hu.irl.cameractrls) with the
system Python, because the sandboxed app can neither start the recorder nor be told which
camera to open (it always opens the first by name, often the laptop's built-in one). Additions:
  - only the chosen camera is listed (built-in and IR cameras caused 5 fps / black preview mix-ups)
  - the preview button toggles a mirrored preview (while recording: the recorder's preview)
  - a red "Nagrywaj" button with the elapsed time, driving ../recorder/recorder.py
  - a microphone list (recorder + voice teleprompter): "automatycznie" = mic.conf order, or one chosen by hand
If the app's internals change after a Flathub update, camera/kamera-ustawienia.sh falls back
to the plain cameractrls window.
"""
from __future__ import annotations

import importlib
import json
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import studio_config  # after sys.path.insert: repo root, shared settings

try:
    SETTINGS = studio_config.load()
except (OSError, ValueError) as e:
    sys.exit(f"studio.conf: {e} (fix it with studio_config.py set, or edit {studio_config.config_path()})")
DEVICE_ID = studio_config.camera_id(SETTINGS)
if not DEVICE_ID:
    sys.exit("No camera chosen. List them: studio_config.py cameras; then: studio_config.py set camera NAME")
DEVICE = str(studio_config.camera_device(SETTINGS))
SIZE, FPS = SETTINGS["video_size"], SETTINGS["fps"]
APP_BIN = studio_config.cameractrls_bin()
if APP_BIN is None:
    sys.exit("cameractrls not found: flatpak install --user flathub hu.irl.cameractrls")
RECORDER = Path(__file__).resolve().parent.parent / "recorder" / "recorder.py"

sys.path.insert(0, str(APP_BIN))  # the app looks up cameraview.py and its icons via sys.path[0]
# loaded by name: APP_BIN is found at run time (user or system Flatpak), so no static path can point at it
cameractrls = importlib.import_module("cameractrls")
cameractrlsgtk = importlib.import_module("cameractrlsgtk")

sys.path.insert(0, str(RECORDER.parent))
from recorder import (  # same guides and microphone bar as the recording preview
    GUIDES,
    PANEL_PREVIEW_TAG,
    meter_font,
    preview_filter,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pick_mic  # shared microphone choice (camera/pick_mic.py)

Gtk = cameractrlsgtk.Gtk  # the exact Gtk 3 / GLib the app pinned with gi.require_version
GLib = cameractrlsgtk.GLib

cameractrls.v4ldirs.clear()  # the GUI imported this same dict: list only the chosen camera
cameractrls.v4ldirs["/dev/v4l/by-id/"] = DEVICE_ID

PREVIEW_TITLE = "Podgląd kamery"  # recorder.py start() closes it by this title to free the camera
# mirrored settings preview with straightness guides; ffplay instead of cameraview, which cannot draw them
PREVIEW_CMD = ["ffplay", "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer", "-flags", "low_delay",
               "-framedrop", "-an", "-window_title", PREVIEW_TITLE,
               "-f", "v4l2", "-input_format", "mjpeg", "-video_size", SIZE, "-framerate", FPS,
               "-i", DEVICE, "-vf", f"hflip,scale=1280:-2,{GUIDES}"]
PREVIEW_MATCH = f"^ffplay .*-window_title {PREVIEW_TITLE}"  # anchored: never a shell mentioning it
FEED_MATCH = f"^ffmpeg .*comment={PANEL_PREVIEW_TAG}"  # the preview's ffmpeg (recorder.py start() kills it by the same tag)
PREVIEW_LOG = Path.home() / ".local/state/recorder/panel-preview.log"
# the same picture plus the recording preview's MIKROFON bar for the chosen microphone: camera + mic -> ffmpeg -> ffplay
PLAY_CMD = ["ffplay", "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer", "-probesize", "32", "-framedrop",
            "-autoexit", "-window_title", PREVIEW_TITLE, "-f", "nut", "-"]  # autoexit: no frozen window when the feed dies


def feed_cmd(mic: str) -> list[str]:
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-fflags", "nobuffer", "-flags", "low_delay",
            "-thread_queue_size", "64", "-f", "v4l2", "-input_format", "mjpeg", "-video_size", SIZE,
            "-framerate", FPS, "-i", DEVICE,
            "-thread_queue_size", "64", "-f", "pulse", "-sample_rate", "48000", "-channels", "2", "-i", mic,
            "-filter_complex", preview_filter(meter_font(), video="0:v", audio="1:a"), "-map", "[out]",
            "-metadata", f"comment={PANEL_PREVIEW_TAG}", "-c:v", "rawvideo", "-pix_fmt", "yuv420p", "-f", "nut", "-"]

CSS = b"""
.rec-button { background: #c62828; color: #fff; font-weight: bold; }
.rec-button.on { background: #fff; color: #c62828; }
"""


def recorder_status() -> dict | None:
    """Recorder state, or None when the check itself failed (keep showing the last state)."""
    try:
        r = subprocess.run([str(RECORDER), "status", "--json"], capture_output=True, text=True, timeout=3, check=True)
        data = json.loads(r.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return {**data, "available": True} if isinstance(data, dict) else None


def preview_running() -> bool:
    return subprocess.run(["pgrep", "-f", PREVIEW_MATCH], capture_output=True, check=False).returncode == 0


children: list[subprocess.Popen] = []  # preview processes, reaped by reap() (no zombies in the long-lived panel)
preview_generation = 0  # bumped by every deliberate stop: a pending fallback of an older preview stands down


def reap() -> None:
    children[:] = [c for c in children if c.poll() is None]


def preview_failure(returncode: int | None, log_text: str, stopped: bool, recorder_busy: bool) -> str | None:
    """Why the settings preview's ffmpeg ended on its own; None = still running, or it was meant to end.

    "audio": PipeWire's audio input failed -> the picture-only preview still works. "other": e.g. the camera
    held by another program (exit 240 = EBUSY) -> tell the user. A missing microphone is no error: PipeWire
    then records the default input (measured: exit 0, empty log). Ends that are not failures: the window
    closed (broken pipe, exit 224), a stop or the recorder taking the camera (SIGTERM, exit 255, empty log: the
    recorder kills the feed ~1 s before its state says so, so the empty log is what tells a kill from a failure).
    """
    low = log_text.lower()
    if returncode in (None, 0) or stopped or recorder_busy or not low.strip() or "broken pipe" in low:
        return None
    return "audio" if "pulse" in low else "other"


def stop_preview() -> None:
    """Close the settings preview (also an old cameraview one from before this panel)."""
    global preview_generation
    preview_generation += 1
    subprocess.run(["pkill", "-f", "^python3 /app/bin/cameraview.py"], capture_output=True, check=False)
    subprocess.run(["pkill", "-f", PREVIEW_MATCH], capture_output=True, check=False)
    subprocess.run(["pkill", "-f", FEED_MATCH], capture_output=True, check=False)
    reap()


def feed_running() -> bool:
    return subprocess.run(["pgrep", "-f", FEED_MATCH], capture_output=True, check=False).returncode == 0


def recorder_busy() -> bool:
    s = recorder_status()
    if s is None:
        return True  # status unknown (e.g. under encode load): never reach for the camera on a guess
    return bool(s.get("recording") or s.get("phase"))


def start_preview() -> None:
    """Settings preview with the microphone bar; picture only (as before) if the audio input fails."""
    mic = pick_mic.current(timeout=2) or "default"
    PREVIEW_LOG.parent.mkdir(parents=True, exist_ok=True)
    # appended, one header per start: an earlier failure stays readable after the next preview
    with PREVIEW_LOG.open("a", encoding="utf-8") as err:
        err.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} preview, mic={mic}\n")
        err.flush()
        offset = err.tell()
        # no pipes to this process: an open pipe would make the app's check_preview_open() -> communicate() block GTK
        feed = subprocess.Popen(feed_cmd(mic), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err,
                                start_new_session=True)
        # window errors only echo the feed's end: the log keeps ffmpeg's own reason for the notification
        play = subprocess.Popen(PLAY_CMD, stdin=feed.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    if feed.stdout:
        feed.stdout.close()  # ffplay holds it now; ffmpeg ends on a broken pipe when the window closes
    children.extend([feed, play])
    generation = preview_generation

    def fallback() -> bool:
        if feed.poll() is None and generation == preview_generation:
            return True  # still running: keep watching, a failure later than the start is reported too
        try:
            with PREVIEW_LOG.open("rb") as f:
                f.seek(offset)
                log_text = f.read().decode("utf-8", errors="replace")
        except OSError:
            log_text = ""
        why = preview_failure(feed.poll(), log_text, generation != preview_generation, recorder_busy())
        last = (log_text.strip().splitlines() or ["(pusty log)"])[-1][-160:]
        if why:
            print(f"{time.strftime('%H:%M:%S')} preview failed ({why}, exit {feed.returncode}): {last}; see {PREVIEW_LOG}",
                  file=sys.stderr)
        elif feed.returncode not in (None, 0, 224, 255) and generation == preview_generation:
            print(f"{time.strftime('%H:%M:%S')} preview ended (exit {feed.returncode}), not reported as a failure; see {PREVIEW_LOG}", file=sys.stderr)
        if why == "audio":
            children.append(subprocess.Popen(PREVIEW_CMD, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL, start_new_session=True))
            notify("Podgląd bez paska mikrofonu: wejście audio nie działa")  # after the picture: a slow daemon never delays it
        elif why == "other":
            notify(f"Podgląd nie wystartował: {last}")
        reap()
        return False
    GLib.timeout_add(1000, fallback)


def restart_step(recorder_busy: bool, button_locked: bool, window_open: bool, feed_alive: bool, tries_left: int) -> str:
    """Next step of opening the preview after the old one was stopped: "stop" (a recording takes the camera:
    the button locks at once, the recorder's state ~1 s later), "wait" (the old preview still holds the camera),
    "give_up" (it did not let go in time), or "start"."""
    if recorder_busy or button_locked:
        return "stop"
    if window_open or feed_alive:
        return "wait" if tries_left > 0 else "give_up"
    return "start"


def start_preview_when_free(button_locked: Callable[[], bool], tries: int = 12) -> None:
    """Open the preview once the stopped one has let go of the camera (checked every 250 ms, ~3 s at most)."""
    left = [tries]

    def step() -> bool:
        what = restart_step(recorder_busy(), button_locked(), preview_running(), feed_running(), left[0])
        if what == "wait":
            left[0] -= 1
            return True
        if what == "start":
            start_preview()
        elif what == "give_up":
            print(f"{time.strftime('%H:%M:%S')} preview not reopened: the old one still holds the camera", file=sys.stderr)
            notify("Podgląd nie wystartował: kamera wciąż zajęta. Kliknij podgląd jeszcze raz.")
        return False
    GLib.timeout_add(250, step)


def notify(text: str) -> None:
    """Desktop notification; a stuck or missing notification daemon must not block or break the panel."""
    try:
        subprocess.run(["notify-send", "Kamera", text], timeout=5, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"notification not shown ({e}): {text}", file=sys.stderr)


def run_recorder(command: str) -> None:
    subprocess.Popen([str(RECORDER), command], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


class PanelWindow(cameractrlsgtk.CameraCtrlsWindow):
    def init_window(self) -> None:
        super().init_window()
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(self.get_screen(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.rec_button = Gtk.Button(label="● Nagrywaj", tooltip_text="Start/stop nagrania 2K do ~/Videos/Nagrania (Ctrl+R)")
        self.rec_button.get_style_context().add_class("rec-button")
        self.rec_button.connect("clicked", self.on_record)
        headerbar = self.get_titlebar()
        headerbar.pack_start(self.rec_button)
        headerbar.show_all()
        self.mic_combo = Gtk.ComboBoxText(tooltip_text="Mikrofon nagrania i teleprompera. Teleprompter przełącza się w ~5 s, "
                                          "trwające nagranie zostaje na starym mikrofonie (zmiana od następnego).")
        self.mic_shown: tuple | None = None
        self.mic_handler = self.mic_combo.connect("changed", self.on_mic)
        headerbar.pack_start(self.mic_combo)
        self.mic_combo.show()
        self.refresh_mics()
        GLib.timeout_add(3000, self.refresh_mics)  # plugged in / unplugged microphones appear without reopening
        self.open_cam_button.set_tooltip_text("Podgląd: pokaż / schowaj")
        self.recording = False
        self.busy_until = 0.0
        GLib.timeout_add(1000, self.refresh_recording)

    def refresh_mics(self, force: bool = False) -> bool:
        reap()
        mics = pick_mic.live_microphones(timeout=2)  # GTK thread: a stuck PipeWire must not freeze the panel for long
        if not mics and self.mic_shown is not None:
            return True  # pw-dump hiccup (the laptop's own microphones never vanish): keep the last list
        choice, used = pick_mic.read_choice(), pick_mic.current(mics)
        shown = (tuple(mics), choice, used)
        if shown == self.mic_shown and not force:
            return True
        self.mic_shown = shown
        names = dict(mics)
        self.mic_combo.handler_block(self.mic_handler)  # rebuilding the list is not a choice
        self.mic_combo.remove_all()
        self.mic_combo.append("auto", f"Mikrofon: automatycznie ({names.get(used or '', 'domyślny systemu')})")
        for name, desc in mics:
            self.mic_combo.append(name, f"Mikrofon: {desc}")
        if choice and choice not in names:
            self.mic_combo.append(choice, "Mikrofon: wybrany jest odłączony (działa automatycznie)")
        self.mic_combo.set_active_id(choice or "auto")
        self.mic_combo.handler_unblock(self.mic_handler)
        return True  # keep the timer

    def on_mic(self, combo: object) -> None:
        mic_id = self.mic_combo.get_active_id()
        if mic_id is None:
            return
        try:
            pick_mic.write_choice(None if mic_id == "auto" else mic_id)
        except (OSError, ValueError) as e:
            print(f"microphone choice not saved: {e}", file=sys.stderr)
            notify(f"Nie zapisano wyboru mikrofonu: {e}")
        self.refresh_mics(force=True)  # show the new state (and "automatycznie (...)" label) right away
        if preview_running() and not recorder_busy():
            stop_preview()  # the bar follows the new microphone
            start_preview_when_free(lambda: not self.rec_button.get_sensitive())

    def on_record(self, _button: object) -> None:
        if not self.rec_button.get_sensitive():  # Ctrl+R obeys the same lock as the button
            return
        self.rec_button.set_sensitive(False)
        self.rec_button.set_label("…")
        self.busy_until = GLib.get_monotonic_time() / 1e6 + 20  # re-enabled when the state flips (or after 20 s)
        run_recorder("toggle")

    def refresh_recording(self) -> bool:
        s = recorder_status()
        if s is None:
            if not RECORDER.exists():
                self.rec_button.set_sensitive(False)
                self.rec_button.set_label("nagrywarka niedostępna")
            return True  # one failed check (e.g. under encode load) must not flip the button
        was, self.recording = self.recording, bool(s.get("recording"))
        saving = not self.recording and bool(s.get("saving"))
        if was != self.recording or saving or GLib.get_monotonic_time() / 1e6 > self.busy_until:
            self.busy_until = 0.0
            self.rec_button.set_sensitive(not saving)
            seconds = int(s.get("seconds") or 0)
            self.rec_button.set_label(f"■ Stop {seconds // 60}:{seconds % 60:02d}" if self.recording
                                      else "Zapisuję nagranie…" if saving else "● Nagrywaj")
        ctx = self.rec_button.get_style_context()
        (ctx.add_class if self.recording else ctx.remove_class)("on")
        return True  # keep the timer


class PanelApp(cameractrlsgtk.CameraCtrlsApp):
    def __init__(self) -> None:
        Gtk.Application.__init__(self, application_id="pl.kamiljan.kamerapanel")
        self.window = None
        self.child_processes: list[subprocess.Popen] = []

    def do_startup(self) -> None:
        super().do_startup()
        action = cameractrlsgtk.Gio.SimpleAction.new("record", None)
        action.connect("activate", lambda *_: self.window and self.window.on_record(None))
        self.add_action(action)
        self.set_accels_for_action("app.record", ["<Primary>r"])  # same as the red button

    def do_activate(self) -> None:
        if self.window:
            self.window.present()
            return
        self.window = PanelWindow(application=self, title="Kamera — ustawienia i nagrywanie")
        self.window.present()
        GLib.idle_add(self.show_preview_on_start)

    def show_preview_on_start(self) -> bool:
        if not (recorder_status() or {}).get("recording"):
            self.open_camera_window(None, None)
        return False

    def open_camera_window(self, action: object, device: object) -> None:
        """Preview button: toggle. During a recording the camera is busy -> toggle the recorder's preview."""
        if (recorder_status() or {}).get("recording"):
            run_recorder("preview")
            return
        if preview_running():
            stop_preview()
            return
        if feed_running():  # a just-stopped preview may still hold the camera
            stop_preview()
            start_preview_when_free(lambda: bool(self.window and not self.window.rec_button.get_sensitive()))
            return
        start_preview()


def main() -> int:
    app = PanelApp()
    code = app.run(sys.argv[:1])
    stop_preview()
    return code


if __name__ == "__main__":
    sys.exit(main())
