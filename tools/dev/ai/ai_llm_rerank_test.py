"""`ai_llm_rerank_test`: клиент реранжирования llama.cpp — офлайн, HTTP подменён.

Стратегия та же, что у `qdrant_/qdrant_rerank_test` и `qdrant_/qdrant__test`:
живой сервер недоступен, поэтому подменяем `httpx` в модуле заглушкой и проверяем
наши правила: сортировка по оценке и потолок `top_n`, отброс битых индексов,
молчаливый `None` при выключенном сервисе, даун-маркер на сетевой ошибке с
пропуском вызовов внутри TTL и его снятие после успеха, bearer-заголовок только
при заданном ключе, склейка URL со слэшем и без. Формат запроса к самому серверу
отдельно проверен живым вызовом (см. docs/clacoto.md).
"""
import asyncio
import os
import sys
import time
import types
from pathlib import Path

# pytest подсовывает в sys.path каталог этого файла, и `import ai` спотыкается
# о соседние папки; разворачиваем пути так же, как делают сами модули слоя.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

import pytest

import ai.ai_llm_rerank as rr

RERANK_URL = 'http://mock/v1'


class _StubHttpx:
    """Заглушка httpx: пишет каждый вызов и отвечает готовыми `results` либо ошибкой.

    `TransportError` — базовый класс сетевых бед в заглушке; тест кидает его
    экземпляр, и модуль должен превратить это в `None` плюс даун-маркер.
    """

    class TransportError(Exception):
        pass

    def __init__(self, results, error=None):
        self.results = results
        self.error = error
        self.calls = []

    def Timeout(self, total, connect=None):  # noqa: N802 — имя как у httpx.Timeout
        return ('Timeout', total, connect)

    def Client(self, **kwargs):  # noqa: N802 — имя как у httpx.Client
        return _StubClient(self, kwargs)

    def AsyncClient(self, **kwargs):  # noqa: N802 — имя как у httpx.AsyncClient
        return _StubAsyncClient(self, kwargs)


