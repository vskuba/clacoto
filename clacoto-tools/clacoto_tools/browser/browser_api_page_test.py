"""Tests for the live-session HTTP-API: record picking, schemas, option plumbing — offline.

No browser, no HTTP server: the pool and neighbouring modules are replaced, pydantic schemas
are called directly. Separately — the cookie handle: it is built over the real
`browser_cookie` functions, so it is tested with live state parsing.
"""
import asyncio

import pytest


# ————— session picking —————

def test_entry_missing_is_404(monkeypatch):
    _patch_entry(monkeypatch, None)

    with pytest.raises(HTTPException) as e:
        asyncio.run(page_api.browser_api_page_read('s1', page_api.BrowserPageRead()))
    assert e.value.status_code == 404


def test_entry_dead_content_is_409(monkeypatch):
    """The session exists but its content is dead — 409: a 404 would say there is no session."""
    _patch_entry(monkeypatch, _entry(closed=True))

    with pytest.raises(HTTPException) as e:
        asyncio.run(page_api.browser_api_page_read('s1', page_api.BrowserPageRead()))
    assert e.value.status_code == 409


def test_every_handler_refuses_dead_content(monkeypatch):
    _patch_entry(monkeypatch, _entry(closed=True))

    for handler, args in [
        (page_api.browser_api_page_capture, (page_api.BrowserPageCapture(),)),
        (page_api.browser_api_page_watch_start, (page_api.BrowserPageWatch(),)),
        (page_api.browser_api_page_console_start, (page_api.BrowserPageConsole(),)),
        (page_api.browser_api_page_cookie, ('',)),
    ]:
        with pytest.raises(HTTPException) as e:
            asyncio.run(handler('s1', *args))
        assert e.value.status_code == 409, handler


# ————— schemas —————

def test_max_chars_bounds():
    assert page_api.BrowserPageRead().limit > 0
    with pytest.raises(ValidationError):
        page_api.BrowserPageRead(limit=99)
    with pytest.raises(ValidationError):
        page_api.BrowserPageRead(limit=200001)


def test_capture_quality_bounds():
    assert page_api.BrowserPageCapture().quality == page_api.BROWSER_CAPTURE_QUALITY
    with pytest.raises(ValidationError):
        page_api.BrowserPageCapture(quality=9)
    with pytest.raises(ValidationError):
        page_api.BrowserPageCapture(quality=101)


def test_state_save_name_required():
    with pytest.raises(ValidationError):
        page_api.BrowserPageStateSave(name='')
    with pytest.raises(ValidationError):
        page_api.BrowserPageStateSave(name='long' * 20)


# ————— watcher and console option plumbing —————

def test_watch_start_omits_zero_limit(monkeypatch):
    """`limit=0` means "as default" — options must not contain it."""
    seen = {}

    async def _start(entry, **options):
        seen.update(options)
        return {'live': True}

    _patch_entry(monkeypatch, _entry())
    monkeypatch.setattr(page_api, 'browser_watch_start', _start)

    asyncio.run(page_api.browser_api_page_watch_start(
        's1', page_api.BrowserPageWatch(selector='form', attributes=True)))

    assert 'limit' not in seen
    assert seen['selector'] == 'form' and seen['attributes'] is True


def test_watch_start_passes_explicit_limit(monkeypatch):
    seen = {}

    async def _start(entry, **options):
        seen.update(options)
        return {}

    _patch_entry(monkeypatch, _entry())
    monkeypatch.setattr(page_api, 'browser_watch_start', _start)

    asyncio.run(page_api.browser_api_page_watch_start(
        's1', page_api.BrowserPageWatch(limit=25)))

    assert seen['limit'] == 25


def test_watch_get_asks_take_with_clear_flag(monkeypatch):
    taken = []
    _patch_entry(monkeypatch, _entry(watch=None))
    monkeypatch.setattr(page_api, 'browser_watch_take',
                        lambda entry, clear: (taken.append(clear), [{'m': 1}])[1])
    monkeypatch.setattr(page_api, 'browser_watch_info', lambda w: {'live': False})

    answer = asyncio.run(page_api.browser_api_page_watch_get('s1', clear=False))

    assert taken == [False] and answer['total'] == 1


def test_console_start_filter_and_limit(monkeypatch):
    seen = {}
    _patch_entry(monkeypatch, _entry())
    monkeypatch.setattr(page_api, 'browser_console_session_start',
                        lambda entry, **kw: (seen.update(kw), {'rows': []})[1])
    monkeypatch.setattr(page_api, 'browser_console_info', lambda state: {'live': True})

    asyncio.run(page_api.browser_api_page_console_start(
        's1', page_api.BrowserPageConsole(filter='TypeError')))

    assert seen == {'text_filter': 'TypeError'}


def test_console_get_passes_kinds_over_stored_rows(monkeypatch):
    """Picking works over what accumulated: `kinds` reaches `browser_console_rows` as a string."""
    seen = {}
    state = {'rows': [{'kind': 'error', 'text': 'boom'}]}
    _patch_entry(monkeypatch, _entry(console=state))
    real_rows = page_api.browser_console_rows

    def _rows(st, text_filter='', kinds=''):
        seen.update({'same_state': st is state, 'filter': text_filter, 'kinds': kinds})
        return real_rows(st, text_filter=text_filter, kinds=kinds)

    monkeypatch.setattr(page_api, 'browser_console_rows', _rows)
    monkeypatch.setattr(page_api, 'browser_console_info', lambda s: {'live': True})

    answer = asyncio.run(page_api.browser_api_page_console_get('s1', kinds='error'))

    assert seen['same_state'] and seen['kinds'] == 'error'
    assert answer['total'] == 1


