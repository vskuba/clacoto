"""Open-tab reading tests — offline: the tab list and the CDP answers are substituted."""
import base64
import io
import json
import os
import types
import urllib.request

import pytest

import clacoto_tools.browser.browser_tab as tab
import clacoto_tools.browser.browser_tab_cdp as cdp


def test_tab_is_found_by_a_piece_of_address(monkeypatch):
    monkeypatch.setattr(cdp, 'browser_tab_cdp_list', _tabs)
    assert tab.browser_tab_find('PAYONEER')['id'] == 'B'


def test_tab_is_found_by_title(monkeypatch):
    monkeypatch.setattr(cdp, 'browser_tab_cdp_list', _tabs)
    assert tab.browser_tab_find('inbox')['id'] == 'A'


def test_missing_tab_lists_what_is_open(monkeypatch):
    monkeypatch.setattr(cdp, 'browser_tab_cdp_list', _tabs)
    with pytest.raises(LookupError, match='mail.example'):
        tab.browser_tab_find('bank')


def test_reading_text_and_frame(monkeypatch, tmp_path):
    calls = []

    def fake_call(sock, call_id, method, params):
        calls.append(method)
        if method == 'Runtime.evaluate':
            return {'result': {'value': {'text': 'Balances\n0.00 USD', 'truncated': False}}}
        if method == 'Page.getLayoutMetrics':
            return {'cssContentSize': {'width': 100, 'height': 200}}
        return {'data': base64.b64encode(b'PNG').decode()}

    monkeypatch.setattr(cdp, 'browser_tab_cdp_list', _tabs)
    monkeypatch.setattr(tab, 'adb_ws_open', lambda url, timeout: _Sock())
    monkeypatch.setattr(tab, '_call', fake_call)
    shot = tmp_path / 's.png'
    page = tab.browser_tab_read('payoneer', shot=str(shot))
    assert '0.00 USD' in page['text']
    assert page['url'].startswith('https://myaccount.payoneer.com')
    assert shot.read_bytes() == b'PNG'
    assert calls == ['Runtime.evaluate', 'Page.getLayoutMetrics', 'Page.captureScreenshot']


def test_call_skips_foreign_messages(monkeypatch):
    answers = iter(['{"method": "Page.loadEventFired"}', '{"id": 7, "result": {"ok": 1}}'])
    monkeypatch.setattr(cdp, 'adb_ws_send', lambda sock, payload: None)
    monkeypatch.setattr(cdp, 'adb_ws_recv', lambda sock: next(answers))
    assert cdp._call(None, 7, 'X', {}) == {'ok': 1}


def test_opening_reads_and_closes_its_own_tab(monkeypatch):
    seen, prog = [], _progress()
    answers = iter([{'id': 'T', 'url': '', 'webSocketDebuggerUrl': 'ws://x/T'}, {'result': True}])
    monkeypatch.setattr(urllib.request, 'urlopen', _http(answers, seen))
    monkeypatch.setattr(tab, 'adb_ws_open', lambda url, timeout: _Sock())

    def fake_call(sock, call_id, method, params):
        if tab.BROWSER_TAB_PROGRESS_JS in params['expression']:
            return {'result': {'value': next(prog)}}
        return {'result': {'value': {'text': 'Job posted today', 'truncated': False}}}

    monkeypatch.setattr(tab, '_call', fake_call)
    monkeypatch.setattr(tab, 'time', _Clock())
    page = tab.browser_tab_open('https://x.test/a')
    assert page['id'] == 'T' and page['title'] == 'A page'
    assert page['text'] == 'Job posted today' and page['chars'] == len('Job posted today')
    assert any(u.startswith('http://127.0.0.1:9223/json/new?https%3A%2F%2Fx.test%2Fa') for m, u in seen), \
        'the address goes url-encoded into json/new'
    assert ('PUT', 'http://127.0.0.1:9223/json/close/T') in seen


def test_opening_with_keep_flag_does_not_close_the_tab(monkeypatch):
    seen, prog = [], _progress()
    answers = iter([{'id': 'T', 'url': '', 'webSocketDebuggerUrl': 'ws://x/T'}])
    monkeypatch.setattr(urllib.request, 'urlopen', _http(answers, seen))
    monkeypatch.setattr(tab, 'adb_ws_open', lambda url, timeout: _Sock())

    def fake_call(sock, call_id, method, params):
        if tab.BROWSER_TAB_PROGRESS_JS in params['expression']:
            return {'result': {'value': next(prog)}}
        return {'result': {'value': {'text': 'kept open', 'truncated': False}}}

    monkeypatch.setattr(tab, '_call', fake_call)
    monkeypatch.setattr(tab, 'time', _Clock())
    page = tab.browser_tab_open('https://x.test/a', close=False)
    assert page['text'] == 'kept open'
    assert not any('json/close' in u for m, u in seen)


