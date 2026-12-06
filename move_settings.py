"""Validate search limits and exchange live settings with the player process."""

import json
from pathlib import Path


def validate_movetime(milliseconds):
    if type(milliseconds) is not int or milliseconds <= 1200:
        raise ValueError("Move time must be greater than 1.2 seconds.")
    return milliseconds


def seconds_to_milliseconds(seconds):
    try:
        milliseconds = round(float(seconds) * 1000)
    except (ValueError, OverflowError):
        raise ValueError("Enter a finite number of seconds greater than 1.2.") from None
    return validate_movetime(milliseconds)


def validate_depth(depth):
    if depth is not None and (type(depth) is not int or depth < 1):
        raise ValueError("Depth must be a positive integer, or 0 for automatic depth in the GUI.")
    return depth


def parse_depth(value):
    try:
        depth = int(value)
    except (ValueError, TypeError):
        raise ValueError("Depth must be a whole number; use 0 for automatic depth.") from None
    return validate_depth(None if depth == 0 else depth)


def save_movetime(path, milliseconds, depth=None):
    validate_movetime(milliseconds)
    validate_depth(depth)
    path = Path(path)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps({'movetime': milliseconds, 'depth': depth}), encoding='utf-8')
    temporary.replace(path)


def load_movetime(path, fallback):
    return load_search_settings(path, fallback)[0]


def load_search_settings(path, fallback_time, fallback_depth=None):
    if not path:
        return fallback_time, fallback_depth
    settings = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(settings, dict):
        raise ValueError("Invalid move-time settings")
    return validate_movetime(settings.get('movetime')), validate_depth(settings.get('depth', fallback_depth))
