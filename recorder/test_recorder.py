"""recorder.py: the repeated-frame summary after a take (no camera, no ffmpeg run).

Run: cd recorder && python3 -m unittest test_recorder
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import recorder

# two -progress blocks as ffmpeg 8 writes them (-stats_period 5), the last one is the final count
PROGRESS = """frame=150
fps=30.00
dup_frames=3
drop_frames=0
progress=continue
frame=42834
fps=30.00
dup_frames=3197
drop_frames=0
progress=end
"""


class RepeatedFramesTest(unittest.TestCase):
    def test_last_block_wins(self):
        self.assertEqual(recorder.repeated_frames(PROGRESS), (42834, 3197))

    def test_missing_counters(self):
        self.assertEqual(recorder.repeated_frames(""), (0, 0))

    def test_progress_goes_to_the_state_dir_not_next_to_the_video(self):
        mkv = Path("/home/x/Videos/Nagrania/2026-10-22_12-51-30.mkv")
        cmd = recorder.ffmpeg_cmd(mkv, "default", {**recorder.studio_config.DEFAULTS, "camera": "usb-X-video-index0"})
        path = Path(cmd[cmd.index("-progress") + 1])
        self.assertEqual(path, recorder.STATE_DIR / "2026-10-22_12-51-30.progress")
        self.assertLess(cmd.index("-progress"), cmd.index("-i"))  # a global option: before the inputs


class EncoderSettingsTest(unittest.TestCase):
    MKV = Path("/tmp/2026-10-22_12-51-30.mkv")

    def cmd(self, **over: str) -> list[str]:
        settings = {**recorder.studio_config.DEFAULTS, "camera": "usb-Acme_Cam-video-index0", **over}
        return recorder.ffmpeg_cmd(self.MKV, "default", settings)

    def test_camera_size_and_fps_come_from_the_settings(self):
        cmd = self.cmd(video_size="1920x1080", fps="25")
        self.assertEqual(cmd[cmd.index("-i") - 4:cmd.index("-i") + 2],
                         ["-video_size", "1920x1080", "-framerate", "25", "-i", "/dev/v4l/by-id/usb-Acme_Cam-video-index0"])

    def test_vaapi_uses_the_render_node(self):
        cmd = self.cmd(render_node="/dev/dri/renderD129")
        self.assertEqual(cmd[cmd.index("-vaapi_device") + 1], "/dev/dri/renderD129")
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "h264_vaapi")

    def test_x264_needs_no_gpu(self):
        cmd = self.cmd(encoder="x264")
        self.assertNotIn("-vaapi_device", cmd)
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "libx264")
        self.assertIn("16M", cmd)  # same bitrate as the GPU path


class StartWithoutCameraTest(unittest.TestCase):
    def test_no_camera_chosen_is_told_not_crashed(self):
        settings = {**recorder.studio_config.DEFAULTS}
        with mock.patch.object(recorder, "active", return_value=False), \
                mock.patch.object(recorder, "recover_orphans"), \
                mock.patch.object(recorder.studio_config, "load", return_value=settings), \
                mock.patch.object(recorder, "notify") as notify:
            self.assertEqual(recorder.start(), 1)
        self.assertEqual(notify.call_args.args[0], "Brak kamery")
        self.assertIn("set camera", notify.call_args.args[1])


class JudderNoteTest(unittest.TestCase):
    def note(self, progress: str | None) -> tuple[str, list[str], bool]:
        with tempfile.TemporaryDirectory() as d, mock.patch.object(recorder, "STATE_DIR", Path(d)), \
                mock.patch.object(recorder, "log") as log:
            mkv = Path(d) / "2026-10-22_12-51-30.mkv"
            if progress is not None:
                (Path(d) / "2026-10-22_12-51-30.progress").write_text(progress)
            text = recorder.judder_note(mkv)
            left = (Path(d) / "2026-10-22_12-51-30.progress").exists()
            return text, [c.args[0] for c in log.call_args_list], left

    def test_visible_judder_is_reported_and_logged(self):
        text, logged, left = self.note(PROGRESS)
        self.assertIn("7% klatek powtórzonych", text)
        self.assertIn("3197 repeated (7.5%)", logged[0])
        self.assertFalse(left)  # counters consumed, no files pile up in the state dir

    def test_a_few_repeats_stay_quiet_but_logged(self):
        text, logged, _ = self.note("frame=3000\ndup_frames=30\nprogress=end\n")
        self.assertEqual(text, "")
        self.assertIn("30 repeated (1.0%)", logged[0])

    def test_no_counters_never_breaks_the_save(self):
        text, logged, _ = self.note(None)
        self.assertEqual(text, "")
        self.assertIn("frame counters unknown", logged[0])


class FailedSaveTest(unittest.TestCase):
    def test_a_broken_take_still_consumes_the_counters(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(recorder, "STATE_DIR", Path(d)), \
                mock.patch.object(recorder, "log"), mock.patch.object(recorder, "notify") as notify, \
                mock.patch.object(recorder, "probe", return_value=(0.0, {})):
            progress = Path(d) / "2026-10-22_12-51-30.progress"
            progress.write_text(PROGRESS)
            self.assertIsNone(recorder._finalize(Path(d) / "2026-10-22_12-51-30.mkv"))
            self.assertFalse(progress.exists())
            self.assertEqual(notify.call_args.args[0], "Nagranie nieudane")


if __name__ == "__main__":
    unittest.main()
