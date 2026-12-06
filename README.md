# Pikafish for PlayOK Xiangqi

**Open source · [GPL-3.0](LICENSE)**

This Python app provides a desktop GUI for playing and reviewing PlayOK Xiangqi games with Pikafish. It launches Chromium, reads the displayed board, and sends the starting position and observed move history to a separately installed Pikafish engine over UCI. Command-line mode is also available. Use automatic play at a table where your opponent has agreed to play against an engine.

## Launch the GUI

After installing the dependencies below, open a terminal in this project folder, activate your Python environment, and run:

```sh
python playok.py --gui
```

Select the Pikafish executable with **Browse**, then click **Open PlayOK**. The GUI includes a Chinese-character board, live evaluation, move-time and depth settings, move review, and a choice to start another game when the current game finishes. See [Desktop GUI](#desktop-gui) for the full steps.

## Install

Install Python 3.10 or newer and download a [Pikafish release](https://github.com/official-pikafish/Pikafish/releases) for your OS and CPU. Extract it and keep the matching NNUE weights next to the executable, or pass their path with `--network`.

From this folder on Linux:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python playok.py --gui
```

On Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe playok.py --gui
```

On Linux the Pikafish binary must be executable. If Chromium reports missing operating-system libraries, see [Playwright’s browser setup](https://playwright.dev/python/docs/browsers). You can also pass `--chromium /path/to/chromium` to use an installed Chromium.

## Play a game

### Desktop GUI

Launch the dashboard from the project folder:

```sh
python playok.py --gui
```

The dashboard shows a live board, highlighted last move, move history, and game log. PlayOK opens fullscreen by default and fills the browser window. The engine path is detected from a local installation when possible; otherwise use **Browse** to select it. No `--engine` argument is needed when launching the GUI. Tkinter is required (on Ubuntu, install `python3-tk` if it is missing). Run the GUI on a desktop session; on this cloud machine, view it through the desktop dashboard.

Pieces use Chinese characters, with a Chinese-capable font selected automatically. **Position score** shows the engine's evaluation for the displayed position: positive favors Red, negative favors Black, and `+M3` means Red has a forced win in the engine's reported mate distance. Numeric scores are the engine's `cp` value divided by 100, not win percentages. The score uses Red's perspective even when the viewer is flipped. Each new position gets a short evaluation, followed by deeper updates while Pikafish thinks; the panel shows the search depth and clears stale scores when a move arrives. The default move time is 3.5 seconds, and custom values must exceed 1.2 seconds.

1. Set **Play as**, **PlayOK bottom** (the color at the bottom of the browser board), and **Seconds / move**. The default remains 3.5 seconds.
2. Click **Open PlayOK**, then log in and take a seat at a fresh table in the browser.
3. Click **Set up board** in the GUI. The table window is put into fullscreen, and the app detects the starting grid automatically. If detection or color validation fails, follow the prompts to click the centers of the top-left and bottom-right corner pieces in PlayOK.
4. Start the game in PlayOK and click **Start tracking** in the GUI. The dashboard updates after each observed move.
5. **Stop** closes the player and its browser. The last tracked position and history remain visible. **Flip viewer** rotates only the dashboard board.

The visible PlayOK status text **player #1 wins** or **player #2 wins** ends the game, including when that label is above or beside the board. Hidden labels and chat history are ignored. Draws and aborted games also end tracking. The browser stays open and the GUI offers **New game** and **Finish session**.

**New game** clicks PlayOK's visible Start button once, waits for the game and opponent to be ready, then resumes tracking with the validated fullscreen board coordinates and color templates. It checks that the board is back at the starting position (or Red has made its first move). No repeat corner selection or Start tracking click is needed on this path. If the Start button or fixed layout is unavailable, the GUI falls back to manual board setup. You can change **Play as** and **PlayOK bottom** before choosing the next game if colors have swapped. Each new game clears move history, displayed evaluations, and Pikafish's previous game history. **Finish session** closes the browser and engine while leaving the last tracked board and history visible in the GUI.

### Review moves

Use **First**, **Back**, **Next**, and **Last** below the board to step through the current game's recorded positions, or click a move in the history list. **Live** returns to the latest tracked position. Reviewing changes only the GUI view: live play and tracking continue independently, and incoming moves do not move the review cursor. The last-move highlight and any saved evaluation follow the reviewed position. You can also review after a game ends or after finishing the session. Choosing a new game resets this game's review history.

### Export game records / 棋谱导出

Click **Export record** in the GUI and choose:

- **Save Dpxq / DhtmlXQ…** — save a UTF-8 text file containing `[DhtmlXQ]` code for the [Dpxq record converter and dynamic board](https://www.dpxq.com/hldcg/dhtmlxq/). The file includes the standard starting position, the move sequence, and saved evaluations as move comments. Use **Copy Dpxq code** to copy the same record for pasting into Dpxq tools.
- **Save moves log…** — save a readable text log with numbered rounds, Red and Black moves in ICCS notation, the result banner, and saved evaluations.
- **Save JSON record…** — save structured moves, the starting FEN, timestamps, result text, and Red-perspective evaluations for other software.

Exports contain the full tracked move list at the time you export, even if the viewer is reviewing an earlier move. You can export during play or after the game finishes. Save the record **before choosing New game**, which resets the current game's history. No record is uploaded automatically.

Only moves verified by the tracker are included; an unverified final move may be absent if the result banner appears before it can be read. The export keeps the original `player #1 wins` or `player #2 wins` message and leaves the color-based outcome unknown unless established; player numbers are not assumed to mean Red or Black. The DhtmlXQ coordinates and tags follow [Dpxq's published format](https://www.dpxq.com/hldcg/dhtmlxq/dhtmlxq_show.htm).

### Engine search settings

Set **Seconds / move** and **Depth**, then click **Apply settings** to change the search limits, including during a game. Depth `0` uses automatic depth, limited by time; a positive depth sets a maximum search depth. Pikafish stops searching when either the depth or time limit is reached, so it may not reach the chosen depth in the available time. The app still waits the configured move time before playing an early engine reply. A running search keeps its original settings; changes apply to the next engine move. Move time must be greater than 1.2 seconds. The screenshot interval remains 3.5–4 seconds independently of these settings.

In command-line mode, add `--depth 18` to cap search at depth 18. Omit `--depth` to let the time limit determine the depth. For example: `python playok.py --engine /path/to/pikafish --movetime 5000 --depth 18 --side black`. These limits use Pikafish's [UCI search commands](https://github.com/official-pikafish/Pikafish/wiki/UCI-%26-Commands#go).

The dashboard displays the app's tracked position without taking additional screenshots. Keep PlayOK open for login, calibration, and playing the actual game. The engine and browser run separately so the dashboard stays responsive during analysis. The command-line mode below is still available.

### Command line

1. In the Chromium window the app opens, join PlayOK as a guest or log in yourself. Create or join a fresh Xiangqi table and sit in the seat matching `--side`. Use a board theme with visibly different colors for both sides.
2. With the starting pieces visible, press Enter in the terminal. The app makes the table fullscreen and detects the starting grid automatically. If prompted, click the **center** of the top-left corner piece and then the bottom-right corner piece; the calibration overlay catches these clicks. If the board shows the other side at the bottom, pass `--orientation red` or `--orientation black` when running the app.
3. Start the game in PlayOK and press Enter in the terminal again. Leave the browser zoom, board theme, and board orientation fixed for the game. If you play Black, Red can make its first move before this second Enter.
4. The terminal prints moves in ICCS coordinates, for example `h2e2`. Press Ctrl+C to stop. Restart the app and set up a fresh starting position for each new game.

The detected board coordinates remain fixed for that game. Keep the browser fullscreen, with the same zoom and board orientation. The app checks the viewport and board placement before reading or clicking and stops if the layout changes. Board geometry is detected anew for each game, so a different screen size does not reuse stale coordinates. Automatic setup only locates the board; move reading still uses the existing screenshot reader.

`--suggest` prints the engine’s move and waits for you to play. Each engine move waits at least 3.5 seconds by default, including when the engine returns a forced move early. Use `--movetime 5000` for five seconds per move; values must be greater than 1200 milliseconds. `--idle-seconds 300` waits up to five minutes for a readable opposing move.

If the board flashes while the app reads moves, restart with `--software-rendering` to try disabling Chromium's GPU acceleration.

Screenshots are spaced by a randomly chosen interval of 3.5–4 seconds, shared across calibration, board polling, and the check before clicking a move. Engine analysis or a slow capture can lengthen the interval. Move verification allows 20 seconds and still requires two separately captured, matching boards. The GUI updates when a move is confirmed; engine move time remains a separate setting.

To check the engine independently of the browser:

```text
python playok.py --engine /path/to/pikafish --fen "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1"
```

## Board reading

The app samples color distributions around all 90 intersections. It starts with the known piece layout, then identifies each move from the two intersections whose occupancy changes. The move history preserves piece identity and gives Pikafish the full position history. The app checks the visible board before sending a move and waits for the expected result after clicking. A restart, takeback, or skipped move can break synchronization and stop the app. It cannot join a game already in progress.

Pikafish is GPL-3.0 and is installed separately. The design uses the same general engine-plus-screen architecture as [yingwang/xiangqi-bot](https://github.com/yingwang/xiangqi-bot), with a PlayOK-specific calibrated board reader.

## License

This app is open source under the **GNU General Public License v3.0 only** (`GPL-3.0-only`). See [LICENSE](LICENSE) for the full terms.

The separately installed Pikafish engine and other dependencies retain their own licenses.
