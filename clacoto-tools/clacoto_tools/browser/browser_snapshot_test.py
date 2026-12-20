"""Page-snapshot tests — offline: instead of Chromium a substitute page with a ready tree.

What gets checked is the parsing of tree lines (roles, labels, links), the generation of selectors
(computed, the role fallback, erasing an ambiguous one), the `[ref=.. sel=..]` annotation,
and the handler's answer codes. The browser is not brought up.
"""
import asyncio

import pytest


SNAPSHOT = """\
- page "Orders" [ref=e1]:
  - generic [ref=e4]:
    - textbox "Username" [ref=e2]
    - button "Save" [ref=e3]
    - link "Help" [ref=e5]
    - text "Total: 10"
"""


# ————— parsing tree lines —————

def test_lines_parse_keeps_document_order_and_roles():
    elements = snapshot._lines_parse(SNAPSHOT, interactive_only=True)
    assert [item['ref'] for item in elements] == ['e2', 'e3', 'e5']
    assert [item['role'] for item in elements] == ['textbox', 'button', 'link']
    assert elements[0]['name'] == 'Username'


def test_lines_parse_without_filter_keeps_everything_refable():
    elements = snapshot._lines_parse(SNAPSHOT, interactive_only=False)
    assert [item['ref'] for item in elements] == ['e1', 'e4', 'e2', 'e3', 'e5']


def test_lines_parse_line_without_name_has_empty_name():
    elements = snapshot._lines_parse('- button [ref=e7]', interactive_only=True)
    assert elements == [{'ref': 'e7', 'role': 'button', 'name': '', 'selector': ''}]


def test_lines_parse_respects_element_limit():
    text = '\n'.join(f'- button "b{i}" [ref=e{i}]' for i in range(100))
    assert len(snapshot._lines_parse(text, interactive_only=True)) == \
        snapshot.BROWSER_SNAPSHOT_ELEMENT_LIMIT


# ————— the role fallback selector —————

def test_role_selector_quotes_name():
    assert snapshot._role_selector('button', 'Save') == 'role=button[name="Save"]'
    assert snapshot._role_selector('button', 'Said "hi"') == \
        'role=button[name="Said \\"hi\\""]'


def test_role_selector_without_name_is_not_offered():
    """`role=button` without a label matches half the page — we do not issue it at all."""
    assert snapshot._role_selector('button', '') == ''


def test_annotate_adds_selector_next_to_ref():
    text = '- button "OK" [ref=e3]\n- link "X" [ref=e5]\n'
    out = snapshot._annotate(text, {'e3': '#save'})
    assert '[ref=e3 sel="#save"]' in out
    assert '[ref=e5]' in out                      # a foreign link untouched
    assert snapshot._annotate(text, {}) == text   # an empty map — text as it was


# ————— selectors: a page failure does not drop the snapshot —————

def test_selectors_compute_empty_refs_without_touching_page():
    page = _Page()
    assert asyncio.run(snapshot._selectors_compute(page, [])) == {}
    assert page.evaluate_payloads == []


def test_selectors_compute_survives_page_evaluate_failure():
    """Selectors did not compute — the snapshot is still useful: an empty map, not an exception."""
    page = _Page(evaluate_error='Execution context was destroyed')
    assert asyncio.run(snapshot._selectors_compute(page, ['e2'])) == {}


def test_selectors_compute_skips_dead_refs():
    """A stale link (the page left) — no descriptor, and it does not travel into the page."""
    page = _Page(dead_refs=['e2'])
    assert asyncio.run(snapshot._selectors_compute(page, ['e2', 'e3'])) == {}
    assert page.evaluate_payloads == [['e3']]


# ————— the request —————

def test_request_url_must_be_http_or_empty():
    assert snapshot.BrowserSnapshotRequest(url=' https://a.test/x ').url == 'https://a.test/x'
    assert snapshot.BrowserSnapshotRequest(url='').url == ''
    with pytest.raises(ValueError):
        snapshot.BrowserSnapshotRequest(url='shop.test')
    with pytest.raises(ValueError):
        snapshot.BrowserSnapshotRequest(url='ftp://a.test')


