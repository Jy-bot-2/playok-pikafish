"""Browser checks for fullscreen board setup and stable coordinates."""

from types import SimpleNamespace
from urllib.parse import quote
import unittest
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

from board import START
from browser_controls import click_start, find_result
from browser_layout import FixedLayout, detect_grid, fullscreen
from playok import BOARD_PICKER, calibrate, restart_game, screenshot


class BrowserLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.page = self.browser.new_page(viewport={'width': 1280, 'height': 850})
        self.addCleanup(self.page.close)
        pieces = []
        for index, piece in enumerate(START):
            if piece == '.':
                continue
            row, col = divmod(index, 9)
            color = '#c82020' if piece.isupper() else '#202020'
            svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><circle cx="20" cy="20" r="16" fill="{color}"/></svg>'
            pieces.append(f'<img id="p{index}" src="data:image/svg+xml,{quote(svg)}" style="position:absolute;left:{col*40}px;top:{row*40}px;width:40px;height:40px">')
        self.page.set_content('<div class="bcont" style="position:absolute;left:50px;top:50px;width:360px;height:400px;background:#e8b060">' + ''.join(pieces) + '</div>')
        self.page.wait_for_function("[...document.images].every(i => i.complete && i.naturalWidth)")

    def test_auto_calibration_uses_starting_piece_centers(self):
        with patch.object(self.page, 'evaluate', wraps=self.page.evaluate) as evaluate:
            grid, reader = calibrate(self.page, 'red')
        self.assertEqual((grid.left, grid.top, grid.right, grid.bottom), (70, 70, 390, 430))
        self.assertIs(reader.grid, grid)
        self.assertFalse(any(call.args[0] == BOARD_PICKER for call in evaluate.call_args_list))
        self.assertEqual(detect_grid(self.page, 'black').orientation, 'black')

    def test_missing_or_overlapping_pieces_require_manual_setup(self):
        self.page.locator('#p54').evaluate('(image) => image.style.left = "80px"')
        self.assertIsNone(detect_grid(self.page, 'red'))

    def test_layout_changes_are_detected(self):
        grid = detect_grid(self.page, 'red')
        layout = FixedLayout(self.page, grid)
        layout.check(self.page)
        self.page.locator('.bcont').evaluate('(board) => board.style.left = "60px"')
        with self.assertRaisesRegex(RuntimeError, 'layout changed'):
            layout.check(self.page)

    def test_resize_is_detected(self):
        layout = FixedLayout(self.page, detect_grid(self.page, 'red'))
        self.page.set_viewport_size({'width': 1024, 'height': 768})
        with self.assertRaisesRegex(RuntimeError, 'layout changed'):
            layout.check(self.page)

    def test_fullscreen_protocol(self):
        fullscreen(self.page)
        session = self.page.context.new_cdp_session(self.page)
        try:
            window = session.send('Browser.getWindowForTarget')
            self.assertEqual(window['bounds']['windowState'], 'fullscreen')
        finally:
            session.detach()

    def test_result_labels_outside_grid_and_hidden_old_results(self):
        grid = detect_grid(self.page, 'red')
        for winner in (1, 2):
            self.page.evaluate('''winner => {
                document.querySelector('#status')?.remove();
                const status = document.createElement('div');
                status.id = 'status'; status.className = 'tstatlabl';
                status.style = 'position:absolute;left:700px;top:20px';
                status.innerHTML = 'player&nbsp;#' + winner + ' wins<br>start again';
                document.body.append(status);
            }''', winner)
            self.assertEqual(find_result(self.page, grid), f'player #{winner} wins')
        self.page.locator('#status').evaluate('(status) => status.style.display = "none"')
        self.assertIsNone(find_result(self.page, grid))

    def test_restart_clicks_start_once_and_reuses_fixed_board(self):
        grid, reader = calibrate(self.page, 'red')
        layout = FixedLayout(self.page, grid)
        self.page.evaluate('''() => {
            window.startClicks = 0;
            document.body.classList.add('tstatact');
            const overlay = document.createElement('div'); overlay.className = 'tsinbo';
            overlay.style = 'position:absolute;left:160px;top:220px';
            overlay.innerHTML = '<div class="tstatlabl">player #1 wins</div><div class="tstatstrl"><button>start</button></div>';
            overlay.querySelector('button').onclick = () => {
                window.startClicks++; overlay.style.display='none'; document.body.classList.remove('tstatact');
            };
            document.body.append(overlay);
        }''')
        capture = SimpleNamespace(take=lambda page, grid: screenshot(page, grid))
        options = SimpleNamespace(gui_events=False, side='black', orientation='red', idle_seconds=2)
        prepared = restart_game(self.page, grid, reader, layout, capture, options)
        self.assertIsNotNone(prepared)
        self.assertEqual(self.page.evaluate('window.startClicks'), 1)
        self.assertEqual(prepared[0], grid)
        self.assertIs(prepared[1], reader)

    def test_missing_start_button_does_not_click_a_guessed_point(self):
        self.assertFalse(click_start(self.page))


class CalibrationFallbackTests(unittest.TestCase):
    def test_manual_fallback_when_geometry_is_unavailable(self):
        points = [[70, 70], [390, 430]]
        page = Mock()
        page.evaluate.side_effect = [None, points]
        reader = object()
        with patch('playok.BoardReader', return_value=reader):
            grid, actual = calibrate(page, 'red', SimpleNamespace(take=lambda *args: object()))
        self.assertIs(actual, reader)
        self.assertEqual(grid.left, 70)
        self.assertEqual(page.evaluate.call_args.args[0], BOARD_PICKER)

    def test_failed_color_validation_falls_back_to_corner_picker(self):
        points = [[70, 70], [390, 430]]
        page = Mock()
        page.evaluate.side_effect = [points, points]
        reader = object()
        with patch('playok.BoardReader', side_effect=[ValueError('unreadable board'), reader]):
            _, actual = calibrate(page, 'red', SimpleNamespace(take=lambda *args: object()))
        self.assertIs(actual, reader)
        self.assertEqual(page.evaluate.call_args.args[0], BOARD_PICKER)


if __name__ == '__main__':
    unittest.main()
