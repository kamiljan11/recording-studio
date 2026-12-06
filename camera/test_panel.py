"""camera/panel.py logic that runs without a window: the settings preview command and its fallback decision.

Imports the panel (GTK + the cameractrls app's modules), but starts nothing: no camera, microphone or window.
"""
import io
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

os.environ["STUDIO_CAMERA"] = "usb-Test_Cam-video-index0"  # panel refuses to start without a chosen camera
import panel  # after STUDIO_CAMERA is set

PANEL_PREVIEW_TAG, preview_filter = panel.PANEL_PREVIEW_TAG, panel.preview_filter  # recorder.py, via the panel's path

MIC = "alsa_input.usb-R__DE_Wireless_ME_RX_8002EAEA-01.analog-stereo"


class FeedCommandTest(unittest.TestCase):
    def test_camera_then_microphone_mapped_into_the_bar(self):
        cmd = panel.feed_cmd(MIC)
        inputs = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-i"]
        self.assertEqual(inputs, [panel.DEVICE, MIC])  # 0 = camera, 1 = microphone
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertTrue(graph.startswith("[0:v]scale=960:-2,hflip"))  # scale first: flipping 2560 px costs more
        self.assertIn("[1:a]aformat", graph)
        self.assertEqual(cmd[-3:], ["-f", "nut", "-"])

    def test_tag_the_recorder_kills_is_on_the_feed(self):
        cmd = " ".join(panel.feed_cmd(MIC))
        self.assertRegex("ffmpeg " + cmd.split(" ", 1)[1], panel.FEED_MATCH)
        self.assertIn(f"comment={PANEL_PREVIEW_TAG}", cmd)
        recorder_src = (Path(panel.RECORDER)).read_text(encoding="utf-8")
        self.assertIn('f"^ffmpeg .*comment={PANEL_PREVIEW_TAG}"', recorder_src)
        launcher = (Path(panel.__file__).parent / "kamera-ustawienia.sh").read_text(encoding="utf-8")
        self.assertIn(f"comment={PANEL_PREVIEW_TAG}", launcher)  # second icon click closes the feed too
        self.assertIsNone(re.search(panel.FEED_MATCH, "ffmpeg -f v4l2 -i /dev/video0 -f pulse -i x out.mkv"))

    def test_recording_preview_keeps_its_single_input(self):
        graph = preview_filter("")
        self.assertTrue(graph.startswith("[0:v]scale=960:-2,hflip"))
        self.assertIn("[0:a]aformat", graph)


class FallbackDecisionTest(unittest.TestCase):
    # ffmpeg 8 logs measured on this laptop (2026-10-22): window closed, camera held by another program
    PIPE = ("[vost#0:0/rawvideo @ 0x1] Error submitting a packet to the muxer: Broken pipe\n"
            "[out#0/nut @ 0x2] Error muxing a packet\n")
    BUSY = f"[video4linux2,v4l2 @ 0x1] ioctl(VIDIOC_STREAMON): Device or resource busy\n{panel.DEVICE}: Device or resource busy\n"
    PULSE = "[pulse @ 0x1] pa_context_connect() failed: Connection refused\n"

    def decide(self, rc: int | None = 1, log: str = BUSY, stopped=False, busy=False):
        return panel.preview_failure(rc, log, stopped, busy)

    def test_audio_input_failure_falls_back_to_picture_only(self):
        self.assertEqual(self.decide(log=self.PULSE), "audio")

    def test_busy_camera_is_reported_not_retried_as_picture_only(self):
        self.assertEqual(self.decide(rc=240, log=self.BUSY), "other")

    def test_normal_ends_are_not_failures(self):
        self.assertIsNone(self.decide(rc=None))           # still running
        self.assertIsNone(self.decide(rc=0, log=""))      # also a missing microphone: PipeWire uses the default input
        self.assertIsNone(self.decide(rc=224, log=self.PIPE))  # window closed
        self.assertIsNone(self.decide(rc=255, log="", stopped=True))  # preview button / mic change stopped it
        self.assertIsNone(self.decide(rc=255, log="", busy=True))     # the recorder took the camera
        self.assertIsNone(self.decide(rc=255, log=""))  # ...before its state file says so (start() sleeps 1 s first)

class RestartStepTest(unittest.TestCase):
    def test_opens_once_the_old_preview_let_go(self):
        self.assertEqual(panel.restart_step(False, False, False, False, 12), "start")

    def test_waits_while_the_old_preview_holds_the_camera_then_gives_up(self):
        self.assertEqual(panel.restart_step(False, False, False, True, 12), "wait")   # old feed still alive
        self.assertEqual(panel.restart_step(False, False, True, False, 3), "wait")    # old window still open
        self.assertEqual(panel.restart_step(False, False, False, True, 0), "give_up")

    def test_a_starting_recording_always_wins(self):
        for args in ((True, False), (False, True)):  # recorder state set / record button just pressed
            self.assertEqual(panel.restart_step(*args, False, True, 12), "stop")
            self.assertEqual(panel.restart_step(*args, False, False, 12), "stop")


class MicLabelTest(unittest.TestCase):
    def test_notification_names(self):
        label = sys.modules["recorder"].mic_label  # imported by the panel from ../recorder
        self.assertEqual(label("alsa_input.usb-R__DE_Wireless_ME_RX_8002EAEA-01.analog-stereo"), "RODE")
        self.assertEqual(label("alsa_input.usb-Foo_Wireless_ME_RX-01.analog-stereo"), "RODE")  # mic.conf's RODE pattern
        self.assertEqual(label("alsa_input.usb-Logitech_Wireless_Headset-00.analog-stereo"),
                         "alsa_input.usb-Logitech_Wireless_Headset-00.analog-stereo")
        self.assertEqual(label("alsa_input.pci-0000_c4_00.5-platform-amd_sdw.HiFi__Mic__source"), "laptopa")
        self.assertEqual(label("default"), "domyślny systemu")


class NotifyTest(unittest.TestCase):
    def test_a_stuck_or_missing_daemon_never_breaks_the_panel(self):
        for error in (subprocess.TimeoutExpired("notify-send", 5), FileNotFoundError("notify-send")):
            with mock.patch.object(panel.subprocess, "run", side_effect=error) as run, \
                    mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                panel.notify("Podgląd nie wystartował: x")
            self.assertEqual(run.call_args.kwargs["timeout"], 5)  # never waits on the GTK thread without a limit
            self.assertIn("notification not shown", err.getvalue())


if __name__ == "__main__":
    unittest.main()
