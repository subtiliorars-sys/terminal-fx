"""Regression coverage for note timing in the generative composer.

Every event's ``start`` and ``dur`` are in composition units; ``unit`` is how
many seconds one unit lasts.  Historically ``synthesize`` scaled ``start`` by
``unit`` but passed ``dur`` straight to ``tone``, where it is seconds, so every
note lasted far longer than its written value (12 units became 12 seconds
instead of ~2 seconds at 88 BPM).
"""

import os
import tempfile
import unittest
import wave

from termfx.composer import compose, synthesize, write_wav


class NoteTimingTests(unittest.TestCase):
    def test_note_duration_is_scaled_by_unit(self):
        # One four-unit note at 0.1 s per unit: 0.4 s of sound, then silence.
        # The 1.5 s trailing tail must be silent, or the duration was taken as
        # seconds (4 s) instead of units (0.4 s).  A tenor sustains linearly so
        # the tail is audibly nonzero even when the duration is misread.
        events = [(0.0, 4.0, 60, 0.5, "tenor")]
        samples = synthesize(events, total_units=4.0, unit=0.1, sr=8000)
        tail = int(1.5 * 8000)
        self.assertEqual(max(abs(s) for s in samples[-tail:]), 0)

    def test_note_offsets_are_still_scaled_by_unit(self):
        # A note at the very end starts near total_units * unit.
        events = [(3.0, 1.0, 60, 0.5, "bell")]
        samples = synthesize(events, total_units=4.0, unit=0.1, sr=8000)
        # First sample of the note is at 3 * 0.1 s, last at 4 * 0.1 s.
        self.assertEqual(max(abs(s) for s in samples[:int(0.2 * 8000)]), 0)
        self.assertGreater(max(abs(s) for s in samples[int(0.3 * 8000):int(0.4 * 8000)]), 0)

    def test_composed_piece_duration_matches_measures_and_bpm(self):
        # 16 measures x 12 units per measure, 88 BPM, quarter = 60/88 s.
        events, total_units, unit = compose(measures=16, bpm=88.0, seed=1)
        expected = total_units * unit + 1.5
        samples = synthesize(events, total_units, unit, sr=1000)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "piece.wav")
            write_wav(path, samples, sr=1000)
            with wave.open(path) as wf:
                self.assertAlmostEqual(wf.getnframes() / 1000, expected, places=1)


if __name__ == "__main__":
    unittest.main()