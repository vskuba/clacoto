"""Client of a separate LLM reranking service (llama.cpp `--reranking`).

Search: llm reranker client over llama cpp, rerank candidates with a cross encoder, separate reranking service
Documentation: ai_llm

The reranker is a lightweight standalone service (`/v1/rerank` in llama.cpp, a model like
Qwen3-Reranker-0.6B): it receives a query and a list of candidate texts, answers
with relevance scores. It has nothing to do with Qdrant — this is a common LLM client
any calling side can use (search, ranking).

Request format: `{query, documents: [...], top_n}`, answer:
`{results: [{index, relevance_score}]}`.

The module never throws exceptions: if `LLM_RERANK_API_URL` is not set,
the service is marked "down" or any error happened — `ai_llm_rerank` answers
`None`, and the caller keeps the original result order.

## ⚠ The service lives only in the LAN — hence the down marker

The reranker is raised locally (`http://127.0.0.1:8080`) and unreachable from outside: without
protection every search would wait for a timeout. So on a network error or timeout
a marker `~/.cache/ai_llm_rerank/down-<address hash>` (unix time) is written, and for the next
`AI_LLM_RERANK_DOWN_TTL` seconds calls are skipped silently; a successful answer
removes the marker. A refusal outside the LAN is logged **once** per down period via
`logger_info` — an expected situation, not an exception for the log.

## Settings (via `config_get`, i.e. the project's `.env`/`.env.local`)

    LLM_RERANK_API_URL   — base up to `/v1`, e.g. http://127.0.0.1:8080/v1;
                           the code appends `/rerank` itself. Empty — disabled.
    LLM_RERANK_API_KEY   — optional; set — `Authorization: Bearer <key>`.
    LLM_RERANK_TIMEOUT   — total request timeout in seconds, default 3.

Synchronous call — for synchronous layer clients (e.g. the sync CLI `tool_find`),
asynchronous (`ai_llm_rerank_async`) — for async callers; one contract.
"""
import hashlib
import time
from pathlib import Path

import httpx

from clacoto_tools.config_.config_ import config_get
from clacoto_tools.logging_.logging_ import logger_exception, logger_info

# Setting names in the environment. ⚠ The `LLM_` prefix — as in `LLM_FAKE_API_URL`:
# variables of the most diverse services live in the environment, a bare `RERANK_API_URL`
# would not say whose it is.
AI_LLM_RERANK_URL_ENV = 'LLM_RERANK_API_URL'
AI_LLM_RERANK_KEY_ENV = 'LLM_RERANK_API_KEY'
AI_LLM_RERANK_TIMEOUT_ENV = 'LLM_RERANK_TIMEOUT'

# Default total request timeout, seconds.
AI_LLM_RERANK_TIMEOUT_DEFAULT = 3.0

# ⚠ The connect timeout is short: the reranker is either in the LAN (answers the TCP
# handshake in milliseconds) or absent entirely — a long connect would make every
# call outside the LAN hang until the total timeout.
AI_LLM_RERANK_CONNECT_TIMEOUT = 0.5

# The "down" marker folder and its TTL in seconds: a fresh marker — calls are skipped.
AI_LLM_RERANK_CACHE_DIR = Path.home() / '.cache' / 'ai_llm_rerank'
AI_LLM_RERANK_DOWN_TTL = 300


