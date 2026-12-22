"""DOM watcher tests — offline: pages and contexts are substitutes, the JS is checked by text.

Whether a page is worth watching or not is decided by parsing functions on live
Python structures: the batch assembler, the record limit with a lost counter,
the start/stop/info/take commands, and the substitution of constants into the page script.
"""
import asyncio
import time

import clacoto_tools.browser.browser_watch as watch


# ————— the page script —————

def test_page_js_has_no_unsubstituted_placeholders():
    js = watch.BROWSER_WATCH_JS
    for token in ('__KEY__', '__FLUSH__', '__TEXT_LIMIT__', '__BATCH_LIMIT__', '__SELECTOR_ONE__'):
        assert token not in js
    assert watch.BROWSER_WATCH_KEY in js
    assert str(watch.BROWSER_WATCH_FLUSH_MS) in js
    assert str(watch.BROWSER_WATCH_BATCH_LIMIT) in js
    assert 'const selectorOf = ' in js and '(el) => {' in js, 'the selector is substituted, not cut out'


# ————— batches from the page —————

def test_batch_put_appends_rows_with_timestamp():
    entry = _entry()
    entry['watch'] = _state()
    watch._batch_put(entry, {'rows': [{'kind': 'added', 'selector': 'ul.chat',
                                       'text': 'hi'}], 'dropped': 0})
    assert len(entry['watch']['rows']) == 1
    row = entry['watch']['rows'][0]
    assert row['kind'] == 'added' and row['text'] == 'hi' and row['at']


def test_batch_put_evicts_oldest_and_counts_lost():
    entry = _entry(watch_state=_state(limit=2,
                                      rows=[{'kind': 'old', 'selector': '', 'text': '', 'at': 'x'}]))
    for i in range(3):
        watch._batch_put(entry, {'rows': [{'kind': 'n', 'selector': '', 'text': str(i)}]})

    assert [r['text'] for r in entry['watch']['rows']] == ['1', '2']
    assert entry['watch']['dropped'] == 2, 'a dropped thing must not vanish silently'


def test_batch_put_truncates_fields_and_skips_garbage():
    entry = _entry(watch_state=_state(limit=10))
    watch._batch_put(entry, {'rows': [
        {'kind': 'k' * 50, 'selector': 's' * 900, 'text': 't' * 900},
        'not a dict',
        {'kind': 'childList'},
    ], 'dropped': 4})

    assert len(entry['watch']['rows']) == 2
    assert len(entry['watch']['rows'][0]['kind']) == 20
    assert len(entry['watch']['rows'][0]['selector']) == 500
    assert len(entry['watch']['rows'][0]['text']) == watch.BROWSER_WATCH_TEXT_LIMIT
    assert entry['watch']['rows'][1]['text'] == ''
    assert entry['watch']['dropped'] == 4


def test_batch_put_survives_broken_payload_and_missing_state():
    watch._batch_put({}, {'rows': []})                    # no watcher — silently

    entry = _entry(watch_state=_state())
    watch._batch_put(entry, 'not a dict')                 # junk from the window — silently
    watch._batch_put(entry, {'rows': 'not a list'})
    watch._batch_put(entry, {'dropped': 3})               # without rows — only the counter
    assert entry['watch']['rows'] == [] and entry['watch']['dropped'] == 3


# ————— commands —————

def test_start_installs_once_and_resets_rows(monkeypatch):
    entry = _entry()
    _patch_pages(monkeypatch, [])

    info = asyncio.run(watch.browser_watch_start(entry, selector='ul.chat', attributes=False))
    assert info['live'] is True and info['selector'] == 'ul.chat'
    assert entry['context'].binds == [watch.BROWSER_WATCH_BINDING]
    assert len(entry['context'].scripts) == 1, 'the init script is put once'
    assert 'page' in entry['context'].events, 'a popped-up window must fall under watching'

    entry['watch']['rows'] = [{'kind': 'old', 'selector': '', 'text': '', 'at': 'x'}]
    asyncio.run(watch.browser_watch_start(entry))
    assert entry['watch']['rows'] == [], 'a repeated start begins the history from a clean slate'
    assert len(entry['context'].scripts) == 1


def test_start_defaults_and_string_limit(monkeypatch):
    entry = _entry()
    _patch_pages(monkeypatch, [])
    info = asyncio.run(watch.browser_watch_start(entry, limit='120'))
    assert info['selector'] == 'body'
    assert entry['watch']['limit'] == 120, 'the limit arrives even as a string from the form'


def test_start_wakes_live_pages_with_options(monkeypatch):
    page = _Page()
    entry = _entry(pages=[page])
    _patch_pages(monkeypatch, [page])
    asyncio.run(watch.browser_watch_start(entry, selector='ul.chat', attributes=True))
    assert len(page.evals) == 2, 'the script, the load wait, the start with the setting'
    assert 'w.start' in page.evals[-1]


