"""Клиент отдельного LLM-сервиса реранжирования (llama.cpp `--reranking`).

Реранкер — лёгкий standalone-сервис (`/v1/rerank` в llama.cpp, модель вроде
Qwen3-Reranker-0.6B): получает запрос и список текстов-кандидатов, отвечает
оценками релевантности. К Qdrant отношения не имеет — это общий LLM-клиент,
которым могут пользоваться любые вызывающие стороны (поиск, ранжирование).

Формат запроса: `{query, documents: [...], top_n}`, ответ:
`{results: [{index, relevance_score}]}`.

Модуль никогда не бросает исключений: если `LLM_RERANK_API_URL` не задан,
сервис помечен «лежит» или случилась любая ошибка — `ai_llm_rerank` отвечает
`None`, и вызывающий сохраняет исходный порядок выдачи.

## ⚠ Сервис живёт только в LAN — отсюда даун-маркер

Реранкер поднят локально (`http://127.0.0.1:8080`) и извне недоступен: без
защиты каждый поиск ждал бы таймаута. Поэтому на сетевую ошибку или таймаут
пишется маркер `~/.cache/ai_llm_rerank/down-<хеш адреса>` (unix-время), и следующие
`AI_LLM_RERANK_DOWN_TTL` секунд вызовы пропускаются молча; успешный ответ
маркер снимает. Отказ вне LAN логируется **один раз** за даун-период через
`logger_info` — ожидаемая ситуация, а не исключение для журнала.

## Настройки (через `config_get`, т.е. `.env`/`.env.local` проекта)

    LLM_RERANK_API_URL   — база до `/v1`, например http://127.0.0.1:8080/v1;
                           код сам дописывает `/rerank`. Пусто — выключено.
    LLM_RERANK_API_KEY   — необязателен; задан — `Authorization: Bearer <key>`.
    LLM_RERANK_TIMEOUT   — общий таймаут запроса в секундах, по умолчанию 3.

Синхронный вызов — для синхронных клиентов слоя (например sync CLI `tool_find`),
асинхронный (`ai_llm_rerank_async`) — для async-вызывающих; контракт один.
"""
import hashlib
import time
from pathlib import Path

import httpx

from config.config import config_get
from logging_.logging_ import logger_exception, logger_info

# Имена настроек в окружении. ⚠ Префикс `LLM_` — как у `LLM_FAKE_API_URL`:
# в окружении живут переменные самых разных служб, голое `RERANK_API_URL`
# не сказало бы, чей он.
AI_LLM_RERANK_URL_ENV = 'LLM_RERANK_API_URL'
AI_LLM_RERANK_KEY_ENV = 'LLM_RERANK_API_KEY'
AI_LLM_RERANK_TIMEOUT_ENV = 'LLM_RERANK_TIMEOUT'

# Общий таймаут запроса по умолчанию, секунды.
AI_LLM_RERANK_TIMEOUT_DEFAULT = 3.0

# ⚠ Таймаут соединения короткий: реранкер либо в LAN (отвечает за миллисекунды
# на TCP-рукопожатие), либо его нет вовсе — долгий connect заставлял бы каждый
# вызов вне LAN висеть до общего таймаута.
AI_LLM_RERANK_CONNECT_TIMEOUT = 0.5

# Папка маркера «лежит» и её TTL в секундах: свежий маркер — вызовы пропускаются.
AI_LLM_RERANK_CACHE_DIR = Path.home() / '.cache' / 'ai_llm_rerank'
AI_LLM_RERANK_DOWN_TTL = 300


def ai_llm_rerank(query: str, texts: list[str],
                  top_n: int | None = None) -> list[tuple[int, float]] | None:
    """Отранжировать тексты-кандидаты по релевантности запросу (синхронно).

    Args:
        query: текст запроса.
        texts: тексты-кандидаты; позиция в списке — индекс в ответе реранкера.
        top_n: сколько пар вернуть (лучшие первыми); `None` — все.

    Returns:
        list[tuple[int, float]] | None: пары `(индекс, оценка)`, отсортированные
        по убыванию оценки, не больше `top_n`; индексы вне `[0, len(texts))`
        и дубликаты отброшены. `None` — когда сервис выключен (`LLM_RERANK_API_URL`
        не задан), помечен «лежит» или случилась любая ошибка; исключений не
        бросает. Пустой список кандидатов — пустой результат, без HTTP-вызова.
    """
    settings = _ai_llm_rerank_settings()
    if settings is None or _ai_llm_rerank_down_active(settings['url']):
        return None
    if not texts:
        return []

    try:
        with httpx.Client(**_ai_llm_rerank_client_kwargs(settings)) as client:
            response = client.post(_ai_llm_rerank_url(settings['url']),
                                   json=_ai_llm_rerank_payload(query, texts, top_n))
            response.raise_for_status()
            scored = _ai_llm_rerank_scored(response.json(), len(texts), top_n)
        _ai_llm_rerank_marker_clear(settings['url'])  # сервис жив — даун-метка больше не нужна
        return scored
    except httpx.TransportError:
        # Сеть или таймаут: сервис вне досягаемости — маркер и тихий пропуск.
        _ai_llm_rerank_mark_down(settings['url'])
        return None
    except Exception as e:
        # Сервис ответил, но не так, как ждём: это уже его косяк, в журнал.
        logger_exception(f"⚠️ LLM rerank: неожиданный ответ реранкера: {e}", e)
        return None


