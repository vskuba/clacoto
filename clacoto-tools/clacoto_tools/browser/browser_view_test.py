"""Live window tests — offline: the socket and Chromium are not brought up, only message parsing.

What gets checked are the decisions that need no browser: the tab index bounds, the refusal to close
the first tab, the clipboard cut, the recording of an address-bar navigation, the tab list's payload,
the errors' _first line_, and the frame queue's back pressure.
"""
import asyncio

import pytest


# ————— error text —————

def test_error_text_first_line_only():
    assert view._error_text(RuntimeError('first\nCall log:\n  <ws> ...')) == 'first'


def test_error_text_falls_back_to_class_name():
    """A Playwright timeout has empty text — the client needs to be shown at least something."""
    assert view._error_text(TimeoutError('')) == 'TimeoutError'


def test_error_text_is_capped():
    assert len(view._error_text(ValueError('x' * 500))) == view.BROWSER_VIEW_ERROR_LIMIT


# ————— the tabs payload —————

def test_tabs_payload_indexes_and_active(monkeypatch):
    pages = [_Page('https://a.test/1'), _Page('https://a.test/2')]
    monkeypatch.setattr(view, 'browser_pool_context_pages', lambda ctx: pages)

    payload = view._tabs_payload(None, pages[1])
    assert payload['tabs'] == [{'index': 0, 'url': 'https://a.test/1'},
                               {'index': 1, 'url': 'https://a.test/2'}]
    assert payload['active'] == 1


def test_tabs_payload_active_zero_when_current_vanished(monkeypatch):
    pages = [_Page('https://a.test/1')]
    monkeypatch.setattr(view, 'browser_pool_context_pages', lambda ctx: pages)
    assert view._tabs_payload(None, _Page('https://a.test/gone'))['active'] == 0


def test_switch_to_existing_tab_by_index(monkeypatch):
    _out, switched, _pages = _apply({'type': 'tab', 'index': 1}, monkeypatch=monkeypatch)
    assert switched and switched[0].url == 'https://a.test/2'


def test_switch_out_of_range_is_error():
    for index in (-1, 5):
        with pytest.raises(RuntimeError, match='no such tab'):
            _apply({'type': 'tab', 'index': index})


def test_first_tab_cannot_be_closed():
    """The first tab is the session itself: closing it means silently killing the session."""
    with pytest.raises(RuntimeError, match='first tab'):
        _apply({'type': 'tab_close', 'index': 0})


def test_close_tab_by_index():
    pages = [_Page(), _Page('https://a.test/2')]
    _run(view._message_apply({'type': 'tab_close', 'index': 1}, _Ctx(pages),
                             {'page': pages[0], 'metadata': {}}, _noop, _noop, 's1', None))
    assert pages[1].closed is True


def test_close_missing_tab_reports_without_closing():
    pages = [_Page(), _Page('https://a.test/2')]
    with pytest.raises(RuntimeError, match='no such tab'):
        _run(view._message_apply({'type': 'tab_close', 'index': 7}, _Ctx(pages),
                                 {'page': pages[0], 'metadata': {}}, _noop, _noop, 's1', None))
    assert not pages[1].closed


def test_inspect_flag_goes_to_session_not_window(monkeypatch):
    calls = []

    async def inspect_set(entry, on):
        calls.append((entry, on))

    monkeypatch.setattr(view, 'browser_inspect_set', inspect_set)
    entry = {'session_id': 's1'}

    _apply({'type': 'inspect', 'on': True}, entry=entry)
    assert calls == [(entry, True)]

    _apply({'type': 'inspect', 'on': False}, entry=None)
    assert len(calls) == 1, 'without a session being recorded the flag has nowhere to go'


def test_copy_returns_selection_cut_to_paste_limit(monkeypatch):
    huge = 'x' * (view.BROWSER_VIEW_INPUT_PASTE_LIMIT + 1)
    out, _s, _p = _apply({'type': 'copy'},
                         state={'page': _Page(evaluate_result=huge), 'metadata': {}})
    assert out == [{'type': 'clipboard', 'text': huge[:view.BROWSER_VIEW_INPUT_PASTE_LIMIT]}]

    out, _s, _p = _apply({'type': 'copy'},
                         state={'page': _Page(evaluate_result=None), 'metadata': {}})
    assert out == [{'type': 'clipboard', 'text': ''}]


def test_goto_is_recorded_with_typed_url(monkeypatch):
    """We record what was typed, not the final page.url: this is the address the person showed."""
    recorded = []
    monkeypatch.setattr(view, 'browser_record_goto', lambda sid, url: recorded.append((sid, url)))

    out, _s, pages = _apply({'type': 'goto', 'url': 'shop.test/x'}, pages=[_Page()])
    assert recorded == [('s1', 'https://shop.test/x')]
    assert pages[0].gotos == ['https://shop.test/x']


