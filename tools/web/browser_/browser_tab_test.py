"""Тесты чтения открытой вкладки — офлайн: список вкладок и ответы CDP подменены."""
import base64
import io
import json
import os
import types
import urllib.request

import pytest

import browser_.browser_tab as tab


def _tabs(cdp=None):
    return [{'id': 'A', 'url': 'https://mail.example/inbox', 'title': 'Inbox', 'ws': 'ws://x/A'},
            {'id': 'B', 'url': 'https://myaccount.payoneer.com/ma/', 'title': 'Payoneer: Home',
             'ws': 'ws://x/B'}]


def test_вкладка_находится_по_куску_адреса(monkeypatch):
    monkeypatch.setattr(tab, 'browser_tab_list', _tabs)
    assert tab.browser_tab_find('PAYONEER')['id'] == 'B'


def test_вкладка_находится_по_заголовку(monkeypatch):
    monkeypatch.setattr(tab, 'browser_tab_list', _tabs)
    assert tab.browser_tab_find('inbox')['id'] == 'A'


def test_нет_вкладки_говорит_что_открыто(monkeypatch):
    monkeypatch.setattr(tab, 'browser_tab_list', _tabs)
    with pytest.raises(LookupError, match='mail.example'):
        tab.browser_tab_find('bank')


class _Sock:
    def close(self):
        pass


def test_чтение_текста_и_кадра(monkeypatch, tmp_path):
    calls = []

    def fake_call(sock, call_id, method, params):
        calls.append(method)
        if method == 'Runtime.evaluate':
            return {'result': {'value': {'text': 'Balances\n0.00 USD', 'truncated': False}}}
        if method == 'Page.getLayoutMetrics':
            return {'cssContentSize': {'width': 100, 'height': 200}}
        return {'data': base64.b64encode(b'PNG').decode()}

    monkeypatch.setattr(tab, 'browser_tab_list', _tabs)
    monkeypatch.setattr(tab, 'adb_ws_open', lambda url, timeout: _Sock())
    monkeypatch.setattr(tab, '_call', fake_call)
    shot = tmp_path / 's.png'
    page = tab.browser_tab_read('payoneer', shot=str(shot))
    assert '0.00 USD' in page['text']
    assert page['url'].startswith('https://myaccount.payoneer.com')
    assert shot.read_bytes() == b'PNG'
    assert calls == ['Runtime.evaluate', 'Page.getLayoutMetrics', 'Page.captureScreenshot']


def test_вызов_пропускает_чужие_сообщения(monkeypatch):
    answers = iter(['{"method": "Page.loadEventFired"}', '{"id": 7, "result": {"ok": 1}}'])
    monkeypatch.setattr(tab, 'adb_ws_send', lambda sock, payload: None)
    monkeypatch.setattr(tab, 'adb_ws_recv', lambda sock: next(answers))
    assert tab._call(None, 7, 'X', {}) == {'ok': 1}


class _Clock:
    """Часы без ожидания: монотонное время шагает от вызова к вызову, sleep не ждёт."""

    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        self.t += 0.2
        return self.t

    def sleep(self, seconds):
        pass


def _http(answers, seen):
    """DevTools HTTP: каждое обращение к порту записывается, ответ — из очереди."""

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
    while True:  # дальше текст стоит на месте — страница дорисовалась
        yield {'ready': 'complete', 'href': 'https://x.test/a', 'title': 'A page', 'chars': 200}


def test_открытие_читает_и_закрывает_свою_вкладку(monkeypatch):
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
        'адрес уходит закодированным в json/new'
    assert ('PUT', 'http://127.0.0.1:9223/json/close/T') in seen


def test_открытие_с_флагом_keep_вкладку_не_закрывает(monkeypatch):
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


def test_chrome_отвечает_никакого_запуска(monkeypatch):
    seen = []
    answers = iter([{'Browser': 'Chrome/141.0', 'webSocketDebuggerUrl': 'ws://x/devtools/browser'}])
    monkeypatch.setattr(urllib.request, 'urlopen', _http(answers, seen))
    monkeypatch.setattr(tab.subprocess, 'Popen',
                        lambda *a, **kw: pytest.fail('живой Chrome запускать не надо'))
    out = tab.browser_tab_chrome()
    assert out == {'started': False, 'browser': 'Chrome/141.0',
                   'ws': 'ws://x/devtools/browser'}


def test_mёртвый_порт_поднимает_chrome_отвязанно(monkeypatch):
    seen = []
    answers = iter([ConnectionRefusedError('порт пуст'),
                    {'Browser': 'Chrome/141.0', 'webSocketDebuggerUrl': 'ws://x/devtools/browser'}])
    monkeypatch.setattr(urllib.request, 'urlopen', _http(answers, seen))
    launched = {}

    def popen(argv, **kwargs):
        launched['argv'], launched['kwargs'] = argv, kwargs
        return types.SimpleNamespace(pid=4242)

    monkeypatch.setattr(tab.subprocess, 'Popen', popen)
    monkeypatch.setattr(tab, 'time', _Clock())
    out = tab.browser_tab_chrome(url='https://www.upwork.com')
    assert out['started'] is True and out['pid'] == 4242
    assert launched['kwargs']['start_new_session'] is True, 'иначе умрёт вместе с сессией агента'
    assert launched['kwargs']['stderr'] is tab.subprocess.DEVNULL
    argv = launched['argv']
    assert argv[0] == tab.BROWSER_TAB_CHROME_BIN
    assert f"--user-data-dir={os.path.expanduser(tab.BROWSER_TAB_CHROME_PROFILE)}" in argv
    assert '--remote-debugging-port=9223' in argv and '--no-first-run' in argv
    assert argv[-1] == 'https://www.upwork.com'
