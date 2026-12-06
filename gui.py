"""Desktop dashboard for the PlayOK player; the browser runs in a child process."""

import json
from datetime import datetime
import os
from pathlib import Path
import queue
import signal
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from board import START, square_index
from move_settings import parse_depth, save_movetime, seconds_to_milliseconds
from review import MoveReview
from game_record import build_record, serialize_record

ROOT = Path(__file__).resolve().parent
PIECES = dict(zip("RNBAKCP", "車馬相仕帥炮兵")) | dict(zip("rnbakcp", "車馬象士將砲卒"))


def chinese_font(root):
    available = set(tkfont.families(root))
    for name in ("Noto Serif CJK TC", "Noto Sans CJK SC", "Microsoft YaHei", "PingFang TC",
                 "WenQuanYi Micro Hei", "Droid Sans Fallback"):
        if name in available:
            return name
    return "TkDefaultFont"


def find_engine():
    for directory in (ROOT.parent / ".local" / "opt", Path.home() / ".local" / "opt"):
        for candidate in sorted(directory.glob("pikafish*/Pikafish*"), reverse=True):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return ""


def limits_label(milliseconds, depth):
    return f"{milliseconds / 1000:g} s · depth {depth if depth is not None else 'auto'}"


class GameWindow:
    def __init__(self, root, options):
        self.root, self.options = root, options
        self.process = None
        self.settings_directory = None
        self.settings_path = None
        self.events = queue.Queue()
        self.position, self.moves = START, []
        self.review = MoveReview()
        self.game_finished = False
        self.playing_side = options.side
        self.record_started_at = datetime.now().astimezone().isoformat(timespec='seconds')
        self.record_result = None
        self.stage = None
        self.stopping = self.closing = self.terminal_status = False
        self.finishing = False
        self.last_result = "Game finished."
        self.force_stop_job = None
        self.engine = tk.StringVar(value=options.engine or find_engine())
        self.side = tk.StringVar(value=options.side)
        self.orientation = tk.StringVar(value=options.orientation or options.side)
        self.seconds = tk.StringVar(value=f"{options.movetime / 1000:g}")
        self.depth = tk.StringVar(value=str(getattr(options, 'depth', None) or 0))
        self.time_note = tk.StringVar(value=limits_label(options.movetime, getattr(options, 'depth', None)))
        self.suggest = tk.BooleanVar(value=options.suggest)
        self.software = tk.BooleanVar(value=options.software_rendering)
        self.status = tk.StringVar(value="Ready. Open PlayOK to begin a new game.")
        self.turn = tk.StringVar(value="Red moves first")
        self.counter = tk.StringVar(value="0 moves")
        self.score = tk.StringVar(value="—")
        self.score_detail = tk.StringVar(value="Start tracking to evaluate the position")
        self.review_note = tk.StringVar(value='Live position')
        self.piece_font = chinese_font(root)
        self.flipped = options.side == "black"
        root.title("Pikafish · Live Xiangqi")
        root.geometry("1120x850")
        root.minsize(950, 740)
        root.configure(background="#edf1f5")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.build()
        self.update_review()
        self.poll_job = root.after(80, self.poll)

    def build(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background="#edf1f5")
        style.configure("TLabel", background="#edf1f5", foreground="#203044")
        style.configure("Title.TLabel", font=("DejaVu Sans", 21, "bold"))
        style.configure("TButton", padding=(12, 7))
        style.configure("Treeview", rowheight=26, font=("DejaVu Sans", 10))
        frame = ttk.Frame(self.root, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Pikafish / Live Xiangqi", style="Title.TLabel").pack(anchor="w")
        ttk.Label(frame, text="Watch the tracked game and control the PlayOK player.").pack(anchor="w", pady=(3, 12))

        config = ttk.Frame(frame)
        config.pack(fill="x")
        config.columnconfigure(1, weight=1)
        ttk.Label(config, text="Pikafish engine").grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.engine_entry = ttk.Entry(config, textvariable=self.engine)
        self.engine_entry.grid(row=0, column=1, sticky="ew")
        self.browse_button = ttk.Button(config, text="Browse…", command=self.browse)
        self.browse_button.grid(row=0, column=2, padx=(8, 0))
        settings = ttk.Frame(frame)
        settings.pack(fill="x", pady=10)
        self.settings_widgets = [self.engine_entry, self.browse_button]
        self.seat_widgets = []
        for label, variable in (("Play as", self.side), ("PlayOK bottom", self.orientation)):
            ttk.Label(settings, text=label).pack(side="left", padx=(0, 6))
            widget = ttk.Combobox(settings, textvariable=variable, values=("red", "black"), state="readonly", width=7)
            widget.pack(side="left", padx=(0, 16))
            self.settings_widgets.append(widget)
            self.seat_widgets.append(widget)
        for label, variable in (("Suggestions only", self.suggest), ("Software rendering", self.software)):
            widget = ttk.Checkbutton(settings, text=label, variable=variable)
            widget.pack(side="left", padx=(0, 12))
            self.settings_widgets.append(widget)

        timing = ttk.Frame(frame)
        timing.pack(fill="x", pady=(0, 10))
        ttk.Label(timing, text="Seconds / move").pack(side="left", padx=(0, 6))
        self.time_entry = ttk.Spinbox(timing, from_=1.3, to=600, increment=0.1, textvariable=self.seconds, width=7)
        self.time_entry.pack(side="left", padx=(0, 8))
        ttk.Label(timing, text="Depth (0 = auto)").pack(side="left", padx=(6, 6))
        self.depth_entry = ttk.Spinbox(timing, from_=0, to=128, increment=1, textvariable=self.depth, width=5)
        self.depth_entry.pack(side="left", padx=(0, 8))
        self.apply_time_button = ttk.Button(timing, text="Apply settings", command=self.apply_move_time)
        self.apply_time_button.pack(side="left")
        ttk.Label(timing, textvariable=self.time_note).pack(side="left", padx=12)

        controls = ttk.Frame(frame)
        controls.pack(fill="x", pady=(0, 10))
        self.open_button = ttk.Button(controls, text="Open PlayOK", command=self.start)
        self.open_button.pack(side="left")
        self.next_button = ttk.Button(controls, text="Set up board", command=self.advance, state="disabled")
        self.next_button.pack(side="left", padx=8)
        self.stop_button = ttk.Button(controls, text="Stop", command=self.stop, state="disabled")
        self.stop_button.pack(side="left")
        ttk.Button(controls, text="Flip viewer", command=self.flip).pack(side="right")
        self.export_button = ttk.Menubutton(controls, text='Export record')
        self.export_button.pack(side='right', padx=8)
        export_menu = tk.Menu(self.export_button, tearoff=False)
        for label, format_name in (('Save Dpxq / DhtmlXQ…', 'dhtmlxq'), ('Save moves log…', 'text'), ('Save JSON record…', 'json')):
            export_menu.add_command(label=label, command=lambda format_name=format_name: self.export_record(format_name))
        export_menu.add_separator()
        export_menu.add_command(label='Copy Dpxq code', command=self.copy_record)
        self.export_button.configure(menu=export_menu)
        ttk.Label(frame, textvariable=self.status, wraplength=1020, font=("DejaVu Sans", 11, "bold")).pack(anchor="w", pady=(0, 10))

        body = ttk.Frame(frame)
        body.pack(fill="both", expand=True)
        board_panel = ttk.Frame(body)
        board_panel.pack(side='left', fill='both', expand=True, padx=(0, 16))
        self.canvas = tk.Canvas(board_panel, background="#f4d8a4", highlightthickness=0, width=570, height=540, takefocus=True)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda event: self.draw())
        self.canvas.bind('<Button-1>', lambda event: self.canvas.focus_set())
        self.canvas.bind('<Left>', lambda event: self.review_action('back'))
        self.canvas.bind('<Right>', lambda event: self.review_action('next'))
        navigation = ttk.Frame(board_panel)
        navigation.pack(fill='x', pady=(6, 0))
        self.review_buttons = {}
        for action, label in (('first', 'First'), ('back', 'Back'), ('next', 'Next'), ('last', 'Last'), ('live', 'Live')):
            button = ttk.Button(navigation, text=label, command=lambda action=action: self.review_action(action))
            button.pack(side='left', padx=(0, 4))
            self.review_buttons[action] = button
        ttk.Label(board_panel, textvariable=self.review_note).pack(anchor='w', pady=(4, 0))
        sidebar = ttk.Frame(body, width=300)
        sidebar.pack(side="right", fill="y")
        ttk.Label(sidebar, textvariable=self.turn, font=("DejaVu Sans", 13, "bold")).pack(anchor="w")
        ttk.Label(sidebar, textvariable=self.counter).pack(anchor="w", pady=(3, 10))
        ttk.Label(sidebar, text="Position score", font=("DejaVu Sans", 10, "bold")).pack(anchor="w")
        ttk.Label(sidebar, textvariable=self.score, font=("DejaVu Sans", 25, "bold")).pack(anchor="w")
        ttk.Label(sidebar, textvariable=self.score_detail, wraplength=285).pack(anchor="w")
        ttk.Label(sidebar, text="+ favors Red · − favors Black", font=("DejaVu Sans", 9)).pack(anchor="w", pady=(3, 12))
        history = ttk.Frame(sidebar)
        history.pack(fill="both", expand=True)
        self.history = ttk.Treeview(history, columns=("ply", "side", "move"), show="headings", height=10)
        for key, label, width in (("ply", "#", 42), ("side", "Side", 75), ("move", "Move", 100)):
            self.history.heading(key, text=label)
            self.history.column(key, width=width, anchor="center")
        scroll = ttk.Scrollbar(history, command=self.history.yview)
        self.history.configure(yscrollcommand=scroll.set)
        self.history.pack(side="left", fill="both", expand=True)
        self.history.bind('<<TreeviewSelect>>', self.review_selection)
        scroll.pack(side="right", fill="y")
        ttk.Label(sidebar, text="Game log", font=("DejaVu Sans", 10, "bold")).pack(anchor="w", pady=(12, 4))
        self.log = tk.Text(sidebar, width=36, height=8, wrap="word", state="disabled", background="#17283b", foreground="#e6eef5", relief="flat", padx=8, pady=8)
        self.log.pack(fill="x")
        ttk.Label(frame, text="紅方：帥 仕 相 馬 車 炮 兵       黑方：將 士 象 馬 車 砲 卒", font=(self.piece_font, 11)).pack(pady=(10, 0))

    def browse(self):
        filename = filedialog.askopenfilename(title="Choose the Pikafish executable")
        if filename:
            self.engine.set(filename)

    def write_log(self, line):
        self.log.configure(state="normal")
        self.log.insert("end", line.rstrip() + "\n")
        if int(self.log.index("end-1c").split('.')[0]) > 500:
            self.log.delete("1.0", "2.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def start(self):
        if self.process is not None:
            return
        try:
            engine = Path(self.engine.get()).expanduser().resolve(strict=True)
            if not engine.is_file():
                raise ValueError("Choose the Pikafish executable file.")
            milliseconds = seconds_to_milliseconds(self.seconds.get())
            depth = parse_depth(self.depth.get())
        except (ValueError, OSError, OverflowError) as error:
            messagebox.showerror("Check settings", str(error))
            return
        command = [sys.executable, "-u", str(ROOT / "playok.py"), "--gui-events",
                   "--engine", str(engine), "--side", self.side.get(),
                   "--orientation", self.orientation.get(), "--movetime", str(milliseconds),
                   "--url", self.options.url, "--idle-seconds", str(self.options.idle_seconds)]
        for flag, value in (("--network", self.options.network), ("--chromium", self.options.chromium)):
            if value:
                command.extend([flag, value])
        if self.suggest.get():
            command.append("--suggest")
        if self.software.get():
            command.append("--software-rendering")
        if depth is not None:
            command.extend(['--depth', str(depth)])
        try:
            self.settings_directory = tempfile.TemporaryDirectory(prefix="playok-settings-")
            self.settings_path = Path(self.settings_directory.name) / 'settings.json'
            save_movetime(self.settings_path, milliseconds, depth)
            command.extend(['--settings-file', str(self.settings_path)])
            self.process = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                            errors="replace", bufsize=1, start_new_session=os.name != "nt")
        except OSError as error:
            self.cleanup_settings()
            messagebox.showerror("Could not start", str(error))
            return
        self.options.movetime = milliseconds
        self.options.depth = depth
        self.time_note.set(limits_label(milliseconds, depth))
        self.stage = None
        self.stopping = self.terminal_status = False
        self.finishing = False
        self.reset_game()
        self.status.set("Starting Pikafish and opening PlayOK…")
        self.open_button.configure(state="disabled")
        self.stop_button.configure(text="Stop", state="normal")
        for widget in self.settings_widgets:
            widget.configure(state="disabled")
        self.draw()
        threading.Thread(target=self.read_output, args=(self.process,), daemon=True).start()

    def reset_game(self):
        self.position, self.moves = START, []
        self.review.reset()
        self.game_finished = False
        self.record_started_at = datetime.now().astimezone().isoformat(timespec='seconds')
        self.record_result = None
        self.playing_side = self.side.get()
        self.terminal_status = False
        self.flipped = self.side.get() == 'black'
        self.history.delete(*self.history.get_children())
        self.turn.set('Red moves first')
        self.counter.set('0 moves')
        self.score.set('—')
        self.score_detail.set('Start tracking to evaluate the position')
        self.update_review()

    def current_record(self):
        if not self.moves and not self.game_finished:
            messagebox.showinfo('Export record', 'No moves have been recorded yet.')
            return None
        return build_record(self.moves, self.review.scores, playing_side=self.playing_side,
                            result_text=self.record_result, started_at=self.record_started_at,
                            game_finished=self.game_finished)

    def export_record(self, format_name):
        try:
            record = self.current_record()
            if record is None:
                return
            extension = '.json' if format_name == 'json' else '.txt'
            suffix = '-dhtmlxq' if format_name == 'dhtmlxq' else '-moves' if format_name == 'text' else '-record'
            filename = filedialog.asksaveasfilename(
                title='Save game record', defaultextension=extension,
                initialfile=datetime.now().astimezone().strftime('playok-%Y%m%d-%H%M%S') + suffix + extension,
                filetypes=[('JSON record' if format_name == 'json' else 'Text record', '*' + extension), ('All files', '*')])
            if filename:
                Path(filename).write_text(serialize_record(record, format_name), encoding='utf-8')
                self.write_log(f'Saved {record["move_count"]} tracked moves to {filename}')
        except (ValueError, OSError) as error:
            messagebox.showerror('Could not export record', str(error))

    def copy_record(self):
        try:
            record = self.current_record()
            if record is None:
                return
            self.root.clipboard_clear()
            self.root.clipboard_append(serialize_record(record, 'dhtmlxq'))
            self.write_log(f'Copied Dpxq code for {record["move_count"]} tracked moves. Paste it into the Dpxq converter.')
        except (ValueError, tk.TclError) as error:
            messagebox.showerror('Could not copy record', str(error))

    def review_action(self, action):
        if action == 'live':
            self.review.live()
        elif action == 'first':
            self.review.select(0)
        elif action == 'last':
            self.review.select(len(self.moves))
        else:
            self.review.step(-1 if action == 'back' else 1)
        selection = self.history.selection()
        if selection:
            self.history.selection_remove(*selection)
        if self.review.cursor is not None and self.review.ply:
            item = self.history.get_children()[self.review.ply-1]
            self.history.selection_set(item)
            self.history.see(item)
        self.update_review()

    def review_selection(self, event=None):
        selection = self.history.selection()
        if selection:
            ply = int(self.history.item(selection[0], 'values')[0])
            if self.review.cursor != ply:
                self.review.select(ply)
                self.update_review()

    def update_review(self):
        ply, total = self.review.ply, len(self.moves)
        reviewing = self.review.cursor is not None
        self.review_note.set(f'Reviewing move {ply} of {total} · live play continues independently' if reviewing and self.process and not self.game_finished
                             else f'Reviewing move {ply} of {total}' if reviewing else f'Live position · {total} moves')
        actor = 'Red' if ply % 2 == 0 else 'Black'
        self.turn.set('Game finished' if self.game_finished and not reviewing else f'{"Review · " if reviewing else ""}{actor} to move')
        self.counter.set(f'{total} moves · Playing {self.playing_side.title()}')
        if self.review.score is not None:
            self.show_score(self.review.score)
        else:
            self.score.set('—' if reviewing or not self.moves else '…')
            self.score_detail.set('No saved evaluation for this position' if reviewing else 'Evaluating this position…')
        for action, disabled in (('first', ply == 0), ('back', ply == 0), ('next', ply == total), ('last', ply == total), ('live', not reviewing)):
            self.review_buttons[action].configure(state='disabled' if disabled else 'normal')
        self.draw()

    def show_score(self, event):
        value = event['value']
        if event['kind'] == 'mate':
            winner = ('Red' if event['actor'] == 'black' else 'Black') if value == 0 else ('Red' if value > 0 else 'Black')
            self.score.set('Mate' if value == 0 else f"{'+' if value > 0 else '−'}M{abs(value)}")
            detail = f'{winner} wins' if value == 0 else f'{winner} has a forced win'
        else:
            self.score.set(f'{value / 100:+.2f}')
            detail = 'Balanced' if value == 0 else f'{"Red" if value > 0 else "Black"} advantage'
        self.score_detail.set(f"{detail} · depth {event['depth']}")

    def apply_move_time(self):
        if self.stopping and self.process:
            return
        try:
            milliseconds = seconds_to_milliseconds(self.seconds.get())
            depth = parse_depth(self.depth.get())
            if self.process and self.settings_path:
                save_movetime(self.settings_path, milliseconds, depth)
        except (ValueError, OSError) as error:
            messagebox.showerror("Check search settings", str(error))
            return
        self.options.movetime = milliseconds
        self.options.depth = depth
        label = limits_label(milliseconds, depth)
        self.time_note.set(f"Next engine move: {label}" if self.process else label)
        self.write_log(f"Search settings: {label}. Applies to the next engine move.")

    def cleanup_settings(self):
        if self.settings_directory is not None:
            self.settings_directory.cleanup()
        self.settings_directory = self.settings_path = None

    def read_output(self, process):
        for line in process.stdout:
            if line.startswith("@@PLAYOK "):
                try:
                    self.events.put(json.loads(line[len("@@PLAYOK "):]))
                    continue
                except json.JSONDecodeError:
                    pass
            self.events.put({"event": "log", "message": line})
        code = process.wait()
        process.stdout.close()
        self.events.put({"event": "exit", "code": code})

    def advance(self):
        if not self.process or not self.stage or self.stopping:
            return
        stage, self.stage = self.stage, None
        self.next_button.configure(state="disabled")
        try:
            answer = json.dumps({'continue': True, 'side': self.side.get(), 'orientation': self.orientation.get()}) if stage == 'again' else ''
            self.process.stdin.write(answer + "\n")
            self.process.stdin.flush()
            if stage == 'again':
                self.stop_button.configure(text='Stop')
                for widget in self.seat_widgets:
                    widget.configure(state='disabled')
                self.status.set('Requesting the next game using the PlayOK Start button…')
            else:
                self.status.set("Setting up the fullscreen PlayOK board…" if stage == "calibrate" else "Reading the game…")
        except (OSError, ValueError):
            self.status.set("The player has stopped. Check the game log.")

    def stop(self):
        if not self.process or self.stopping:
            return
        if self.stage == 'again':
            try:
                self.process.stdin.write('no\n')
                self.process.stdin.flush()
            except (OSError, ValueError):
                pass
            else:
                self.finishing = self.stopping = True
                self.stage = None
                self.status.set('Finishing the session and closing its browser…')
                self.next_button.configure(state='disabled')
                self.stop_button.configure(state='disabled')
                self.apply_time_button.configure(state='disabled')
                self.force_stop_job = self.root.after(10000, self.force_stop)
                return
        self.stopping = True
        self.status.set("Stopping the player and closing its browser…")
        self.next_button.configure(state="disabled")
        self.stop_button.configure(state="disabled")
        self.apply_time_button.configure(state="disabled")
        if self.process.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"], capture_output=True)
                else:
                    self.process.send_signal(signal.SIGINT)
            except ProcessLookupError:
                pass
        self.force_stop_job = self.root.after(10000, self.force_stop)

    def force_stop(self):
        self.force_stop_job = None
        if self.process and self.process.poll() is None:
            if os.name == "nt":
                self.process.kill()
            else:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def handle(self, event):
        kind = event.get("event")
        if kind == 'new_game':
            self.reset_game()
            self.stop_button.configure(text='Stop')
            self.write_log(f"Preparing game {event['number']}.")
        elif kind == "board":
            self.position, self.moves = event["position"], event["moves"]
            self.review.update(self.moves)
            self.playing_side = event['side']
            for index in range(len(self.history.get_children()), len(self.moves)):
                item = self.history.insert("", "end", values=(index + 1, "Red" if index % 2 == 0 else "Black", self.moves[index]))
                if self.review.cursor is None:
                    self.history.see(item)
            self.update_review()
        elif kind == "evaluation":
            self.review.save_score(event)
            if event.get('ply') == self.review.ply and self.review.score is not None:
                self.show_score(self.review.score)
        elif kind == "movetime":
            current = (event['milliseconds'], event.get('depth'))
            configured = (self.options.movetime, getattr(self.options, 'depth', None))
            self.time_note.set(f"Using {limits_label(*current)}" if current == configured
                               else f"Current: {limits_label(*current)} · next: {limits_label(*configured)}")
        elif kind == "prompt":
            if not self.stopping:
                self.stage = event["stage"]
                if self.stage == 'again':
                    self.next_button.configure(text='New game', state='normal')
                    self.stop_button.configure(text='Finish session', state='normal')
                    for widget in self.seat_widgets:
                        widget.configure(state='readonly')
                    self.status.set(f'{self.last_result} Choose New game or Finish session.')
                else:
                    self.next_button.configure(text="Set up board" if self.stage == "calibrate" else "Start tracking", state="normal")
                    self.status.set("Take a seat at a fresh PlayOK table, then click Set up board." if self.stage == "calibrate" else "Start the game in PlayOK, then click Start tracking.")
        elif kind in ("status", "error", "result"):
            if not self.stopping:
                self.status.set(event["message"])
            if kind in ("error", "result"):
                self.terminal_status = True
                self.write_log(event["message"])
            if kind == 'result':
                self.last_result = event['message']
                self.record_result = event['message']
                self.game_finished = True
                self.update_review()
        elif kind == "log":
            self.write_log(event["message"])
        elif kind == "exit":
            if self.force_stop_job:
                self.root.after_cancel(self.force_stop_job)
                self.force_stop_job = None
            if self.process and self.process.stdin:
                try:
                    self.process.stdin.close()
                except OSError:
                    pass
            self.process, self.stage = None, None
            self.cleanup_settings()
            if self.finishing:
                self.status.set('Session finished. Open PlayOK to begin again.')
            elif self.stopping:
                self.status.set("Stopped. Open PlayOK to begin a new game.")
            elif not self.terminal_status:
                self.status.set("Game finished." if event["code"] == 0 else "Player stopped. Check the game log.")
            self.next_button.configure(state="disabled")
            self.stop_button.configure(text='Stop', state="disabled")
            self.open_button.configure(state="normal")
            self.apply_time_button.configure(state="normal")
            for widget in self.settings_widgets:
                widget.configure(state="readonly" if isinstance(widget, ttk.Combobox) else "normal")
            if self.closing:
                self.destroy()

    def poll(self):
        self.poll_job = None
        try:
            while True:
                self.handle(self.events.get_nowait())
                if self.closing and self.process is None:
                    return
        except queue.Empty:
            pass
        if self.root.winfo_exists():
            self.poll_job = self.root.after(80, self.poll)

    def flip(self):
        self.flipped = not self.flipped
        self.draw()

    def draw(self):
        canvas = self.canvas
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        step = min((width - 70) / 8, (height - 70) / 9)
        if step <= 0:
            return
        left, top = (width - 8*step)/2, (height - 9*step)/2

        def point(index):
            row, col = divmod(89-index if self.flipped else index, 9)
            return left + col*step, top + row*step

        ink = "#80512e"
        for row in range(10):
            y = top + row*step
            canvas.create_line(left, y, left + 8*step, y, fill=ink)
        for col in range(9):
            x = left + col*step
            if col in (0, 8):
                canvas.create_line(x, top, x, top + 9*step, fill=ink)
            else:
                for first, last in ((0, 4), (5, 9)):
                    canvas.create_line(x, top + first*step, x, top + last*step, fill=ink)
        for row in (0, 7):
            canvas.create_line(left+3*step, top+row*step, left+5*step, top+(row+2)*step, fill=ink)
            canvas.create_line(left+5*step, top+row*step, left+3*step, top+(row+2)*step, fill=ink)
        canvas.create_text(width/2, top+4.5*step, text="楚 河         漢 界", fill=ink, font=(self.piece_font, max(10, int(step*.26))))
        for col in range(9):
            file = chr(ord('i')-col) if self.flipped else chr(ord('a')+col)
            canvas.create_text(left+col*step, top+9*step+22, text=file, fill=ink)
        for row in range(10):
            canvas.create_text(left-22, top+row*step, text=str(row if self.flipped else 9-row), fill=ink)
        if self.review.last_move:
            for square in (self.review.last_move[:2], self.review.last_move[2:]):
                x, y = point(square_index(square))
                r = step*.46
                canvas.create_rectangle(x-r, y-r, x+r, y+r, outline="#d79513", width=3, fill="#f5c86c")
        # Negative font sizes are pixels, so desktop DPI cannot enlarge the
        # glyphs beyond their pieces. Account for the chosen CJK font's metrics.
        pixel_size = max(6, int(step*.5))
        self.piece_label_font = tkfont.Font(root=self.root, family=self.piece_font, size=-pixel_size, weight="bold")
        while pixel_size > 6:
            extent = max(self.piece_label_font.metrics('linespace'),
                         *(self.piece_label_font.measure(char) for char in set(PIECES.values())))
            if extent + 4 <= step*.68:
                break
            pixel_size -= 1
            self.piece_label_font.configure(size=-pixel_size)
        for index, piece in enumerate(self.review.position):
            if piece == '.':
                continue
            x, y = point(index)
            radius = step*.38
            color = "#ba3530" if piece.isupper() else "#25364a"
            canvas.create_oval(x-radius+2, y-radius+3, x+radius+2, y+radius+3, fill="#c09a62", outline="")
            canvas.create_oval(x-radius, y-radius, x+radius, y+radius, fill="#fff0cc", outline=color, width=2, tags=("piece-body",))
            canvas.create_text(x, y, text=PIECES[piece], fill=color, font=self.piece_label_font, tags=("piece-label",))

    def close(self):
        self.closing = True
        if self.process:
            self.stop()
        else:
            self.destroy()

    def destroy(self):
        if self.poll_job is not None:
            self.root.after_cancel(self.poll_job)
            self.poll_job = None
        self.cleanup_settings()
        self.root.destroy()


def launch(options):
    root = tk.Tk()
    GameWindow(root, options)
    root.mainloop()
    return 0


if __name__ == "__main__":
    from playok import main
    sys.exit(main(["--gui", *sys.argv[1:]]))
