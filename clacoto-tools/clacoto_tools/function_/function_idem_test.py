"""Checks for function_idem: one run per key, waiters get the first answer, failures free the key."""
import threading
import time

import pytest

from clacoto_tools.function_.function_idem import (FUNCTION_IDEM_DONE,
                                                 function_idem_backend_memory,
                                                 function_idem_backend_redis,
                                                 function_idem_guard, function_idem_run)


def test_first_call_runs_second_returns_the_same_answer():
    """The rule itself: the duplicate never reaches the function and receives its result."""
    calls, backend = [], function_idem_backend_memory()

    def order(item: str) -> dict:
        calls.append(item)
        return {'ok': item}

    first = function_idem_run('key-1', order, 'book', backend=backend)
    second = function_idem_run('key-1', order, 'book AGAIN', backend=backend)

    assert first == second == {'ok': 'book'}
    assert calls == ['book']


def test_empty_key_is_a_plain_call():
    """No key, no promise: every call runs, nothing is remembered."""
    calls = []

    def bump(x: int) -> int:
        calls.append(x)
        return x

    assert function_idem_run('', bump, 1) == 1 and function_idem_run('', bump, 2) == 2
    assert calls == [1, 2]


def test_failure_does_not_spend_the_key():
    """A crashed first attempt must not freeze the answer away — the retry runs."""
    backend = function_idem_backend_memory()
    attempts = []

    def flaky() -> str:
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError('network died')
        return 'ok'

    with pytest.raises(RuntimeError):
        function_idem_run('k', flaky, backend=backend)

    assert function_idem_run('k', flaky, backend=backend) == 'ok'
    assert len(attempts) == 2


def test_duplicate_waits_for_the_running_first_call():
    """The second thread blocks on the claim and returns the value the first one produced."""
    backend = function_idem_backend_memory()
    started, release = threading.Event(), threading.Event()

    def slow() -> str:
        started.set()
        release.wait(5)
        return 'first answer'

    holder = threading.Thread(target=lambda: function_idem_run('k', slow, backend=backend))
    holder.start()
    started.wait(5)
    late = {}

    def waiter():
        late['value'] = function_idem_run('k', slow, backend=backend)

    twin = threading.Thread(target=waiter)
    twin.start()
    time.sleep(0.05)
    assert 'value' not in late, 'the duplicate waits, it does not run'
    release.set()
    holder.join(5)
    twin.join(5)

    assert late['value'] == 'first answer'


def test_wait_timeout_names_the_key_and_the_way_out():
    """When the first call outlives the wait, the duplicate learns to retry with the same key."""
    backend = function_idem_backend_memory()
    release = threading.Event()

    def hang() -> str:
        release.wait(5)
        return 'x'

    threading.Thread(target=lambda: function_idem_run('k', hang, backend=backend)).start()
    time.sleep(0.05)

    with pytest.raises(RuntimeError, match='still running'):
        function_idem_run('k', lambda: 'never', backend=backend, wait_seconds=0.1)
    release.set()


def test_ttl_makes_the_answer_aged_out_and_a_new_run_happens():
    """After the TTL the same key is a new call — reuse has its price."""
    backend = function_idem_backend_memory()
    runs = []

    def once() -> int:
        runs.append(1)
        return len(runs)

    assert function_idem_run('k', once, backend=backend, ttl_seconds=0.05) == 1
    time.sleep(0.06)
    assert function_idem_run('k', once, backend=backend, ttl_seconds=0.05) == 2


def test_redis_backend_claims_with_set_nx_and_publishes_done():
    """Against the fake connection: NX wins the claim, the answer is JSON under the same key."""
    conn = _FakeRedis()
    backend = function_idem_backend_redis(conn, prefix='idem')
    runs = []

    def work() -> dict:
        runs.append(1)
        return {'spent': len(runs)}

    first = backend.once('k1', work, ttl_seconds=60, wait_seconds=0.01)
    record = conn.store['idem:k1']
    second = backend.once('k1', lambda: 'never', ttl_seconds=60, wait_seconds=0.01)

    assert first == second == {'spent': 1}
    assert record.startswith('{"state": "done"') and '"value"' in record


def test_redis_backend_failure_frees_the_key():
    """The crashed first call deletes its claim, so the next one can run — not wait forever."""
    conn = _FakeRedis()
    backend = function_idem_backend_redis(conn, prefix='idem')

    def boom():
        raise RuntimeError('worker died')

    with pytest.raises(RuntimeError):
        backend.once('k', boom, ttl_seconds=60, wait_seconds=0.01)
    assert 'idem:k' not in conn.store
    assert backend.once('k', lambda: 'retry ok', ttl_seconds=60, wait_seconds=0.01) == 'retry ok'


def test_redis_backend_waiter_times_out_or_adopts_gone_claim():
    """A claim that never completes times out; one that vanished mid-wait says the first failed."""
    conn = _FakeRedis()
    backend = function_idem_backend_redis(conn)
    conn.store['idem:k'] = '{"state": "running"}'
    with pytest.raises(RuntimeError, match='still running'):
        backend.once('k', lambda: 'x', ttl_seconds=60, wait_seconds=0.05)

    def disappear():
        time.sleep(0.05)
        conn.store.pop('idem:k')

    threading.Thread(target=disappear).start()
    with pytest.raises(RuntimeError, match='freed the key'):
        backend.once('k', lambda: 'x', ttl_seconds=60, wait_seconds=2)


def test_guard_dedups_by_the_declared_argument():
    """MCP convention: the tool takes `idempotency_key`, the guard keys on it — empty key runs."""
    calls = []

    def send(text: str, idempotency_key: str = '') -> dict:
        calls.append(text)
        return {'sent': text, 'key': idempotency_key}

    wrapped = function_idem_guard(backend=function_idem_backend_memory())('send', send)

    assert wrapped('a', idempotency_key='k-9') == {'sent': 'a', 'key': 'k-9'}
    assert wrapped('b', idempotency_key='k-9') == {'sent': 'a', 'key': 'k-9'}
    assert wrapped('c')['sent'] == 'c' and wrapped('d', idempotency_key='')['sent'] == 'd'
    assert calls == ['a', 'c', 'd']


def test_guard_passes_positional_key_too():
    """Agents send arguments as JSON; both keyword and positional spellings of the key work."""
    def fire(x: str, idempotency_key: str = '') -> dict:
        return {'ran': idempotency_key or x}

    wrapped = function_idem_guard()('fire', fire)

    assert wrapped('v1', 'k-1') == wrapped('v2', 'k-1') == {'ran': 'k-1'}


def test_state_names_are_the_documented_ones():
    """Backend records speak 'done' — the client shape is mcp_task's job, not this module's."""
    assert FUNCTION_IDEM_DONE == 'done'


# ── implementation details ──

class _FakeRedis:
    """The three commands the redis backend uses, over a plain dict."""

    def __init__(self):
        self.store: dict[str, str] = {}

    def set(self, key, value, nx=False, px=None):
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    def get(self, key):
        return self.store.get(key)

    def delete(self, key):
        self.store.pop(key, None)
