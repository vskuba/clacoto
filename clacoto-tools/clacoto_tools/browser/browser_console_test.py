"""Tests for the page journal: message picking, limits, location stamps — offline.

The Playwright page is a stand-in: listeners are plain functions, messages are fake
objects. What is tested are the journal's rules: what gets into a row, what gets evicted, how
filtering works and how listeners are removed.
"""
import pytest

import clacoto_tools.browser.browser_console as con


# ————— subscription —————

def test_start_subscribes_three_streams():
    state = con.browser_console_start(_Page())

    assert _events(state) == ['console', 'pageerror', 'requestfailed']


def test_two_states_on_one_target_do_not_share_rows():
    """Two subscriptions on one run — each journal is its own."""
    page = _Page()
    first = con.browser_console_start(page)
    second = con.browser_console_start(page)

    _fire_console(page, text='shared')

    assert [r['text'] for r in first['rows']] == ['shared']
    assert [r['text'] for r in second['rows']] == ['shared']
    assert first['rows'] is not second['rows']


# ————— what gets into the journal —————

def test_console_row_shape_and_location():
    page = _Page()
    state = con.browser_console_start(page)

    _fire_console(page, 'warning', 'careful', {'url': 'http://a/app.js', 'lineNumber': 12})

    row = state['rows'][0]
    assert row['kind'] == 'warning' and row['text'] == 'careful'
    assert row['where'] == 'http://a/app.js:12'
    assert set(row) == {'kind', 'text', 'where', 'at'}


def test_debug_and_trace_are_dropped():
    """`debug`/`trace` print in a loop — they would crowd out everything useful."""
    page = _Page()
    state = con.browser_console_start(page)

    for type_ in ('debug', 'trace'):
        _fire_console(page, type_, 'noise')

    assert state['rows'] == []


def test_message_without_location_is_norm():
    page = _Page()
    state = con.browser_console_start(page)

    _fire_console(page, 'log', 'from an init script', {})

    assert state['rows'][0]['where'] == ''


def test_location_of_broken_message_is_empty_not_a_crash():
    page = _Page()
    state = con.browser_console_start(page)

    page.fire('console', _Message('log', 'ok', raises=True))

    assert state['rows'][0]['where'] == ''


def test_error_events_land_with_their_kinds():
    page = _Page()
    state = con.browser_console_start(page)

    page.fire('pageerror', _Error('Uncaught TypeError: x is undefined'))
    page.fire('requestfailed', _Request('https://a/api', 'GET', 'net::ERR_CONNECTION_RESET'))

    error_row, net_row = state['rows']
    assert error_row['kind'] == 'pageerror' and 'TypeError' in error_row['text']
    assert net_row['kind'] == 'requestfailed'
    assert net_row['text'] == 'GET net::ERR_CONNECTION_RESET'
    assert net_row['where'] == 'https://a/api'


def test_request_without_failure_reason_still_recorded():
    page = _Page()
    state = con.browser_console_start(page)

    page.fire('requestfailed', _Request('https://a/api', 'POST', None))

    assert state['rows'][0]['text'] == 'POST'


def test_text_is_cut_to_module_limit():
    page = _Page()
    state = con.browser_console_start(page)

    _fire_console(page, 'log', 'x' * (con.BROWSER_CONSOLE_TEXT_LIMIT + 500))

    assert len(state['rows'][0]['text']) == con.BROWSER_CONSOLE_TEXT_LIMIT


# ————— limit and state filter —————

def test_overflow_drops_oldest_and_counts():
    page = _Page()
    state = con.browser_console_start(page, limit=2)

    for i in range(4):
        _fire_console(page, 'log', f'row {i}')

    assert [r['text'] for r in state['rows']] == ['row 2', 'row 3']
    assert state['dropped'] == 2


def test_state_filter_drops_unwanted_text():
    page = _Page()
    state = con.browser_console_start(page, text_filter='TypeError')

    _fire_console(page, 'log', 'normal life')
    _fire_console(page, 'log', 'Uncaught TypeError: boom')

    assert [r['text'] for r in state['rows']] == ['Uncaught TypeError: boom']


# ————— output —————

def test_rows_filters_text_and_kinds():
    state = {'rows': [{'kind': 'error', 'text': 'TypeError boom', 'where': '', 'at': '1'},
                      {'kind': 'log', 'text': 'boom again', 'where': '', 'at': '2'}],
             'dropped': 0}

    assert len(con.browser_console_rows(state)) == 2
    assert len(con.browser_console_rows(state, kinds='error')) == 1
    assert [r['text'] for r in con.browser_console_rows(state, text_filter='AGAIN')] == \
        ['boom again']
    assert [r['text'] for r in con.browser_console_rows(state, kinds='log', text_filter='boom')] \
        == ['boom again']


def test_rows_of_dead_state_reports_empty():
    assert con.browser_console_rows(None) == []


def test_info_distinguishes_live_and_dead():
    assert con.browser_console_info(None) == {'live': False, 'rows': 0, 'dropped': 0,
                                             'uptime_sec': 0}

    page = _Page()
    state = con.browser_console_start(page)
    page.fire('pageerror', _Error('boom'))

    info = con.browser_console_info(state)
    assert info['live'] is True and info['errors'] == 1


