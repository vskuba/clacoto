"""Тесты браузерного потока — офлайн: живой браузер не поднимается.

Проверяются решения, которые живут без Chromium: разбор шагов из командной
строки (порядок между разными флагами!), цепочка редиректов из записанных
событий, замазывание секретов и обход кадров при клике. Клики и ожидание
адреса — на подставных страницах: важно не то, что Playwright умеет, а что
мы зовём его в правильном порядке и не молчим, когда элемента нет.
"""
import re

import pytest

import browser_.browser_flow as flow
from browser_.browser_flow import (browser_flow_chain_table, browser_flow_clean,
                                   browser_flow_click_text, browser_flow_redirect_chain,
                                   browser_flow_steps, browser_flow_url_matches,
                                   browser_flow_wait_url)


# ————— шаги из командной строки —————

def test_steps_keep_order_across_flags():
    """Смешанные флаги идут порядком аргументов команды, а не группами по типу."""
    steps = browser_flow_steps([('click', 'Оплатити'), ('wait-url', '/return'),
                                ('click', 'Cancel'), ('wait-ms', '4000')])
    assert [(s['kind'], s['value']) for s in steps] == [
        ('click', 'Оплатити'), ('wait_url', '/return'), ('click', 'Cancel'), ('wait_ms', 4000)]


def test_steps_accept_flag_spellings():
    kinds = {s['kind'] for s in browser_flow_steps(
        [('--click', 'a'), ('--wait-url', 'b'), ('--wait-ms', '10'), ('wait_url', 'c')])}
    assert kinds == {'click', 'wait_url', 'wait_ms'}


def test_steps_reject_broken_values():
    with pytest.raises(ValueError):
        browser_flow_steps([('click', 'отмена(')])          # неразборчивая регулярка
    with pytest.raises(ValueError):
        browser_flow_steps([('wait-ms', 'полсекунды')])     # не целое
    with pytest.raises(ValueError):
        browser_flow_steps([('wait-ms', '-5')])             # отрицательная пауза
    with pytest.raises(ValueError):
        browser_flow_steps([('wait-url', '')])              # пустая подстрока
    with pytest.raises(ValueError):
        browser_flow_steps([('hover', 'что-то')])           # неизвестный шаг


# ————— ожидание адреса —————

def test_url_matches():
    assert browser_flow_url_matches('https://shop/return?txn=1', '/return')
    assert not browser_flow_url_matches('https://shop/cancel', '/return')
    assert browser_flow_url_matches('https://any', '')       # пустая — «уже»


class _Page:
    """Подставная вкладка: адрес меняется по счётчику пауз, как на живом редиректе."""

    def __init__(self, urls):
        self._urls, self.url, self.pauses = urls, urls[0], 0

    def wait_for_timeout(self, ms):
        self.pauses += 1
        self.url = self._urls[min(self.pauses, len(self._urls) - 1)]


def test_wait_url_polls_until_substring_appears():
    page = _Page(['https://provider/pay', 'https://provider/wait', 'https://shop/return'])
    browser_flow_wait_url(page, '/return', timeout_ms=5000)
    assert page.pauses == 2


def test_wait_url_times_out():
    page = _Page(['https://provider/stuck'])
    with pytest.raises(TimeoutError):
        browser_flow_wait_url(page, '/return', timeout_ms=0)


# ————— клик по тексту —————

class _Loc:
    def __init__(self, frame):
        self.frame = frame

    def or_(self, other):
        return self                      # слияние ролей fake-странице не нужно

    def filter(self, **kw):
        self.frame.filters.append(kw)
        return self

    @property
    def first(self):
        return self

    def click(self, timeout=None):
        if not self.frame.clickable:
            raise TimeoutError('элемента нет')
        self.frame.clicked = timeout


class _Frame:
    def __init__(self, url, clickable=False):
        self.url, self.clickable, self.roles, self.clicked = url, clickable, [], None
        self.filters = []

    def get_by_role(self, role, name=None):
        self.roles.append((role, name))
        return _Loc(self)

    def locator(self, selector):
        return _Loc(self)


class _Pages:
    def __init__(self, frames):
        self.frames = frames


def test_click_takes_first_clickable_frame():
    """Кнопка живёт во вложенном фрейме — обход обязан дойти до него и не бить по чужому."""
    outer, inner = _Frame('https://provider'), _Frame('https://provider/iframe', clickable=True)
    got = browser_flow_click_text(_Pages([outer, inner]), 'cancel|отмена', timeout_ms=1234)
    assert got['frame'] == 'https://provider/iframe'
    assert outer.clicked is None and inner.clicked == 1234
    assert {'visible': True} in inner.filters               # бьём только по видимым
    roles, name = zip(*inner.roles)
    assert set(roles) == {'button', 'link'}
    assert all(r.pattern.startswith('cancel|отмена') and r.flags & re.IGNORECASE for r in name)


