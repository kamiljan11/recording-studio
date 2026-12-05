"""End-to-end: synthetic Polish speech (gTTS fixtures) -> Vosk -> aligner."""
import io
import unittest
from itertools import pairwise
from pathlib import Path

from voice_prompter import asr
from voice_prompter.align import advance, tokenize
from voice_prompter.server import DEFAULT_MODEL

FIX = Path(__file__).parent / "fixtures"


def run(model: asr.Model, audio: bytes, script: str) -> list[int]:
    norms = [t.norm for t in tokenize(script)]
    positions = [0]

    def on_heard(words: list[str]) -> None:
        positions.append(advance(norms, positions[-1], words))

    asr.recognize(model, asr.file_chunks(io.BytesIO(audio), realtime=False), on_heard)
    return positions


@unittest.skipUnless(DEFAULT_MODEL.exists(), "Vosk model not downloaded")
class EndToEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = asr.load_model(str(DEFAULT_MODEL))
        cls.script = (FIX / "script.txt").read_text(encoding="utf-8")
        cls.total = len(tokenize(cls.script))

    def test_follows_reading_to_the_end(self):
        positions = run(self.model, (FIX / "script.raw").read_bytes(), self.script)
        self.assertGreaterEqual(positions[-1], self.total - 1)
        self.assertEqual(positions, sorted(positions), "position must not go backwards while reading")
        steps = [b - a for a, b in pairwise(positions)]
        self.assertLessEqual(max(steps), 6, "no big jumps while reading in order")

    def test_improvisation_does_not_move(self):
        positions = run(self.model, (FIX / "improv.raw").read_bytes(), self.script)
        self.assertLessEqual(positions[-1], 1)

    def test_improvisation_then_reading(self):
        audio = (FIX / "improv.raw").read_bytes() + (FIX / "script.raw").read_bytes()
        positions = run(self.model, audio, self.script)
        self.assertGreaterEqual(positions[-1], self.total - 1)


if __name__ == "__main__":
    unittest.main()
