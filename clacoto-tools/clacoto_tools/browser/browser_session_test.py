"""Tests for the live session from the client side: frame and close — offline.

The container-browser is replaced with a call recorder: what is checked is the client's
contract — where we go and with what, and that the container's refusal doesn't kill the
job. The frame is unrolled with the real `image_uri_bytes`: both the `data:` string
"""
import asyncio
import base64

import pytest

import clacoto_tools.browser.browser_session as session

# A frame as the container gives it: the pixels don't matter, that the bytes arrive whole does.
PNG = b'\x89PNG\r\n\x1a\nframe'


# ————— frame —————

def test_shot_blank_session_returns_empty_without_request(monkeypatch):
    """A blank id — not a trip to the container, but an empty byte right away: nothing to capture."""
    fake = _patch(monkeypatch, answer={'image': base64.b64encode(PNG).decode()})

    for blank in ('', '   ', None):
        assert asyncio.run(session.browser_session_shot(blank)) == b''
    assert fake.reqs == []


def test_shot_posts_capture_with_selector_and_flags(monkeypatch):
    """A frame is a POST to `/capture` with a selector and a whole-page flag, we wait a minute."""
    fake = _patch(monkeypatch, answer={'image': base64.b64encode(PNG).decode()})

    shot = asyncio.run(session.browser_session_shot(
        's7', selector='#hero', full_page=True, base='http://pool:8000'))

    assert shot == PNG
    req = fake.one()
    assert req['method'] == 'POST'
    assert req['path'] == '/browser/session/s7/capture'
    assert req['payload'] == {'selector': '#hero', 'full_page': True}
    assert req['timeout'] == 60.0  # a snapshot of a big page — seconds, not milliseconds
    assert req['base'] == 'http://pool:8000'


def test_shot_defaults_are_visible_part_of_page(monkeypatch):
    """Without arguments — the visible part: empty selector, page not whole."""
    fake = _patch(monkeypatch)

    asyncio.run(session.browser_session_shot('s7'))

    assert fake.one()['payload'] == {'selector': '', 'full_page': False}
    assert fake.one()['base'] == ''  # empty — the shared `BROWSER_UPSTREAM_URL`, the transport decides


def test_shot_full_page_normalized_to_bool(monkeypatch):
    """The JSON contract: the flag is a strict bool, not the caller's truthy garbage."""
    for raw, expected in ((0, False), (1, True), (None, False)):
        fake = _patch(monkeypatch)

        asyncio.run(session.browser_session_shot('s7', full_page=raw))

        assert fake.one()['payload']['full_page'] is expected, raw


def test_shot_decodes_data_uri_and_bare_base64(monkeypatch):
    """The container returns the frame both as a `data:` string and as bare base64 — both versions must work."""
    for image in ('data:image/png;base64,' + base64.b64encode(PNG).decode(),
                  base64.b64encode(PNG).decode()):
        _patch(monkeypatch, answer={'image': image})

        assert asyncio.run(session.browser_session_shot('s7')) == PNG, image


def test_shot_missing_or_empty_image_is_empty_bytes(monkeypatch):
    """An empty page or an answer without a frame — empty bytes, not an exception."""
    for answer in ({}, {'image': ''}, {'image': None}):
        _patch(monkeypatch, answer=answer)

        assert asyncio.run(session.browser_session_shot('s7')) == b'', answer


def test_shot_broken_base64_is_empty_not_error(monkeypatch):
    """A broken frame string must not reach the caller: a frame is an exhibit, not a goal."""
    _patch(monkeypatch, answer={'image': 'A'})  # a length base64 never has

    assert asyncio.run(session.browser_session_shot('s7')) == b''


def test_shot_any_upstream_failure_is_empty_bytes(monkeypatch):
    """No session (404), the container silent — all one answer: an empty frame."""
    for error in (HTTPException(status_code=404, detail='no session'),
                  ConnectionError('container died')):
        _patch(monkeypatch, error=error)

        assert asyncio.run(session.browser_session_shot('s7')) == b'', error


# ————— close —————

def test_close_blank_session_sends_nothing(monkeypatch):
    """Nothing to close — and we don't go to the container: a spare DELETE for nothing."""
    fake = _patch(monkeypatch)

    for blank in ('', '  ', None):
        assert asyncio.run(session.browser_session_close(blank)) is None
    assert fake.reqs == []


def test_close_deletes_session_once_with_moderate_timeout(monkeypatch):
    fake = _patch(monkeypatch)

    asyncio.run(session.browser_session_close('s7', base='http://pool:8000'))

    req = fake.one()
    assert req['method'] == 'DELETE'
    assert req['path'] == '/browser/session/s7'
    assert req['payload'] is None
    assert req['timeout'] == 30
    assert req['base'] == 'http://pool:8000'


def test_close_swallows_any_failure(monkeypatch):
    """The session could have gone stale on its own — complaining about an already closed one is noise."""
    for error in (HTTPException(status_code=404, detail='no session'),
                  ConnectionError('container died')):
        _patch(monkeypatch, error=error)

        assert asyncio.run(session.browser_session_close('s7')) is None, error


@pytest.fixture(autouse=True, scope='module')
def _fastapi_modules():
    """fastapi (~60 MB RSS, logfire and requests behind it) at run time, not at collection:
    every xdist worker collects every file, so a collection-time import lands in all workers
    at once. With `--dist loadfile` only the worker that owns this file pays."""
    global HTTPException
    from fastapi import HTTPException
    yield


class _Upstream:
    """A stand-in for `browser_upstream_request`: remembers trips, answers by a script."""

    def __init__(self, answer=None, error=None):
        self.answer = answer if answer is not None else {}
        self.error = error
        self.reqs = []

    async def __call__(self, method, path, payload=None, timeout=0.0, base=''):
        self.reqs.append({'method': method, 'path': path, 'payload': payload,
                          'timeout': timeout, 'base': base})
        if self.error is not None:
            raise self.error
        return self.answer

    def one(self):
        assert len(self.reqs) == 1, self.reqs
        return self.reqs[0]


def _patch(monkeypatch, **kwargs):
    fake = _Upstream(**kwargs)
    monkeypatch.setattr(session, 'browser_upstream_request', fake)
    return fake
