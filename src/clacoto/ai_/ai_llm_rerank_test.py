"""`ai_llm_rerank_test`: the llama.cpp reranking client — offline, HTTP stubbed.

The strategy is the same as in `qdrant_/qdrant_rerank_test` and `qdrant_/qdrant__test`:
the live server is unreachable, so we substitute `httpx` in the module with a stub and check
our rules: sorting by score and the `top_n` ceiling, dropping broken indices,
silent `None` with the service disabled, a down marker on a network error with
call skipping inside the TTL and its removal after success, a bearer header only
with a set key, URL joining with and without a slash. The request format to the server itself
was separately checked by a live call (see docs/clacoto.md).
"""
import asyncio
import os
import sys
import time
import types
from pathlib import Path

# pytest slips this file's directory into sys.path, and `import ai` trips
# over neighbouring folders; we lay out the paths the same way the layer modules themselves do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ along the path itself

import pytest

import clacoto.ai_.ai_llm_rerank as rr

RERANK_URL = 'http://mock/v1'


def test_rerank_orders_by_relevance(monkeypatch):
    """`(index, score)` pairs go by score descending; the request — in llama.cpp format."""
    stub = _stub(monkeypatch, [
        {'index': 0, 'relevance_score': 0.1},
        {'index': 2, 'relevance_score': 0.9},
        {'index': 1, 'relevance_score': 0.5},
    ])

    out = rr.ai_llm_rerank('query', ['a', 'b', 'c'])

    assert out == [(2, 0.9), (1, 0.5), (0, 0.1)]
    assert stub.calls[0]['json'] == {'query': 'query', 'documents': ['a', 'b', 'c'],
                                     'top_n': 3}


def test_rerank_top_n_limits_result(monkeypatch):
    """No more pairs than `top_n`, even if the server returned more."""
    _stub(monkeypatch, [
        {'index': 0, 'relevance_score': 0.1},
        {'index': 1, 'relevance_score': 0.2},
        {'index': 2, 'relevance_score': 0.3},
        {'index': 3, 'relevance_score': 0.4},
        {'index': 4, 'relevance_score': 0.5},
    ])

    assert rr.ai_llm_rerank('query', list('abcde'), top_n=2) == [(4, 0.5), (3, 0.4)]


def test_rerank_drops_bad_indices(monkeypatch):
    """An index outside `[0, len(texts))` and a duplicate are dropped, the rest fill the list."""
    _stub(monkeypatch, [
        {'index': 0, 'relevance_score': 0.9},
        {'index': 0, 'relevance_score': 0.8},  # duplicate
        {'index': 9, 'relevance_score': 0.7},  # out of range
        {'index': 1, 'relevance_score': 0.3},
    ])

    assert rr.ai_llm_rerank('query', ['a', 'b']) == [(0, 0.9), (1, 0.3)]


def test_rerank_disabled_returns_none_without_http(monkeypatch):
    """Without `LLM_RERANK_API_URL` not a single HTTP call: None at once."""
    monkeypatch.delenv(rr.AI_LLM_RERANK_URL_ENV, raising=False)
    stub = _stub(monkeypatch, [])

    assert rr.ai_llm_rerank('query', ['a'], 1) is None
    assert rr.ai_llm_rerank_enabled() is False
    assert stub.calls == []


def test_rerank_empty_texts_returns_empty(monkeypatch):
    """An empty candidate list — an empty order, no request goes to the server."""
    stub = _stub(monkeypatch, [])

    assert rr.ai_llm_rerank('query', []) == []
    assert stub.calls == []


def test_rerank_network_error_writes_marker(monkeypatch, tmp_path):
    """A network error or timeout — None, a down marker with time in unix seconds."""
    _stub(monkeypatch, [], error=_StubHttpx.TransportError('connection refused'))

    assert rr.ai_llm_rerank('query', ['a'], 1) is None
    assert _marker(tmp_path).exists()
    assert float(_marker(tmp_path).read_text()) > 0


def test_marker_skips_calls_within_ttl_and_expires(monkeypatch, tmp_path):
    """Inside the TTL repeated calls are skipped silently; after expiry — they go again."""
    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}],
                 error=_StubHttpx.TransportError('timed out'))

    assert rr.ai_llm_rerank('query', ['a']) is None  # the first failure sets the marker
    assert rr.ai_llm_rerank('query', ['a']) is None  # inside the TTL — a skip
    assert len(stub.calls) == 1  # there was no second HTTP call
    assert rr.ai_llm_rerank_enabled() is False

    # A "frozen time" marker — the TTL expired, the service is tried again.
    _marker(tmp_path).write_text(str(time.time() - rr.AI_LLM_RERANK_DOWN_TTL - 1))
    stub.error = None  # the network healed — now we answer with scores
    assert rr.ai_llm_rerank_enabled() is True
    assert rr.ai_llm_rerank('query', ['a']) == [(0, 0.5)]
    assert len(stub.calls) == 2


def test_success_clears_marker(monkeypatch, tmp_path):
    """A successful answer removes the down marker — the service counts as alive again."""
    # A marker with expired time: the call goes, answers success — the marker is removed.
    _marker(tmp_path).write_text(str(time.time() - rr.AI_LLM_RERANK_DOWN_TTL - 1))
    _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])

    assert rr.ai_llm_rerank('query', ['a']) == [(0, 0.5)]
    assert not _marker(tmp_path).exists()


