"""studio_config.py: lookup order, validation, atomic writes, camera discovery. No real config is touched.

Run: python3 -m unittest test_studio_config test_doctor
"""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import studio_config as sc


class LookupTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.conf = self.dir / "studio.conf"

    def test_defaults_without_a_file(self):
        values = sc.load(env={}, path=self.conf)
        self.assertEqual(values["camera"], "")
        self.assertEqual(values["read_aloud"], "off")  # online voice is never on by default
        self.assertEqual(values["encoder"], "vaapi")

    def test_env_beats_file_beats_default(self):
        self.conf.write_text("# mine\nfps = 25\nencoder = x264\n")
        got = sc.resolve(env={"STUDIO_FPS": "24"}, path=self.conf)
        self.assertEqual(got["fps"], ("24", "env"))
        self.assertEqual(got["encoder"], ("x264", "file"))
        self.assertEqual(got["video_size"], ("2560x1440", "default"))

    def test_config_path_follows_xdg_then_home(self):
        self.assertEqual(sc.config_path({"XDG_CONFIG_HOME": "/x"}), Path("/x/recording-studio/studio.conf"))
        self.assertEqual(sc.config_path({"HOME": "/h"}), Path("/h/.config/recording-studio/studio.conf"))

    def test_typos_and_bad_values_are_errors_not_defaults(self):
        for text, needle in [("fsp = 30", "unknown setting"), ("fps = fast", "bad value"),
                             ("read_aloud = yes", "bad value"), ("camera", "expected key = value"),
                             ("camera = ../../etc/passwd", "bad value"), ("camera = ..", "bad value"),
                             ("camera = /dev/../etc/passwd", "bad value"), ("encoder = nvenc", "bad value")]:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, needle):
                sc.parse(text)
        with self.assertRaisesRegex(ValueError, "bad value"):
            sc.load(env={"STUDIO_ENCODER": "gpu"}, path=self.conf)

    def test_line_number_in_errors(self):
        with self.assertRaisesRegex(ValueError, "line 3"):
            sc.parse("# c\nfps = 30\nfps = x\n")


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.conf = Path(tempfile.mkdtemp()) / "sub" / "studio.conf"

    def test_creates_replaces_and_keeps_comments(self):
        sc.store("camera", "usb-Acme_Cam_123-video-index0", self.conf)
        self.conf.write_text(self.conf.read_text() + "# keep me\n")
        sc.store("camera", "usb-Other-video-index0", self.conf)
        sc.store("fps", "25", self.conf)
        text = self.conf.read_text()
        self.assertIn("# keep me", text)
        self.assertEqual(text.count("camera ="), 1)
        self.assertEqual(sc.load(env={}, path=self.conf)["camera"], "usb-Other-video-index0")
        self.assertEqual(list(self.conf.parent.glob(".studio-*")), [])  # no temp files left

    def test_refuses_invalid_before_writing(self):
        with self.assertRaises(ValueError):
            sc.store("fps", "0", self.conf)
        self.assertFalse(self.conf.exists())


class CameraTest(unittest.TestCase):
    def test_lists_only_capture_nodes(self):
        d = Path(tempfile.mkdtemp())
        for name in ("usb-B_Cam-video-index0", "usb-B_Cam-video-index1", "usb-A_Cam-video-index0"):
            (d / name).touch()
        self.assertEqual([n for n, _ in sc.list_cameras(d)], ["usb-A_Cam-video-index0", "usb-B_Cam-video-index0"])
        self.assertEqual(sc.list_cameras(d / "missing"), [])

    def test_device_from_name_or_path(self):
        by_id = Path("/dev/v4l/by-id")
        self.assertIsNone(sc.camera_device({"camera": ""}))
        self.assertEqual(sc.camera_device({"camera": "usb-X-video-index0"}, by_id), by_id / "usb-X-video-index0")
        self.assertEqual(sc.camera_device({"camera": "/dev/video2"}), Path("/dev/video2"))
        self.assertEqual(sc.camera_id({"camera": "/dev/v4l/by-id/usb-X-video-index0"}), "usb-X-video-index0")

    def test_cameractrls_user_install_first_then_system(self):
        home, system = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        self.assertIsNone(sc.cameractrls_bin(home, system))
        sys_bin = system / "app/hu.irl.cameractrls/current/active/files/bin"
        sys_bin.mkdir(parents=True)
        (sys_bin / "cameractrls.py").touch()
        self.assertEqual(sc.cameractrls_bin(home, system), sys_bin)
        user_bin = home / ".local/share/flatpak/app/hu.irl.cameractrls/current/active/files/bin"
        user_bin.mkdir(parents=True)
        (user_bin / "cameractrls.py").touch()
        self.assertEqual(sc.cameractrls_bin(home, system), user_bin)


class CliTest(unittest.TestCase):
    def test_set_then_get_in_a_private_config_dir(self):
        d = tempfile.mkdtemp()
        with mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": d}):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(sc.main(["set", "encoder", "x264"]), 0)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(sc.main(["get", "encoder"]), 0)
        self.assertEqual(out.getvalue().strip(), "x264")
        self.assertTrue((Path(d) / "recording-studio/studio.conf").exists())

    def test_bad_usage_and_bad_key(self):
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(sc.main([]), 2)
            self.assertEqual(sc.main(["get", "nope"]), 1)


if __name__ == "__main__":
    unittest.main()
