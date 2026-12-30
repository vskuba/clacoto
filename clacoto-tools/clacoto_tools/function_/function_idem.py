"""Run a function at most once per idempotency key: the second call returns the first one's result.

Search: idempotency key run once, duplicate request returns first result, at most once per key with ttl
Documentation: function_idem

A client that timed out and retried must not order twice, spend twice, or send twice. The
rule is one key: `function_idem_run(key, func)` runs `func` the first time, and every later
call with the same key within the TTL waits for the first one and returns its result. A
*failed* first attempt is not a spent key — the claim is released, and the next call runs.

Two backends, same shapes as the rest of the layer: `function_idem_backend_memory()` for
one process (tests, the local bridge), `function_idem_backend_redis()` for anything with
several workers — there the claim is a `SET NX PX`, which two workers cannot both win.
The stored answer is JSON, so a value that does not survive JSON cannot be promised across
processes (memory keeps any object).

MCP tools get it by argument convention: `function_idem_guard()` plugs into
`mcp_server_new(guards=[...])`, and a tool only declares `idempotency_key: str = ''` and
tells the agent, in its docstring, to reuse the key when it retries.

⚠ The TTL is how long a retry may reuse the answer — not a cache policy. Never store
secrets behind this key.
"""
from __future__ import annotations

import functools
import inspect
import json
import threading
import time

# States a key can be in inside the store.
FUNCTION_IDEM_RUNNING = 'running'
FUNCTION_IDEM_DONE = 'done'


def function_idem_backend_memory() -> 'FunctionIdemMemory':
    """An in-process backend: the first caller runs, the rest wait on an event.

    Search: in memory idempotency backend, single process idempotency store
    """
    return FunctionIdemMemory()


def function_idem_backend_redis(conn=None, prefix: str = 'idem') -> 'FunctionIdemRedis':
    """A Redis backend: `SET NX PX` claims the key atomically across processes.

    Search: redis idempotency backend, distributed idempotency claim key

    Args:
        conn: a redis client; None takes the layer's `redis_conn_get` at first use.
        prefix: key namespace.
    """
    return FunctionIdemRedis(conn, prefix)


def function_idem_run(key: str, func, *args, backend=None, ttl_seconds: float = 3600,
                      wait_seconds: float = 30.0, **kwargs):
    """Run `func(*args, **kwargs)` at most once per `key` within the TTL.

    Search: run once per idempotency key, return first call result for duplicate, at most once execution

    Args:
        key: the idempotency key; an empty key — a plain call, nothing remembered.
        func: a sync function (the backends block on waiting).
        backend: `function_idem_backend_memory()` by default.
        ttl_seconds: how long the answer — and the running claim — live.
        wait_seconds: how long a duplicate waits for the first call before raising.

    Returns:
        The first call's result, possibly after waiting.

    Raises:
        RuntimeError: the first call failed, or the wait timed out (both messages say to retry).
    """
    if not key:
        return func(*args, **kwargs)
    store = backend or function_idem_backend_memory()
    return store.once(key, lambda: func(*args, **kwargs), ttl_seconds, wait_seconds)


def function_idem_guard(backend=None, ttl_seconds: float = 3600,
                        arg_name: str = 'idempotency_key') -> callable:
    """A server guard: calls carrying `arg_name` run at most once per its value.

    Search: idempotency guard for mcp tools, idempotency_key argument convention, mcp server guards dedup

    Order the server's guards so this one runs before audit — a replayed call then appears
    in the audit trail once, as the call that actually ran.
    """
    def guard(name, fn):
        position = _key_position(fn, arg_name)

        def _key_of(args, kwargs):
            if position is not None and len(args) > position:
                return args[position]
            return kwargs.get(arg_name)

        def _block(key, invoke):
            store = backend or _default_backend()
            return store.once(key, invoke, ttl_seconds, _WAIT_SECONDS)

        if inspect.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def _awrapped(*args, **kwargs):
                key = _key_of(args, kwargs)
                if not key:
                    return await fn(*args, **kwargs)
                # The claim has to outlive the await: run the whole round trip in a thread
                # so a duplicate waiting for the answer never blocks this event loop.
                import anyio
                return await anyio.to_thread.run_sync(
                    _block, key, lambda: _run_coro_blocking(fn, args, kwargs))
            return _awrapped
        @functools.wraps(fn)
        def _wrapped(*args, **kwargs):
            key = _key_of(args, kwargs)
            if not key:
                return fn(*args, **kwargs)
            return _block(key, lambda: fn(*args, **kwargs))
        return _wrapped
    return guard


