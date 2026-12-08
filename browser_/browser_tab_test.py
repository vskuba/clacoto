"""Тесты чтения открытой вкладки — офлайн: список вкладок и ответы CDP подменены."""
import base64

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
