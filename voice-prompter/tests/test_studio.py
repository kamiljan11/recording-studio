"""Links to the rest of the repo (studio.py) and the opt-in online voice: no real config, no network."""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from voice_prompter import asr, camera, reader, recording, store, studio
from voice_prompter.server import Prompter, make_handler

REPO = Path(__file__).resolve().parents[2]


class StudioPathsTest(unittest.TestCase):
    def test_parts_are_found_in_this_checkout(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("STUDIO_ROOT", None)
            self.assertEqual(studio.root(), REPO)
            self.assertTrue(recording.recorder().exists())
            self.assertTrue(studio.part("camera", "active_profile.py").exists())

    def test_studio_root_overrides(self):
        with mock.patch.dict(os.environ, {"STUDIO_ROOT": "/elsewhere"}):
            self.assertEqual(recording.recorder(), Path("/elsewhere/recorder/recorder.py"))
            self.assertFalse(recording.available())
            self.assertEqual(camera.status(), camera.UNKNOWN)
            self.assertIsNone(asr.mic_target())  # missing pick_mic.py -> default input, no crash

    def test_setting_reads_the_shared_config_and_survives_a_broken_one(self):
        conf = Path(tempfile.mkdtemp())
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(conf)}):
            os.environ.pop("STUDIO_READ_ALOUD", None)
            self.assertEqual(studio.setting("read_aloud", "off"), "off")
            (conf / "recording-studio").mkdir()
            (conf / "recording-studio" / "studio.conf").write_text("read_aloud = edge\n")
            self.assertEqual(studio.setting("read_aloud", "off"), "edge")
            (conf / "recording-studio" / "studio.conf").write_text("read_aloud = maybe\n")
            with self.assertLogs("voice_prompter.studio", "WARNING"):
                self.assertEqual(studio.setting("read_aloud", "off"), "off")
        with mock.patch.dict(os.environ, {"STUDIO_ROOT": "/elsewhere"}):
            self.assertEqual(studio.setting("read_aloud", "off"), "off")


class ReadAloudOptInTest(unittest.TestCase):
    def test_only_edge_enables_it(self):
        self.assertTrue(reader.enabled("edge"))
        for value in ("off", "", "on", "EDGE"):
            self.assertFalse(reader.enabled(value))

    def test_disabled_reader_answers_with_the_privacy_reason(self):
        state = Prompter(store.Script("jeden dwa trzy", "t", ""))
        state.reader = None  # what server.main() does when read_aloud is off
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state, 0, Path(tempfile.mkdtemp())))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/read",
                                     data=json.dumps({"action": "toggle"}).encode(), method="POST")
        with self.assertRaises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(err.exception.code, 409)
        self.assertIn("Microsoft", json.loads(err.exception.read())["error"])


if __name__ == "__main__":
    unittest.main()