class _StubClient:
    """Синхронный клиент-заглушка: один `post` на вызов, контекстный менеджер."""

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
    """Асинхронный вариант того же: `async with` и `await client.post(...)`."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, json=None):
        return _StubClient.post(self, url, json=json)


@pytest.fixture(autouse=True)
def _offline(monkeypatch, tmp_path):
    """Гасим журнал, уводим кэш маркера в tmp_path и ставим адрес реранкера."""
    monkeypatch.setattr(rr, 'logger_info', lambda msg, **kw: None)
    monkeypatch.setattr(rr, 'logger_exception', lambda msg, exc=None, **kw: None)
    monkeypatch.setattr(rr, 'AI_LLM_RERANK_CACHE_DIR', tmp_path)
    monkeypatch.setenv(rr.AI_LLM_RERANK_URL_ENV, RERANK_URL)


def _stub(monkeypatch, results, error=None) -> _StubHttpx:
    """Подмена транспорта: `httpx` в модуле — заглушка с готовым ответом."""
    stub = _StubHttpx(results, error)
    monkeypatch.setattr(rr, 'httpx', stub)
    return stub


def _marker(tmp_path) -> Path:
    """Маркер текущего адреса (свой на каждый URL) в подменённой папке кэша."""
    url = os.environ.get('LLM_RERANK_API_URL', '')
    return rr._ai_llm_rerank_marker_path(url)


def test_rerank_orders_by_relevance(monkeypatch):
    """Пары `(индекс, оценка)` идут по убыванию оценки; запрос — в формате llama.cpp."""
    stub = _stub(monkeypatch, [
        {'index': 0, 'relevance_score': 0.1},
        {'index': 2, 'relevance_score': 0.9},
        {'index': 1, 'relevance_score': 0.5},
    ])

    out = rr.ai_llm_rerank('запрос', ['а', 'б', 'в'])

    assert out == [(2, 0.9), (1, 0.5), (0, 0.1)]
    assert stub.calls[0]['json'] == {'query': 'запрос', 'documents': ['а', 'б', 'в'],
                                     'top_n': 3}


def test_rerank_top_n_limits_result(monkeypatch):
    """Пар не больше `top_n`, даже если сервер вернул больше."""
    _stub(monkeypatch, [
        {'index': 0, 'relevance_score': 0.1},
        {'index': 1, 'relevance_score': 0.2},
        {'index': 2, 'relevance_score': 0.3},
        {'index': 3, 'relevance_score': 0.4},
        {'index': 4, 'relevance_score': 0.5},
    ])

    assert rr.ai_llm_rerank('запрос', list('abcde'), top_n=2) == [(4, 0.5), (3, 0.4)]


def test_rerank_drops_bad_indices(monkeypatch):
    """Индекс вне `[0, len(texts))` и дубликат отбрасываются, остальные добирают список."""
    _stub(monkeypatch, [
        {'index': 0, 'relevance_score': 0.9},
        {'index': 0, 'relevance_score': 0.8},  # дубликат
        {'index': 9, 'relevance_score': 0.7},  # вне диапазона
        {'index': 1, 'relevance_score': 0.3},
    ])

    assert rr.ai_llm_rerank('запрос', ['а', 'б']) == [(0, 0.9), (1, 0.3)]


def test_rerank_disabled_returns_none_without_http(monkeypatch):
    """Без `LLM_RERANK_API_URL` ни одного HTTP-вызова: сразу None."""
    monkeypatch.delenv(rr.AI_LLM_RERANK_URL_ENV, raising=False)
    stub = _stub(monkeypatch, [])

    assert rr.ai_llm_rerank('запрос', ['а'], 1) is None
    assert rr.ai_llm_rerank_enabled() is False
    assert stub.calls == []


def test_rerank_empty_texts_returns_empty(monkeypatch):
    """Пустой список кандидатов — пустой порядок, запрос к серверу не уходит."""
    stub = _stub(monkeypatch, [])

    assert rr.ai_llm_rerank('запрос', []) == []
    assert stub.calls == []


def test_rerank_network_error_writes_marker(monkeypatch, tmp_path):
    """Сетевая ошибка или таймаут — None, даун-маркер с временем в unix-секундах."""
    _stub(monkeypatch, [], error=_StubHttpx.TransportError('connection refused'))

    assert rr.ai_llm_rerank('запрос', ['а'], 1) is None
    assert _marker(tmp_path).exists()
    assert float(_marker(tmp_path).read_text()) > 0


def test_marker_skips_calls_within_ttl_and_expires(monkeypatch, tmp_path):
    """Внутри TTL повторные вызовы молча пропускаются; после истечения — снова ходят."""
    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}],
                 error=_StubHttpx.TransportError('timed out'))

    assert rr.ai_llm_rerank('запрос', ['а']) is None  # первый провал ставит маркер
    assert rr.ai_llm_rerank('запрос', ['а']) is None  # внутри TTL — пропуск
    assert len(stub.calls) == 1  # второго HTTP-вызова не было
    assert rr.ai_llm_rerank_enabled() is False

    # Маркер «зависшего времени» — TTL истёк, сервис снова пробуется.
    _marker(tmp_path).write_text(str(time.time() - rr.AI_LLM_RERANK_DOWN_TTL - 1))
    stub.error = None  # сеть починилась — теперь отвечаем оценками
    assert rr.ai_llm_rerank_enabled() is True
    assert rr.ai_llm_rerank('запрос', ['а']) == [(0, 0.5)]
    assert len(stub.calls) == 2


def test_success_clears_marker(monkeypatch, tmp_path):
    """Успешный ответ снимает даун-маркер — сервис снова считается живым."""
    # Маркер с истёкшим временем: вызов идёт, отвечает успех — маркер снимаётся.
    _marker(tmp_path).write_text(str(time.time() - rr.AI_LLM_RERANK_DOWN_TTL - 1))
    _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])

    assert rr.ai_llm_rerank('запрос', ['а']) == [(0, 0.5)]
    assert not _marker(tmp_path).exists()


def test_bearer_header_only_with_key(monkeypatch):
    """`Authorization: Bearer` идёт только при заданном `LLM_RERANK_API_KEY`."""
    monkeypatch.setenv(rr.AI_LLM_RERANK_KEY_ENV, 'secret')
    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])
    rr.ai_llm_rerank('запрос', ['а'])
    assert stub.calls[0]['headers']['Authorization'] == 'Bearer secret'

    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])
    monkeypatch.delenv(rr.AI_LLM_RERANK_KEY_ENV, raising=False)
    rr.ai_llm_rerank('запрос', ['а'])
    assert 'Authorization' not in stub.calls[0]['headers']


def test_url_join_with_and_without_trailing_slash(monkeypatch):
    """Слэш в конце базы URL не удваивается: `/v1` и `/v1/` дают один и тот же адрес."""
    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])
    rr.ai_llm_rerank('запрос', ['а'])
    assert stub.calls[0]['url'] == 'http://mock/v1/rerank'

    monkeypatch.setenv(rr.AI_LLM_RERANK_URL_ENV, RERANK_URL + '/')
    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])
    rr.ai_llm_rerank('запрос', ['а'])
    assert stub.calls[0]['url'] == 'http://mock/v1/rerank'


def test_connect_timeout_is_short(monkeypatch):
    """Таймаут соединения короткий (0.5 c), общий берётся из настроек; мусор — дефолт."""
    monkeypatch.setenv(rr.AI_LLM_RERANK_TIMEOUT_ENV, '7')
    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])
    rr.ai_llm_rerank('запрос', ['а'])
    assert stub.calls[0]['timeout'] == ('Timeout', 7.0, rr.AI_LLM_RERANK_CONNECT_TIMEOUT)

    monkeypatch.setenv(rr.AI_LLM_RERANK_TIMEOUT_ENV, 'медленно')
    stub = _stub(monkeypatch, [{'index': 0, 'relevance_score': 0.5}])
    rr.ai_llm_rerank('запрос', ['а'])
    assert stub.calls[0]['timeout'] == ('Timeout', rr.AI_LLM_RERANK_TIMEOUT_DEFAULT,
                                        rr.AI_LLM_RERANK_CONNECT_TIMEOUT)


def test_async_variant_same_contract(monkeypatch):
    """Асинхронный вызов ранжирует так же; сетевая ошибка — тот же None и маркер."""
    stub = _stub(monkeypatch, [
        {'index': 1, 'relevance_score': 0.2},
        {'index': 0, 'relevance_score': 0.8},
    ])

    assert asyncio.run(rr.ai_llm_rerank_async('запрос', ['а', 'б'], top_n=2)) == [
        (0, 0.8), (1, 0.2)]

    stub.error = _StubHttpx.TransportError('timed out')
    assert asyncio.run(rr.ai_llm_rerank_async('запрос', ['а'])) is None


def test_marker_is_per_url(monkeypatch, tmp_path):
    """Недоступность одного адреса не выключает другой: маркер свой на каждый URL."""
    monkeypatch.setenv('LLM_RERANK_API_URL', 'http://farm-a/v1')
    _stub(monkeypatch, [], error=_StubHttpx.TransportError('connection refused'))
    assert rr.ai_llm_rerank('q', ['a']) is None
    assert rr._ai_llm_rerank_down_active('http://farm-a/v1')
    assert not rr._ai_llm_rerank_down_active('http://farm-b/v1')
    assert rr._ai_llm_rerank_down_active('http://farm-a/v1/')  # хвостовой слеш — тот же адрес
