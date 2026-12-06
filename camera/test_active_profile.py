import tempfile
import unittest
from pathlib import Path
from unittest import mock

import active_profile
from active_profile import describe, match, parse_controls, parse_presets

LISTING = (
    "Basic / Crop\n"
    " zoom_absolute = 100\t( default: 110 min: 100 max: 400 )\n"
    "Color / Color Preset\n"
    " color_preset\t\t( buttons: default, blossom )\n"
    "Color / Color\n"
    " brightness = 160\t( default: 128 min: 0 max: 255 )\n"
    " white_balance_temperature = 5800\t( default: 5000 ) | inactive\n"
    "Capture / Capture\n"
    " resolution = 2560x1440\t( values: 3840x2160, 2560x1440 )\n"
    "Capture / Info\n"
    " card = Razer Kiyo Pro Ultra\n"
)
INI = """
[preset_1]
brightness = 160
zoom_absolute = 100
resolution = 2560x1440

[preset_2]
brightness = 200
zoom_absolute = 100
resolution = 2560x1440
"""


class ActiveProfileTest(unittest.TestCase):
    def test_parse_controls_skips_buttons_and_info(self):
        self.assertEqual(parse_controls(LISTING), {"zoom_absolute": "100", "brightness": "160",
                                                   "white_balance_temperature": "5800",
                                                   "resolution": "2560x1440", "card": "Razer Kiyo Pro Ultra"})

    def test_exact_preset_is_active(self):
        s = match(parse_controls(LISTING), parse_presets(INI))
        self.assertEqual((s["profile"], s["diff"]), (1, {}))
        self.assertEqual(describe({"camera": True, **s}), "profil 1")

    def test_changed_setting_reports_nearest_preset(self):
        current = {**parse_controls(LISTING), "brightness": "170"}
        s = match(current, parse_presets(INI))
        self.assertIsNone(s["profile"])
        self.assertEqual(s["nearest"], 1)
        self.assertEqual(s["diff"], {"brightness": ("170", "160")})
        self.assertIn("brightness 170 (w profilu 160)", describe({"camera": True, **s}))

    def test_unreadable_listing_is_not_a_match(self):
        s = match({}, parse_presets(INI))
        self.assertIsNone(s["profile"])
        self.assertIn("error", s)
        self.assertEqual(describe({"camera": True, **s}), "nie mogę odczytać ustawień kamery")

    def test_preset_control_missing_from_listing_is_a_difference(self):
        current = {k: v for k, v in parse_controls(LISTING).items() if k != "zoom_absolute"}
        s = match(current, parse_presets(INI))
        self.assertIsNone(s["profile"])
        self.assertEqual(s["diff"], {"zoom_absolute": ("?", "100")})

    def test_values_with_spaces_and_lines_without_tab(self):
        self.assertEqual(parse_controls(" mode = a b\t( x )\n c = 3\n"), {"mode": "a b", "c": "3"})

    def test_no_presets_or_no_camera(self):
        self.assertEqual(match({"brightness": "1"}, {})["nearest"], None)
        self.assertEqual(describe({"camera": False, "profile": None, "nearest": None, "diff": {}}), "brak kamery")


class StatusTest(unittest.TestCase):
    def test_no_camera_chosen_or_unplugged(self):
        for camera in ("", "usb-Not_Plugged_In-video-index0"):
            with self.subTest(camera=camera):
                s = active_profile.status({**active_profile.studio_config.DEFAULTS, "camera": camera})
                self.assertFalse(s["camera"])
                self.assertEqual(describe(s), "brak kamery")

    def test_broken_config_is_named(self):
        with mock.patch.object(active_profile.studio_config, "load", side_effect=ValueError("line 1: bad value")):
            s = active_profile.status()
        self.assertIn("bad value", describe(s))

    def test_presets_file_is_named_after_the_chosen_camera(self):
        cam = Path(tempfile.mkdtemp()) / "usb-Acme-video-index0"
        cam.touch()
        presets = Path(tempfile.mkdtemp())
        (presets / "usb-Acme-video-index0.ini").write_text(INI)
        run = mock.Mock(return_value=mock.Mock(stdout=LISTING))
        with mock.patch.object(active_profile, "PRESETS_DIR", presets), mock.patch("subprocess.run", run):
            s = active_profile.status({**active_profile.studio_config.DEFAULTS, "camera": str(cam)})
        self.assertTrue(s["camera"])
        self.assertIsNotNone(s["nearest"])
        self.assertIn(str(cam), run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
