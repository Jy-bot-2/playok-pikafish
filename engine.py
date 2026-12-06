"""Small UCI client for an independently installed Pikafish executable."""

import queue
import re
import subprocess
import threading
import time
from pathlib import Path
from move_settings import validate_depth

MOVE = re.compile(r"[a-i][0-9][a-i][0-9]\Z")


def parse_evaluation(line):
    """Read an exact principal-line score, from the root side's perspective."""
    tokens = line.split()
    if not tokens or tokens[0] != "info" or "string" in tokens:
        return None
    if "lowerbound" in tokens or "upperbound" in tokens:
        return None
    try:
        if "multipv" in tokens and int(tokens[tokens.index("multipv") + 1]) != 1:
            return None
        index = tokens.index("score")
        kind, value = tokens[index + 1], int(tokens[index + 2])
        depth = int(tokens[tokens.index("depth") + 1])
        if kind in ("cp", "mate"):
            return dict(kind=kind, value=value, depth=depth)
    except (ValueError, IndexError):
        pass
    return None


class Pikafish:
    def __init__(self, executable, network=None):
        self.executable = Path(executable).expanduser().resolve(strict=True)
        self.network = Path(network).expanduser().resolve(strict=True) if network else None
        self.lines = queue.Queue()
        self.process = None
        self.evaluation = None

    def __enter__(self):
        self.process = subprocess.Popen(
            [str(self.executable)], cwd=self.executable.parent,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            encoding="utf-8", errors="replace", bufsize=1,
        )
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self.send("uci")
            self.wait_for("uciok", 15)
            if self.network:
                self.send(f"setoption name EvalFile value {self.network}")
            self.send("isready")
            self.wait_for("readyok", 30)
        except BaseException:
            self.__exit__()
            raise
        return self

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(line.strip())
        self.lines.put(None)

    def new_game(self):
        self.send('ucinewgame')
        self.send('isready')
        self.wait_for('readyok', 30)
        self.evaluation = None

    def send(self, command):
        if "\n" in command or "\r" in command:
            raise ValueError("UCI commands must fit on one line")
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()

    def wait_for(self, keyword, timeout, on_line=None):
        deadline = time.monotonic() + timeout
        last_line = ""
        while True:
            try:
                line = self.lines.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                raise RuntimeError(f"Pikafish timed out waiting for {keyword}. {last_line}") from None
            if line is None:
                raise RuntimeError(f"Pikafish exited before {keyword}. {last_line}")
            if on_line is not None:
                on_line(line)
            if line == keyword or line.startswith(keyword + " "):
                return line
            if line:
                last_line = line

    def _search(self, position, milliseconds, on_info=None, depth=None):
        validate_depth(depth)
        self.evaluation = None

        def observe(line):
            score = parse_evaluation(line)
            if score is not None:
                self.evaluation = score
                if on_info is not None:
                    on_info(dict(score))

        self.send(f"position {position}")
        command = f"go movetime {milliseconds}"
        if depth is not None:
            command += f" depth {depth}"
        self.send(command)
        response = self.wait_for("bestmove", milliseconds / 1000 + 12, on_line=observe).split()
        if len(response) < 2:
            raise RuntimeError("Pikafish returned an empty bestmove response")
        move = response[1]
        if move in {"(none)", "0000", "none"}:
            return None
        if not MOVE.fullmatch(move):
            raise RuntimeError(f"Unexpected Pikafish move {move!r}")
        return move

    def evaluate(self, position, milliseconds=250, on_info=None, depth=None):
        self._search(position, milliseconds, on_info, depth=depth)
        return self.evaluation

    def best_move(self, position, milliseconds, on_info=None, depth=None):
        ready_at = time.monotonic() + milliseconds / 1000
        move = self._search(position, milliseconds, on_info, depth=depth)
        if move is None:
            return None
        # Forced moves can return early; still wait the configured move time.
        while (remaining := ready_at - time.monotonic()) > 0:
            time.sleep(remaining)
        return move

    def __exit__(self, *_):
        if self.process.poll() is None:
            try:
                self.send("quit")
                self.process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                self.process.kill()
                self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()