class FunctionIdemMemory:
    """Per-process claims: the first caller runs, the rest wait on an `threading.Event`."""

    def __init__(self):
        self._lock = threading.Lock()
        self._entries: dict[str, dict] = {}

    def once(self, key: str, invoke, ttl_seconds: float, wait_seconds: float):
        """The whole rule for one key: claim, run, publish — or wait and return."""
        with self._lock:
            entry = self._entries.get(key)
            first = entry is None or time.monotonic() - entry['since'] >= ttl_seconds
            if first:
                entry = self._entries[key] = {'since': time.monotonic(), 'ttl': ttl_seconds,
                                              'state': FUNCTION_IDEM_RUNNING,
                                              'done': threading.Event()}
        if not first:
            return self._wait(entry, key, wait_seconds)
        try:
            value = invoke()
        except BaseException as exc:  # noqa: BLE001 — a failed run must not spend the key
            with self._lock:
                self._entries.pop(key, None)
            entry['state'], entry['error'] = 'failed', f'{type(exc).__name__}: {exc}'
            entry['done'].set()
            raise
        entry['value'], entry['state'] = value, FUNCTION_IDEM_DONE
        entry['done'].set()
        return value

    def _wait(self, entry, key, wait_seconds):
        if not entry['done'].wait(wait_seconds):
            raise RuntimeError(f'Idempotency key {key!r}: the first call is still running after '
                               f'{wait_seconds:g} s — retry later with the same key.')
        if entry['state'] == 'failed':
            raise RuntimeError(f'Idempotency key {key!r}: the first call failed ({entry["error"]}); '
                               'the key is free — repeat the call.')
        return entry['value']


class FunctionIdemRedis:
    """Cross-process claims in one Redis key: `SET NX PX` is the race-free line."""

    def __init__(self, conn=None, prefix: str = 'idem'):
        self._conn = conn
        self.prefix = prefix

    def once(self, key: str, invoke, ttl_seconds: float, wait_seconds: float):
        """Claim, run, publish the JSON answer; a loser polls until the answer or the claim dies."""
        rkey = f'{self.prefix}:{key}'
        claim = json.dumps({'state': FUNCTION_IDEM_RUNNING})
        if not self._connection().set(rkey, claim, nx=True, px=int(ttl_seconds * 1000)):
            return self._await_first(rkey, wait_seconds)
        try:
            value = invoke()
        except BaseException:  # noqa: BLE001 — a failed run frees the key for a retry
            self._connection().delete(rkey)
            raise
        self._connection().set(rkey, json.dumps({'state': FUNCTION_IDEM_DONE, 'value': value}),
                               px=int(ttl_seconds * 1000))
        return value

    def _await_first(self, rkey: str, wait_seconds: float):
        conn = self._connection()
        deadline = time.monotonic() + wait_seconds
        while True:
            raw = conn.get(rkey)
            if raw is None:
                raise RuntimeError('the first call for this idempotency key failed and freed the '
                                   'key — repeat the call.')
            record = json.loads(raw)
            if record['state'] == FUNCTION_IDEM_DONE:
                return record['value']
            if time.monotonic() >= deadline:
                raise RuntimeError('the first call for this idempotency key is still running; '
                                   f'retry later with the same key (waited {wait_seconds:g} s).')
            time.sleep(0.05)

    def _connection(self):
        if self._conn is None:
            from clacoto_tools.redis_.redis_ import redis_conn_get
            self._conn = redis_conn_get()
        return self._conn


# ── implementation details ──

_WAIT_SECONDS = 30.0
_default_backend_instance: FunctionIdemMemory | None = None


def _default_backend() -> FunctionIdemMemory:
    global _default_backend_instance
    if _default_backend_instance is None:
        _default_backend_instance = function_idem_backend_memory()
    return _default_backend_instance


def _key_position(fn, arg_name: str) -> int | None:
    """Where `arg_name` sits positionally in `fn`, so the guard can read it from raw args."""
    try:
        return list(inspect.signature(fn).parameters).index(arg_name)
    except (ValueError, TypeError):
        return None


def _run_coro_blocking(fn, args, kwargs):
    import asyncio
    return asyncio.run(fn(*args, **kwargs))
