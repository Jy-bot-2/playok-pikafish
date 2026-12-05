"""Translate visible board changes into Xiangqi positions and ICCS moves."""

from dataclasses import dataclass
from math import dist

START = "".join([
    "rnbakabnr", ".........", ".c.....c.", "p.p.p.p.p", ".........",
    ".........", "P.P.P.P.P", ".C.....C.", ".........", "RNBAKABNR",
])


def side(piece):
    return "." if piece == "." else ("red" if piece.isupper() else "black")


def colors(position):
    return tuple(map(side, position))


def square_name(index):
    row, column = divmod(index, 9)
    return f"{chr(ord('a') + column)}{9 - row}"


def square_index(name):
    return (9 - int(name[1])) * 9 + ord(name[0]) - ord("a")


def apply_move(position, move, actor):
    origin, target = square_index(move[:2]), square_index(move[2:])
    if origin == target or side(position[origin]) != actor or side(position[target]) == actor:
        raise ValueError(f"Inconsistent {actor} move {move}")
    updated = list(position)
    updated[target], updated[origin] = updated[origin], "."
    return "".join(updated)


def infer_move(position, observed, actor):
    before = colors(position)
    changed = [i for i, (a, b) in enumerate(zip(before, observed, strict=True)) if a != b]
    if len(changed) != 2:
        return None
    for origin, target in (changed, changed[::-1]):
        if before[origin] == actor and observed[origin] == ".":
            if before[target] != actor and observed[target] == actor:
                return square_name(origin) + square_name(target)
    return None


@dataclass(frozen=True)
class Grid:
    left: float
    top: float
    right: float
    bottom: float
    orientation: str

    def point(self, index):
        row, col = divmod(index if self.orientation == "red" else 89 - index, 9)
        return self.left + col * (self.right - self.left) / 8, self.top + row * (self.bottom - self.top) / 9

    def feature(self, image, index):
        x, y = self.point(index)
        step_x = (self.right - self.left) / 8
        step_y = (self.bottom - self.top) / 9
        samples = [
            image.getpixel((round(x + col * step_x / 22), round(y + row * step_y / 22)))
            for row in range(-7, 8) for col in range(-7, 8) if row * row + col * col <= 49
        ]
        # Color percentiles are stable across different glyphs of one side.
        return tuple(
            values[round((len(values) - 1) * q)]
            for channel in zip(*samples)
            for values in (sorted(channel),)
            for q in (0.25, 0.4, 0.55, 0.7, 0.85)
        )


class BoardReader:
    def __init__(self, grid, image):
        self.grid = grid
        self.templates = {".": [], "red": [], "black": []}
        for index, piece in enumerate(START):
            # Skip the central empty ranks, where PlayOK shows its start overlay.
            if piece == "." and 3 <= index // 9 <= 6:
                continue
            self.templates[side(piece)].append(grid.feature(image, index))
        for category, features in self.templates.items():
            for feature in features:
                own = min(dist(feature, item) for item in features if item is not feature)
                other = min(
                    dist(feature, item)
                    for label, samples in self.templates.items() if label != category
                    for item in samples
                )
                if other < 25 or own + 12 >= other:
                    raise ValueError("Calibration could not separate the piece colors and empty squares")
        # PlayOK darkens the vacated square to about 75% of the board color.
        # Include that appearance so a highlighted empty square still reads empty.
        self.templates["."].extend(
            tuple(round(value * 0.75) for value in feature)
            for feature in self.templates["."][:]
        )

    def read(self, image):
        result = []
        for index in range(90):
            feature = self.grid.feature(image, index)
            scores = sorted(
                (min(dist(feature, ref) for ref in templates), label)
                for label, templates in self.templates.items()
            )
            score, label = scores[0]
            if score > 145 or scores[1][0] - score < 12:
                return None
            result.append(label)
        return tuple(result)
