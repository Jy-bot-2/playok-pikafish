"""Check live move-time updates and their application at search boundaries."""

from argparse import Namespace
from contextlib import redirect_stdout, redirect_stderr
import io
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from board import START, colors
from move_settings import load_movetime, load_search_settings, parse_depth, save_movetime, seconds_to_milliseconds
from playok import GameOver, Match, main


class MoveSettingsTests(unittest.TestCase):
    def test_seconds_validation(self):
        self.assertEqual(seconds_to_milliseconds('5.5'), 5500)
        self.assertEqual(seconds_to_milliseconds('1.201'), 1201)
        self.assertEqual(seconds_to_milliseconds('1.3'), 1300)
        for value in ('1.2', '1.1', '-1', 'nan', 'inf', 'abc'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                seconds_to_milliseconds(value)

    def test_file_roundtrip_and_invalid_value(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'settings.json'
            save_movetime(path, 5000)
            self.assertEqual(load_movetime(path, 3500), 5000)
            with self.assertRaises(ValueError):
                save_movetime(path, 1200)
            self.assertEqual(load_movetime(path, 3500), 5000)
            self.assertFalse(path.with_suffix('.tmp').exists())

    def test_cli_threshold(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            main(['--engine', 'unused', '--movetime', '1200'])
        self.assertEqual(error.exception.code, 2)
        with patch('playok.Pikafish'), patch('playok.run_browser', return_value=0) as browser:
            self.assertEqual(main(['--engine', 'unused', '--movetime', '1201', '--depth', '12']), 0)
        self.assertEqual(browser.call_args.args[1].movetime, 1201)
        self.assertEqual(browser.call_args.args[1].depth, 12)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(['--engine', 'unused', '--depth', '0'])

    def test_depth_validation_and_automatic_mode(self):
        self.assertIsNone(parse_depth('0'))
        self.assertEqual(parse_depth('12'), 12)
        for value in ('-1', '1.5', 'abc'):
            with self.assertRaises(ValueError):
                parse_depth(value)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'settings.json'
            save_movetime(path, 5000, 12)
            self.assertEqual(load_search_settings(path, 3500), (5000, 12))
            save_movetime(path, 5000, None)
            self.assertEqual(load_search_settings(path, 3500, 12), (5000, None))

    def test_changes_apply_to_next_search(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'settings.json'
            save_movetime(path, 5000, 8)
            options = Namespace(side='red', gui_events=False, movetime=3500, settings_file=str(path))
            engine = Mock()
            durations = []

            def search(position, milliseconds, depth=None):
                durations.append((milliseconds, depth))
                # A setting changed during a search must not change that search.
                save_movetime(path, 7000, 12)
                self.assertEqual(options.movetime, milliseconds)
                self.assertEqual(options.depth, depth)
                return None

            engine.best_move.side_effect = search
            match = Match(SimpleNamespace(url='test-table'), None, None, engine, options)
            with patch.object(match, 'wait_for_board', return_value=colors(START)), redirect_stdout(io.StringIO()):
                for _ in range(2):
                    with self.assertRaises(GameOver):
                        match.run()
            self.assertEqual(durations, [(5000, 8), (7000, 12)])


if __name__ == '__main__':
    unittest.main()