async def ai_llm_rerank_async(query: str, texts: list[str],
                              top_n: int | None = None) -> list[tuple[int, float]] | None:
    """То же, что `ai_llm_rerank`, но для async-вызывающих; контракт один к одному."""
    settings = _ai_llm_rerank_settings()
    if settings is None or _ai_llm_rerank_down_active(settings['url']):
        return None
    if not texts:
        return []

    try:
        async with httpx.AsyncClient(
                **_ai_llm_rerank_client_kwargs(settings)) as client:
            response = await client.post(_ai_llm_rerank_url(settings['url']),
                                         json=_ai_llm_rerank_payload(query, texts, top_n))
            response.raise_for_status()
            scored = _ai_llm_rerank_scored(response.json(), len(texts), top_n)
        _ai_llm_rerank_marker_clear(settings['url'])  # сервис жив — даун-метка больше не нужна
        return scored
    except httpx.TransportError:
        _ai_llm_rerank_mark_down(settings['url'])
        return None
    except Exception as e:
        logger_exception(f"⚠️ LLM rerank: неожиданный ответ реранкера: {e}", e)
        return None


def ai_llm_rerank_enabled() -> bool:
    """Задан ли адрес реранкера и не помечен ли он сейчас «лежит»."""
    settings = _ai_llm_rerank_settings()
    return settings is not None and not _ai_llm_rerank_down_active(settings['url'])


def _ai_llm_rerank_settings() -> dict | None:
    """Настройки вызова из окружения; `None` — адрес не задан, сервис выключен."""
    url = str(config_get(AI_LLM_RERANK_URL_ENV, '') or '').strip()
    if not url:
        return None

    try:
        timeout = float(config_get(AI_LLM_RERANK_TIMEOUT_ENV, AI_LLM_RERANK_TIMEOUT_DEFAULT))
    except (TypeError, ValueError):
        timeout = AI_LLM_RERANK_TIMEOUT_DEFAULT

    return {'url': url,
            'key': str(config_get(AI_LLM_RERANK_KEY_ENV, '') or '').strip(),
            'timeout': timeout}


def _ai_llm_rerank_url(base: str) -> str:
    """Адрес ручки `/rerank` от базы настроек: хвостовой слэш не удваивается."""
    return base.rstrip('/') + '/rerank'


def _ai_llm_rerank_client_kwargs(settings: dict) -> dict:
    """Ключевые аргументы httpx-клиента: таймаут с коротким connect и bearer-заголовок."""
    headers = {}
    if settings['key']:
        headers['Authorization'] = f"Bearer {settings['key']}"

    return {'timeout': httpx.Timeout(settings['timeout'],
                                     connect=AI_LLM_RERANK_CONNECT_TIMEOUT),
            'headers': headers}


def _ai_llm_rerank_payload(query: str, texts: list[str], top_n: int | None) -> dict:
    """Тело запроса в формате llama.cpp `/rerank`."""
    return {'query': query, 'documents': list(texts),
            'top_n': len(texts) if top_n is None else top_n}


def _ai_llm_rerank_scored(data, count: int, top_n: int | None) -> list[tuple[int, float]]:
    """Пары `(индекс, оценка)` из ответа реранкера, лучшие первыми.

    Индексы вне `[0, count)` и дубликаты отбрасываются; не больше `top_n` штук.
    Мусор в ответе (`KeyError`, `TypeError`, …) бросается наружу — вызывающий
    превращает это в `logger_exception` и `None`.
    """
    scored = sorted(data['results'],
                    key=lambda item: float(item['relevance_score']), reverse=True)

    result = []
    for item in scored:
        if top_n is not None and len(result) >= top_n:
            break

        index = int(item['index'])
        if 0 <= index < count and index not in [one for one, _ in result]:
            result.append((index, float(item['relevance_score'])))

    return result


def _ai_llm_rerank_down_active(url: str) -> bool:
    """Стоит ли свежий даун-маркер: внутри TTL вызовы пропускаются."""
    try:
        marked_at = float(_ai_llm_rerank_marker_path(url).read_text())
    except (OSError, ValueError):
        return False

    return time.time() - marked_at < AI_LLM_RERANK_DOWN_TTL


def _ai_llm_rerank_mark_down(url: str) -> None:
    """Пометить сервис «лежит»: маркер с временем и журнал — один раз за даун-период.

    ⚠ Повторная отметка при уже живом маркере ничего не меняет: молчаливый пропуск
    внутри TTL и так не доходит до сети, а лишний журнал за каждый пропущенный вызов
    только замусорил бы его.
    """
    if _ai_llm_rerank_down_active(url):
        return

    path = _ai_llm_rerank_marker_path(url)

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(time.time()))
    except OSError:
        # Кэш не записался — даун-период не живуч, но вызовы и так не падают.
        pass

    logger_info(f"ℹ️ LLM rerank недоступен, пропускаем вызовы на "
                f"{AI_LLM_RERANK_DOWN_TTL} c (маркер {path})")


def _ai_llm_rerank_marker_clear(url: str) -> None:
    """Снять даун-маркер после успешного ответа."""
    try:
        _ai_llm_rerank_marker_path(url).unlink(missing_ok=True)
    except OSError:
        pass


def _ai_llm_rerank_marker_path(url: str) -> Path:
    """Маркер «лежит» — свой на каждый адрес: у проектов могут быть разные реранкеры,
    и недоступность одного не должна выключать другой."""
    digest = hashlib.sha1(url.rstrip('/').encode()).hexdigest()[:12]
    return Path(AI_LLM_RERANK_CACHE_DIR) / f'down-{digest}'