def test_goto_without_session_or_url_records_nothing(monkeypatch):
    recorded = []
    monkeypatch.setattr(view, 'browser_record_goto', lambda sid, url: recorded.append((sid, url)))

    _apply({'type': 'goto', 'url': 'shop.test/x'}, pages=[_Page()], session_id='')
    _apply({'type': 'goto', 'url': '   '}, pages=[_Page()])
    assert recorded == []


def test_unknown_message_goes_to_input_apply(monkeypatch):
    calls = []

    async def apply(page, message, metadata):
        calls.append((page, message, metadata))

    monkeypatch.setattr(view, 'browser_view_input_apply', apply)
    state = {'page': _Page(), 'metadata': {'deviceWidth': 1280}}

    _apply({'type': 'mouse', 'action': 'move'}, state=state)
    assert calls and calls[0][0] is state['page'] and calls[0][1] == {'type': 'mouse', 'action': 'move'}


# ————— screencast: the queue and back pressure —————

def test_cast_start_params_and_frame_backpressure():
    """Frames through ack; a queue that is full — the old frame is lost, the new one wins."""
    sent, handlers = [], {}

    class _Cdp:
        def on(self, event, handler):
            handlers[event] = handler

        async def send(self, method, params):
            sent.append((method, params))

    class _Ctx:
        async def new_cdp_session(self, page):
            return _Cdp()

    page = _Page()
    page.context = _Ctx()
    frames = asyncio.Queue(maxsize=2)
    state, tasks = {'metadata': {}}, set()

    async def drive():
        cdp = await view._cast_start(page, frames, state, tasks)
        for old in ('A', 'B'):
            await frames.put(old)             # the queue is jammed with stale frames
        handlers['Page.screencastFrame']({'data': 'C', 'sessionId': 'f1',
                                          'metadata': {'deviceWidth': 900}})
        await asyncio.gather(*tasks)     # run the frame acknowledgments through

    asyncio.run(drive())

    assert ('Page.startScreencast', {
        'format': view.BROWSER_VIEW_FORMAT, 'quality': view.BROWSER_VIEW_QUALITY,
        'maxWidth': view.BROWSER_VIEW_MAX_WIDTH, 'maxHeight': view.BROWSER_VIEW_MAX_HEIGHT,
        'everyNthFrame': 1}) in sent
    assert state['metadata'] == {'deviceWidth': 900}
    got = [frames.get_nowait(), frames.get_nowait()]
    assert got == ['B', 'C'], 'a full queue displaces the old frame without refusing the new one'
    assert any(m == 'Page.screencastFrameAck' for m, _ in sent), 'every frame must be acknowledged'


def test_cast_stop_survives_errors():
    """We kill it calmly: the page could close between the frame and the stop."""
    class _Cdp:
        async def send(self, method, params=None):
            raise RuntimeError('target closed')

        async def detach(self):
            raise RuntimeError('target closed')

    asyncio.run(view._cast_stop(_Cdp()))    # does not throw
    asyncio.run(view._cast_stop(None))      # and with emptiness too


def test_cast_stop_detaches_when_pages_alive():
    log = []

    class _Cdp:
        async def send(self, method, params=None):
            log.append(method)

        async def detach(self):
            log.append('detach')

    asyncio.run(view._cast_stop(_Cdp()))
    assert log == ['Page.stopScreencast', 'detach']


@pytest.fixture(autouse=True, scope='module')
def _fastapi_modules():
    """fastapi (~60 MB RSS, logfire and requests behind it) at run time, not at collection:
    every xdist worker collects every file, so a collection-time import lands in all workers
    at once. With `--dist loadfile` only the worker that owns this file pays. The router
    module builds its routes at import, so it comes here too."""
    global view
    import clacoto_tools.browser.browser_view as view
    yield


class _Page:
    def __init__(self, url='https://a.test/1', closed=False, evaluate_result=''):
        self.url = url
        self.closed = closed
        self.evaluate_result = evaluate_result
        self.gotos = []
        self.closed_pages = []

    def is_closed(self):
        return self.closed

    async def evaluate(self, js, arg=None):
        return self.evaluate_result

    async def goto(self, url, **kwargs):
        self.gotos.append(url)

    async def close(self):
        self.closed_pages.append(self.url)
        self.closed = True


async def _noop(*args, **kwargs):
    return None


def _run(coro):
    return asyncio.run(coro)


# ————— message parsing —————

def _apply(message, pages=None, state=None, session_id='s1', entry=None, monkeypatch=None):
    """A run of one client message; returns (emitted, chosen tabs, pages)."""
    pages = pages if pages is not None else [_Page(), _Page('https://a.test/2')]
    if monkeypatch is not None:
        monkeypatch.setattr(view, 'browser_pool_context_pages', lambda ctx: pages)
    out, switched = [], []

    async def emit(msg):
        out.append(msg)

    async def view_switch(page):
        switched.append(page)

    state = state if state is not None else {'page': pages[0], 'metadata': {}, 'cdp': None}
    _run(view._message_apply(message, None, state, view_switch, emit, session_id, entry))
    return out, switched, pages


class _Ctx:
    def __init__(self, pages):
        self.pages = pages
