"""Play one Xiangqi game using the visible PlayOK board and a local UCI engine."""

import argparse
import io
import json
import random
import re
import sys
import time
from dataclasses import replace
from urllib.parse import urlsplit

from board import BoardReader, Grid, START, apply_move, colors, infer_move, square_index
from browser_layout import FixedLayout, detect_grid, fullscreen
from browser_controls import RESULT, click_start, find_result, game_running
from engine import Pikafish
from move_settings import load_search_settings

DEFAULT_URL = "https://www.playok.com/en/xiangqi/"
BOARD_VERIFY_SECONDS = 20
BOARD_PICKER = """
() => new Promise(resolve => {
    const overlay = document.createElement('div');
    Object.assign(overlay.style, {
        position: 'fixed', inset: '0', zIndex: '2147483647',
        cursor: 'crosshair', touchAction: 'none'
    });
    const label = document.createElement('div');
    Object.assign(label.style, {
        position: 'fixed', top: '8px', left: '8px', padding: '10px',
        background: '#222', color: '#fff', font: '16px sans-serif',
        pointerEvents: 'none'
    });
    label.textContent = 'Click the center of the top-left corner piece.';
    overlay.append(label);
    document.documentElement.append(overlay);
    const points = [];
    overlay.addEventListener('pointerdown', event => {
        event.preventDefault();
        event.stopPropagation();
        points.push([event.clientX, event.clientY]);
        if (points.length === 1) {
            label.textContent = 'Click the center of the bottom-right corner piece.';
        }
    });
    overlay.addEventListener('click', event => {
        event.preventDefault();
        event.stopPropagation();
        if (points.length === 2) {
            overlay.remove();
            resolve(points);
        }
    });
    window.addEventListener('keydown', event => {
        if (event.key === 'Escape' && overlay.isConnected) {
            overlay.remove();
            resolve(null);
        }
    });
})
"""


def is_playok(url):
    parts = urlsplit(url)
    return (parts.scheme == "https" and parts.hostname in {"playok.com", "www.playok.com"}
            and re.fullmatch(r"/[a-z]{2}/xiangqi/?", parts.path) is not None)


def is_table(url):
    return is_playok(url) and re.fullmatch(r"\d+", urlsplit(url).fragment) is not None


class GameOver(Exception):
    pass


def notify(options, event, **data):
    if getattr(options, "gui_events", False):
        print("@@PLAYOK " + json.dumps({"event": event, **data}), flush=True)


def prompt(options, stage, message):
    notify(options, "prompt", stage=stage, message=message)
    return input("" if getattr(options, "gui_events", False) else message)


def request_new_game(options):
    answer = prompt(options, 'again', 'Play another game? [y/N] ').strip()
    if answer.lower() in ('', 'n', 'no'):
        return False
    if not getattr(options, 'gui_events', False):
        return answer.lower() in ('y', 'yes')
    choice = json.loads(answer)
    if not isinstance(choice, dict) or choice.get('continue') is not True:
        return False
    if choice.get('side') not in ('red', 'black') or choice.get('orientation') not in ('red', 'black'):
        raise ValueError('Choose a valid playing side and board orientation for the next game')
    options.side, options.orientation = choice['side'], choice['orientation']
    return True


def screenshot(page, grid=None):
    from PIL import Image

    # Repeated captures must not cancel/restart the visible page's animations
    # or change input styles; both can cause flicker in a headed browser.
    data = page.screenshot(
        scale="css", timeout=5_000, animations="allow", caret="initial",
    )
    image = Image.open(io.BytesIO(data)).convert("RGB")
    if grid:
        margin = 0.4 * max((grid.right - grid.left) / 8, (grid.bottom - grid.top) / 9)
        if (grid.left < margin or grid.top < margin or grid.right + margin >= image.width
                or grid.bottom + margin >= image.height):
            raise ValueError("All four board corners must be visible with space for the pieces")
    return image


class CaptureTimeout(Exception):
    pass


