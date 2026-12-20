"""Sign-based wait tests — offline: the page is a substitute, living runs on real milliseconds.

The silence windows are taken small (tens of ms) so the file runs fast; what gets checked are
the decisions: normalizing the page's answer, "in flight" does not count the page as calm,
requestfailed releases the page, and an empty wait is the caller's error.
"""
import asyncio

import pytest

import clacoto_tools.browser.browser_wait as wait


def test_dom_stable_normalizes_page_answer():
    page_calls = []

    class _Page:
        async def evaluate(self, js, arg):
            page_calls.append((js, arg))
            return {'waited_ms': 1234, 'mutations': '34', 'calm': 1}

    result = asyncio.run(wait.browser_wait_dom_stable(_Page(), quiet_ms=250, timeout_ms=9000))
    assert result == {'waited_ms': 1234, 'mutations': 34, 'calm': True}
    js, arg = page_calls[0]
    assert js is wait.BROWSER_WAIT_STABLE_JS and arg == [250, 9000, wait.BROWSER_WAIT_POLL_MS]


def test_dom_stable_missing_fields_are_zeros():
    class _Page:
        async def evaluate(self, js, arg):
            return {'calm': None}

    assert asyncio.run(wait.browser_wait_dom_stable(_Page())) == \
        {'waited_ms': 0, 'mutations': 0, 'calm': False}


def test_dom_stable_hung_page_is_not_an_error():
    """The page answered not at all — `calm: False`, not an exception: the caller decides itself."""
    class _Page:
        async def evaluate(self, js, arg):
            raise RuntimeError('Execution context was destroyed')

    result = asyncio.run(wait.browser_wait_dom_stable(_Page()))
    assert result['calm'] is False and result['mutations'] == 0


def test_network_idle_quiet_page_becomes_idle():
    page, result = _idle(30, 500)
    assert result['idle'] is True and result['requests'] == 0
    assert sorted(page.removed) == sorted(page.handlers), 'listeners must be removed'


def test_network_idle_in_flight_request_never_becomes_idle():
    """Requested an hour ago and unfinished — the page is not calm, the cap fired."""
    async def driver(page):
        await asyncio.sleep(0.01)
        page.emit('request', 'r1')

    # The cap is generous: on a loaded worker the driver's 10 ms timer must get a turn
    # before the wait gives up, or the request is never seen (a 150 ms cap lost that race).
    page, result = _idle(30, 1000, driver)
    assert result['idle'] is False
    assert result['requests'] == 1
    assert result['waited_ms'] >= 100
    assert page.removed, 'listeners are removed on timeout too'


def test_network_idle_failed_request_counts_as_finished():
    """requestfailed is also an end: the socket died, but the page is not asking anymore."""
    async def driver(page):
        await asyncio.sleep(0.01)
        page.emit('request', 'r1')
        await asyncio.sleep(0.01)
        page.emit('requestfailed', 'r1')
        await asyncio.sleep(0.05)

    page, result = _idle(30, 1000, driver)
    assert result['idle'] is True and result['requests'] == 1
    assert result['waited_ms'] < 1000, 'there is no point waiting the whole cap after the request ended'


def test_network_idle_orphan_finishes_do_not_go_negative():
    """End events without a request do not drag the counter negative and do not hang the wait."""
    async def driver(page):
        for event in ('requestfinished', 'requestfailed', 'requestfinished'):
            await asyncio.sleep(0.01)
            page.emit(event, 'ghost')

    page, result = _idle(30, 1000, driver)
    assert result['idle'] is True and result['requests'] == 0
    assert result['waited_ms'] < 1000


# ————— waiting for text —————

def test_wait_text_empty_needle_is_caller_error():
    class _Page:
        pass

    for empty in ('', '   ', None):
        with pytest.raises(ValueError):
            asyncio.run(wait.browser_wait_text(_Page(), empty))


def test_wait_text_passes_needle_as_argument_not_code():
    seen = {}

    class _Page:
        async def wait_for_function(self, js, arg=None, timeout=None):
            seen['arg'] = arg
            seen['timeout'] = timeout
            assert 'innerText' in js and 'indexOf(needle)' in js

    assert asyncio.run(wait.browser_wait_text(_Page(), 'Save"d', selector='main',
                                             timeout_ms=100)) is True
    assert seen['arg'] == ['main', 'Save"d']
    assert seen['timeout'] == 100


def test_wait_text_timeout_reports_reason():
    class _Page:
        async def wait_for_function(self, js, arg=None, timeout=None):
            raise RuntimeError('Timeout 5000ms exceeded\nCall log:\n  waiting for function')

    with pytest.raises(TimeoutError) as exc:
        asyncio.run(wait.browser_wait_text(_Page(), 'Done', timeout_ms=5000))
    message = str(exc.value)
    assert 'Done' in message and '5000' in message
    assert 'Timeout 5000ms exceeded' in message and 'Call log' not in message


def test_wait_text_empty_exception_message_shows_class():
    class _Page:
        async def wait_for_function(self, js, arg=None, timeout=None):
            raise RuntimeError('')

    with pytest.raises(TimeoutError, match='RuntimeError'):
        asyncio.run(wait.browser_wait_text(_Page(), 'Done', timeout_ms=100))


class _NetPage:
    """A page with hands: the test itself pokes the listeners, as if they were Chromium's network."""

    def __init__(self):
        self.handlers = {}
        self.removed = []

    def on(self, event, handler):
        self.handlers[event] = handler

    def remove_listener(self, event, handler):
        self.removed.append(event)

    def emit(self, event, request):
        self.handlers[event](request)


def _idle(quiet_ms, timeout_ms, driver=None):
    page = _NetPage()

    async def drive():
        # the listeners stand up synchronously, before the first await — no race with the driver
        task = asyncio.create_task(driver(page)) if driver else None
        result = await wait.browser_wait_network_idle(page, quiet_ms, timeout_ms)
        if task:
            await task
        return page, result

    return asyncio.run(drive())
