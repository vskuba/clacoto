"""Опциональный реранкинг результатов поиска через reranker-сервер llama.cpp.

Reranker — лёгкий отдельный сервис (`/v1/rerank` в llama.cpp): получает запрос и
список текстов-кандидатов, отвечает оценками релевантности. Формат запроса:
`{query, documents: [...], top_n}`, ответ: `{results: [{index, relevance_score}]}`.

Модуль никогда не бросает исключений: если `QDRANT_RERANK_URL` не задан или произошла
любая ошибка (таймаут, плохой ответ, сетевой сбой), `qdrant_rerank` возвращает `None`,
и вызывающий сохраняет прежний порядок выдачи.

Настройка через `config_get` (см. также `QDRANT_RERANK_TIMEOUT` и `QDRANT_RERANK_POOL`
в `qdrant_.qdrant_search`):

    QDRANT_RERANK_URL — адрес сервера, например http://192.0.2.2:8093/v1/rerank;
                        пусто или не задан — реранкинг выключен.
"""
from config.config import config_get
from http_.http_pool import http_pool_client
from logging_.logging_ import logger_exception

QDRANT_RERANK_DEFAULT_TIMEOUT = 3.0


async def qdrant_rerank(query: str, texts: list[str], top_n: int) -> list[int] | None:
    """Отсортировать тексты-кандидаты по релевантности запросу и вернуть их индексы.

    Args:
        query: текст запроса.
        texts: тексты-кандидаты; позиция в списке — индекс в ответе reranker-а.
        top_n: сколько индексов вернуть (лучшие первыми).

    Returns:
        list[int] | None: индексы, отсортированные по убыванию релевантности, не больше
        `top_n`. `None` — когда URL не задан (`QDRANT_RERANK_URL`) или случилась любая
        ошибка: вызывающий оставляет исходный порядок. Исключений не бросает.
    """
    url = config_get('QDRANT_RERANK_URL', '').strip()
    if not url:
        return None
    if not texts:
        return []

    try:
        data = await _qdrant_rerank_post(url, query, texts, top_n)
        return _qdrant_rerank_indices(data, len(texts), top_n)
    except Exception as e:
        logger_exception(f"⚠️ Qdrant rerank не сработал, исходный порядок сохранён: {e}", e)
        return None


async def _qdrant_rerank_post(url: str, query: str, texts: list[str], top_n: int) -> dict:
    """Один POST к reranker-у в формате llama.cpp; возвращает разобранный JSON ответа."""
    async with http_pool_client(timeout=_qdrant_rerank_timeout()) as client:
        response = await client.post(url, json={
            'query': query,
            'documents': texts,
            'top_n': top_n,
        })
        response.raise_for_status()
        return response.json()


def _qdrant_rerank_timeout() -> float:
    """Сколько ждать ответ reranker-а: `QDRANT_RERANK_TIMEOUT`, по умолчанию 3 секунды.

    Мусорное значение не роняет вызов, а откатывается к умолчанию.
    """
    try:
        return float(config_get('QDRANT_RERANK_TIMEOUT', '3'))
    except (TypeError, ValueError):
        return QDRANT_RERANK_DEFAULT_TIMEOUT


def _qdrant_rerank_indices(data: dict, count: int, top_n: int) -> list[int]:
    """Достать индексы из ответа reranker-а, отсортированные по убыванию оценки.

    Индексы вне `[0, count)` и дубликаты отбрасываются; не больше `top_n` штук.
    """
    results = data['results']
    scored = sorted(results, key=lambda item: item['relevance_score'], reverse=True)

    indices = []
    for item in scored:
        if len(indices) >= top_n:
            break
        index = int(item['index'])
        if 0 <= index < count and index not in indices:
            indices.append(index)
    return indices