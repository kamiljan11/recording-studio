"""recorder.py: the repeated-frame summary after a take (no camera, no ffmpeg run).

Run: cd ~/laptop-setup/recorder && python3 -m unittest test_recorder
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
        cmd = recorder.ffmpeg_cmd(mkv, "default")
        path = Path(cmd[cmd.index("-progress") + 1])
        self.assertEqual(path, recorder.STATE_DIR / "2026-10-22_12-51-30.progress")
        self.assertLess(cmd.index("-progress"), cmd.index("-i"))  # a global option: before the inputs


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
