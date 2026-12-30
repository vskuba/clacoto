"""Per-caller rate limiting (token bucket) and billable-unit metering for MCP tools — usable outside MCP too.

Search: rate limit api calls per caller, token bucket limiter, meter usage units per day, quota exceeded message for agent
Documentation: mcp_kit

`mcp_limit_new` answers "how fast may this caller call right now" (token bucket: `rate`
units per second, `burst` capacity); the spending side — billable units per period — is the
sister module [mcp_meter](mcp_meter.py). Both take the same store shapes: in-memory for
tests and single-process servers, Redis for anything behind more than one worker.

As server guards they plug straight into `mcp_server_new(guards=[...])`:
`mcp_limit_guard(limiter)` refuses with an actionable `McpToolError` (the agent reads
"retry in N seconds" and waits). The caller comes from `mcp_auth_caller()` — over stdio,
the one process is one caller; over HTTP, the API key decides.

⚠ The Redis limiter is eventual, not atomic: bucket state is read and written per call, so
two concurrent workers can each let one call through at the very edge of the bucket. For a
"roughly 5/s per caller" limit that is the right trade; for a hard money cap use the meter
with an atomic increment instead.
"""
from __future__ import annotations

import functools
import json
import math
import threading
import time

from clacoto_tools.mcp_.mcp_auth import mcp_auth_caller
from clacoto_tools.mcp_.mcp_error import McpToolError

# Audit and billing read the status off the exception rather than re-deciding it.
MCP_LIMIT_STATUS = 'limited'


class McpLimitedError(McpToolError):
    """The caller was refused by a limit or a spent quota — retry later, do not fix arguments."""
    audit_status = MCP_LIMIT_STATUS


def mcp_limit_new(rate: float, burst: float | None = None, store=None) -> 'McpLimit':
    """A token bucket: sustained `rate` calls per second, up to `burst` at once.

    Search: create a rate limiter token bucket, allow burst calls per second limit

    Args:
        rate: tokens added per second (a sustained 0.5/s with burst 1 is "one call every two seconds").
        burst: bucket capacity; defaults to `max(rate, 1)` — one quiet second refills one call.
        store: a store from `mcp_limit_store_new_memory` / `mcp_limit_store_new_redis`; None — memory.
    """
    return McpLimit(rate=float(rate), burst=float(burst if burst is not None else max(rate, 1.0)),
                    store=store or mcp_limit_store_new_memory())


def mcp_limit_store_new_memory() -> 'McpLimitStoreMemory':
    """An in-process dict store — for tests and single-worker servers.

    Search: in memory rate limit store, single process token bucket storage
    """
    return McpLimitStoreMemory()


def mcp_limit_store_new_redis(conn=None, prefix: str = 'mcplimit') -> 'McpLimitStoreRedis':
    """A Redis-backed store — the bucket survives restarts and is shared across workers.

    Search: redis rate limit store, shared token bucket across workers

    Args:
        conn: a redis client; None takes the layer's `redis_conn_get` lazily, at first use.
        prefix: key namespace, so one Redis can hold several servers' buckets.
    """
    return McpLimitStoreRedis(conn, prefix)


def mcp_limit_guard(limiter, cost: int = 1, message: str | None = None):
    """A server guard: refuse over-rate callers with an actionable "retry in N seconds".

    Search: rate limit guard for mcp tools, mcp server guards limit calls, reject mcp tool over rate

    Pass to `mcp_server_new(guards=[mcp_limit_guard(limiter)])`. The refusal is an
    `McpLimitedError` (`is_error` content the model can read, `limited` for the audit),
    naming the wait: "Rate limit reached — retry in 2.4 s."
    """
    def guard(name, fn):
        def _refuse_if_over(args, kwargs):
            caller = _caller_id()
            verdict = limiter.check(caller, cost=cost)
            if not verdict['allowed']:
                wait = f"{verdict['retry_after']:.1f}"
                raise McpLimitedError(message or
                                      f"Rate limit reached for '{name}': retry in {wait} s — "
                                      'slow down, do not retry immediately.')
        if _is_async(fn):
            @functools.wraps(fn)
            async def _awrapped(*args, **kwargs):
                _refuse_if_over(args, kwargs)
                return await fn(*args, **kwargs)
            return _awrapped
        @functools.wraps(fn)
        def _wrapped(*args, **kwargs):
            _refuse_if_over(args, kwargs)
            return fn(*args, **kwargs)
        return _wrapped
    return guard


