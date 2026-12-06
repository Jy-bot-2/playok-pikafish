"""Fullscreen browser setup and one-time board geometry detection."""

from board import START, Grid


AUTO_CORNERS = """
expected => {
    const candidates = [];
    for (const board of document.querySelectorAll('.bcont')) {
        if (!board.checkVisibility({checkOpacity:true, checkVisibilityCSS:true})) continue;
        const pieces = [...board.querySelectorAll('img')].filter(image =>
            image.complete && image.naturalWidth
            && image.checkVisibility({checkOpacity:true, checkVisibilityCSS:true}));
        if (pieces.length !== 32) continue;
        const centers = pieces.map(image => {
            const r = image.getBoundingClientRect();
            return [r.left + r.width/2, r.top + r.height/2];
        });
        const left = Math.min(...centers.map(p => p[0]));
        const right = Math.max(...centers.map(p => p[0]));
        const top = Math.min(...centers.map(p => p[1]));
        const bottom = Math.max(...centers.map(p => p[1]));
        const dx = (right-left)/8, dy = (bottom-top)/9;
        if (Math.min(dx,dy) < 15 || dx/dy < .55 || dx/dy > 1.8) continue;
        const occupied = new Set();
        let valid = true;
        for (const [x,y] of centers) {
            const col = (x-left)/dx, row = (y-top)/dy;
            if (Math.abs(col-Math.round(col)) > .15 || Math.abs(row-Math.round(row)) > .15) valid = false;
            occupied.add(Math.round(row)*9 + Math.round(col));
        }
        if (valid && occupied.size === 32 && expected.every(i => occupied.has(i)))
            candidates.push([[left,top], [right,bottom]]);
    }
    return candidates.length === 1 ? candidates[0] : null;
}
"""

LAYOUT_STATE = """
grid => {
    const boards = [...document.querySelectorAll('.bcont')].filter(board => {
        const r = board.getBoundingClientRect();
        return board.checkVisibility({checkOpacity:true, checkVisibilityCSS:true})
            && r.left <= grid.left && r.top <= grid.top && r.right >= grid.right && r.bottom >= grid.bottom;
    });
    const r = boards.length === 1 ? boards[0].getBoundingClientRect() : null;
    return {width: innerWidth, height: innerHeight,
            board: r ? [r.left, r.top, r.width, r.height] : null};
}
"""


def fullscreen(page):
    # Also handles a table opened by PlayOK in a separate popup window.
    session = page.context.new_cdp_session(page)
    try:
        window = session.send('Browser.getWindowForTarget')
        session.send('Browser.setWindowBounds',
                     {'windowId': window['windowId'], 'bounds': {'windowState': 'fullscreen'}})
    finally:
        session.detach()
    page.wait_for_timeout(350)


def detect_grid(page, orientation):
    # The starting occupancy is symmetric under a 180-degree rotation.
    occupied = [index for index, piece in enumerate(START) if piece != '.']
    points = page.evaluate(AUTO_CORNERS, occupied)
    return Grid(*points[0], *points[1], orientation) if points is not None else None


class FixedLayout:
    def __init__(self, page, grid):
        self.grid = dict(left=grid.left, top=grid.top, right=grid.right, bottom=grid.bottom)
        self.state = page.evaluate(LAYOUT_STATE, self.grid)

    def check(self, page):
        current = page.evaluate(LAYOUT_STATE, self.grid)
        if current != self.state:
            raise RuntimeError('The PlayOK window or board layout changed. Restart board setup before playing.')
