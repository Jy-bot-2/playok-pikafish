"""Play one Xiangqi game using the visible PlayOK board and a local UCI engine."""

import argparse
import io
import re
import sys
import time
from urllib.parse import urlsplit

from board import BoardReader, Grid, START, apply_move, colors, infer_move, square_index
from engine import Pikafish

DEFAULT_URL = "https://www.playok.com/en/xiangqi/"
RESULT = re.compile(r"^(?:player #[12] wins|draw|game aborted)(?:\s|$)", re.I)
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


def calibrate(page, orientation):
    points = page.evaluate(BOARD_PICKER)
    if points is None:
        raise ValueError("Calibration canceled")
    grid = Grid(*points[0], *points[1], orientation)
    width = (grid.right - grid.left) / 8
    height = (grid.bottom - grid.top) / 9
    if min(width, height) < 15 or not 0.55 < width / height < 1.8:
        raise ValueError("Invalid board grid. Click the centers of the two corner pieces")
    return grid, BoardReader(grid, screenshot(page, grid))


class Match:
    def __init__(self, page, grid, reader, engine, options):
        self.page = page
        self.grid = grid
        self.reader = reader
        self.engine = engine
        self.options = options
        self.table = page.url
        self.position = START
        self.moves = []
        self.side = options.side
        self.opponent = "red" if self.side == "black" else "black"
        self.actor = "red"

    def check_page(self):
        if self.page.is_closed() or self.page.url != self.table:
            raise RuntimeError("PlayOK table changed or its tab closed")

    def read(self):
        self.check_page()
        if self.moves:
            results = self.page.get_by_text(RESULT)
            for candidate in results.all():
                bounds = candidate.bounding_box(timeout=500)
                if bounds is None:
                    continue
                center_x = bounds["x"] + bounds["width"] / 2
                center_y = bounds["y"] + bounds["height"] / 2
                if self.grid.left < center_x < self.grid.right and self.grid.top < center_y < self.grid.bottom:
                    raise GameOver(candidate.inner_text(timeout=500).splitlines()[0])
        return self.reader.read(screenshot(self.page, self.grid))

    def record(self, move):
        self.position = apply_move(self.position, move, self.actor)
        self.moves.append(move)
        print(f"{len(self.moves):3} {self.actor:5} {move}", flush=True)
        self.actor = "black" if self.actor == "red" else "red"

    def wait_for_board(self, accept, timeout):
        deadline = time.monotonic() + timeout
        previous = None
        while time.monotonic() < deadline:
            observed = self.read()
            if observed is not None and observed == previous and accept(observed):
                return observed
            previous = observed
            time.sleep(0.20)
        return None

    def click(self, move):
        for square in (move[:2], move[2:]):
            self.check_page()
            self.page.mouse.click(*self.grid.point(square_index(square)))

    def run(self):
        while True:
            if self.actor == self.opponent:
                observed = self.wait_for_board(
                    lambda board: infer_move(self.position, board, self.actor) is not None,
                    self.options.idle_seconds,
                )
                if observed is None:
                    print("Stopped waiting for a readable opposing move. Check the PlayOK tab.")
                    return
                self.record(infer_move(self.position, observed, self.actor))
                continue

            if self.wait_for_board(lambda board: board == colors(self.position), 8) is None:
                raise RuntimeError("The visible board does not match the tracked position")
            uci_position = "startpos" + (" moves " + " ".join(self.moves) if self.moves else "")
            move = self.engine.best_move(uci_position, self.options.movetime)
            if move is None:
                print("Pikafish reports no legal move.")
                return
            expected = apply_move(self.position, move, self.actor)
            if self.options.suggest:
                print(f"Pikafish suggests {move}. Play a move in the browser.", flush=True)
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
                8,
            )
            if observed is None:
                raise RuntimeError(f"Could not verify {move}. Check the board or game result.")
            self.record(move)
            if observed != colors(expected):
                self.record(infer_move(self.position, observed, self.actor))


def run_browser(engine, options):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=False, executable_path=options.chromium,
            args=["--disable-gpu"] if options.software_rendering else [],
        )
        page = browser.new_page(viewport={"width": 1280, "height": 850}, device_scale_factor=1)
        try:
            page.goto(options.url, wait_until="domcontentloaded")
            print("Take a seat at a fresh table with the pieces in the starting layout.")
            input("When your seat and the whole board are visible, press Enter to calibrate. ")
            # The sync driver dispatches pending popup and navigation events
            # when it resumes after the blocking terminal prompt.
            page.wait_for_timeout(250)
            tables = [tab for tab in page.context.pages if is_table(tab.url)]
            if len(tables) != 1:
                raise ValueError("Keep exactly one PlayOK Xiangqi table open")
            page = tables[0]
            table = page.url
            grid, reader = calibrate(page, options.orientation or options.side)
            print("Calibration captured. Start the game in PlayOK. Leave browser zoom unchanged.")
            input("Once the game starts, press Enter here. ")
            if page.url != table:
                raise ValueError("The table changed after calibration")
            try:
                Match(page, grid, reader, engine, options).run()
            except GameOver as result:
                print(f"PlayOK result: {result}")
        except Exception as error:
            print(f"Stopped: {error}", file=sys.stderr)
            return 1
        finally:
            if not page.is_closed():
                try:
                    input("Press Enter to close the browser. ")
                except (EOFError, KeyboardInterrupt):
                    pass
            browser.close()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, help="path to the Pikafish executable")
    parser.add_argument("--network", help="optional explicit path to the NNUE network")
    parser.add_argument("--movetime", type=int, default=650, help="engine milliseconds per move")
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
    options = parser.parse_args()
    if options.movetime < 1 or options.idle_seconds < 1:
        parser.error("movetime and idle-seconds must be positive")
    if not options.fen and not is_playok(options.url):
        parser.error("url must be an HTTPS PlayOK Xiangqi page")
    try:
        with Pikafish(options.engine, options.network) as engine:
            if options.fen:
                print(engine.best_move(f"fen {options.fen}", options.movetime) or "(no legal move)")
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
