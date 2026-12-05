"""Small UCI client for an independently installed Pikafish executable."""

import queue
import re
import subprocess
import threading
import time
from pathlib import Path

MOVE = re.compile(r"[a-i][0-9][a-i][0-9]\Z")


class Pikafish:
    def __init__(self, executable, network=None):
        self.executable = Path(executable).expanduser().resolve(strict=True)
        self.network = Path(network).expanduser().resolve(strict=True) if network else None
        self.lines = queue.Queue()
        self.process = None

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

    def send(self, command):
        if "\n" in command or "\r" in command:
            raise ValueError("UCI commands must fit on one line")
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()

    def wait_for(self, keyword, timeout):
        deadline = time.monotonic() + timeout
        last_line = ""
        while True:
            try:
                line = self.lines.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                raise RuntimeError(f"Pikafish timed out waiting for {keyword}. {last_line}") from None
            if line is None:
                raise RuntimeError(f"Pikafish exited before {keyword}. {last_line}")
            if line == keyword or line.startswith(keyword + " "):
                return line
            if line:
                last_line = line

    def best_move(self, position, milliseconds):
        self.send(f"position {position}")
        self.send(f"go movetime {milliseconds}")
        response = self.wait_for("bestmove", milliseconds / 1000 + 12).split()
        if len(response) < 2:
            raise RuntimeError("Pikafish returned an empty bestmove response")
        move = response[1]
        if move in {"(none)", "0000", "none"}:
            return None
        if not MOVE.fullmatch(move):
            raise RuntimeError(f"Unexpected Pikafish move {move!r}")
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
