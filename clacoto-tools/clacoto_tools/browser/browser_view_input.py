"""Live window input: a client message to a real event in the page.

Search: live window input client message to real event, turn client messages into page actions, live view input handling
Documentation: browser_view

Input goes through `page.mouse` / `page.keyboard`, not through `element.click()`:
the page must not tell the observer apart from a person. That is how hover, focus,
dragging, and handlers that watch `isTrusted` work.

A separate file from the window itself (`browser_view`), because it grows separately:
the window is frames, tabs, and a socket, while here it is the parsing of mouse and keyboard events, and
the intersection between them is exactly one — the current page.
"""

# How much text we accept per one paste. The clipboard can be a megabyte
# (someone copied the whole page), and a paste goes as one socket message.
BROWSER_VIEW_INPUT_PASTE_LIMIT = 100000

# Defaults for when there was no frame yet and there is no metadata. They match
# the session window size from the pool: a click before the first frame is a rarity, but it should
# land where the person poked, not into the top left corner.
BROWSER_VIEW_INPUT_WIDTH = 1280
BROWSER_VIEW_INPUT_HEIGHT = 800

# How long we wait for a navigation typed into the address bar. The same as the
# pool's REST navigation waits: there is no difference for the page, and two different
# deadlines would have to be explained.
BROWSER_VIEW_INPUT_GOTO_TIMEOUT_MS = 30000


async def browser_view_input_apply(page, message: dict, metadata: dict) -> None:
    """Parses a client message into an action upon the page.

    Search: parse a client message into a page action, apply live view input, turn a message into an event
    """
    kind = message.get('type', '')

    if kind == 'mouse':
        x, y = _point(message, metadata)
        action = message.get('action', 'click')
        button = message.get('button', 'left')

        if action == 'move':
            await page.mouse.move(x, y)
        elif action == 'down':
            await page.mouse.move(x, y)
            await page.mouse.down(button=button)
        elif action == 'up':
            await page.mouse.up(button=button)
        else:
            await page.mouse.click(x, y, button=button, click_count=int(message.get('clicks', 1)))

    elif kind == 'wheel':
        x, y = _point(message, metadata)
        await page.mouse.move(x, y)
        await page.mouse.wheel(_number(message.get('dx')), _number(message.get('dy')))

    elif kind == 'key':
        # A line like `Control+a` — Playwright will split it into modifiers itself.
        key = message.get('key', '')
        if key:
            await page.keyboard.press(key)

    elif kind == 'text':
        text = message.get('text', '')
        if text:
            await page.keyboard.type(text)

    elif kind == 'paste':
        # The page's clipboard is its own, and it is empty: something was copied in the system, but
        # `Control+v` goes into someone else's Chromium, where there was nothing to copy.
        # That is why the text arrives together with the message, and what inserts it is
        # `insert_text` — one input event, like a real paste, not
        # character-by-character typing, on which hints and autocompletion go crazy.
        text = (message.get('text', '') or '')[:BROWSER_VIEW_INPUT_PASTE_LIMIT]
        if text:
            await page.keyboard.insert_text(text)

    elif kind == 'goto':
        url = browser_view_input_url(message.get('url', ''))
        if url:
            await page.goto(url, wait_until='domcontentloaded',
                            timeout=BROWSER_VIEW_INPUT_GOTO_TIMEOUT_MS)

    elif kind == 'back':
        await page.go_back()

    elif kind == 'forward':
        await page.go_forward()

    elif kind == 'reload':
        await page.reload()


def browser_view_input_url(value: str) -> str:
    """An address from the window's bar. We append the scheme, not reject.

    Search: address from the window bar with scheme appended, normalize the typed url, live view navigation url

    In the REST handlers (`browser_api`) an address without a scheme is a request error: there a program
    sends it, and a silently guessed `https://` would hide its typo. Here a person
    types the address into the address bar, and they write "example.com" deliberately.
    """
    value = (value or '').strip()
    if value and '://' not in value:
        return f'https://{value}'
    return value


def _number(value, default: float = 0.0) -> float:
    """A number from a client message: `null` and junk we count as the default value.

    `dict.get(key, 0)` does not help here: the default applies to a missing
    key, not to a sent `null`. And `null` comes routinely — the client divides
    a coordinate by the picture's size, and while there is no frame, division by zero gives `NaN`,
    which `JSON.stringify` turns into exactly `null`.
    """
    try:
        number = float(value)
    except (TypeError, ValueError):
        return float(default)

    # NaN slips past `float()`, but silently zeroes out the arithmetic after itself.
    return float(default) if number != number else number


def _point(message: dict, metadata: dict) -> tuple[float, float]:
    """A normalized frame point to CSS pixels of the viewport.

    The client sends a fraction of the width and height (0..1), not pixels: it draws the picture
    at an arbitrary size and need not know into what Chromium squeezed it under
    `maxWidth`. The reverse recalculation is done by the last frame's metadata —
    `deviceWidth`/`deviceHeight` there are the viewport in CSS pixels.
    """
    width = _number(metadata.get('deviceWidth'), BROWSER_VIEW_INPUT_WIDTH)
    height = _number(metadata.get('deviceHeight'), BROWSER_VIEW_INPUT_HEIGHT)
    offset_top = _number(metadata.get('offsetTop'))

    x = min(max(_number(message.get('x')), 0.0), 1.0) * width
    y = min(max(_number(message.get('y')), 0.0), 1.0) * height + offset_top

    return x, y
