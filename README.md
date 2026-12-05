# Pikafish for PlayOK Xiangqi

This Python command-line app launches Chromium, reads the displayed PlayOK Xiangqi board, and plays one game for the seat you choose. It sends the starting position and the observed move history to a separately installed Pikafish engine over UCI. Use automatic play at a table where your opponent has agreed to play against an engine.

## Install

Install Python 3.10 or newer and download a [Pikafish release](https://github.com/official-pikafish/Pikafish/releases) for your OS and CPU. Extract it and keep the matching NNUE weights next to the executable, or pass their path with `--network`.

From this folder on Linux:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python playok.py --engine /path/to/pikafish --side black
```

On Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe playok.py --engine "C:\Engines\Pikafish\pikafish.exe" --side black
```

On Linux the Pikafish binary must be executable. If Chromium reports missing operating-system libraries, see [Playwright’s browser setup](https://playwright.dev/python/docs/browsers). You can also pass `--chromium /path/to/chromium` to use an installed Chromium.

## Play a game

1. In the Chromium window the app opens, join PlayOK as a guest or log in yourself. Create or join a fresh Xiangqi table and sit in the seat matching `--side`. Use a board theme with visibly different colors for both sides.
2. With the starting pieces visible, press Enter in the terminal. Click the **center** of the top-left corner piece and then the bottom-right corner piece. The calibration overlay catches these clicks. If the board shows the other side at the bottom, pass `--orientation red` or `--orientation black` when running the app.
3. Start the game in PlayOK and press Enter in the terminal again. Leave the browser zoom, board theme, and board orientation fixed for the game. If you play Black, Red can make its first move before this second Enter.
4. The terminal prints moves in ICCS coordinates, for example `h2e2`. Press Ctrl+C to stop. Restart the app and calibrate a fresh starting position for each new game.

`--suggest` prints the engine’s move and waits for you to play. `--movetime 1000` gives Pikafish one second per move. `--idle-seconds 300` waits up to five minutes for a readable opposing move.

If the board flashes while the app reads moves, restart with `--software-rendering` to try disabling Chromium's GPU acceleration.

To check the engine independently of the browser:

```text
python playok.py --engine /path/to/pikafish --fen "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1"
```

## Board reading

The app samples color distributions around all 90 intersections. It starts with the known piece layout, then identifies each move from the two intersections whose occupancy changes. The move history preserves piece identity and gives Pikafish the full position history. The app checks the visible board before sending a move and waits for the expected result after clicking. A restart, takeback, or skipped move can break synchronization and stop the app. It cannot join a game already in progress.

Pikafish is GPL-3.0 and is installed separately. The design uses the same general engine-plus-screen architecture as [yingwang/xiangqi-bot](https://github.com/yingwang/xiangqi-bot), with a PlayOK-specific calibrated board reader.
