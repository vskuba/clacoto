"""Tests for the browser flow — offline: no live browser is started.

What is checked are the decisions that live without Chromium: parsing steps from the command
line (order across different flags!), the redirect chain from recorded
events, secret masking, and frame traversal on a click. Clicking and waiting for an
address run on stand-in pages: what matters is not what Playwright can do, but that
we call it in the right order and don't stay silent when there is no element.
"""
import re

import pytest

import clacoto_tools.browser.browser_flow as flow
from clacoto_tools.browser.browser_flow import (browser_flow_chain_table, browser_flow_clean,
                                   browser_flow_click_text, browser_flow_redirect_chain,
                                   browser_flow_steps, browser_flow_url_matches,
                                   browser_flow_wait_url)


# ————— steps from the command line —————

def test_steps_keep_order_across_flags():
    """Mixed flags go in command-argument order, not grouped by type."""
    steps = browser_flow_steps([('click', 'Pay'), ('wait-url', '/return'),
                                ('click', 'Cancel'), ('wait-ms', '4000')])
    assert [(s['kind'], s['value']) for s in steps] == [
        ('click', 'Pay'), ('wait_url', '/return'), ('click', 'Cancel'), ('wait_ms', 4000)]


def test_steps_accept_flag_spellings():
    kinds = {s['kind'] for s in browser_flow_steps(
        [('--click', 'a'), ('--wait-url', 'b'), ('--wait-ms', '10'), ('wait_url', 'c')])}
    assert kinds == {'click', 'wait_url', 'wait_ms'}


def test_steps_reject_broken_values():
    with pytest.raises(ValueError):
        browser_flow_steps([('click', 'cancel(')])           # an illegible regex
    with pytest.raises(ValueError):
        browser_flow_steps([('wait-ms', 'half a second')])    # not a whole number
    with pytest.raises(ValueError):
        browser_flow_steps([('wait-ms', '-5')])               # a negative pause
    with pytest.raises(ValueError):
        browser_flow_steps([('wait-url', '')])                # an empty substring
    with pytest.raises(ValueError):
        browser_flow_steps([('hover', 'something')])          # an unknown step


# ————— waiting for an address —————

def test_url_matches():
    assert browser_flow_url_matches('https://shop/return?txn=1', '/return')
    assert not browser_flow_url_matches('https://shop/cancel', '/return')
    assert browser_flow_url_matches('https://any', '')       # empty means "already"


def test_wait_url_polls_until_substring_appears():
    page = _Page(['https://provider/pay', 'https://provider/wait', 'https://shop/return'])
    browser_flow_wait_url(page, '/return', timeout_ms=5000)
    assert page.pauses == 2


def test_wait_url_times_out():
    page = _Page(['https://provider/stuck'])
    with pytest.raises(TimeoutError):
        browser_flow_wait_url(page, '/return', timeout_ms=0)


def test_click_takes_first_clickable_frame():
    """The button lives in a nested frame — the traversal must reach it and not hit a foreign one."""
    outer, inner = _Frame('https://provider'), _Frame('https://provider/iframe', clickable=True)
    got = browser_flow_click_text(_Pages([outer, inner]), 'cancel|pay', timeout_ms=1234)
    assert got['frame'] == 'https://provider/iframe'
    assert outer.clicked is None and inner.clicked == 1234
    assert {'visible': True} in inner.filters               # hit only visible ones
    roles, name = zip(*inner.roles)
    assert set(roles) == {'button', 'link'}
    assert all(r.pattern.startswith('cancel|pay') and r.flags & re.IGNORECASE for r in name)


def test_click_without_match_raises():
    with pytest.raises(LookupError):
        browser_flow_click_text(_Pages([_Frame('https://provider')]), 'leave')


def test_chain_plain_landing():
    events = [_nav('about:blank'), _req('https://p/start', 200), _nav('https://p/start')]
    assert browser_flow_redirect_chain(events) == [
        {'url': 'https://p/start', 'status': 200, 'method': 'GET'}]


def test_chain_hops_without_duplicates():
    """302→302→200: three visits, each hop once, statuses of their own requests."""
    events = [_req('https://p/a', 302, 'https://api/p/b'),
              _req('https://api/p/b', 302, 'https://shop.example/c'),
              _req('https://shop.example/c', 200),
              _nav('https://shop.example/c')]
    chain = browser_flow_redirect_chain(events)
    assert [row['url'] for row in chain] == ['https://p/a', 'https://api/p/b', 'https://shop.example/c']
    assert [row['status'] for row in chain] == [302, 302, 200]


def test_chain_collapsed_redirect_keeps_hop():
    """A redirect collapsed by the browser: only the first hop was requested — the second is still in the chain."""
    events = [_req('https://p/a', 302, 'https://p/b'), _nav('https://p/b')]
    assert browser_flow_redirect_chain(events) == [
        {'url': 'https://p/a', 'status': 302, 'method': 'GET'},
        {'url': 'https://p/b', 'status': None, 'method': None}]