def test_request_depth_is_bounded():
    assert snapshot.BrowserSnapshotRequest(depth=0).depth == 0
    with pytest.raises(ValueError):
        snapshot.BrowserSnapshotRequest(depth=21)


# ————— assembling the snapshot whole —————

def test_take_requires_session_or_url():
    with pytest.raises(ValueError):
        asyncio.run(snapshot.browser_snapshot_take())


def test_take_unknown_session_raises_key_error(monkeypatch):
    monkeypatch.setattr(snapshot, 'browser_pool_session_get', lambda sid: None)
    with pytest.raises(KeyError):
        asyncio.run(snapshot.browser_snapshot_take(session_id='none'))


def test_take_session_with_closed_page_raises_runtime_error(monkeypatch):
    _patch_session(monkeypatch, _Page(closed=True))
    with pytest.raises(RuntimeError):
        asyncio.run(snapshot.browser_snapshot_take(session_id='s9'))


def test_take_existing_session_computes_and_falls_back_selectors(monkeypatch):
    """One trip for selectors: by role the fallback, the ambiguous one — erased."""
    page = _Page(selectors={'e2': '#username'},
                 counts={'role=button[name="Save"]': 1, 'role=link[name="Help"]': 3})
    _patch_session(monkeypatch, page)
    closed = []
    monkeypatch.setattr(snapshot, 'browser_pool_session_close',
                        lambda sid: _noop(closed.append(sid)))

    result = asyncio.run(snapshot.browser_snapshot_take(session_id='s9'))

    by_ref = {item['ref']: item['selector'] for item in result['elements']}
    assert by_ref == {'e2': '#username',                       # computed on the page
                      'e3': 'role=button[name="Save"]',        # the single match
                      'e5': ''}                               # three "Help" — erased
    assert page.evaluate_payloads == [['e2', 'e3', 'e5']]     # one trip, not three
    assert '[ref=e2 sel="#username"]' in result['snapshot']
    assert result['session_kept'] is True
    assert result['url'] == 'https://shop.test/orders'
    assert result['truncated'] is False
    assert closed == []                                       # someone else's session we do not close


def test_take_own_session_opens_navigates_and_closes(monkeypatch):
    page = _Page()
    opened, closed = [], []

    async def session_open(**kwargs):
        opened.append(1)
        return {'session_id': 'tmp'}

    monkeypatch.setattr(snapshot, 'browser_pool_session_open', session_open)
    monkeypatch.setattr(snapshot, 'browser_pool_session_get',
                        lambda sid: {'session_id': 'tmp', 'page': page})
    monkeypatch.setattr(snapshot, 'browser_pool_session_close',
                        lambda sid: _noop(closed.append(sid)))

    result = asyncio.run(snapshot.browser_snapshot_take(url='https://shop.test/orders'))

    assert page.gotos == ['https://shop.test/orders']
    assert opened == [1] and closed == ['tmp']
    assert result['session_kept'] is False


def test_take_own_session_closes_when_page_wont_open(monkeypatch):
    """The page did not open — we clean the session up ourselves, ConnectionError upward."""
    page = _Page(goto_error='net::ERR_NAME_NOT_RESOLVED')

    async def session_open(**kwargs):
        return {'session_id': 'tmp'}

    monkeypatch.setattr(snapshot, 'browser_pool_session_open', session_open)
    monkeypatch.setattr(snapshot, 'browser_pool_session_get',
                        lambda sid: {'session_id': 'tmp', 'page': page})
    closed = []
    monkeypatch.setattr(snapshot, 'browser_pool_session_close',
                        lambda sid: _noop(closed.append(sid)))

    with pytest.raises(ConnectionError):
        asyncio.run(snapshot.browser_snapshot_take(url='https://no-such-host.test'))
    assert closed == ['tmp']


def test_take_bad_root_selector_is_value_error(monkeypatch):
    """Strict mode: the root matched several — this is a 422 reason, ValueError."""
    _patch_session(monkeypatch, _Page(snapshot_error='Error: strict mode violation: locator("div")'))
    with pytest.raises(ValueError, match='did not fit'):
        asyncio.run(snapshot.browser_snapshot_take(session_id='s9', selector='div'))


