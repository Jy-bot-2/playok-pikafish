"""Verify the screenshot schedule without waiting in real time."""

from argparse import Namespace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from board import START, colors
from playok import BoardCapture, CaptureTimeout, Match


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.timestamps = []
        self.page = SimpleNamespace(url='test-table', is_closed=lambda: False)
        self.clock = patch('playok.time.monotonic', side_effect=lambda: self.now)
        self.sleep = patch('playok.time.sleep', side_effect=self.advance)
        self.shots = patch('playok.screenshot', side_effect=self.snapshot)
        self.clock.start()
        self.sleep.start()
        self.shots.start()
        self.addCleanup(self.clock.stop)
        self.addCleanup(self.sleep.stop)
        self.addCleanup(self.shots.stop)

    def advance(self, seconds):
        self.now += seconds

    def snapshot(self, page, grid):
        self.timestamps.append(self.now)
        return colors(START)

    def match(self, capture):
        return Match(self.page, None, SimpleNamespace(read=lambda image: image), None,
                     Namespace(side='black'), capture=capture)

    def test_calibration_and_direct_reads_share_schedule(self):
        capture = BoardCapture()
        with patch('playok.random.uniform', side_effect=[3.5, 4.0, 3.75]):
            capture.take(self.page)  # Initial calibration image.
            match = self.match(capture)
            match.read()
            match.read()  # Includes the same path as the check before a click.
        self.assertEqual(self.timestamps, [0.0, 3.5, 7.5])

    def test_confirmation_uses_two_fresh_frames(self):
        capture = BoardCapture()
        capture.next_capture = 4.0
        with patch('playok.random.uniform', return_value=3.5):
            observed = self.match(capture).wait_for_board(lambda board: board == colors(START), 20)
        self.assertEqual(observed, colors(START))
        self.assertEqual(self.timestamps, [4.0, 7.5])

    def test_timeout_does_not_force_an_early_capture(self):
        capture = BoardCapture()
        capture.next_capture = 4.0
        self.assertIsNone(self.match(capture).wait_for_board(lambda board: True, 3))
        self.assertEqual(self.timestamps, [])
        with self.assertRaises(CaptureTimeout):
            capture.take(self.page, deadline=3)

    def test_analysis_delay_does_not_add_another_interval(self):
        capture = BoardCapture()
        with patch('playok.random.uniform', return_value=3.5):
            capture.take(self.page)
            self.advance(5)
            capture.take(self.page)
        self.assertEqual(self.timestamps, [0.0, 5.0])


if __name__ == '__main__':
    unittest.main()