def test_chrome_answering_means_no_launch(monkeypatch):
    seen = []
    answers = iter([{'Browser': 'Chrome/141.0', 'webSocketDebuggerUrl': 'ws://x/devtools/browser'}])
    monkeypatch.setattr(urllib.request, 'urlopen', _http(answers, seen))
    monkeypatch.setattr(tab.subprocess, 'Popen',
                        lambda *a, **kw: pytest.fail('no need to launch live Chrome'))
    out = tab.browser_tab_chrome()
    assert out == {'started': False, 'browser': 'Chrome/141.0',
                   'ws': 'ws://x/devtools/browser'}


def test_dead_port_launches_chrome_detached(monkeypatch):
    seen = []
    answers = iter([ConnectionRefusedError('port is empty'),
                    {'Browser': 'Chrome/141.0', 'webSocketDebuggerUrl': 'ws://x/devtools/browser'}])
    monkeypatch.setattr(urllib.request, 'urlopen', _http(answers, seen))
    launched = {}

    def popen(argv, **kwargs):
        launched['argv'], launched['kwargs'] = argv, kwargs
        return types.SimpleNamespace(pid=4242)

    monkeypatch.setattr(tab.subprocess, 'Popen', popen)
    monkeypatch.setattr(tab, 'time', _Clock())
    monkeypatch.setattr(tab, 'BROWSER_TAB_CHROME_PROFILE', '/prof/.chrome')
    out = tab.browser_tab_chrome(url='https://www.upwork.com')
    assert out['started'] is True and out['pid'] == 4242
    assert launched['kwargs']['start_new_session'] is True, 'otherwise it dies with the agent session'
    assert launched['kwargs']['stderr'] is tab.subprocess.DEVNULL
    argv = launched['argv']
    assert argv[0] == tab.BROWSER_TAB_CHROME_BIN
    assert '--user-data-dir=/prof/.chrome' in argv
    assert '--remote-debugging-port=9223' in argv and '--no-first-run' in argv
    assert argv[-1] == 'https://www.upwork.com'


# ————— profile resolution: env / .clacoto/.env / auto-detect / default —————

def test_profile_from_real_environment(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setattr(tab, 'BROWSER_TAB_CHROME_PROFILE', '')
    monkeypatch.setenv('BROWSER_TAB_CHROME_PROFILE', '~/env-chrome')
    assert tab.browser_tab_chrome_profile() == str(tmp_path / 'env-chrome')


def test_profile_from_machine_local_env(tmp_path, monkeypatch):
    """The project machine file `.clacoto/.env` names the profile when the env stays silent."""
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(tmp_path))
    monkeypatch.delenv('CLACOTO_LOCAL_ENV', raising=False)
    monkeypatch.delenv('BROWSER_TAB_CHROME_PROFILE', raising=False)
    monkeypatch.setattr(tab, 'BROWSER_TAB_CHROME_PROFILE', '')
    cfg = tmp_path / '.clacoto'
    cfg.mkdir(parents=True)
    (cfg / '.env').write_text('BROWSER_TAB_CHROME_PROFILE=~/file-chrome\n', encoding='utf-8')
    assert tab.browser_tab_chrome_profile() == str(tmp_path / 'file-chrome')


def test_profile_autodetects_newest_home_chrome_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('BROWSER_TAB_CHROME_PROFILE', raising=False)
    monkeypatch.setattr(tab, 'BROWSER_TAB_CHROME_PROFILE', '')
    old, new = tmp_path / '.old-chrome', tmp_path / '.new-chrome'
    old.mkdir()
    new.mkdir()
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))
    assert tab.browser_tab_chrome_profile() == str(new)


def test_profile_default_when_nothing_found(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('BROWSER_TAB_CHROME_PROFILE', raising=False)
    monkeypatch.setattr(tab, 'BROWSER_TAB_CHROME_PROFILE', '')
    assert tab.browser_tab_chrome_profile() == str(tmp_path / '.chrome')


def _tabs(cdp=None):
    return [{'id': 'A', 'url': 'https://mail.example/inbox', 'title': 'Inbox', 'ws': 'ws://x/A'},
            {'id': 'B', 'url': 'https://myaccount.payoneer.com/ma/', 'title': 'Payoneer: Home',
             'ws': 'ws://x/B'}]


def _http(answers, seen):
    """DevTools HTTP: every trip to the port is logged, the answer is from a queue."""

    def fake(req, timeout=None):
        url = getattr(req, 'full_url', req)
        seen.append((getattr(req, 'method', 'GET'), url))
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(json.dumps(answer).encode())

    return fake


def _progress():
    yield {'ready': 'loading', 'href': 'https://x.test/a', 'title': 'A page', 'chars': 10}
    yield {'ready': 'complete', 'href': 'https://x.test/a', 'title': 'A page', 'chars': 90}
    while True:  # further on the text stands still — the page finished drawing
        yield {'ready': 'complete', 'href': 'https://x.test/a', 'title': 'A page', 'chars': 200}


class _Sock:
    def close(self):
        pass


class _Clock:
    """A clock without waiting: monotonic time steps from call to call, sleep does not wait."""

    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        self.t += 0.2
        return self.t

    def sleep(self, seconds):
        pass