def test_stop_drops_state_and_stops_pages(monkeypatch):
    page = _Page()
    rows = [{'kind': 'r', 'selector': '', 'text': 'x', 'at': 't'}]
    entry = _entry(pages=[page], watch_state=_state(rows=rows))
    _patch_pages(monkeypatch, [page])

    assert asyncio.run(watch.browser_watch_stop(entry)) == rows
    assert 'watch' not in entry, 'the last watcher removes both the script and the state'
    assert any('w.stop' in js for js in page.evals)
    assert page.evals.count(watch.BROWSER_WATCH_JS) <= 1


def test_stop_without_watch_is_empty(monkeypatch):
    _patch_pages(monkeypatch, [])
    assert asyncio.run(watch.browser_watch_stop(_entry())) == []


def test_info_shape_with_and_without_watcher():
    assert watch.browser_watch_info(None) == {'live': False, 'rows': 0, 'dropped': 0,
                                             'selector': '', 'uptime_sec': 0}

    state = _state(rows=[{'kind': 'r', 'selector': '', 'text': 'x', 'at': 't'}],
                   dropped=5, started_at=time.time() - 10)
    info = watch.browser_watch_info(state)
    assert info['live'] is True and info['rows'] == 1 and info['dropped'] == 5
    assert info['selector'] == 'body' and info['uptime_sec'] >= 10


def test_take_clears_by_default_and_keeps_on_demand():
    rows = [{'kind': 'r', 'selector': '', 'text': 'x', 'at': 't'}]
    entry = _entry(watch_state=_state(rows=rows))

    assert watch.browser_watch_take(entry, clear=False) == rows
    assert entry['watch']['rows'] == rows
    assert watch.browser_watch_take(entry) == rows
    assert entry['watch']['rows'] == [] and entry['watch']['dropped'] == 0

    entry.pop('watch')
    assert watch.browser_watch_take(entry) == []


# ————— the page outfit —————

def test_install_puts_binding_script_and_listener_once():
    entry = _entry()
    asyncio.run(watch._install(entry))
    assert entry['watch_installed'] is True
    assert entry['context'].binds == [watch.BROWSER_WATCH_BINDING]
    assert entry['context'].scripts == [watch.BROWSER_WATCH_JS]

    asyncio.run(watch._install(entry))
    assert len(entry['context'].binds) == 1


def test_page_start_scripts_page_and_starts_with_options():
    page = _Page()
    asyncio.run(watch._page_start(page, {'selector': 'ul.chat', 'attributes': True}))
    assert page.evals[0] == watch.BROWSER_WATCH_JS, 'already open windows get the script here'
    assert 'w.start(opts)' in page.evals[-1]


def test_page_start_skips_dead_page():
    page = _Page(closed=True)
    asyncio.run(watch._page_start(page, {'selector': 'body'}))
    assert page.evals == []


def test_page_arm_arms_without_wait_then_starts():
    """Catching up with a popped-up window: wait for the document and switch watching on by the setting."""
    page = _Page()
    asyncio.run(watch._page_arm(page, _state(selector='ul.chat')))
    assert page.evals == [('load', 'domcontentloaded'), watch.BROWSER_WATCH_JS, page.evals[2]]
    assert 'w.start(opts)' in page.evals[-1]


def test_page_stop_silent_for_dead_page():
    page = _Page(closed=True)
    asyncio.run(watch._page_stop(page))
    assert page.evals == []


class _Page:
    def __init__(self, closed=False):
        self.closed = closed
        self.evals = []

    def is_closed(self):
        return self.closed

    async def evaluate(self, js, arg=None):
        self.evals.append(js)

    async def wait_for_load_state(self, state):
        self.evals.append(('load', state))


class _Context:
    def __init__(self):
        self.binds = []
        self.scripts = []
        self.events = []

    async def expose_binding(self, name=None, addBinding=None, world=None):
        self.binds.append(name)

    async def add_init_script(self, script):
        self.scripts.append(script)

    def on(self, event, handler):
        self.events.append(event)


def _entry(pages=(), context=None, watch_state=None):
    context = context or _Context()
    entry = {'context': context, 'session_id': 's1'}
    entry['pages'] = list(pages)
    context.pages = entry['pages']
    if watch_state is not None:
        entry['watch'] = watch_state
    return entry


def _state(limit=3, rows=None, dropped=0, **kwargs):
    state = {'rows': rows if rows is not None else [], 'dropped': dropped,
             'limit': limit, 'live': True, 'selector': 'body'}
    state.update(kwargs)
    return state


def _patch_pages(monkeypatch, pages):
    monkeypatch.setattr(watch, 'browser_pool_pages', lambda entry: pages)
