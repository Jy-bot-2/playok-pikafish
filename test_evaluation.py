"""Check UCI score handling and the perspective sent to the viewer."""

from argparse import Namespace
from contextlib import redirect_stdout
import io
import json
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from engine import Pikafish, parse_evaluation
from playok import Match


class EvaluationTests(unittest.TestCase):
    def test_exact_principal_scores_only(self):
        self.assertEqual(parse_evaluation('info depth 18 multipv 1 score cp -125 nodes 12'),
                         dict(kind='cp', value=-125, depth=18))
        self.assertEqual(parse_evaluation('info depth 9 score mate -3 pv a0a1'),
                         dict(kind='mate', value=-3, depth=9))
        for line in ('info depth 18 score cp 90 lowerbound', 'info depth 18 multipv 2 score cp 90',
                     'info string depth 18 score cp 90', 'info depth 1 score cp bad'):
            self.assertIsNone(parse_evaluation(line))

    def test_search_stream_and_mate(self):
        engine = Pikafish(sys.executable)
        seen = []
        for line in ('info depth 8 score cp 42', 'info depth 9 score cp 60 lowerbound', 'bestmove a0a1'):
            engine.lines.put(line)
        with patch.object(engine, 'send') as send:
            result = engine.evaluate('startpos', milliseconds=1, on_info=seen.append)
        self.assertEqual(result, dict(kind='cp', value=42, depth=8))
        self.assertEqual(seen, [result])
        self.assertEqual(send.call_args_list[-1].args, ('go movetime 1',))
        for line in ('info depth 0 score mate 0', 'bestmove (none)'):
            engine.lines.put(line)
        with patch.object(engine, 'send'):
            self.assertEqual(engine.evaluate('startpos', milliseconds=1), dict(kind='mate', value=0, depth=0))

    def test_early_move_still_waits(self):
        engine = Pikafish(sys.executable)
        with patch.object(engine, '_search', return_value='a0a1'), \
             patch('engine.time.monotonic', side_effect=[10, 10.2, 13.5]), \
             patch('engine.time.sleep') as sleep:
            self.assertEqual(engine.best_move('startpos', 3500), 'a0a1')
        self.assertAlmostEqual(sleep.call_args.args[0], 3.3)

    def test_depth_and_time_are_both_sent(self):
        engine = Pikafish(sys.executable)
        for line in ('info depth 4 score cp 20', 'bestmove a0a1'):
            engine.lines.put(line)
        with patch.object(engine, 'send') as send:
            self.assertEqual(engine.evaluate('startpos', 250, depth=4)['depth'], 4)
        self.assertEqual(send.call_args_list[-1].args, ('go movetime 250 depth 4',))
        with patch.object(engine, 'send') as send, self.assertRaises(ValueError):
            engine.evaluate('startpos', depth=0)
        send.assert_not_called()

    def test_red_perspective_follows_current_position(self):
        class Evaluator:
            def evaluate(self, position, on_info):
                on_info(dict(kind='cp', value=60, depth=10))

        output = io.StringIO()
        with redirect_stdout(output):
            match = Match(SimpleNamespace(url='test-table'), None, None, Evaluator(), Namespace(gui_events=True, side='black'))
            match.record('a3a4')
        scores = [json.loads(line[len('@@PLAYOK '):]) for line in output.getvalue().splitlines()
                  if line.startswith('@@PLAYOK ') and '"event": "evaluation"' in line]
        self.assertEqual([score['value'] for score in scores], [60, -60])
        self.assertEqual([score['ply'] for score in scores], [0, 1])
        self.assertEqual(scores[-1]['position'], match.position)


if __name__ == '__main__':
    unittest.main()
