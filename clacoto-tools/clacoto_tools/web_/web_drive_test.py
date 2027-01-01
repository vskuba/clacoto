"""Tests of the CDP plumbing `web_drive`: event parsing, waiting for the document, the run — offline.

Chrome is not started: `subprocess.Popen`, the `adb_ws_*` transport and the DevTools
target are substituted; the network (`urllib.request.urlopen`) is a dummy too. What is
checked is the decisions, not mock calls: what landed in the console, when a tab counts as
loaded, what a CDP error smells of, and what the run's JS wrapper is built from.
"""
import base64
import json
import socket

import pytest

from clacoto_tools.web_ import web_drive


# ————— parsing DevTools events —————

def test_console_api_joins_args_and_keeps_level():
    """console.log('a', obj): values and descriptions over a space, the level from the event."""
    con = []
    web_drive._record({'method': 'Runtime.consoleAPICalled', 'params': {
        'type': 'warning',
        'args': [{'value': 'a'}, {'description': 'Object'}]}}, con)
    assert con == [{'level': 'warning', 'text': 'a Object'}]


def test_page_error_gets_where_and_line_one_based(monkeypatch):
    """A page's fall: level page-error, `where` url:line, the CDP numbering +1."""
    con = []
    monkeypatch.setattr(web_drive, '_snippet', lambda url, line: 'broken line')
    web_drive._record({'method': 'Runtime.exceptionThrown', 'params': {
        'exceptionDetails': {'url': 'http://h/a.js', 'lineNumber': 4,
                             'exception': {'description': 'TypeError x'}}}}, con)
    assert con[0]['level'] == 'page-error'
    assert con[0]['where'] == 'http://h/a.js:5'
    assert con[0]['text'] == 'TypeError x' and con[0]['chunk'] == 'broken line'


def test_log_entry_info_ignored_error_kept():
    """Log.entryAdded: info is noise, past it; error — into the console with the address."""
    con = []
    web_drive._record({'method': 'Log.entryAdded', 'params': {
        'entry': {'level': 'info', 'text': 'meh'}}}, con)
    web_drive._record({'method': 'Log.entryAdded', 'params': {
        'entry': {'level': 'error', 'text': 'CORS', 'url': 'http://h/a.js',
                  'lineNumber': 9}}}, con)
    assert con == [{'level': 'error', 'text': 'CORS', 'where': 'http://h/a.js:10'}]


def test_snippet_picks_line_or_gives_up_silently(monkeypatch):
    """A piece of source by line number; the network did not answer — empty, not an exception."""
    def fake(url, timeout=3):
        return _Resp(b'one\ntwo\nthree\n')
    monkeypatch.setattr('urllib.request.urlopen', fake)
    assert web_drive._snippet('http://h/a.js', 1) == 'two'

    def dead(url, timeout=3):
        raise OSError('no route')
    monkeypatch.setattr('urllib.request.urlopen', dead)
    assert web_drive._snippet('http://h/a.js', 0) == ''


# ————— addressing and waiting —————

def test_page_target_picks_our_page_among_blank(monkeypatch):
    """Among about:blank and service targets, the page-type one with our URL is taken."""
    pages = [{'type': 'page', 'url': 'about:blank', 'webSocketDebuggerUrl': 'ws://b'},
             {'type': 'other', 'url': 'http://h/p', 'webSocketDebuggerUrl': 'ws://o'},
             {'type': 'page', 'url': 'http://h/p', 'webSocketDebuggerUrl': 'ws://yes'}]
    monkeypatch.setattr('urllib.request.urlopen',
                        lambda *a, **kw: _Resp(json.dumps(pages).encode()))
    assert web_drive._page_target(9222, 'http://h/p') == 'ws://yes'


def test_wait_document_accepts_redirect_and_state(monkeypatch):
    """about:blank — we wait; a redirect to /login?next= with a readyState is a legitimate load."""
    seen = ['about:blank|loading', 'http://h/login?next=%2Fp|interactive']
    calls = []

    def fake_cdp(sock, msg_id, method, params, console, timeout=15.0):
        calls.append(1)
        return {'result': {'value': seen[min(len(calls) - 1, len(seen) - 1)]}}
    monkeypatch.setattr(web_drive, '_cdp', fake_cdp)
    monkeypatch.setattr(web_drive.time, 'sleep', lambda s: None)
    web_drive._wait_document(None, 'http://h/p', [])
    assert len(calls) == 2


