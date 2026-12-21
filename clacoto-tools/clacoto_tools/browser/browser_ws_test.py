"""Websocket capture tests — offline: the browser is not opened, sleep is substituted.

The waiting loop spins real seconds — a substituted `asyncio.sleep` compresses it to
an instant, and then its decision gets checked: wait for a connection, not a pause; do not
close someone else's session; leave the page only when you already stand on it.
"""
import asyncio

import pytest

_REAL_SLEEP = asyncio.sleep


# ————— "the same page" —————

@pytest.mark.parametrize('current,target,same', [
    ('https://a.test/chat', 'https://a.test/chat', True),
    ('https://a.test/chat/', 'https://a.test/chat', True),
    ('https://a.test/chat#room-2', 'https://a.test/chat', True),
    ('https://a.test/chat#room-2', 'https://a.test/chat#room-3', True),
    ('https://a.test/chat', 'https://a.test/chat/', True),
    ('https://a.test/chat', 'https://a.test/other', False),
    ('https://a.test', 'https://a.test/chat', False),
])
def test_same_page_ignores_hash_and_trailing_slash(current, target, same):
    """A hash and a slash do not cause a reload — meaning the socket is already up and there is nothing to wait for."""
    assert ws._same_page(current, target) is same


# ————— capture —————

def test_capture_own_session_is_closed_after(monkeypatch):
    page = _Page()
    opened, closed = _wire(monkeypatch, page)
    _fast_sleep(monkeypatch, fire_at=2, page=page)

    result = asyncio.run(ws.browser_ws_capture_post(
        ws.BrowserWsCapture(url='https://chat.test/room', wait_sec=5)))

    assert result == {'sockets': ['wss://chat.test/ws'], 'session_id': ''}
    assert opened and opened[0]['name'] == 'ws-capture'
    assert closed == ['s-own'], 'your own session is always killed'
    assert page.gotos == [('https://chat.test/room',
                           {'wait_until': 'domcontentloaded', 'timeout': 60000})]


def test_capture_foreign_session_is_never_closed(monkeypatch):
    """A person could have opened someone else's session — the page cannot be taken away from them."""
    page = _Page()
    opened, closed = _wire(monkeypatch, page)
    _fast_sleep(monkeypatch, fire_at=1, page=page)

    result = asyncio.run(ws.browser_ws_capture_post(
        ws.BrowserWsCapture(url='https://chat.test/room', session_id='s9', wait_sec=2)))

    assert opened == [] and closed == []
    assert result['session_id'] == 's9'


def test_capture_returns_every_socket_up_to_limit(monkeypatch):
    page = _Page()
    _wire(monkeypatch, page, opened=[])

    async def fire_all(*_a):
        for i in range(ws.BROWSER_WS_LIMIT + 2):
            page.handlers['websocket'](_Socket(f'wss://a.test/s{i}'))
        await _REAL_SLEEP(0)

    monkeypatch.setattr(asyncio, 'sleep', fire_all)

    result = asyncio.run(ws.browser_ws_capture_post(
        ws.BrowserWsCapture(url='https://chat.test/room', wait_sec=1)))
    assert result['sockets'] == [f'wss://a.test/s{i}' for i in range(ws.BROWSER_WS_LIMIT)]


def test_capture_waits_for_socket_instead_of_full_timeout(monkeypatch):
    """The socket came up after a couple of steps — we do not spin further: a tab costs 143 MB."""
    page = _Page()
    _wire(monkeypatch, page, opened=[])
    calls = _fast_sleep(monkeypatch, fire_at=3, page=page)

    asyncio.run(ws.browser_ws_capture_post(
        ws.BrowserWsCapture(url='https://chat.test/room', wait_sec=30)))

    assert calls.count(0.5) == 3 and 2 in calls, 'after a find — a pause for neighboring sockets'
    assert 8 not in calls


def test_capture_returns_empty_when_nothing_connected(monkeypatch):
    page = _Page()
    _wire(monkeypatch, page, opened=[])
    calls = _fast_sleep(monkeypatch)

    result = asyncio.run(ws.browser_ws_capture_post(
        ws.BrowserWsCapture(url='https://chat.test/room', wait_sec=2)))
    assert result['sockets'] == [] and calls.count(0.5) == 4


def test_capture_leaves_warmup_away_only_from_target_page(monkeypatch):
    page = _Page(url='https://a.test/feed')
    _wire(monkeypatch, page, opened=[])
    _fast_sleep(monkeypatch)

    asyncio.run(ws.browser_ws_capture_post(
        ws.BrowserWsCapture(url='https://a.test/chat', wait_sec=1)))
    assert [url for url, _ in page.gotos] == ['https://a.test/chat'], 'leaving a foreign page is pointless'

    page = _Page(url='https://a.test/chat#x')
    _wire(monkeypatch, page, opened=[])
    calls = _fast_sleep(monkeypatch, page=page)

    asyncio.run(ws.browser_ws_capture_post(
        ws.BrowserWsCapture(url='https://a.test/chat', warmup_url='https://a.test/',
                            wait_sec=1)))
    assert [url for url, _ in page.gotos] == ['https://a.test/', 'https://a.test/chat']
    assert ws.BROWSER_WS_WARMUP_SEC in calls


