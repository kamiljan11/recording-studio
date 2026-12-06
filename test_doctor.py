"""doctor.py: which machine facts make a required check fail, and that the fix hints are concrete.

evaluate() is pure, so the facts here are made up; gather() is only smoke-tested (read-only).
"""
import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from unittest import mock

import doctor
import studio_config

ALL_COMMANDS = {c: True for c in (*doctor.COMMANDS, *doctor.OPTIONAL_COMMANDS)}
READY = doctor.Facts(
    system="Linux", python=(3, 12), commands=ALL_COMMANDS, browser="chromium", cameractrls=True, gtk3=True,
    venv_vosk=True, venv_edge_tts=False, model=True, cameras=["usb-Acme-video-index0"],
    settings={**studio_config.DEFAULTS, "camera": "usb-Acme-video-index0"},
    camera_present=True, render_node=True, encoders=frozenset({"h264_vaapi", "libx264"}),
)


def failed(facts: doctor.Facts) -> dict[str, str]:
    return {c.name: c.fix for c in doctor.evaluate(facts) if c.required and not c.ok}


class EvaluateTest(unittest.TestCase):
    def test_ready_machine_passes(self):
        self.assertEqual(failed(READY), {})

    def test_not_linux(self):
        self.assertIn("linux", failed(replace(READY, system="Darwin")))

    def test_missing_command_names_its_package(self):
        fails = failed(replace(READY, commands={**ALL_COMMANDS, "pw-record": False}))
        self.assertEqual(fails, {"pw-record": "sudo apt install pipewire-bin"})

    def test_optional_things_only_warn(self):
        facts = replace(READY, browser=None, commands={**ALL_COMMANDS, "notify-send": False})
        self.assertEqual(failed(facts), {})
        warned = {c.name for c in doctor.evaluate(facts) if not c.ok}
        self.assertEqual(warned, {"browser", "notify-send"})

    def test_no_camera_chosen_lists_what_is_plugged_in(self):
        facts = replace(READY, settings={**READY.settings, "camera": ""})
        check = next(c for c in doctor.evaluate(facts) if c.name == "camera chosen")
        self.assertFalse(check.ok)
        self.assertIn("usb-Acme-video-index0", check.detail)
        self.assertIn("set camera NAME", check.fix)

    def test_unplugged_camera(self):
        self.assertIn("camera plugged in", failed(replace(READY, camera_present=False)))

    def test_no_vaapi_suggests_cpu_encoder(self):
        fails = failed(replace(READY, encoders=frozenset({"libx264"})))
        self.assertIn("set encoder x264", fails["encoder h264_vaapi"])
        x264 = replace(READY, encoders=frozenset({"libx264"}), settings={**READY.settings, "encoder": "x264"})
        self.assertEqual(failed(x264), {})

    def test_read_aloud_needs_edge_tts_only_when_switched_on(self):
        self.assertEqual(failed(READY), {})  # off by default: edge-tts not needed
        on = replace(READY, settings={**READY.settings, "read_aloud": "edge"})
        self.assertIn("edge-tts (read aloud)", failed(on))
        self.assertEqual(failed(replace(on, venv_edge_tts=True)), {})

    def test_broken_config_is_reported_not_guessed(self):
        fails = failed(replace(READY, settings={}, config_error="line 2: bad value for fps: 'x'"))
        self.assertIn("studio.conf", fails)


class MainTest(unittest.TestCase):
    def test_exit_code_and_json(self):
        for facts, code in ((READY, 0), (replace(READY, model=False), 1)):
            out = io.StringIO()
            with self.subTest(code=code), mock.patch.object(doctor, "gather", return_value=facts), redirect_stdout(out):
                self.assertEqual(doctor.main(["--json"]), code)
            self.assertEqual(json.loads(out.getvalue())["ok"], code == 0)

    def test_gather_runs_read_only_on_this_machine(self):
        facts = doctor.gather()
        self.assertIsInstance(facts.commands, dict)
        self.assertEqual(facts.python, tuple(__import__("sys").version_info[:2]))


if __name__ == "__main__":
    unittest.main()