def test_bearer_header_only_with_key(monkeypatch):
    """`Authorization: Bearer` goes only with a set `LLM_RERANK_API_KEY`."""
    monkeypatch.setenv(rr.AI_LLM_RERANK_KEY_ENV, 'secret')
    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])
    rr.ai_llm_rerank('query', ['a'])
    assert stub.calls[0]['headers']['Authorization'] == 'Bearer secret'

    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])
    monkeypatch.delenv(rr.AI_LLM_RERANK_KEY_ENV, raising=False)
    rr.ai_llm_rerank('query', ['a'])
    assert 'Authorization' not in stub.calls[0]['headers']


def test_url_join_with_and_without_trailing_slash(monkeypatch):
    """A slash at the end of the URL base is not doubled: `/v1` and `/v1/` give the same address."""
    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])
    rr.ai_llm_rerank('query', ['a'])
    assert stub.calls[0]['url'] == 'http://mock/v1/rerank'

    monkeypatch.setenv(rr.AI_LLM_RERANK_URL_ENV, RERANK_URL + '/')
    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])
    rr.ai_llm_rerank('query', ['a'])
    assert stub.calls[0]['url'] == 'http://mock/v1/rerank'


def test_connect_timeout_is_short(monkeypatch):
    """The connect timeout is short (0.5 s), the total is taken from settings; garbage — the default."""
    monkeypatch.setenv(rr.AI_LLM_RERANK_TIMEOUT_ENV, '7')
    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])
    rr.ai_llm_rerank('query', ['a'])
    assert stub.calls[0]['timeout'] == ('Timeout', 7.0, rr.AI_LLM_RERANK_CONNECT_TIMEOUT)

    monkeypatch.setenv(rr.AI_LLM_RERANK_TIMEOUT_ENV, 'slowly')
    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])
    rr.ai_llm_rerank('query', ['a'])
    assert stub.calls[0]['timeout'] == ('Timeout', rr.AI_LLM_RERANK_TIMEOUT_DEFAULT,
                                        rr.AI_LLM_RERANK_CONNECT_TIMEOUT)


def test_async_variant_same_contract(monkeypatch):
    """The async call ranks the same; a network error — the same None and marker."""
    stub = _stub(monkeypatch, [
        {'index': 1, 'relevance_score': 0.2},
        {'index': 0, 'relevance_score': 0.8},
    ])

    assert asyncio.run(rr.ai_llm_rerank_async('query', ['a', 'b'], top_n=2)) == [
        (0, 0.8), (1, 0.2)]

    stub.error = _StubHttpx.TransportError('timed out')
    assert asyncio.run(rr.ai_llm_rerank_async('query', ['a'])) is None


def test_marker_is_per_url(monkeypatch, tmp_path):
    """One address's unavailability does not disable another: the marker is own per URL."""
    monkeypatch.setenv('LLM_RERANK_API_URL', 'http://farm-a/v1')
    _stub(monkeypatch, [], error=_StubHttpx.TransportError('connection refused'))
    assert rr.ai_llm_rerank('q', ['a']) is None
    assert rr._ai_llm_rerank_down_active('http://farm-a/v1')
    assert not rr._ai_llm_rerank_down_active('http://farm-b/v1')
    assert rr._ai_llm_rerank_down_active('http://farm-a/v1/')  # trailing slash — the same address


class _StubHttpx:
    """httpx stub: records every call and answers with ready `results` or an error.

    `TransportError` — the base class of network troubles in the stub; the test throws
    an instance of it, and the module must turn this into `None` plus a down marker.
    """

    class TransportError(Exception):
        pass

    def __init__(self, results, error=None):
        self.results = results
        self.error = error
        self.calls = []

    def Timeout(self, total, connect=None):  # noqa: N802 — name as in httpx.Timeout
        return ('Timeout', total, connect)

    def Client(self, **kwargs):  # noqa: N802 — name as in httpx.Client
        return _StubClient(self, kwargs)

    def AsyncClient(self, **kwargs):  # noqa: N802 — name as in httpx.AsyncClient
        return _StubAsyncClient(self, kwargs)


class _StubClient:
    """Synchronous stub client: one `post` per call, a context manager."""

    def __init__(self, httpx, kwargs):
        self.httpx = httpx
        self.kwargs = kwargs

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, json=None):
        self.httpx.calls.append({'url': url, 'json': json, **self.kwargs})

        if self.httpx.error is not None:
            raise self.httpx.error

        return types.SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {'results': self.httpx.results},
        )


class _StubAsyncClient(_StubClient):
    """Asynchronous variant of the same: `async with` and `await client.post(...)`."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, json=None):
        return _StubClient.post(self, url, json=json)


@pytest.fixture(autouse=True)
def _offline(monkeypatch, tmp_path):
    """Silence the log, move the marker cache to tmp_path and set the reranker address."""
    monkeypatch.setattr(rr, 'logger_info', lambda msg, **kw: None)
    monkeypatch.setattr(rr, 'logger_exception', lambda msg, exc=None, **kw: None)
    monkeypatch.setattr(rr, 'AI_LLM_RERANK_CACHE_DIR', tmp_path)
    monkeypatch.setenv(rr.AI_LLM_RERANK_URL_ENV, RERANK_URL)


def _stub(monkeypatch, results, error=None) -> _StubHttpx:
    """Transport substitution: `httpx` in the module — a stub with a ready answer."""
    stub = _StubHttpx(results, error)
    monkeypatch.setattr(rr, 'httpx', stub)
    return stub


def _marker(tmp_path) -> Path:
    """The current address marker (own per URL) in the substituted cache folder."""
    url = os.environ.get('LLM_RERANK_API_URL', '')
    return rr._ai_llm_rerank_marker_path(url)