def test_take_text_is_capped_and_marked_truncated(monkeypatch):
    long_text = '- button "OK" [ref=e1]\n' + 'x' * (snapshot.BROWSER_SNAPSHOT_TEXT_LIMIT + 1)
    _patch_session(monkeypatch, _Page(snapshot_text=long_text))

    result = asyncio.run(snapshot.browser_snapshot_take(session_id='s9'))
    assert result['truncated'] is True
    assert len(result['snapshot']) == snapshot.BROWSER_SNAPSHOT_TEXT_LIMIT


# ————— handler codes —————

@pytest.mark.parametrize('error,code', [
    (KeyError('s'), 404),
    (ValueError('no url'), 422),
    (RuntimeError('page is closed'), 409),
    (ConnectionError('host unavailable'), 502),
])
def test_post_maps_errors_to_status_codes(monkeypatch, error, code):
    async def boom(**kwargs):
        raise error

    monkeypatch.setattr(snapshot, 'browser_snapshot_take', boom)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(snapshot.browser_snapshot_post(
            snapshot.BrowserSnapshotRequest(session_id='s')))
    assert exc.value.status_code == code


@pytest.fixture(autouse=True, scope='module')
def _fastapi_modules():
    """fastapi (~60 MB RSS, logfire and requests behind it) at run time, not at collection:
    every xdist worker collects every file, so a collection-time import lands in all workers
    at once. With `--dist loadfile` only the worker that owns this file pays. The router
    module builds its routes at import, so it comes here too."""
    global HTTPException, snapshot
    from fastapi import HTTPException
    import clacoto_tools.browser.browser_snapshot as snapshot
    yield


class _Handle:
    def __init__(self, ref):
        self.ref = ref

    async def dispose(self):
        pass


class _Locator:
    def __init__(self, page, selector):
        self.page = page
        self.selector = selector

    async def element_handle(self, timeout=None):
        ref = self.selector.removeprefix('aria-ref=')
        if ref in self.page.dead_refs:
            raise RuntimeError('link is stale')
        return _Handle(ref)

    async def aria_snapshot(self, mode=None, depth=None):
        if self.page.snapshot_error:
            raise ValueError(self.page.snapshot_error)
        return self.page.snapshot_text

    async def count(self):
        return self.page.counts.get(self.selector, 1)


class _Page:
    def __init__(self, snapshot_text=SNAPSHOT, selectors=None, counts=None, dead_refs=(),
                 closed=False, goto_error='', snapshot_error='', evaluate_error=''):
        self.url = 'https://shop.test/orders'
        self.snapshot_text = snapshot_text
        self.selectors = selectors or {}
        self.counts = counts or {}
        self.dead_refs = set(dead_refs)
        self.goto_error = goto_error
        self.snapshot_error = snapshot_error
        self.evaluate_error = evaluate_error
        self.gotos = []
        self.evaluate_payloads = []
        self.closed = closed

    def is_closed(self):
        return self.closed

    async def goto(self, url, **kwargs):
        self.gotos.append(url)
        if self.goto_error:
            raise ConnectionError(self.goto_error)

    async def title(self):
        return 'Orders'

    async def aria_snapshot(self, mode=None, depth=None):
        if self.snapshot_error:
            raise ValueError(self.snapshot_error)
        return self.snapshot_text

    def locator(self, selector):
        return _Locator(self, selector)

    async def evaluate(self, js, arg=None):
        if self.evaluate_error:
            raise RuntimeError(self.evaluate_error)
        self.evaluate_payloads.append([handle.ref for handle in arg])
        return [self.selectors.get(handle.ref, '') for handle in arg]


async def _noop(*args, **kwargs):
    return None


def _patch_session(monkeypatch, page, session_id='s9', pool_get=True):
    """The session is already opened by a person: the pool is substituted, nobody starts or closes it."""
    entry = {'session_id': session_id, 'page': page}
    if pool_get:
        monkeypatch.setattr(snapshot, 'browser_pool_session_get', lambda sid: entry)
    return entry
