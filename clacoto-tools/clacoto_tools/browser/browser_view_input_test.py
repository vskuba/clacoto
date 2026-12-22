"""Live window parsing tests — offline: instead of a page a self-recorder of calls.

No Chromium: what gets checked is what is decided without it — address normalization,
the recalculation of a normalized point into viewport pixels, `null`/NaN filters, and which
event each client message gives birth to (and whether it gives birth to a spare one).
"""
import asyncio

import clacoto_tools.browser.browser_view_input as view_input


# ————— address —————

def test_url_gets_https_scheme_not_rejection():
    """A person writes "example.com" in the address bar deliberately — we append the scheme."""
    assert view_input.browser_view_input_url('example.com') == 'https://example.com'
    assert view_input.browser_view_input_url('  shop.test/cart  ') == 'https://shop.test/cart'


def test_url_keeps_explicit_scheme_and_skips_empty():
    for raw in ('http://a.test', 'https://a.test', 'ws://a.test'):
        assert view_input.browser_view_input_url(raw) == raw
    for empty in ('', '   ', None):
        assert view_input.browser_view_input_url(empty) == ''


# ————— parsing numbers and the point —————

def test_number_null_and_garbage_become_default():
    """`null` comes routinely (NaN in JSON → null), and it must not zero out a coordinate."""
    assert view_input._number(None, 12.5) == 12.5
    assert view_input._number('abc') == 0.0
    assert view_input._number(float('nan'), 7.0) == 7.0
    assert view_input._number('2.5') == 2.5


def test_point_uses_frame_metadata_and_clamps_fraction():
    """Frame fractions are recalculated by the last frame's metadata; an edge — not past the edge."""
    meta = {'deviceWidth': 900, 'deviceHeight': 500}
    assert view_input._point({'x': 0.5, 'y': 0.25}, meta) == (450.0, 125.0)
    assert view_input._point({'x': 2, 'y': -1}, meta) == (900.0, 0.0)
    assert view_input._point({'x': None, 'y': None}, meta) == (0.0, 0.0)


def test_point_falls_back_to_window_size_and_adds_scroll_offset():
    """There is no metadata yet — the defaults equal the session window size; offsetTop shifts y."""
    assert view_input._point({'x': 0.5, 'y': 0.5}, {}) == (640.0, 400.0)
    assert view_input._point({'x': 0.5, 'y': 0.5}, {'deviceWidth': 1280,
                                                    'deviceHeight': 800,
                                                    'offsetTop': 20}) == (640.0, 420.0)


# ————— message to event —————

def test_mouse_move_only_moves():
    assert _apply({'type': 'mouse', 'action': 'move', 'x': 0.5, 'y': 0.5}) == \
        [('mouse.move', {'x': 640.0, 'y': 400.0})]


def test_mouse_down_moves_then_presses_with_button():
    log = _apply({'type': 'mouse', 'action': 'down', 'x': 0.5, 'y': 0.5, 'button': 'right'})
    assert log == [('mouse.move', {'x': 640.0, 'y': 400.0}),
                   ('mouse.down', {'button': 'right'})]


def test_mouse_up_does_not_move_first():
    """To release is not to drag: `up` does not move the cursor, otherwise a drag would run off."""
    log = _apply({'type': 'mouse', 'action': 'up', 'x': 0.5, 'y': 0.5, 'button': 'right'})
    assert log == [('mouse.up', {'button': 'right'})]


def test_mouse_click_default_action_counts_clicks():
    """Without `action` — an ordinary click; `clicks` reaches click_count (a double click)."""
    log = _apply({'type': 'mouse', 'x': 0.1, 'y': 0.1, 'clicks': 2})
    assert log == [('mouse.click', {'x': 128.0, 'y': 80.0, 'button': 'left',
                                    'click_count': 2})]


def test_wheel_moves_and_survives_null_deltas():
    log = _apply({'type': 'wheel', 'x': 0.5, 'y': 0.5, 'dx': None, 'dy': '120'})
    assert log == [('mouse.move', {'x': 640.0, 'y': 400.0}),
                   ('mouse.wheel', {'dx': 0.0, 'dy': 120.0})]


def test_key_presses_and_empty_key_is_quiet():
    assert _apply({'type': 'key', 'key': 'Control+a'}) == \
        [('keyboard.press', {'key': 'Control+a'})]
    assert _apply({'type': 'key', 'key': ''}) == []


def test_text_types_and_empty_text_is_quiet():
    assert _apply({'type': 'text', 'text': 'hi'}) == \
        [('keyboard.type', {'text': 'hi'})]
    assert _apply({'type': 'text', 'text': ''}) == []


def test_paste_inserts_whole_text_and_cuts_the_limit():
    """A paste — one insert_text event; a megabyte clipboard is cut, not sent whole."""
    huge = 'x' * (view_input.BROWSER_VIEW_INPUT_PASTE_LIMIT + 1)
    log = _apply({'type': 'paste', 'text': huge})
    assert len(log) == 1 and len(log[0][1]['text']) == view_input.BROWSER_VIEW_INPUT_PASTE_LIMIT
    assert _apply({'type': 'paste', 'text': ''}) == []


def test_goto_normalizes_url_and_waits_domcontentloaded():
    log = _apply({'type': 'goto', 'url': 'shop.test/x'})
    assert log == [('goto', {'url': 'https://shop.test/x',
                             'wait_until': 'domcontentloaded',
                             'timeout': view_input.BROWSER_VIEW_INPUT_GOTO_TIMEOUT_MS})]
    assert _apply({'type': 'goto', 'url': '   '}) == []


def test_navigation_messages_map_to_page_methods():
    assert _apply({'type': 'back'}) == [('go_back', {})]
    assert _apply({'type': 'forward'}) == [('go_forward', {})]
    assert _apply({'type': 'reload'}) == [('reload', {})]


def test_unknown_message_does_nothing():
    assert _apply({'type': 'wat'}) == []
    assert _apply({}) == []


class _Mouse:
    def __init__(self, log):
        self.log = log

    async def move(self, x, y):
        self.log.append(('mouse.move', {'x': x, 'y': y}))

    async def down(self, button='left'):
        self.log.append(('mouse.down', {'button': button}))

    async def up(self, button='left'):
        self.log.append(('mouse.up', {'button': button}))

    async def click(self, x, y, button='left', click_count=1):
        self.log.append(('mouse.click', {'x': x, 'y': y, 'button': button,
                                         'click_count': click_count}))

    async def wheel(self, dx, dy):
        self.log.append(('mouse.wheel', {'dx': dx, 'dy': dy}))


class _Keyboard:
    def __init__(self, log):
        self.log = log

    async def press(self, key):
        self.log.append(('keyboard.press', {'key': key}))

    async def type(self, text):
        self.log.append(('keyboard.type', {'text': text}))

    async def insert_text(self, text):
        self.log.append(('keyboard.insert_text', {'text': text}))


class _Page:
    """A self-recording page: instead of live events — lines into a common log."""

    def __init__(self):
        self.log = []
        self.mouse = _Mouse(self.log)
        self.keyboard = _Keyboard(self.log)

    async def goto(self, url, **kwargs):
        self.log.append(('goto', {'url': url, **kwargs}))

    async def go_back(self):
        self.log.append(('go_back', {}))

    async def go_forward(self):
        self.log.append(('go_forward', {}))

    async def reload(self):
        self.log.append(('reload', {}))


def _apply(message, metadata=None):
    page = _Page()
    asyncio.run(view_input.browser_view_input_apply(page, message, metadata or {}))
    return page.log
