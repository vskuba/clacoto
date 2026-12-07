"""`qdrant_rerank_test`: реранкинг через reranker-сервер llama.cpp — офлайн, HTTP подменён.

Стратегия та же, что у `qdrant__test`: живой сервер недоступен, поэтому подменяем
приватный транспорт `_qdrant_rerank_post` и проверяем наши правила: сортировка по
оценке, потолок `top_n`, молчаливый откат в `None` при любой ошибке и при unset-URL.
Формат запроса к самому серверу отдельно проверен живым вызовом (см. docs).
"""
import asyncio
import sys
from pathlib import Path

# pytest подсовывает в sys.path каталог этого файла, и `import qdrant_` спотыкается
# о соседний `qdrant_.py`; разворачиваем пути так же, как делают сами модули слоя.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

import qdrant_.qdrant_rerank as rr

RERANK_URL = 'http://mock/v1/rerank'


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    """Журнал глушим: проверка идёт по возвращаемым значениям, не по логам."""
    monkeypatch.setattr(rr, 'logger_exception', lambda msg, exc=None, **kw: None)


def _mock_post(monkeypatch, results):
    """Подмена транспорта: `_qdrant_rerank_post` отвечает готовым `results` и пишет аргументы."""
    seen = {}

    async def fake(url, query, texts, top_n):
        seen['args'] = (url, query, texts, top_n)
        return {'results': results}

    monkeypatch.setattr(rr, '_qdrant_rerank_post', fake)
    return seen


def test_rerank_reorders_by_relevance(monkeypatch):
    """Индексы возвращаются по убыванию `relevance_score`, лучшие первыми;
    запрос к серверу уходит в формате llama.cpp."""
    monkeypatch.setenv('QDRANT_RERANK_URL', RERANK_URL)
    seen = _mock_post(monkeypatch, [
        {'index': 0, 'relevance_score': 0.1},
        {'index': 2, 'relevance_score': 0.9},
        {'index': 1, 'relevance_score': 0.5},
    ])

    out = asyncio.run(rr.qdrant_rerank('запрос', ['а', 'б', 'в'], 3))

    assert out == [2, 1, 0]
    assert seen['args'] == (RERANK_URL, 'запрос', ['а', 'б', 'в'], 3)


def test_rerank_top_n_respected(monkeypatch):
    """Индексов не больше `top_n`, даже если сервер вернул больше."""
    monkeypatch.setenv('QDRANT_RERANK_URL', RERANK_URL)
    _mock_post(monkeypatch, [
        {'index': i, 'relevance_score': i * 0.1} for i in range(5)
    ])

    assert asyncio.run(rr.qdrant_rerank('запрос', list('abcde'), 2)) == [4, 3]


def test_rerank_skips_out_of_range_and_duplicates(monkeypatch):
    """Индекс вне `[0, len(texts))` и дубликат отбрасываются, остальные добирают список."""
    monkeypatch.setenv('QDRANT_RERANK_URL', RERANK_URL)
    _mock_post(monkeypatch, [
        {'index': 0, 'relevance_score': 0.9},
        {'index': 0, 'relevance_score': 0.8},  # дубликат
        {'index': 9, 'relevance_score': 0.7},  # вне диапазона
        {'index': 1, 'relevance_score': 0.3},
    ])

    assert asyncio.run(rr.qdrant_rerank('запрос', ['а', 'б'], 5)) == [0, 1]


def test_rerank_timeout_returns_none(monkeypatch):
    """Таймаут сервера — это None, а не исключение наружу."""
    monkeypatch.setenv('QDRANT_RERANK_URL', RERANK_URL)

    async def fake(url, query, texts, top_n):
        raise TimeoutError('timed out')

    monkeypatch.setattr(rr, '_qdrant_rerank_post', fake)
    assert asyncio.run(rr.qdrant_rerank('запрос', ['а'], 1)) is None


def test_rerank_http_error_returns_none(monkeypatch):
    """Сетевая ошибка или плохой код ответа — тот же молчаливый откат в None."""
    monkeypatch.setenv('QDRANT_RERANK_URL', RERANK_URL)

    async def fake(url, query, texts, top_n):
        raise RuntimeError('connection refused')

    monkeypatch.setattr(rr, '_qdrant_rerank_post', fake)
    assert asyncio.run(rr.qdrant_rerank('запрос', ['а', 'б'], 2)) is None


def test_rerank_bad_response_returns_none(monkeypatch):
    """Ответ без `results` (или с мусором внутри) — None, без исключения."""
    monkeypatch.setenv('QDRANT_RERANK_URL', RERANK_URL)

    async def fake(url, query, texts, top_n):
        return {'not_results': []}

    monkeypatch.setattr(rr, '_qdrant_rerank_post', fake)
    assert asyncio.run(rr.qdrant_rerank('запрос', ['а'], 1)) is None


def test_rerank_unset_url_returns_none_without_http(monkeypatch):
    """Без `QDRANT_RERANK_URL` ни одного HTTP-вызова: сразу None."""
    monkeypatch.delenv('QDRANT_RERANK_URL', raising=False)

    def boom(*args, **kwargs):
        raise AssertionError('HTTP не должен вызываться при unset-URL')

    monkeypatch.setattr(rr, '_qdrant_rerank_post', boom)
    assert asyncio.run(rr.qdrant_rerank('запрос', ['а'], 1)) is None


def test_rerank_empty_texts_returns_empty_without_http(monkeypatch):
    """Пустой список кандидатов — пустой порядок, запрос к серверу не уходит."""
    monkeypatch.setenv('QDRANT_RERANK_URL', RERANK_URL)

    def boom(*args, **kwargs):
        raise AssertionError('HTTP не должен вызываться для пустого списка')

    monkeypatch.setattr(rr, '_qdrant_rerank_post', boom)
    assert asyncio.run(rr.qdrant_rerank('запрос', [], 3)) == []


def test_rerank_timeout_from_env(monkeypatch):
    """Таймаут читается из `QDRANT_RERANK_TIMEOUT`; мусорное значение — дефолт 3."""
    monkeypatch.setenv('QDRANT_RERANK_TIMEOUT', '7')
    assert rr._qdrant_rerank_timeout() == 7.0

    monkeypatch.setenv('QDRANT_RERANK_TIMEOUT', 'медленно')
    assert rr._qdrant_rerank_timeout() == rr.QDRANT_RERANK_DEFAULT_TIMEOUT == 3.0