def test_wait_document_timeout_is_not_fatal(monkeypatch):
    """The page stayed about:blank after all — an exit without an exception (let the script say)."""
    clock = iter([0.0] + [i for i in range(0, 300)])

    def fake_cdp(sock, msg_id, method, params, console, timeout=15.0):
        return {'result': {'value': 'about:blank|loading'}}
    monkeypatch.setattr(web_drive, '_cdp', fake_cdp)
    monkeypatch.setattr(web_drive.time, 'sleep', lambda s: None)
    monkeypatch.setattr(web_drive.time, 'monotonic', lambda: next(clock))
    web_drive._wait_document(None, 'http://h/p', [])


def test_cdp_returns_result_records_events_and_raises_on_error(monkeypatch):
    """Between the request, events go into the console; an error answer — a RuntimeError in words."""
    inbox = [json.dumps({'method': 'Runtime.consoleAPICalled',
                         'params': {'type': 'log', 'args': [{'value': 'hi'}]}}),
             json.dumps({'id': 1, 'result': {'ok': 1}})]
    monkeypatch.setattr(web_drive, 'adb_ws_send', lambda s, p: None)
    monkeypatch.setattr(web_drive, 'adb_ws_recv', lambda s: inbox.pop(0))
    monkeypatch.setattr(web_drive, '_drain', lambda s, con: None)
    con = []
    assert web_drive._cdp(_Sock(), 1, 'Runtime.enable', {}, con) == {'ok': 1}
    assert con == [{'level': 'log', 'text': 'hi'}]

    monkeypatch.setattr(web_drive, 'adb_ws_recv',
                        lambda s: json.dumps({'id': 1, 'error': {'message': 'no such method'}}))
    with pytest.raises(RuntimeError, match='no such method'):
        web_drive._cdp(_Sock(), 1, 'Bad.method', {}, [])


def test_cdp_timeout_words_name_method_and_budget(monkeypatch):
    """Silent DevTools — a RuntimeError naming the method, and it does not hang."""
    def timeout(sock):
        raise socket.timeout()
    monkeypatch.setattr(web_drive, 'adb_ws_send', lambda s, p: None)
    monkeypatch.setattr(web_drive, 'adb_ws_recv', timeout)
    with pytest.raises(RuntimeError, match='Runtime.enable'):
        web_drive._cdp(_Sock(), 1, 'Runtime.enable', {}, [], timeout=0.05)


def test_eval_refuses_missing_page_and_url_goes_straight(monkeypatch, tmp_path):
    """No local file — a FileNotFoundError; a URL goes into the run without serving."""
    monkeypatch.setattr(web_drive, 'web_shot_browser', lambda: '/bin/chrome')
    with pytest.raises(FileNotFoundError):
        web_drive.web_drive_eval(str(tmp_path / 'nope.html'), 'return 1')

    seen = []
    monkeypatch.setattr(web_drive, '_drive',
                        lambda browser, url, *a, **kw: seen.append(url))
    web_drive.web_drive_eval('https://site.example/x', 'return 1')
    assert seen == ['https://site.example/x']


def test_local_page_is_served_from_its_directory(monkeypatch, tmp_path):
    """Local HTML travels into the run as `served/name.html`, not file://."""
    from contextlib import contextmanager

    @contextmanager
    def serve(directory, port=0):
        assert directory == str(tmp_path)
        yield 'http://127.0.0.1:8123'
    monkeypatch.setattr(web_drive, 'web_shot_serve', serve)
    monkeypatch.setattr(web_drive, 'web_shot_browser', lambda: '/bin/chrome')
    seen = []
    monkeypatch.setattr(web_drive, '_drive',
                        lambda browser, url, *a, **kw: seen.append(url))
    page = tmp_path / 'p.html'
    page.write_text('<html></html>', encoding='utf-8')
    web_drive.web_drive_eval(str(page), 'return 1')
    assert seen == ['http://127.0.0.1:8123/p.html']