def test_stop_detaches_every_handler():
    page = _Page()
    state = con.browser_console_start(page)

    con.browser_console_stop(state)

    assert sorted(page.removed) == ['console', 'pageerror', 'requestfailed']
    assert con.browser_console_info(state)['live'] is False
    assert state['rows'] == [], 'detaching listeners leaves records alone'


def test_stop_survives_undeletachable_handler():
    """A dead listener won't detach — the stop must still go through."""
    page = _Page(detach_raises=True)
    state = con.browser_console_start(page)

    con.browser_console_stop(state)

    assert con.browser_console_info(state)['live'] is False


@pytest.fixture
def pool_targets(monkeypatch):
    monkeypatch.setattr(con, 'browser_pool_pages', lambda entry: entry['_pages'])


def test_session_start_watches_all_targets_and_the_context(pool_targets):
    entry = _session([_Page(), _Page()])

    state = con.browser_console_session_start(entry, text_filter='err')

    assert _events(state) == ['console', 'console', 'page', 'pageerror',
                              'pageerror', 'requestfailed', 'requestfailed']
    assert state['filter'] == 'err'
    assert 'page' in entry['context'].handlers


def test_session_popups_get_listeners_once(pool_targets):
    entry = _session([_Page()])
    state = con.browser_console_session_start(entry)

    popup = _Page()
    entry['context'].fire('page', popup)

    assert sorted(popup.handlers) == ['console', 'pageerror', 'requestfailed']
    assert len(state['handlers']) == 3 + 1 + 3

    popup.fire('console', _Message('log', 'from popup'))
    assert state['rows'][-1]['text'] == 'from popup'


def test_session_stop_returns_rows_and_detaches_all(pool_targets):
    entry = _session([_Page()])
    con.browser_console_session_start(entry)
    page = entry['_pages'][0]
    page.fire('pageerror', _Error('upala'))

    rows = con.browser_console_session_stop(entry)

    assert rows[0]['kind'] == 'pageerror'
    assert 'console' not in entry
    assert page.handlers['pageerror'] == []
    assert entry['context'].handlers['page'] == []


def test_session_start_replaces_previous_journal(pool_targets):
    """A second start doesn't double the listeners: the window's journal must not grow twofold."""
    entry = _session([_Page()])
    con.browser_console_session_start(entry)
    state2 = con.browser_console_session_start(entry)

    entry['_pages'][0].fire('console', _Message('log', 'one'))

    assert [r['text'] for r in state2['rows']] == ['one']
    assert len(entry['_pages'][0].handlers['console']) == 1


def test_session_stop_without_start_is_empty():
    assert con.browser_console_session_stop({}) == []


# ————— the location stamp —————

@pytest.mark.parametrize('location, expected', [
    ({'url': 'http://a/x.js', 'lineNumber': 3}, 'http://a/x.js:3'),
    ({'url': 'http://a/x.js'}, 'http://a/x.js'),
    ({'url': '', 'lineNumber': 9}, ''),
    ({}, ''),
])
def test_location_formatting(location, expected):
    assert con._location(_Message(location=location)) == expected


class _Message:
    def __init__(self, type_='log', text='hi', location=None, raises=False):
        self.type = type_
        self.text = text
        self._loc = location if location is not None else {'url': 'a.js', 'lineNumber': 7}
        self.raises = raises

    @property
    def location(self):
        if self.raises:
            raise RuntimeError('no access')
        return self._loc


class _Error:
    def __init__(self, message):
        self.message = message

    def __str__(self):
        return self.message


class _Request:
    def __init__(self, url='https://a/api', method='GET', failure='net::ERR_FAILED'):
        self.url = url
        self.method = method
        self.failure = failure


class _Page:
    def __init__(self, detach_raises=False):
        self.handlers = {}
        self.removed = []
        self.detach_raises = detach_raises

    def on(self, event, handler):
        self.handlers.setdefault(event, []).append(handler)

    def remove_listener(self, event, handler):
        if self.detach_raises:
            raise RuntimeError('page is dead')
        if handler not in self.handlers.get(event, []):
            raise RuntimeError('no such listener')
        self.handlers[event].remove(handler)
        self.removed.append(event)

    def fire(self, event, arg):
        for handler in list(self.handlers.get(event, [])):
            handler(arg)


def _fire_console(page, type_='log', text='hi', location=None):
    page.fire('console', _Message(type_, text, location))


def _events(state):
    return sorted(h[1] for h in state['handlers'])


# ————— session mode —————

class _Context:
    def __init__(self):
        self.handlers = {}

    def on(self, event, handler):
        self.handlers.setdefault(event, []).append(handler)

    def remove_listener(self, event, handler):
        self.handlers[event].remove(handler)

    def fire(self, event, arg):
        for handler in list(self.handlers.get(event, [])):
            handler(arg)


def _session(pages):
    return {'session_id': 's1', 'context': _Context(), '_pages': pages}