def test_capture_click_instead_of_goto(monkeypatch):
    page = _Page()
    _wire(monkeypatch, page, opened=[])
    _fast_sleep(monkeypatch, fire_at=1, page=page)

    asyncio.run(ws.browser_ws_capture_post(
        ws.BrowserWsCapture(url='https://chat.test/room', click_selector='button.chat',
                            wait_sec=1)))
    assert page.clicks == ['button.chat'] and page.gotos == []


def test_capture_broken_page_is_502_and_session_still_closed(monkeypatch):
    page = _Page()

    async def boom(url, **kwargs):
        raise RuntimeError('net::ERR_NAME_NOT_RESOLVED')

    page.goto = boom
    _, closed = _wire(monkeypatch, page)
    _fast_sleep(monkeypatch)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(ws.browser_ws_capture_post(
            ws.BrowserWsCapture(url='https://nope.test/', wait_sec=1)))
    assert exc.value.status_code == 502 and 'ERR_NAME_NOT_RESOLVED' in exc.value.detail
    assert closed, 'the session is killed even when the page did not open'


def test_capture_unknown_session_is_404(monkeypatch):
    page = _Page()
    _wire(monkeypatch, page, opened=[], get_result='missing')

    with pytest.raises(HTTPException) as exc:
        asyncio.run(ws.browser_ws_capture_post(
            ws.BrowserWsCapture(url='https://a.test/x', session_id='none', wait_sec=1)))
    assert exc.value.status_code == 404


def test_capture_pool_full_is_409(monkeypatch):
    page = _Page()

    async def refuse(**kwargs):
        raise RuntimeError('all sessions are busy')

    _, closed = _wire(monkeypatch, page)
    monkeypatch.setattr(ws, 'browser_pool_session_open', refuse)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(ws.browser_ws_capture_post(
            ws.BrowserWsCapture(url='https://a.test/x', wait_sec=1)))
    assert exc.value.status_code == 409 and closed == []


# ————— the request model —————

def test_model_bounds_waiting():
    assert ws.BrowserWsCapture(url='https://a.test').wait_sec == ws.BROWSER_WS_WAIT_SEC
    with pytest.raises(Exception):
        ws.BrowserWsCapture(url='https://a.test', wait_sec=0)


@pytest.fixture(autouse=True, scope='module')
def _fastapi_modules():
    """fastapi (~60 MB RSS, logfire and requests behind it) at run time, not at collection:
    every xdist worker collects every file, so a collection-time import lands in all workers
    at once. With `--dist loadfile` only the worker that owns this file pays. The router
    module builds its routes at import, so it comes here too."""
    global HTTPException, ws
    from fastapi import HTTPException
    import clacoto_tools.browser.browser_ws as ws
    yield


class _Socket:
    def __init__(self, url):
        self.url = url


class _Page:
    def __init__(self, url='https://other.test/home'):
        self.url = url
        self.gotos = []
        self.clicks = []
        self.handlers = {}

    def on(self, event, handler):
        self.handlers[event] = handler

    async def goto(self, url, **kwargs):
        self.gotos.append((url, kwargs))

    async def click(self, selector, **kwargs):
        self.clicks.append(selector)


def _wire(monkeypatch, page, opened=None, closed=None, get_result='auto'):
    """Puts the pool's substitutes; returns the journals of opens and closes."""
    opened = opened if opened is not None else []
    closed = closed if closed is not None else []
    entry = {'session_id': 's9', 'page': page}

    async def session_open(**kwargs):
        opened.append(kwargs)
        return {'session_id': 's-own', 'page': page}

    async def session_close(session_id):
        closed.append(session_id)

    monkeypatch.setattr(ws, 'browser_pool_session_open', session_open)
    monkeypatch.setattr(ws, 'browser_pool_session_close', session_close)
    monkeypatch.setattr(ws, 'browser_pool_session_get',
                        lambda sid: entry if get_result == 'auto' else None)
    return opened, closed


def _fast_sleep(monkeypatch, fire_at=None, page=None, socket_url='wss://chat.test/ws'):
    """Instant sleep; at the `fire_at` step the page supposedly raises the socket."""
    calls = []

    async def fake_sleep(seconds):
        calls.append(seconds)
        if fire_at is not None and len(calls) == fire_at:
            page.handlers['websocket'](_Socket(socket_url))
        await _REAL_SLEEP(0)

    monkeypatch.setattr(asyncio, 'sleep', fake_sleep)
    return calls