def test_drive_runs_wrapper_collects_storage_and_shot(monkeypatch, tmp_path):
    """The run: the wrapper with wait_ms, the value, localStorage as a string, the PNG to disk."""
    shot = tmp_path / 'shot.png'
    argvs, calls = _fake_drive(monkeypatch, tmp_path,
                               {'eval': {'result': {'value': 42}}})

    res = web_drive._drive('/bin/chrome', 'http://h/p', 'return 1 + 1',
                           3000, 'k', str(shot), (100, 200))

    assert res['value'] == 42 and res['storage'] == {'k': 'v1'}
    assert shot.read_bytes() == b'IMG'
    js = calls['eval']
    assert 'return 1 + 1' in js and '3000' in js
    assert '__USER__' not in js and '__WAIT__' not in js
    assert 'localStorage.getItem("k")' in calls['storage']
    assert '--remote-debugging-port=0' in ' '.join(argvs[0])


def test_the_wait_of_the_caller_covers_every_step(monkeypatch, tmp_path):
    """A run allowed 30 s waits 35 s for each answer, the loading included; a short run keeps the usual budget."""
    _fake_drive(monkeypatch, tmp_path, {'eval': {'result': {'value': 1}}})
    answers, waits = web_drive._cdp, []

    def timed(sock, msg_id, method, params, console, timeout=web_drive.WEB_DRIVE_TIMEOUT):
        waits.append(timeout)
        return answers(sock, msg_id, method, params, console, timeout=timeout)
    monkeypatch.setattr(web_drive, '_cdp', timed)

    web_drive._drive('/bin/chrome', 'http://h/p', 'return 1', 30000, 'k', str(tmp_path / 's.png'), (100, 200))
    assert len(waits) >= 5 and set(waits) == {35.0}, waits

    waits.clear()
    web_drive._drive('/bin/chrome', 'http://h/p', 'return 1', 1000, '', '', (100, 200))
    assert min(waits[:3]) == web_drive.WEB_DRIVE_TIMEOUT, waits


def test_drive_wrapper_exception_raises_runtime(monkeypatch, tmp_path):
    """The wrapper itself fell — a RuntimeError with a description, not a silent None."""
    argvs, calls = _fake_drive(monkeypatch, tmp_path,
                               {'eval': {'exceptionDetails':
                                         {'exception': {'description': 'boom'}}}})
    with pytest.raises(RuntimeError, match='boom'):
        web_drive._drive('/bin/chrome', 'http://h/p', 'return 1',
                         1000, (), '', (100, 200))


class _Resp:
    """A urllib answer: a context manager with a .read()."""

    def __init__(self, payload: bytes):
        self._p = payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._p


# ————— one CDP call —————

class _Sock:
    def settimeout(self, t):
        pass

    def close(self):
        pass


# ————— the run in full —————

class _Session:
    def __init__(self, profile):
        self.profile = profile

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _fake_drive(monkeypatch, tmp_path, answers):
    """A `_drive` frame without chrome: the profile in tmp_path, the transport and targets — dummies."""
    argvs, calls = [], {}
    monkeypatch.setattr(web_drive, 'web_shot_browser', lambda: '/bin/chrome')
    monkeypatch.setattr(web_drive, 'web_shot_argv', lambda b, size=None: ['chrome'])
    profile = tmp_path / 'profile'
    profile.mkdir(exist_ok=True)

    def fake_chrome(argv, **kw):
        argvs.append(list(argv))
        return _Session(str(profile))

    monkeypatch.setattr(web_drive, 'web_headless_chrome', fake_chrome)
    monkeypatch.setattr(web_drive, '_wait_port', lambda p: 9222)
    monkeypatch.setattr(web_drive, '_page_target',
                        lambda port, url: 'ws://target')
    monkeypatch.setattr(web_drive, 'adb_ws_open', lambda url: _Sock())

    def fake_cdp(sock, msg_id, method, params, console, timeout=15.0):
        expr = params.get('expression', '')
        if 'location.href' in expr:
            return {'result': {'value': 'http://h/p|complete'}}
        if method == 'Runtime.evaluate' and 'localStorage' in expr:
            calls['storage'] = expr
            return {'result': {'value': 'v1'}}
        if method == 'Runtime.evaluate':
            calls['eval'] = expr
            return answers['eval']
        if method == 'Page.captureScreenshot':
            return {'data': base64.b64encode(b'IMG').decode()}
        return {}
    monkeypatch.setattr(web_drive, '_cdp', fake_cdp)
    return argvs, calls