class BoardCapture:
    """Share one capture schedule across calibration, polling, and move checks."""

    def __init__(self):
        self.next_capture = 0.0

    def take(self, page, grid=None, deadline=None):
        while True:
            now = time.monotonic()
            if deadline is not None and max(now, self.next_capture) >= deadline:
                raise CaptureTimeout
            remaining = self.next_capture - now
            if remaining <= 0:
                break
            time.sleep(remaining)
        self.next_capture = time.monotonic() + random.uniform(3.5, 4.0)
        return screenshot(page, grid)


def calibrate(page, orientation, capture=None, options=None):
    capture = capture or BoardCapture()
    grid = detect_grid(page, orientation)
    if grid is not None:
        try:
            reader = BoardReader(grid, capture.take(page, grid))
        except ValueError as error:
            print(f"Automatic board setup could not validate the board: {error}", flush=True)
        else:
            print("Board position detected automatically.", flush=True)
            return grid, reader
    if options is not None:
        notify(options, "status", message="Click the top-left piece, then the bottom-right piece in PlayOK.")
    print("Click the centers of the top-left and bottom-right corner pieces.", flush=True)
    points = page.evaluate(BOARD_PICKER)
    if points is None:
        raise ValueError("Calibration canceled")
    grid = Grid(*points[0], *points[1], orientation)
    width = (grid.right - grid.left) / 8
    height = (grid.bottom - grid.top) / 9
    if min(width, height) < 15 or not 0.55 < width / height < 1.8:
        raise ValueError("Invalid board grid. Click the centers of the two corner pieces")
    return grid, BoardReader(grid, capture.take(page, grid))


class Match:
    def __init__(self, page, grid, reader, engine, options, capture=None, layout=None):
        self.page = page
        self.grid = grid
        self.reader = reader
        self.engine = engine
        self.options = options
        self.capture = capture or BoardCapture()
        self.layout = layout
        self.table = page.url
        self.position = START
        self.moves = []
        self.side = options.side
        self.opponent = "red" if self.side == "black" else "black"
        self.actor = "red"
        self.publish()

    def publish(self):
        notify(self.options, "board", position=self.position, moves=list(self.moves),
               actor=self.actor, side=self.side)
        if getattr(self.options, "gui_events", False) and self.engine is not None:
            limits = {'depth': self.options.depth} if getattr(self.options, 'depth', None) is not None else {}
            self.engine.evaluate(self.uci_position(), on_info=self.publish_evaluation, **limits)

    def uci_position(self):
        return "startpos" + (" moves " + " ".join(self.moves) if self.moves else "")

    def publish_evaluation(self, score):
        # Keep the display in Red's perspective, independent of turn or view.
        value = score["value"] if self.actor == "red" else -score["value"]
        notify(self.options, "evaluation", position=self.position, ply=len(self.moves),
               actor=self.actor, kind=score["kind"], value=value, depth=score["depth"])

    def check_page(self):
        if self.page.is_closed() or self.page.url != self.table:
            raise RuntimeError("PlayOK table changed or its tab closed")
        if self.grid is not None:
            result = find_result(self.page, self.grid)
            if result:
                raise GameOver(result)
        if self.layout is not None:
            self.layout.check(self.page)

    def read(self, deadline=None):
        self.check_page()
        image = self.capture.take(self.page, self.grid, deadline)
        self.check_page()
        return self.reader.read(image)

    def record(self, move):
        self.position = apply_move(self.position, move, self.actor)
        self.moves.append(move)
        print(f"{len(self.moves):3} {self.actor:5} {move}", flush=True)
        self.actor = "black" if self.actor == "red" else "red"
        self.publish()

    def wait_for_board(self, accept, timeout):
        deadline = time.monotonic() + timeout
        previous = None
        while time.monotonic() < deadline:
            try:
                observed = self.read(deadline)
            except CaptureTimeout:
                return None
            if observed is not None and observed == previous and accept(observed):
                return observed
            previous = observed
        return None

    def click(self, move):
        for square in (move[:2], move[2:]):
            self.check_page()
            self.page.mouse.click(*self.grid.point(square_index(square)))

    def refresh_movetime(self):
        self.options.movetime, self.options.depth = load_search_settings(
            getattr(self.options, 'settings_file', None), self.options.movetime, getattr(self.options, 'depth', None))
        notify(self.options, 'movetime', milliseconds=self.options.movetime, depth=self.options.depth)

    def run(self):
        while True:
            if self.actor == self.opponent:
                notify(self.options, "status", message=f"Waiting for {self.opponent.title()} to move")
                observed = self.wait_for_board(
                    lambda board: infer_move(self.position, board, self.actor) is not None,
                    self.options.idle_seconds,
                )
                if observed is None:
                    print("Stopped waiting for a readable opposing move. Check the PlayOK tab.")
                    return
                self.record(infer_move(self.position, observed, self.actor))
                continue

            if self.wait_for_board(lambda board: board == colors(self.position), BOARD_VERIFY_SECONDS) is None:
                raise RuntimeError("The visible board does not match the tracked position")
            self.refresh_movetime()
            limits = {'depth': self.options.depth} if self.options.depth is not None else {}
            notify(self.options, "status", message="Pikafish is thinking…")
            if getattr(self.options, "gui_events", False):
                move = self.engine.best_move(self.uci_position(), self.options.movetime,
                                             on_info=self.publish_evaluation, **limits)
            else:
                move = self.engine.best_move(self.uci_position(), self.options.movetime, **limits)
            if move is None:
                raise GameOver(f"{self.actor.title()} has no legal move.")
            expected = apply_move(self.position, move, self.actor)
            if self.options.suggest:
                print(f"Pikafish suggests {move}. Play a move in the browser.", flush=True)
                notify(self.options, "status", message=f"Suggested move: {move}. Play it in PlayOK.")
                observed = self.wait_for_board(
                    lambda board: infer_move(self.position, board, self.actor) is not None,
                    self.options.idle_seconds,
                )
                if observed is None:
                    print("Stopped waiting for a readable move.")
                    return
                self.record(infer_move(self.position, observed, self.actor))
                continue

            if self.read() != colors(self.position):
                raise RuntimeError("The board changed during engine analysis")
            self.click(move)
            # A fast reply can land between the click and the first screenshot.
            observed = self.wait_for_board(
                lambda board: board == colors(expected)
                or infer_move(expected, board, self.opponent) is not None,
                BOARD_VERIFY_SECONDS,
            )
            if observed is None:
                raise RuntimeError(f"Could not verify {move}. Check the board or game result.")
            self.record(move)
            if observed != colors(expected):
                self.record(infer_move(self.position, observed, self.actor))


