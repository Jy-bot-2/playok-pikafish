"""Check replay navigation without changing the live move sequence."""

import unittest

from board import START, apply_move
from review import MoveReview


class ReviewTests(unittest.TestCase):
    def test_back_forward_and_capture(self):
        review = MoveReview()
        review.update(['a3a4', 'a6a5', 'a4a5'])
        self.assertEqual(sum(piece != '.' for piece in review.position), 31)
        review.step(-1)
        self.assertEqual(review.ply, 2)
        self.assertEqual(sum(piece != '.' for piece in review.position), 32)
        review.select(0)
        self.assertEqual(review.position, START)
        self.assertIsNone(review.last_move)
        review.step(1)
        self.assertEqual(review.position, apply_move(START, 'a3a4', 'red'))
        self.assertEqual(review.last_move, 'a3a4')

    def test_incoming_moves_do_not_move_review_cursor(self):
        review = MoveReview()
        review.update(['a3a4'])
        review.select(0)
        review.update(['a3a4', 'a6a5'])
        self.assertEqual(review.position, START)
        self.assertEqual(len(review.moves), 2)
        review.live()
        self.assertEqual(review.ply, 2)
        self.assertEqual(review.position, review.positions[-1])

    def test_scores_belong_to_their_positions(self):
        review = MoveReview()
        review.update(['a3a4'])
        initial = dict(ply=0, position=START, kind='cp', value=20, depth=10)
        current = dict(ply=1, position=review.position, kind='cp', value=-40, depth=12)
        review.save_score(initial)
        review.save_score(current)
        self.assertEqual(review.score, current)
        review.select(0)
        self.assertEqual(review.score, initial)
        review.save_score(dict(ply=0, position=review.positions[1], value=900))
        self.assertEqual(review.score, initial)
        review.reset()
        self.assertEqual(review.position, START)
        self.assertIsNone(review.score)


if __name__ == '__main__':
    unittest.main()
