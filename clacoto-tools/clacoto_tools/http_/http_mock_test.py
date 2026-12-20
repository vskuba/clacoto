"""Network guard tests: outside — a refusal, localhost — passes; patch return after removal."""
import sys
import types

import httpx
import pytest

import clacoto_tools.http_.http_mock as hm
from clacoto_tools.http_.http_mock import HttpMockError, http_mock_allowed, http_mock_guard, http_mock_guard_start


def test_allowed_plain_logic():
    assert http_mock_allowed('localhost', 8021, [('localhost', 8021)])
    assert http_mock_allowed('localhost', 5555, [('localhost', 0)])      # any port
    assert not http_mock_allowed('localhost', 8021, [('localhost', 9999)])
    assert not http_mock_allowed('evil.example', 443, [('localhost', 0)])


def test_error_is_assertion_subclass():
    """For pytest this is a failed test, not a dependence on the network."""
    assert issubclass(HttpMockError, AssertionError)


def test_sync_transport_blocked_before_network():
    """The ban fires before connecting: the error is HttpMockError, not a network timeout."""
    original = httpx.HTTPTransport.handle_request
    stop = http_mock_guard_start()
    try:
        t = httpx.HTTPTransport()
        try:
            with pytest.raises(HttpMockError, match='httpx'):
                t.handle_request(httpx.Request('GET', 'https://evil.example/x'))
        finally:
            t.close()
    finally:
        stop()
    assert httpx.HTTPTransport.handle_request is original               # the patch removed entirely


def test_async_transport_blocked_before_network():
    import asyncio

    stop = http_mock_guard_start()
    try:
        t = httpx.AsyncHTTPTransport()
        try:
            with pytest.raises(HttpMockError):
                asyncio.run(t.handle_async_request(httpx.Request('GET', 'https://evil.example')))
        finally:
            asyncio.run(t.aclose())
    finally:
        stop()


def test_default_port_checked_for_https():
    """Without a port on https, 443 is checked — the bare address `evil.example` is no hole."""
    assert not http_mock_allowed('evil.example', 443, hm.HTTP_MOCK_ALLOW_DEFAULT)


def test_websockets_blocked_and_allowed_via_wildcard(monkeypatch):
    """connect is substituted: a foreign address — a refusal, an allowed one — reaches the original."""
    calls = []
    stub = types.ModuleType('websockets')
    stub.connect = lambda uri, *a, **kw: calls.append(uri)
    monkeypatch.setitem(sys.modules, 'websockets', stub)

    stop = http_mock_guard_start(allow=[('localhost', 0)])
    try:
        with pytest.raises(HttpMockError, match='websockets'):
            stub.connect('wss://evil.example/socket')
        stub.connect('ws://localhost:8123/devtools')                     # an allowed one passed
    finally:
        stop()
    assert calls == ['ws://localhost:8123/devtools']
    assert stub.connect.__name__ == '<lambda>'                           # the original returned


def test_guard_context_manager_sets_and_restores():
    original = httpx.HTTPTransport.handle_request
    with http_mock_guard(allow=[('localhost', 8021)]):
        assert httpx.HTTPTransport.handle_request is not original
        t = httpx.HTTPTransport()
        try:
            with pytest.raises(HttpMockError):
                t.handle_request(httpx.Request('GET', 'https://evil.example'))
        finally:
            t.close()
    assert httpx.HTTPTransport.handle_request is original


def test_guard_without_websockets_stays_quiet(monkeypatch):
    """No library in the environment — the guard does not fall over and guards only httpx."""
    monkeypatch.setattr(hm, '_websockets', lambda: (None, None))
    original = httpx.HTTPTransport.handle_request
    stop = http_mock_guard_start()
    try:
        t = httpx.HTTPTransport()
        try:
            with pytest.raises(HttpMockError):
                t.handle_request(httpx.Request('GET', 'https://evil.example'))
        finally:
            t.close()
    finally:
        stop()
    assert httpx.HTTPTransport.handle_request is original