def ai_llm_rerank(query: str, texts: list[str],
                  top_n: int | None = None) -> list[tuple[int, float]] | None:
    """Rank candidate texts by relevance to the query (synchronously).

    Search: rank texts by relevance to a query, rerank search candidates with a model, cross encoder scoring of documents

    Args:
        query: query text.
        texts: candidate texts; position in the list — the index in the reranker answer.
        top_n: how many pairs to return (best first); `None` — all.

    Returns:
        list[tuple[int, float]] | None: `(index, score)` pairs, sorted
        by score descending, no more than `top_n`; indices outside `[0, len(texts))`
        and duplicates dropped. `None` — when the service is disabled (`LLM_RERANK_API_URL`
        not set), marked "down" or any error happened; throws no
        exceptions. An empty candidate list — an empty result, without an HTTP call.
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
        _ai_llm_rerank_marker_clear(settings['url'])  # service alive — the down mark is no longer needed
        return scored
    except httpx.TransportError:
        # Network or timeout: the service out of reach — a marker and a silent skip.
        _ai_llm_rerank_mark_down(settings['url'])
        return None
    except Exception as e:
        # The service answered, but not as expected: this is its own fault, into the log.
        logger_exception(f"⚠️ LLM rerank: unexpected reranker answer: {e}", e)
        return None


async def ai_llm_rerank_async(query: str, texts: list[str],
                              top_n: int | None = None) -> list[tuple[int, float]] | None:
    """The same as `ai_llm_rerank`, but for async callers; the contract is one to one.

    Search: async rerank of candidate texts, rerank for async callers, same rerank contract for coroutines
    """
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
        _ai_llm_rerank_marker_clear(settings['url'])  # service alive — the down mark is no longer needed
        return scored
    except httpx.TransportError:
        _ai_llm_rerank_mark_down(settings['url'])
        return None
    except Exception as e:
        logger_exception(f"⚠️ LLM rerank: unexpected reranker answer: {e}", e)
        return None


def ai_llm_rerank_enabled() -> bool:
    """Whether the reranker address is set and not currently marked "down".

    Search: is the reranker configured and alive, reranker address set or marked down, should we rerank at all
    """
    settings = _ai_llm_rerank_settings()
    return settings is not None and not _ai_llm_rerank_down_active(settings['url'])


def _ai_llm_rerank_settings() -> dict | None:
    """Call settings from the environment; `None` — address not set, service disabled."""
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
    """The `/rerank` endpoint address from the settings base: the trailing slash is not doubled."""
    return base.rstrip('/') + '/rerank'


def _ai_llm_rerank_client_kwargs(settings: dict) -> dict:
    """httpx client keyword arguments: timeout with a short connect and a bearer header."""
    headers = {}
    if settings['key']:
        headers['Authorization'] = f"Bearer {settings['key']}"

    return {'timeout': httpx.Timeout(settings['timeout'],
                                     connect=AI_LLM_RERANK_CONNECT_TIMEOUT),
            'headers': headers}


def _ai_llm_rerank_payload(query: str, texts: list[str], top_n: int | None) -> dict:
    """Request body in the llama.cpp `/rerank` format."""
    return {'query': query, 'documents': list(texts),
            'top_n': len(texts) if top_n is None else top_n}


def _ai_llm_rerank_scored(data, count: int, top_n: int | None) -> list[tuple[int, float]]:
    """`(index, score)` pairs from the reranker answer, best first.

    Indices outside `[0, count)` and duplicates are dropped; no more than `top_n` items.
    Garbage in the answer (`KeyError`, `TypeError`, …) is thrown out — the caller
    turns it into `logger_exception` and `None`.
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
    """Whether a fresh down marker stands: inside the TTL calls are skipped."""
    try:
        marked_at = float(_ai_llm_rerank_marker_path(url).read_text())
    except (OSError, ValueError):
        return False

    return time.time() - marked_at < AI_LLM_RERANK_DOWN_TTL


def _ai_llm_rerank_mark_down(url: str) -> None:
    """Mark the service "down": a marker with time and a log — once per down period.

    ⚠ A repeated mark with an already live marker changes nothing: the silent skip
    inside the TTL does not reach the network anyway, and an extra log per skipped call
    would only litter it.
    """
    if _ai_llm_rerank_down_active(url):
        return

    path = _ai_llm_rerank_marker_path(url)

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(time.time()))
    except OSError:
        # The cache did not write — the down period is not durable, but calls do not fall anyway.
        pass

    logger_info(f"ℹ️ LLM rerank unavailable, skipping calls for "
                f"{AI_LLM_RERANK_DOWN_TTL} s (marker {path})")


def _ai_llm_rerank_marker_clear(url: str) -> None:
    """Remove the down marker after a successful answer."""
    try:
        _ai_llm_rerank_marker_path(url).unlink(missing_ok=True)
    except OSError:
        pass


def _ai_llm_rerank_marker_path(url: str) -> Path:
    """The "down" marker — own per address: projects may have different rerankers,
    and one's unavailability must not disable another."""
    digest = hashlib.sha1(url.rstrip('/').encode()).hexdigest()[:12]
    return Path(AI_LLM_RERANK_CACHE_DIR) / f'down-{digest}'