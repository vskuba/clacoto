"""Session-thumbnail tests — offline: instead of Chromium a substituted CDP session.

What gets checked is the cache by hold, the "refresh" button, behavior with a hung and a closed
page, the cutting of a multiline error, and the frame request itself (whole window, scale).
"""
import asyncio

import pytest

import clacoto_tools.browser.browser_thumb as thumb


@pytest.fixture
def cache(monkeypatch):
    """A clean cache store and manual clock for the test's duration."""
    monkeypatch.setattr(thumb, '_thumbs', {})
    clock = _Clock()
    monkeypatch.setattr(thumb.time, 'monotonic', clock.monotonic)
    return clock


def test_unknown_session_raises_key_error(monkeypatch, cache):
    _session(monkeypatch, _Page([]), 's1')
    with pytest.raises(KeyError):
        asyncio.run(thumb.browser_thumb_get('no-such'))


def test_first_call_captures_second_is_cache_hit(monkeypatch, cache):
    log = []
    _session(monkeypatch, _Page(log))

    first = asyncio.run(thumb.browser_thumb_get('s1'))
    second = asyncio.run(thumb.browser_thumb_get('s1'))

    assert first['thumb'] == 'data:image/jpeg;base64,QUJDRA==' and first['cached'] is False
    assert second['cached'] is True
    assert second['thumb'] == first['thumb']
    assert len(_shots(log)) == 1, 'a full render must not repeat within the hold'


def test_fresh_bypasses_the_cache(monkeypatch, cache):
    log = []
    _session(monkeypatch, _Page(log))

    asyncio.run(thumb.browser_thumb_get('s1'))
    result = asyncio.run(thumb.browser_thumb_get('s1', fresh=True))

    assert len(_shots(log)) == 2 and result['cached'] is False


def test_expired_ttl_captures_again(monkeypatch, cache):
    log = []
    _session(monkeypatch, _Page(log))

    asyncio.run(thumb.browser_thumb_get('s1'))
    cache.now += thumb.BROWSER_THUMB_TTL_SEC + 1
    asyncio.run(thumb.browser_thumb_get('s1'))

    assert len(_shots(log)) == 2


def test_closed_page_reports_without_cdp(monkeypatch, cache):
    log = []
    _session(monkeypatch, _Page(log, closed=True))

    result = asyncio.run(thumb.browser_thumb_get('s1'))
    assert result == {'thumb': '', 'cached': False, 'error': 'page is closed'}
    assert log == []


def test_failed_capture_keeps_previous_frame(monkeypatch, cache):
    """A hung page does not drop the card: the previous frame stays, the error — one line."""
    log = []
    page = _Page(log)
    _session(monkeypatch, page)
    asyncio.run(thumb.browser_thumb_get('s1'))

    page.fail = 'Timeout 5000ms exceeded'
    result = asyncio.run(thumb.browser_thumb_get('s1', fresh=True))

    assert result['error'] == 'Timeout 5000ms exceeded'   # the multiline tail cut off
    assert result['thumb'].startswith('data:image/jpeg;base64,')
    assert result['cached'] is True

    again = asyncio.run(thumb.browser_thumb_get('s1'))
    assert again['cached'] is True, 'a failure must not overwrite the previous frame'


def test_frame_request_captures_whole_window_scaled(monkeypatch, cache):
    """The frame — the whole window, scaled down, not a cropped corner."""
    log = []
    _session(monkeypatch, _Page(log))
    asyncio.run(thumb.browser_thumb_get('s1'))

    _, method, params = _shots(log)[0]
    assert method == 'Page.captureScreenshot'
    assert params['format'] == 'jpeg' and params['quality'] == thumb.BROWSER_THUMB_QUALITY
    clip = params['clip']
    assert (clip['x'], clip['y']) == (0, 0)
    assert clip['width'] == thumb.BROWSER_POOL_VIEWPORT_WIDTH
    assert clip['height'] == thumb.BROWSER_POOL_VIEWPORT_HEIGHT
    assert clip['scale'] == thumb.BROWSER_THUMB_SCALE


def test_cdp_session_is_detached(monkeypatch, cache):
    log = []
    _session(monkeypatch, _Page(log))
    asyncio.run(thumb.browser_thumb_get('s1'))

    assert ('detach', None, None) in log, 'the cdp session starts for one frame and closes'


def test_forget_drops_cached_frame(monkeypatch, cache):
    log = []
    _session(monkeypatch, _Page(log))
    asyncio.run(thumb.browser_thumb_get('s1'))

    thumb.browser_thumb_forget('s1')
    thumb.browser_thumb_forget('no-such')      # a nonexistent one — silently

    asyncio.run(thumb.browser_thumb_get('s1'))
    assert len(_shots(log)) == 2


def test_short_takes_first_line_type_or_cap():
    assert thumb._short(RuntimeError('first\nsecond')) == 'first'
    assert thumb._short(RuntimeError('')) == 'RuntimeError'
    assert len(thumb._short(RuntimeError('x' * 500))) == 200


class _Cdp:
    def __init__(self, log, fail=''):
        self.log = log
        self.fail = fail

    async def send(self, method, params):
        self.log.append(('send', method, params))
        if self.fail:
            raise RuntimeError(self.fail + '\nCall log:\n  <ws> waiting...')
        return {'data': 'QUJDRA=='}

    async def detach(self):
        self.log.append(('detach', None, None))


class _Context:
    def __init__(self, page):
        self.page = page

    async def new_cdp_session(self, page):
        return _Cdp(self.page.log, self.page.fail)


class _Page:
    def __init__(self, log, closed=False, fail=''):
        self.log = log
        self.closed = closed
        self.fail = fail
        self.context = _Context(self)

    def is_closed(self):
        return self.closed


class _Clock:
    """A monotonic clock with a manual step: we check the hold without real 30 seconds."""

    def __init__(self, start=1000.0):
        self.now = start

    def monotonic(self):
        return self.now


def _session(monkeypatch, page, session_id='s1'):
    monkeypatch.setattr(thumb, 'browser_pool_session_get',
                        lambda sid: {'session_id': sid, 'page': page} if sid == session_id else None)


def _shots(log):
    return [entry for entry in log if entry[0] == 'send']