def test_chain_js_navigation_has_empty_status():
    events = [_req('https://p/a', 200), _nav('https://p/a'), _nav('https://p/done')]
    assert browser_flow_redirect_chain(events)[-1] == {'url': 'https://p/done', 'status': None, 'method': None}


def test_chain_dangling_promise_stays_visible():
    """3xx without confirmation is a hole, not an invented visit: the row stays with an empty status."""
    chain = browser_flow_redirect_chain([_req('https://p/a', 302, 'https://p/b')])
    assert [row['status'] for row in chain] == [302, None]


def test_chain_skips_resource_and_blank_events():
    events = [_nav('about:blank'), _req('https://p/x', 200, nav=False), {'ev': 'step', 'kind': 'click'}]
    assert browser_flow_redirect_chain(events) == []


def test_chain_table_format():
    table = browser_flow_chain_table([{'url': 'https://p/a', 'status': 302, 'method': 'GET'},
                                      {'url': 'https://p/b', 'status': None, 'method': None}])
    assert '302' in table and 'GET' in table and 'https://p/b' in table
    assert '?' in table.split('\n')[1]                      # an empty status is a question mark
    assert browser_flow_chain_table([]) == 'main frame went nowhere'


# ————— masking —————

def test_clean_masks_headers_urls_and_bodies():
    clean = browser_flow_clean({'url': 'https://user:s3cret@p.example/cb',
                                'headers': {'cookie': 'sid=abc', 'authorization': 'Bearer t',
                                            'referer': 'https://provider/cash'},
                                'set-cookie': ['sid=abc'],
                                'post': '{"login":"u","password":"p@ss1","api_key":"k"}'})
    assert clean['url'] == 'https://user:\u2022\u2022\u2022@p.example/cb'
    assert clean['headers']['cookie'] != 'sid=abc' and clean['headers']['authorization'] != 'Bearer t'
    assert clean['headers']['referer'] == 'https://provider/cash'   # a referer is not a secret
    assert clean['set-cookie'] == '\u2022' * 6              # the header value — the mark whole
    assert 'p@ss1' not in clean['post'] and 'k' not in re.findall(r'"api_key":\s*"([^"]*)"', clean['post'])[0]


def test_clean_keeps_plain_fields():
    row = {'method': 'POST', 'url': 'https://p/x', 'status': 302, 'type': 'document', 'nav': True}
    assert browser_flow_clean(row) == row


def test_attach_marks_only_the_main_frames_navigation_as_a_visit():
    """An iframe document is a navigation request too; only a main-frame visit belongs to the chain."""
    page = _AttachPage()
    state = {'rows': [], 'by_req': {}}
    flow._attach(page, state)
    page.handlers['request'](_AttachRequest('https://p/start', page.main_frame))
    page.handlers['request'](_AttachRequest('https://ads.example/frame', object()))
    page.handlers['request'](_AttachRequest('https://p/app.js', page.main_frame, navigation=False))
    assert [row['nav'] for row in state['rows']] == [True, False, False]


class _Page:
    """A stand-in tab: the address changes with the pause counter, like a live redirect."""

    def __init__(self, urls):
        self._urls, self.url, self.pauses = urls, urls[0], 0

    def wait_for_timeout(self, ms):
        self.pauses += 1
        self.url = self._urls[min(self.pauses, len(self._urls) - 1)]


# ————— a click by text —————

class _Loc:
    def __init__(self, frame):
        self.frame = frame

    def or_(self, other):
        return self                      # a fake page needs no role merging

    def filter(self, **kw):
        self.frame.filters.append(kw)
        return self

    @property
    def first(self):
        return self

    def click(self, timeout=None):
        if not self.frame.clickable:
            raise TimeoutError('no such element')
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


# ————— the redirect chain —————

def _req(url, status, location=None, nav=True, method='GET'):
    return {'ev': 'request', 'method': method, 'url': url, 'status': status, 'location': location, 'nav': nav}


def _nav(url):
    return {'ev': 'nav', 'url': url}


class _AttachPage:
    """A stand-in tab for `_attach`: a handler registry and its main frame."""

    def __init__(self):
        self.main_frame = object()
        self.handlers = {}

    def on(self, name, fn):
        self.handlers[name] = fn


class _AttachRequest:
    """A stand-in Playwright request: a navigation flag and the frame it belongs to."""

    def __init__(self, url, frame, navigation=True, method='GET'):
        self.url, self.frame, self.method = url, frame, method
        self._navigation = navigation
        self.resource_type = 'document'
        self.post_data = ''
        self.headers = {}

    def is_navigation_request(self):
        return self._navigation
