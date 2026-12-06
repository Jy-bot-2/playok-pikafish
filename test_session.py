"""Check the explicit decision between games and engine history reset."""

from argparse import Namespace
from contextlib import redirect_stdout
import io
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from board import Grid
from engine import Pikafish
from playok import GameOver, Match, RESULT, request_new_game, run_session


class SessionTests(unittest.TestCase):
    def options(self):
        return Namespace(gui_events=True, side='black', orientation='black', movetime=3500, depth=None)

    def test_two_games_share_the_browser_but_reset_engine(self):
        options = self.options()
        page = Mock()
        page.url = 'https://www.playok.com/en/xiangqi/#1'
        page.is_closed.return_value = False
        page.context.pages = [page]
        engine = Mock()
        seats = []

        def match(*args, **kwargs):
            seats.append((args[4].side, args[4].orientation))
            result = 'player #1 wins' if len(seats) == 1 else 'player #2 wins'
            return SimpleNamespace(run=Mock(side_effect=GameOver(result)))

        answers = ['', '', json.dumps({'continue': True, 'side': 'red', 'orientation': 'black'}), '', '', 'no']
        output = io.StringIO()
        with patch('builtins.input', side_effect=answers), patch('playok.fullscreen'), \
             patch('playok.calibrate', return_value=(object(), object())) as calibrate, \
             patch('playok.FixedLayout'), patch('playok.restart_game', return_value=None), \
             patch('playok.Match', side_effect=match), redirect_stdout(output):
            self.assertEqual(run_session(page, engine, options), 0)
        self.assertEqual(seats, [('black', 'black'), ('red', 'black')])
        self.assertEqual(engine.new_game.call_count, 2)
        self.assertEqual(calibrate.call_count, 2)
        self.assertIs(calibrate.call_args_list[0].args[2], calibrate.call_args_list[1].args[2])
        events = [json.loads(line[len('@@PLAYOK '):]) for line in output.getvalue().splitlines() if line.startswith('@@PLAYOK ')]
        self.assertEqual([event['number'] for event in events if event['event'] == 'new_game'], [1, 2])
        self.assertEqual([event['stage'] for event in events if event['event'] == 'prompt'],
                         ['calibrate', 'start', 'again', 'calibrate', 'start', 'again'])

    def test_declining_does_not_start_another_game(self):
        options = self.options()
        with patch('builtins.input', return_value='no'), redirect_stdout(io.StringIO()):
            self.assertFalse(request_new_game(options))
        self.assertEqual(options.side, 'black')

    def test_result_detected_before_first_recorded_move(self):
        for result in ('player #1 wins', 'player #2 wins', 'draw', 'game aborted'):
            with self.subTest(result=result):
                self.assertIsNotNone(RESULT.match(result))
                page = Mock()
                page.url = 'test-table'
                page.is_closed.return_value = False
                candidate = Mock()
                candidate.bounding_box.return_value = dict(x=100, y=100, width=80, height=20)
                candidate.inner_text.return_value = result
                page.get_by_text.return_value.all.return_value = [candidate]
                page.locator.return_value.all.return_value = []
                match = Match(page, Grid(50, 50, 400, 500, 'red'), None, None, Namespace(gui_events=False, side='black'))
                with self.assertRaisesRegex(GameOver, result):
                    match.read()

    def test_automatic_restart_skips_repeated_manual_prompts(self):
        options = self.options()
        page = Mock()
        page.url = 'https://www.playok.com/en/xiangqi/#1'
        page.is_closed.return_value = False
        page.context.pages = [page]
        engine, grid, reader, layout = Mock(), object(), object(), Mock()
        answers = ['', '', json.dumps({'continue': True, 'side': 'black', 'orientation': 'black'}), 'no']
        with patch('builtins.input', side_effect=answers), patch('playok.fullscreen'), \
             patch('playok.calibrate', return_value=(grid, reader)) as calibrate, \
             patch('playok.FixedLayout', return_value=layout), \
             patch('playok.restart_game', return_value=(grid, reader, layout)) as restart, \
             patch('playok.Match') as match, redirect_stdout(io.StringIO()):
            match.return_value.run.side_effect = [GameOver('player #1 wins'), GameOver('player #2 wins')]
            self.assertEqual(run_session(page, engine, options), 0)
        self.assertEqual(calibrate.call_count, 1)
        self.assertEqual(restart.call_count, 1)
        self.assertEqual(engine.new_game.call_count, 2)

    def test_engine_new_game_clears_search_history(self):
        engine = Pikafish(sys.executable)
        engine.evaluation = {'kind': 'cp', 'value': 100, 'depth': 20}
        engine.lines.put('readyok')
        with patch.object(engine, 'send') as send:
            engine.new_game()
        self.assertEqual([call.args[0] for call in send.call_args_list], ['ucinewgame', 'isready'])
        self.assertIsNone(engine.evaluation)


if __name__ == '__main__':
    unittest.main()
