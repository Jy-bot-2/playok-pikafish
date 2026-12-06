"""Read PlayOK's game-status labels and use its visible Start controls."""

import re

RESULT = re.compile(r'^(?:player\s*#\s*[12]\s+wins|draw|game\s+aborted)(?:\s|[.!]|$)', re.I)


def result_text(text):
    for line in text.splitlines():
        line = ' '.join(line.split())
        if RESULT.match(line):
            return line
    return None


def find_result(page, grid):
    # PlayOK can put the result above/beside the board as well as over it.
    # Its status labels are distinct from the historical messages in chat.
    for label in page.locator('.tstatlabl').all():
        if label.is_visible():
            result = result_text(label.inner_text(timeout=500))
            if result:
                return result
    # Compatibility with older layouts that lack the status-label class.
    for candidate in page.get_by_text(RESULT).all():
        bounds = candidate.bounding_box(timeout=500)
        if bounds is None:
            continue
        x, y = bounds['x'] + bounds['width']/2, bounds['y'] + bounds['height']/2
        if grid.left < x < grid.right and grid.top < y < grid.bottom:
            result = result_text(candidate.inner_text(timeout=500))
            if result:
                return result
    return None


def click_start(page):
    # Prefer the board's overlay; responsive layouts also have a sidebar Start.
    # Resolve its current position instead of clicking a guessed screen point.
    for selector in ('.tsinbo .tstatstrl button', '.tstatstrl button'):
        for button in page.locator(selector).all():
            if button.is_visible() and button.is_enabled():
                button.click(timeout=5000)
                return True
    return False


def game_running(page):
    return page.evaluate("""() => {
        const boards = [...document.querySelectorAll('.bcont')].filter(board =>
            board.checkVisibility({checkOpacity:true, checkVisibilityCSS:true}));
        return boards.length === 1 && !boards[0].closest('.tstatact');
    }""")