def restart_game(page, grid, reader, layout, capture, options):
    """Click Start once after consent, then reuse the fixed, validated grid."""
    notify(options, 'status', message='Starting the next game on PlayOK…')
    table = page.url
    fullscreen(page)
    try:
        layout.check(page)
    except RuntimeError:
        return None
    if not click_start(page):
        return None
    notify(options, 'status', message='Start clicked. Waiting for PlayOK and the other player…')
    deadline = time.monotonic() + options.idle_seconds
    while time.monotonic() < deadline:
        if page.is_closed() or page.url != table:
            raise RuntimeError('The PlayOK table closed while starting another game')
        if game_running(page) and find_result(page, grid) is None:
            new_grid = replace(grid, orientation=options.orientation or options.side)
            reader.grid = new_grid
            observed = reader.read(capture.take(page, new_grid))
            if observed == colors(START) or (observed is not None and infer_move(START, observed, 'red') is not None):
                return new_grid, reader, FixedLayout(page, new_grid)
            return None
        page.wait_for_timeout(200)
    return None


def run_session(page, engine, options):
    """Play further games only after an explicit GUI choice, reusing the browser."""
    context = page.context
    capture = BoardCapture()
    game_number = 0
    prepared = None
    while True:
        game_number += 1
        notify(options, 'new_game', number=game_number)
        if prepared is None:
            print("Take a seat at a fresh table with the pieces in the starting layout.")
            prompt(options, "calibrate", "When seated at a fresh table, press Enter to set up the board. ")
            live_pages = [tab for tab in context.pages if not tab.is_closed()]
            if not live_pages:
                raise RuntimeError('The PlayOK browser tabs were closed')
            live_pages[0].wait_for_timeout(250)
            tables = [tab for tab in context.pages if is_table(tab.url)]
            if len(tables) != 1:
                raise ValueError("Keep exactly one PlayOK Xiangqi table open")
            page = tables[0]
            table = page.url
            notify(options, "status", message="Setting up the fullscreen PlayOK board…")
            fullscreen(page)
            grid, reader = calibrate(page, options.orientation or options.side, capture, options)
            layout = FixedLayout(page, grid)
            print("Board position fixed. Start the game in PlayOK. Leave browser zoom unchanged.")
            prompt(options, "start", "Once the game starts, press Enter here. ")
            if page.url != table:
                raise ValueError("The table changed after calibration")
        else:
            grid, reader, layout = prepared
            prepared = None
        options.movetime, options.depth = load_search_settings(
            getattr(options, 'settings_file', None), options.movetime, getattr(options, 'depth', None))
        engine.new_game()
        try:
            Match(page, grid, reader, engine, options, capture=capture, layout=layout).run()
        except GameOver as result:
            print(f"PlayOK result: {result}", flush=True)
            notify(options, "result", message=str(result))
            if getattr(options, 'gui_events', False) and request_new_game(options):
                prepared = restart_game(page, grid, reader, layout, capture, options)
                if prepared is None:
                    notify(options, 'status', message='Automatic restart was not ready. Set up a fresh board to continue.')
                continue
        break
    return 0


