"""GUI integration checks. Requires Tk and a desktop or virtual X display."""

from argparse import Namespace
from pathlib import Path
import subprocess
import sys
import time
import tkinter as tk
import tempfile
import unittest
from unittest.mock import patch

from board import START, apply_move
from gui import GameWindow


class GameWindowTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        options = Namespace(engine=sys.executable, side="black", orientation="red", movetime=3500,
                            suggest=False, software_rendering=False, network=None, chromium=None,
                            url="https://www.playok.com/en/xiangqi/", idle_seconds=180)
        self.window = GameWindow(self.root, options)
        self.root.update()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        if self.window.process:
            self.window.stop()
            self.until(lambda: self.window.process is None)
        self.window.destroy()

    def until(self, condition, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.root.update()
            if condition():
                return
            time.sleep(.02)
        self.fail("Timed out waiting for GUI state")

    def test_player_prompts_board_updates_and_stop(self):
        # Use the real event producer and pipes, without contacting PlayOK.
        worker = '''
from argparse import Namespace
from types import SimpleNamespace
import sys
import time
from playok import Match, prompt
options = Namespace(gui_events=True, side="black", movetime=3500, settings_file=sys.argv[1])
try:
    prompt(options, "calibrate", "calibrate")
    prompt(options, "start", "start")
    match = Match(SimpleNamespace(url="test-table"), None, None, None, options)
    match.record("a3a4")
    while True:
        match.refresh_movetime()
        time.sleep(.1)
except KeyboardInterrupt:
    pass
'''
        real_popen = subprocess.Popen
        commands = []

        def spawn(command, **kwargs):
            commands.append(command)
            settings_path = command[command.index('--settings-file') + 1]
            return real_popen([sys.executable, '-u', '-c', worker, settings_path], **kwargs)

        with patch('gui.subprocess.Popen', side_effect=spawn):
            self.window.start()
        self.assertIn('--gui-events', commands[0])
        self.assertEqual(commands[0][commands[0].index('--movetime')+1], '3500')
        settings_path = Path(commands[0][commands[0].index('--settings-file')+1])
        self.until(lambda: self.window.stage == 'calibrate')
        self.window.advance()
        self.until(lambda: self.window.stage == 'start')
        self.window.advance()
        self.until(lambda: self.window.moves == ['a3a4'])
        self.assertEqual(self.window.position, apply_move(START, 'a3a4', 'red'))
        self.assertEqual(self.window.turn.get(), 'Black to move')
        self.assertEqual(len(self.window.history.get_children()), 1)
        before = self.window.position
        with patch.object(self.window.canvas, 'winfo_width', return_value=570), patch.object(self.window.canvas, 'winfo_height', return_value=540):
            self.window.draw()
            self.assertGreater(len(self.window.canvas.find_all()), 90)
            self.window.flip()
        self.assertEqual(self.window.position, before)
        self.assertEqual(str(self.window.time_entry['state']), 'normal')
        self.window.seconds.set('6')
        self.window.depth.set('12')
        self.window.apply_move_time()
        self.until(lambda: self.window.time_note.get() == 'Using 6 s · depth 12')
        self.window.stop()
        self.until(lambda: self.window.process is None)
        self.assertEqual(str(self.window.open_button['state']), 'normal')
        self.assertEqual(self.window.position, before)
        self.assertFalse(settings_path.exists())

    def test_error_survives_exit(self):
        self.window.handle({'event': 'error', 'message': 'Calibration failed'})
        self.window.handle({'event': 'exit', 'code': 1})
        self.assertEqual(self.window.status.get(), 'Calibration failed')

    def test_export_all_moves_while_reviewing_an_earlier_position(self):
        moves, position = [], START
        for index, move in enumerate(['a3a4', 'a6a5', 'a4a5']):
            moves.append(move)
            position = apply_move(position, move, 'red' if index % 2 == 0 else 'black')
            self.window.handle(dict(event='board', position=position, moves=list(moves), actor='black' if len(moves) % 2 else 'red', side='black'))
        self.window.handle(dict(event='result', message='player #1 wins'))
        self.window.review_action('first')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'game.txt'
            with patch('gui.filedialog.asksaveasfilename', return_value=str(path)):
                self.window.export_record('dhtmlxq')
            text = path.read_text(encoding='utf-8')
            self.assertIn('[DhtmlXQ_movelist]060503040504[/DhtmlXQ_movelist]', text)
            self.assertIn('player #1 wins', text)
        self.assertEqual(self.window.review.ply, 0)
        self.assertEqual(self.window.position, position)
        with patch.object(self.root, 'clipboard_clear'), patch.object(self.root, 'clipboard_append') as clipboard:
            self.window.copy_record()
            self.assertIn('[DhtmlXQ_movelist]060503040504[/DhtmlXQ_movelist]', clipboard.call_args.args[0])
        self.window.reset_game()
        self.assertIsNone(self.window.record_result)

    def test_empty_record_and_cancelled_export(self):
        with patch('gui.messagebox.showinfo') as info, patch('gui.filedialog.asksaveasfilename') as dialog:
            self.window.export_record('text')
            info.assert_called_once()
            dialog.assert_not_called()

    def test_review_moves_without_rewinding_live_game(self):
        moves, position = [], START
        for index, move in enumerate(['a3a4', 'a6a5']):
            moves.append(move)
            position = apply_move(position, move, 'red' if index % 2 == 0 else 'black')
            self.window.handle(dict(event='board', position=position, moves=list(moves), actor='red' if len(moves) % 2 == 0 else 'black', side='black'))
        self.window.review_action('back')
        previous = apply_move(START, 'a3a4', 'red')
        self.assertEqual(self.window.review.position, previous)
        self.assertEqual(self.window.position, position)
        moves.append('a4a5')
        position = apply_move(position, 'a4a5', 'red')
        self.window.handle(dict(event='board', position=position, moves=list(moves), actor='black', side='black'))
        self.assertEqual(self.window.review.position, previous)
        self.assertEqual(self.window.position, position)
        self.window.review_action('first')
        self.assertEqual(self.window.review.position, START)
        self.window.review_action('live')
        self.assertEqual(self.window.review.position, position)
        self.window.handle(dict(event='result', message='player #1 wins'))
        self.window.review_action('back')
        self.assertEqual(self.window.review.ply, 2)
        self.assertIn('Review', self.window.turn.get())

    def test_choose_next_game_then_finish_session(self):
        worker = '''
from argparse import Namespace
from types import SimpleNamespace
import sys
from playok import Match, notify, prompt, request_new_game
options = Namespace(gui_events=True, side="black", orientation="red", movetime=3500)
for number in (1, 2):
    notify(options, "new_game", number=number)
    prompt(options, "calibrate", "calibrate")
    prompt(options, "start", "start")
    match = Match(SimpleNamespace(url="test-table"), None, None, None, options)
    match.record("a3a4")
    notify(options, "result", message="player #1 wins" if number == 1 else "player #2 wins")
    if not request_new_game(options): break
'''
        real_popen = subprocess.Popen
        with patch('gui.subprocess.Popen', side_effect=lambda command, **kwargs: real_popen([sys.executable, '-u', '-c', worker], **kwargs)):
            self.window.start()
        process = self.window.process
        self.until(lambda: self.window.stage == 'calibrate')
        self.window.advance()
        self.until(lambda: self.window.stage == 'start')
        self.window.advance()
        self.until(lambda: self.window.stage == 'again')
        self.assertIsNone(process.poll())
        self.assertEqual(self.window.next_button['text'], 'New game')
        self.assertEqual(self.window.stop_button['text'], 'Finish session')
        self.assertEqual(len(self.window.history.get_children()), 1)
        self.window.side.set('red')
        self.window.orientation.set('black')
        self.window.advance()
        self.until(lambda: self.window.stage == 'calibrate')
        self.assertIs(self.window.process, process)
        self.assertEqual(self.window.position, START)
        self.assertEqual(self.window.moves, [])
        self.assertEqual(self.window.history.get_children(), ())
        self.assertEqual(self.window.score.get(), '—')
        self.window.advance()
        self.until(lambda: self.window.stage == 'start')
        self.window.advance()
        self.until(lambda: self.window.stage == 'again')
        self.assertIn('Playing Red', self.window.counter.get())
        final_position = self.window.position
        self.window.stop()  # Finish session sends a graceful no response.
        self.until(lambda: self.window.process is None)
        self.assertEqual(process.returncode, 0)
        self.assertEqual(self.window.position, final_position)
        self.assertIn('Session finished', self.window.status.get())

    def test_chinese_piece_labels_and_current_score(self):
        with patch.object(self.window.canvas, 'winfo_width', return_value=570), patch.object(self.window.canvas, 'winfo_height', return_value=540):
            self.window.draw()
        labels = [self.window.canvas.itemcget(item, 'text') for item in self.window.canvas.find_withtag('piece-label')]
        self.assertEqual(len(labels), 32)
        self.assertTrue({'帥', '將', '仕', '士', '相', '象', '兵', '卒'} <= set(labels))
        for label, body in zip(self.window.canvas.find_withtag('piece-label'), self.window.canvas.find_withtag('piece-body')):
            left, top, right, bottom = self.window.canvas.bbox(label)
            x1, y1, x2, y2 = self.window.canvas.coords(body)
            self.assertGreaterEqual(left, x1)
            self.assertGreaterEqual(top, y1)
            self.assertLessEqual(right, x2)
            self.assertLessEqual(bottom, y2)
        score = dict(event='evaluation', position=START, ply=0, actor='red', kind='cp', value=-125, depth=18)
        self.window.handle(score)
        self.assertEqual(self.window.score.get(), '-1.25')
        self.assertIn('Black advantage', self.window.score_detail.get())
        self.window.flip()
        self.assertEqual(self.window.score.get(), '-1.25')
        position = apply_move(START, 'a3a4', 'red')
        self.window.handle(dict(event='board', position=position, moves=['a3a4'], actor='black', side='black'))
        self.window.handle(score)  # A stale result must not label a new position.
        self.assertEqual(self.window.score.get(), '…')
        self.window.handle(dict(event='evaluation', position=position, ply=1, actor='black', kind='mate', value=3, depth=20))
        self.assertEqual(self.window.score.get(), '+M3')
        self.assertIn('Red has a forced win', self.window.score_detail.get())

    def test_rejects_short_move_time(self):
        self.window.seconds.set('1.2')
        with patch('gui.messagebox.showerror') as error, patch('gui.subprocess.Popen') as spawn:
            self.window.start()
            error.assert_called_once()
            spawn.assert_not_called()
        with patch('gui.messagebox.showerror') as error:
            self.window.apply_move_time()
            error.assert_called_once()
        self.assertEqual(self.window.options.movetime, 3500)

    def test_rejects_invalid_depth(self):
        self.window.depth.set('-1')
        with patch('gui.messagebox.showerror') as error, patch('gui.subprocess.Popen') as spawn:
            self.window.start()
            error.assert_called_once()
            spawn.assert_not_called()


if __name__ == '__main__':
    unittest.main()