class McpLimit:
    """The token bucket: `check(caller_id)` answers allow/refuse with the exact retry wait."""

    def __init__(self, rate: float, burst: float, store):
        self.rate = rate
        self.burst = burst
        self.store = store

    def check(self, caller_id: str, cost: float = 1) -> dict:
        """Take `cost` tokens for this caller: `{'allowed', 'retry_after', 'remaining'}`.

        Search: token bucket check allow retry after, rate limit decision for caller
        """
        now = time.monotonic()
        key = f'bucket:{caller_id}'

        def mutate(state):
            tokens = self.burst if state is None else min(
                self.burst, state['tokens'] + self.rate * (now - state['updated']))
            if tokens >= cost:
                return {'tokens': tokens - cost, 'updated': now}, \
                    {'allowed': True, 'retry_after': 0.0, 'remaining': tokens - cost}
            wait = (cost - tokens) / self.rate
            return {'tokens': tokens, 'updated': now}, \
                {'allowed': False, 'retry_after': wait, 'remaining': tokens}
        _value, verdict = self.store.swap(key, mutate, ttl=math.ceil(self.burst / self.rate) + 1)
        return verdict


class McpLimitStoreMemory:
    """Dict store with one lock: `swap` and `incr` are exact within this process."""

    def __init__(self):
        self._lock = threading.Lock()
        self._values: dict[str, tuple] = {}      # key -> (value, expire_monotonic)
        self._counters: dict[str, tuple] = {}    # key -> (number, expire_wall)

    def swap(self, key, mutate, ttl):
        with self._lock:
            self._drop_expired(key)
            value, verdict = mutate(self._values.get(key, (None, 0))[0])
            self._values[key] = (value, time.monotonic() + ttl)
            return value, verdict

    def incr(self, key, amount, ttl) -> float:
        with self._lock:
            now = time.time()
            current, expire = self._counters.get(key, (0.0, 0))
            if expire and expire < now:
                current = 0.0
            current += amount
            self._counters[key] = (current, now + ttl)
            return current

    def counter(self, key) -> float:
        with self._lock:
            current, expire = self._counters.get(key, (0.0, 0))
            return current if not expire or expire >= time.time() else 0.0

    def counters(self) -> list[tuple[str, float]]:
        with self._lock:
            now = time.time()
            return [(key, value) for key, (value, expire) in self._counters.items()
                    if not expire or expire >= now]

    def _drop_expired(self, key) -> None:
        entry = self._values.get(key)
        if entry and entry[1] < time.monotonic():
            self._values.pop(key, None)


class McpLimitStoreRedis:
    """Redis store: `swap` is a WATCH/MULTI loop, `incr` is INCRBY — exact across workers."""

    def __init__(self, conn=None, prefix: str = 'mcplimit'):
        self._conn = conn
        self.prefix = prefix

    def swap(self, key, mutate, ttl):
        conn = self._connection()
        rkey = f'{self.prefix}:{key}'
        for _ in range(_CAS_RETRY):
            with conn.pipeline() as pipe:
                try:
                    pipe.watch(rkey)
                    raw = pipe.get(rkey)
                    state = json.loads(raw) if raw else None
                    value, verdict = mutate(state)
                    pipe.multi()
                    pipe.set(rkey, json.dumps(value), ex=max(1, int(ttl)))
                    pipe.execute()
                    return value, verdict
                except _watch_error(conn):
                    continue
        raise RuntimeError('redis rate store: the bucket key keeps changing under load — retry the call')

    def incr(self, key, amount, ttl) -> float:
        conn = self._connection()
        rkey = f'{self.prefix}:counter:{key}'
        with conn.pipeline() as pipe:
            pipe.incrbyfloat(rkey, amount)
            pipe.expire(rkey, max(1, int(ttl)))
            return float(pipe.execute()[0])

    def counter(self, key) -> float:
        raw = self._connection().get(f'{self.prefix}:counter:{key}')
        return float(raw) if raw else 0.0

    def counters(self) -> list[tuple[str, float]]:
        conn = self._connection()
        out = []
        for key in conn.scan_iter(match=f'{self.prefix}:counter:*'):
            raw = conn.get(key)
            if raw:
                out.append((key.split(':', 2)[2], float(raw)))
        return out

    def _connection(self):
        if self._conn is None:
            from clacoto_tools.redis_.redis_ import redis_conn_get
            self._conn = redis_conn_get()
        return self._conn


# ── implementation details ──

_CAS_RETRY = 8


def _caller_id() -> str:
    """The id the limits key on: the API caller, or 'anonymous' for an open server."""
    caller = mcp_auth_caller() or {}
    return str(caller.get('id') or 'anonymous')


def _is_async(fn) -> bool:
    import inspect
    return inspect.iscoroutinefunction(fn)


def _watch_error(conn):
    """The `WatchError` class of whichever redis package the connection came from."""
    module = type(conn).__module__
    if 'redis' in module:
        from redis.exceptions import WatchError
        return WatchError
    return _FakeWatchError


class _FakeWatchError(Exception):
    """Stand-in for redis-py's WatchError when the store runs against a fake connection."""
