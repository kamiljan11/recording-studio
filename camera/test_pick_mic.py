import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pick_mic

REAL_CHOICE = pick_mic.CHOICE  # the user's file: must stay untouched
from pick_mic import (
    MIC_CONF,
    microphones_from_dump,
    patterns,
    pick,
    read_choice,
    write_choice,
)

RAZER = "alsa_input.usb-Razer_Inc_Razer_Kiyo_Pro_Ultra-02.analog-stereo"
RODE = "alsa_input.usb-RODE_Microphones_Wireless_ME_RX_ABC123-01.analog-stereo"
LAPTOP = "alsa_input.pci-0000_c4_00.6.analog-stereo"
CONF = "# comment\nalsa_input.usb-*rode*\n\n" + RAZER + "\n"


class PickMicTest(unittest.TestCase):
    def test_prefers_rode_when_plugged_in(self):
        self.assertEqual(pick(patterns(CONF), [LAPTOP, RAZER, RODE]), RODE)

    def test_real_rode_name_with_mangled_o_slash(self):
        real = "alsa_input.usb-R__DE_Wireless_ME_RX_8002EAEA-01.analog-stereo"  # "RØDE" as PipeWire names it
        self.assertEqual(pick(patterns(MIC_CONF.read_text()), [RAZER, real]), real)

    def test_falls_back_to_razer_without_rode(self):
        self.assertEqual(pick(patterns(CONF), [LAPTOP, RAZER]), RAZER)

    def test_none_when_nothing_matches(self):
        self.assertIsNone(pick(patterns(CONF), [LAPTOP]))
        self.assertIsNone(pick([], [RAZER]))

    def test_reads_only_hardware_microphones_from_pw_dump(self):
        dump = json.dumps([
            {"type": "PipeWire:Interface:Node", "info": {"props": {"node.name": RAZER, "media.class": "Audio/Source"}}},
            {"type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "easyeffects_source",
                                                                    "media.class": "Audio/Source/Virtual"}}},
            {"type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "alsa_output.x", "media.class": "Audio/Sink"}}},
            {"type": "PipeWire:Interface:Link", "info": None},
        ])
        self.assertEqual(microphones_from_dump(dump), [(RAZER, RAZER)])
        self.assertEqual(microphones_from_dump("not json"), [])

    def test_hand_choice_wins_while_plugged_in(self):
        prefs = patterns(CONF)
        self.assertEqual(pick(prefs, [LAPTOP, RAZER, RODE], choice=LAPTOP), LAPTOP)
        self.assertEqual(pick(prefs, [RAZER, RODE], choice=LAPTOP), RODE)  # unplugged -> mic.conf order
        self.assertEqual(pick(prefs, [LAPTOP, RAZER, RODE], choice=None), RODE)

    def test_choice_file_round_trip_and_auto(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "kamera-panel" / "mic"
            self.assertIsNone(read_choice(f))
            write_choice(RAZER, f)
            self.assertEqual(read_choice(f), RAZER)
            write_choice(None, f)  # "automatycznie"
            self.assertIsNone(read_choice(f))
            write_choice(None, f)  # already automatic: no error
            for bad in ["easyeffects_source", RAZER + "\nalsa_input.x", ""]:
                with self.assertRaises(ValueError, msg=bad):
                    write_choice(bad, f)
            self.assertFalse(f.exists())

    def test_list_carries_descriptions(self):
        dump = json.dumps([{"info": {"props": {"node.name": RODE, "media.class": "Audio/Source",
                                               "node.description": "Wireless ME RX Analog Stereo"}}},
                           {"info": {"props": {"node.name": RAZER, "media.class": "Audio/Source"}}}])
        self.assertEqual(microphones_from_dump(dump), [(RODE, "Wireless ME RX Analog Stereo"), (RAZER, RAZER)])

    def test_current_and_set_cli_use_the_choice_file(self):
        mics = [(LAPTOP, "Laptop"), (RAZER, "Razer"), (RODE, "Rode")]
        real = REAL_CHOICE.read_bytes() if REAL_CHOICE.exists() else None
        with tempfile.TemporaryDirectory() as d, mock.patch.object(pick_mic, "CHOICE", Path(d) / "mic"), \
                mock.patch.object(pick_mic, "MIC_CONF", Path(d) / "mic.conf"), \
                mock.patch.object(pick_mic, "live_microphones", return_value=mics):
            (Path(d) / "mic.conf").write_text(CONF, encoding="utf-8")
            self.assertEqual(pick_mic.current(mics), RODE)  # CONF: RODE first
            self.assertEqual(pick_mic.main(["--set", LAPTOP]), 0)
            self.assertEqual(pick_mic.current(mics), LAPTOP)
            self.assertEqual(pick_mic.main(["--set", "easyeffects_source"]), 1)  # refused, choice kept
            self.assertEqual(pick_mic.current(mics), LAPTOP)
            self.assertEqual(pick_mic.main(["--set"]), 2)
            self.assertEqual(pick_mic.main(["--set", "auto"]), 0)
            self.assertEqual(pick_mic.current(mics), RODE)
            self.assertEqual(os.listdir(d), ["mic.conf"])  # no temp file left behind
        # the user's own choice (read by the teleprompter every 5 s) is never touched by the tests
        self.assertEqual(REAL_CHOICE.read_bytes() if REAL_CHOICE.exists() else None, real)

    def test_pw_dump_failure_means_no_microphones(self):
        for err in (subprocess.TimeoutExpired("pw-dump", 2), FileNotFoundError("pw-dump"),
                    subprocess.CalledProcessError(1, "pw-dump")):
            with self.subTest(err=type(err).__name__), mock.patch.object(pick_mic.subprocess, "run", side_effect=err):
                self.assertEqual(pick_mic.live_microphones(timeout=2), [])

    def test_repeated_pw_dump_failure_is_logged_once(self):
        err = subprocess.TimeoutExpired("pw-dump", 2)
        with mock.patch.object(pick_mic, "last_failure", None), \
                mock.patch.object(pick_mic.subprocess, "run", side_effect=err), mock.patch("sys.stderr") as stderr:
            for _ in range(5):
                pick_mic.live_microphones(timeout=2)
        self.assertEqual(sum("pw-dump failed" in str(c) for c in stderr.write.call_args_list), 1)


if __name__ == "__main__":
    unittest.main()