# ————— cookie handle over real parsers —————

STATE = {'cookies': [
    {'name': 'sid', 'domain': '.site.com', 'path': '/', 'value': '42',
     'expires': 2 ** 31 - 1, 'secure': True},
    {'name': 'adm', 'domain': 'other.com', 'path': '/admin', 'value': 'x', 'expires': -1},
]}


def test_cookie_endpoint_renders_state(monkeypatch):
    async def _state(sid):
        return STATE

    monkeypatch.setattr(page_api, 'browser_pool_storage_state', _state)
    _patch_entry(monkeypatch, _entry())

    answer = asyncio.run(page_api.browser_api_page_cookie('s1', url='https://a.site.com/x'))

    assert answer['header'] == 'sid=42'
    assert 'sid' in answer['netscape'] and answer['netscape'].startswith('# Netscape')
    assert answer['expiry']['total'] == 2


def test_cookie_endpoint_without_url_gives_empty_header(monkeypatch):
    async def _state(sid):
        return STATE

    monkeypatch.setattr(page_api, 'browser_pool_storage_state', _state)
    _patch_entry(monkeypatch, _entry())

    assert asyncio.run(page_api.browser_api_page_cookie('s1'))['header'] == ''


def test_cookie_endpoint_unknown_session_is_404(monkeypatch):
    async def _state(sid):
        raise KeyError(sid)

    monkeypatch.setattr(page_api, 'browser_pool_storage_state', _state)
    _patch_entry(monkeypatch, _entry())

    with pytest.raises(HTTPException) as e:
        asyncio.run(page_api.browser_api_page_cookie('s1', url='https://a.site.com'))
    assert e.value.status_code == 404


def test_cookie_save_bad_name_is_422(monkeypatch):
    async def _state(sid):
        return STATE

    def _save(state, name):
        raise ValueError('login state name is empty')

    monkeypatch.setattr(page_api, 'browser_pool_storage_state', _state)
    monkeypatch.setattr(page_api, 'browser_cookie_state_save', _save)
    _patch_entry(monkeypatch, _entry())

    with pytest.raises(HTTPException) as e:
        asyncio.run(page_api.browser_api_page_cookie_save(
            's1', page_api.BrowserPageStateSave(name='...')))
    assert e.value.status_code == 422


def test_cookie_save_reports_path_and_expiry(monkeypatch):
    async def _state(sid):
        return STATE

    monkeypatch.setattr(page_api, 'browser_pool_storage_state', _state)
    monkeypatch.setattr(page_api, 'browser_cookie_state_save',
                        lambda state, name: f'/tmp/browser_state/{name}.json')
    _patch_entry(monkeypatch, _entry())

    answer = asyncio.run(page_api.browser_api_page_cookie_save(
        's1', page_api.BrowserPageStateSave(name='trial')))

    assert answer['name'] == 'trial'
    assert answer['path'].endswith('trial.json')
    assert answer['expiry']['total'] == 2


def test_cookie_list_counts_states(monkeypatch):
    monkeypatch.setattr(page_api, 'browser_cookie_state_list',
                        lambda: [{'name': 'a'}, {'name': 'b'}])

    assert asyncio.run(page_api.browser_api_page_cookie_list()) == {
        'states': [{'name': 'a'}, {'name': 'b'}], 'total': 2}


# ————— capture/pdf: parameter plumbing only —————

def test_capture_passes_selector_quality(monkeypatch):
    seen = {}

    async def _shot(p, selector='', full_page=False, quality=0):
        seen.update({'selector': selector, 'full_page': full_page, 'quality': quality})
        return {'image': 'data:', 'bytes': 1, 'error': ''}

    _patch_entry(monkeypatch, _entry())
    monkeypatch.setattr(page_api, 'browser_capture_shot', _shot)

    asyncio.run(page_api.browser_api_page_capture(
        's1', page_api.BrowserPageCapture(selector='#pay', quality=90)))

    assert seen == {'selector': '#pay', 'full_page': False, 'quality': 90}


def test_pdf_landscape_flag_reaches_capture(monkeypatch):
    seen = {}

    async def _pdf(p, landscape=False):
        seen['landscape'] = landscape
        return {'pdf': 'data:', 'bytes': 3, 'error': ''}

    _patch_entry(monkeypatch, _entry())
    monkeypatch.setattr(page_api, 'browser_capture_pdf', _pdf)

    asyncio.run(page_api.browser_api_page_pdf('s1', landscape=True))

    assert seen['landscape'] is True


@pytest.fixture(autouse=True, scope='module')
def _fastapi_modules():
    """fastapi (~60 MB RSS, logfire and requests behind it) at run time, not at collection:
    every xdist worker collects every file, so a collection-time import lands in all workers
    at once. With `--dist loadfile` only the worker that owns this file pays. The router
    module builds its routes at import, so it comes here too."""
    global HTTPException, ValidationError, page_api
    from fastapi import HTTPException
    from pydantic import ValidationError
    import clacoto_tools.browser.browser_api_page as page_api
    yield


class _Page:
    def __init__(self, closed=False):
        self._closed = closed

    def is_closed(self):
        return self._closed


def _entry(closed=False, **extra):
    return {'session_id': 's1', 'page': _Page(closed), **extra}


def _patch_entry(monkeypatch, entry):
    monkeypatch.setattr(page_api, 'browser_pool_session_get', lambda sid: entry)
