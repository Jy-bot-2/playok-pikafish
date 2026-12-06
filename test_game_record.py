"""Verify DhtmlXQ coordinates and the complete tracked move log."""

import json
import re
import unittest

from board import START, apply_move
from game_record import START_BINIT, build_record, dhtml_move, serialize_record


class GameRecordTests(unittest.TestCase):
    def test_documented_cannon_move_and_initial_layout(self):
        # Dpxq's published example: 炮二平五 is 7747.
        self.assertEqual(dhtml_move('h2e2'), '7747')
        self.assertEqual(dhtml_move('h9g7'), '7062')
        self.assertEqual(len(START_BINIT), 64)
        pieces = 'RNBAKABNRCCPPPPPrnbakabnrccppppp'
        position = ['.'] * 90
        for index, piece in enumerate(pieces):
            x, y = map(int, START_BINIT[index*2:index*2+2])
            position[y*9+x] = piece
        self.assertEqual(''.join(position), START)

    def test_capture_sequence_roundtrips_from_dhtmlxq(self):
        moves = ['a3a4', 'a6a5', 'a4a5']
        record = build_record(moves, started_at='2026-12-06T10:00:00+08:00')
        text = serialize_record(record, 'dhtmlxq')
        encoded = re.search(r'\[DhtmlXQ_movelist\](\d+)\[/DhtmlXQ_movelist\]', text).group(1)
        decoded = []
        for offset in range(0, len(encoded), 4):
            x1, y1, x2, y2 = map(int, encoded[offset:offset+4])
            decoded.append(f'{chr(97+x1)}{9-y1}{chr(97+x2)}{9-y2}')
        self.assertEqual(decoded, moves)
        original, restored = START, START
        for index, (move, converted) in enumerate(zip(moves, decoded)):
            actor = 'red' if index % 2 == 0 else 'black'
            original = apply_move(original, move, actor)
            restored = apply_move(restored, converted, actor)
        self.assertEqual(restored, original)
        self.assertEqual(sum(piece != '.' for piece in restored), 31)

    def test_raw_player_result_is_not_guessed_as_a_color(self):
        record = build_record(['h2e2'], result_text='player #2 wins', game_finished=True)
        self.assertEqual(record['result'], 'unknown')
        self.assertEqual(record['result_text'], 'player #2 wins')
        code = serialize_record(record, 'dhtmlxq')
        self.assertIn('[DhtmlXQ_result]未知[/DhtmlXQ_result]', code)
        self.assertIn('player #2 wins', code)
        self.assertEqual(build_record([], result_text='draw')['result'], 'draw')

    def test_text_json_and_saved_scores(self):
        moves = ['a3a4', 'a6a5', 'a4a5']
        scores = {1: dict(kind='cp', value=125, depth=12), 3: dict(kind='mate', value=-3, depth=16)}
        record = build_record(moves, scores)
        decoded = json.loads(serialize_record(record, 'json'))
        self.assertEqual(decoded['moves'], moves)
        self.assertEqual(decoded['move_count'], 3)
        self.assertEqual(decoded['evaluations'][0]['perspective'], 'red')
        text = serialize_record(record, 'text')
        for move in moves:
            self.assertIn(move, text)
        self.assertIn('Ply 1: Engine evaluation (Red perspective): +1.25', text)
        self.assertIn('[DhtmlXQ_comment3]', serialize_record(record, 'dhtmlxq'))
        self.assertFalse(record['game_finished'])

    def test_invalid_moves_rejected_and_metadata_does_not_add_tags(self):
        for moves in (['j0a1'], ['a3a3'], ['a6a5']):
            with self.assertRaises(ValueError):
                build_record(moves)
        record = build_record(['a3a4'])
        record['title'] = '[DhtmlXQ_movelist]injected[/DhtmlXQ_movelist]'
        self.assertEqual(serialize_record(record, 'dhtmlxq').count('[DhtmlXQ_movelist]'), 1)


if __name__ == '__main__':
    unittest.main()