def test_click_without_match_raises():
    with pytest.raises(LookupError):
        browser_flow_click_text(_Pages([_Frame('https://provider')]), 'уйти')


# ————— цепочка редиректов —————

def _req(url, status, location=None, nav=True, method='GET'):
    return {'ev': 'request', 'method': method, 'url': url, 'status': status, 'location': location, 'nav': nav}


def _nav(url):
    return {'ev': 'nav', 'url': url}


def test_chain_plain_landing():
    events = [_nav('about:blank'), _req('https://p/start', 200), _nav('https://p/start')]
    assert browser_flow_redirect_chain(events) == [
        {'url': 'https://p/start', 'status': 200, 'method': 'GET'}]


def test_chain_hops_without_duplicates():
    """302→302→200: три захода, каждая ступень один раз, статусы своих запросов."""
    events = [_req('https://p/a', 302, 'https://api/p/b'),
              _req('https://api/p/b', 302, 'https://shop.example/c'),
              _req('https://shop.example/c', 200),
              _nav('https://shop.example/c')]
    chain = browser_flow_redirect_chain(events)
    assert [row['url'] for row in chain] == ['https://p/a', 'https://api/p/b', 'https://shop.example/c']
    assert [row['status'] for row in chain] == [302, 302, 200]


def test_chain_collapsed_redirect_keeps_hop():
    """Схлопнутый браузером редирект: запрос был только на первую ступень — вторая всё равно в цепи."""
    events = [_req('https://p/a', 302, 'https://p/b'), _nav('https://p/b')]
    assert browser_flow_redirect_chain(events) == [
        {'url': 'https://p/a', 'status': 302, 'method': 'GET'},
        {'url': 'https://p/b', 'status': None, 'method': None}]


def test_chain_js_navigation_has_empty_status():
    events = [_req('https://p/a', 200), _nav('https://p/a'), _nav('https://p/done')]
    assert browser_flow_redirect_chain(events)[-1] == {'url': 'https://p/done', 'status': None, 'method': None}


def test_chain_dangling_promise_stays_visible():
    """3xx без подтверждения — дырка, а не выдуманный заход: строка остаётся с пустым статусом."""
    chain = browser_flow_redirect_chain([_req('https://p/a', 302, 'https://p/b')])
    assert [row['status'] for row in chain] == [302, None]


def test_chain_skips_resource_and_blank_events():
    events = [_nav('about:blank'), _req('https://p/x', 200, nav=False), {'ev': 'step', 'kind': 'click'}]
    assert browser_flow_redirect_chain(events) == []


def test_chain_table_format():
    table = browser_flow_chain_table([{'url': 'https://p/a', 'status': 302, 'method': 'GET'},
                                      {'url': 'https://p/b', 'status': None, 'method': None}])
    assert '302' in table and 'GET' in table and 'https://p/b' in table
    assert '?' in table.split('\n')[1]                      # пустой статус — вопросик
    assert browser_flow_chain_table([]) == 'главный фрейм никуда не заходил'


# ————— замазывание —————

def test_clean_masks_headers_urls_and_bodies():
    clean = browser_flow_clean({'url': 'https://user:s3cret@p.example/cb',
                                'headers': {'cookie': 'sid=abc', 'authorization': 'Bearer t',
                                            'referer': 'https://provider/cash'},
                                'set-cookie': ['sid=abc'],
                                'post': '{"login":"u","password":"p@ss1","api_key":"k"}'})
    assert clean['url'] == 'https://user:\u2022\u2022\u2022@p.example/cb'
    assert clean['headers']['cookie'] != 'sid=abc' and clean['headers']['authorization'] != 'Bearer t'
    assert clean['headers']['referer'] == 'https://provider/cash'   # referer — не секрет
    assert clean['set-cookie'] == '\u2022' * 6              # значение заголовка — метка целиком
    assert 'p@ss1' not in clean['post'] and 'k' not in re.findall(r'"api_key":\s*"([^"]*)"', clean['post'])[0]


def test_clean_keeps_plain_fields():
    row = {'method': 'POST', 'url': 'https://p/x', 'status': 302, 'type': 'document', 'nav': True}
    assert browser_flow_clean(row) == row
