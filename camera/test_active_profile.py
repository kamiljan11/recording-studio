import unittest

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


if __name__ == "__main__":
    unittest.main()
