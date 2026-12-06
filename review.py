"""Keep move-review snapshots independent of the live player position."""

from board import START, apply_move


class MoveReview:
    def __init__(self):
        self.reset()

    def reset(self):
        self.moves = []
        self.positions = [START]
        self.scores = {}
        self.cursor = None

    def update(self, moves):
        if moves[:len(self.moves)] != self.moves:
            self.reset()
        for index in range(len(self.moves), len(moves)):
            self.positions.append(apply_move(self.positions[-1], moves[index], 'red' if index % 2 == 0 else 'black'))
        self.moves = list(moves)

    @property
    def ply(self):
        return len(self.moves) if self.cursor is None else self.cursor

    @property
    def position(self):
        return self.positions[self.ply]

    @property
    def last_move(self):
        return self.moves[self.ply-1] if self.ply else None

    @property
    def score(self):
        return self.scores.get(self.ply)

    def select(self, ply):
        self.cursor = max(0, min(ply, len(self.moves)))

    def step(self, delta):
        self.select(self.ply + delta)

    def live(self):
        self.cursor = None

    def save_score(self, event):
        ply = event.get('ply', -1)
        if 0 <= ply < len(self.positions) and event.get('position') == self.positions[ply]:
            self.scores[ply] = dict(event)