def run_browser(engine, options):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        arguments = ["--start-fullscreen"]
        if options.software_rendering:
            arguments.append("--disable-gpu")
        browser = playwright.chromium.launch(
            headless=False, executable_path=options.chromium,
            args=arguments,
        )
        page = browser.new_page(no_viewport=True)
        try:
            notify(options, "status", message="Opening PlayOK…")
            page.goto(options.url, wait_until="domcontentloaded")
            return run_session(page, engine, options)
        except Exception as error:
            print(f"Stopped: {error}", file=sys.stderr)
            notify(options, "error", message=str(error))
            return 1
        finally:
            if not page.is_closed() and not getattr(options, "gui_events", False):
                try:
                    input("Press Enter to close the browser. ")
                except (EOFError, KeyboardInterrupt):
                    pass
            browser.close()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", help="path to the Pikafish executable")
    parser.add_argument("--gui", action="store_true", help="open the live game dashboard")
    parser.add_argument("--gui-events", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--settings-file", help=argparse.SUPPRESS)
    parser.add_argument("--network", help="optional explicit path to the NNUE network")
    parser.add_argument("--depth", type=int, help="maximum engine search depth (default: time-limited automatic depth)")
    parser.add_argument(
        "--movetime", type=int, default=3500,
        help="milliseconds per move (default: 3500; must be greater than 1200)",
    )
    parser.add_argument("--fen", help="print one suggestion for a FEN and exit without a browser")
    parser.add_argument("--side", choices=["red", "black"], default="black")
    parser.add_argument("--orientation", choices=["red", "black"], help="color nearest the viewer")
    parser.add_argument("--chromium", help="optional path to an installed Chromium executable")
    parser.add_argument(
        "--software-rendering", action="store_true",
        help="disable GPU acceleration to troubleshoot board flicker during capture",
    )
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--suggest", action="store_true", help="print suggestions for manual play")
    parser.add_argument("--idle-seconds", type=int, default=180)
    options = parser.parse_args(argv)
    if options.gui:
        if options.fen:
            parser.error("--gui cannot be combined with --fen")
        from gui import launch
        return launch(options)
    if not options.engine:
        parser.error("--engine is required unless --gui is used")
    if options.movetime <= 1200:
        parser.error("movetime must be greater than 1200 milliseconds")
    if options.depth is not None and options.depth < 1:
        parser.error("depth must be a positive integer")
    if options.idle_seconds < 1:
        parser.error("idle-seconds must be positive")
    if not options.fen and not is_playok(options.url):
        parser.error("url must be an HTTPS PlayOK Xiangqi page")
    try:
        with Pikafish(options.engine, options.network) as engine:
            if options.fen:
                print(engine.best_move(f"fen {options.fen}", options.movetime, depth=options.depth) or "(no legal move)")
            else:
                return run_browser(engine, options)
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        print(f"Stopped: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
