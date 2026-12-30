"""Checks for mcp_limit: bucket arithmetic, per-caller isolation, guard refusals, Redis shapes against a fake."""
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import time

from clacoto_tools.mcp_.mcp_limit import (mcp_limit_guard, mcp_limit_new, mcp_limit_store_new_memory,
                                        mcp_limit_store_new_redis)


def test_bucket_allows_burst_then_refuses_with_a_wait():
    """Two tokens, three calls: the third waits — and the wait is the exact refill time."""
    bucket = mcp_limit_new(rate=2, burst=2)

    assert bucket.check('a')['allowed'] and bucket.check('a')['allowed']
    denied = bucket.check('a')

    assert denied['allowed'] is False
    assert 0.4 < denied['retry_after'] <= 0.5 + 1e-9


def test_bucket_refills_and_isolates_callers():
    """Another caller keeps its own bucket; tokens return as the clock moves."""
    bucket = mcp_limit_new(rate=1000, burst=1)

    bucket.check('a')
    assert bucket.check('b')['allowed']
    time.sleep(0.01)
    assert bucket.check('a')['allowed']


def test_limit_guard_refuses_through_the_server_as_actionable_error():
    """With the guard on the server, the third tool call answers is_error with the retry wait."""
    from clacoto_tools.mcp_.mcp_server import mcp_server_new
    from clacoto_tools.mcp_.mcp_testing import mcp_testing_call
    from clacoto_tools.mcp_.mcp_tool import mcp_tool_add

    bucket = mcp_limit_new(rate=0.001, burst=2)
    server = mcp_server_new('demo', '1', guards=[mcp_limit_guard(bucket)])

    def ping(x: str) -> dict:
        """Echo a word."""
        return {'x': x}

    mcp_tool_add(server, ping, title='Ping', read_only=True)

    assert mcp_testing_call(server, 'ping', {'x': 'a'})['is_error'] is False
    assert mcp_testing_call(server, 'ping', {'x': 'b'})['is_error'] is False
    third = mcp_testing_call(server, 'ping', {'x': 'c'})

    assert third['is_error'] is True
    assert 'Rate limit' in third['text'] and 'retry in' in third['text']


def test_limiter_over_redis_store_shares_state_across_backends():
    """The Redis-shaped store keeps the bucket across limiter objects (same connection)."""
    conn = _FakeRedis()
    first = mcp_limit_new(rate=0.001, burst=1, store=mcp_limit_store_new_redis(conn))
    second = mcp_limit_new(rate=0.001, burst=1, store=mcp_limit_store_new_redis(conn))

    assert first.check('a')['allowed'] is True
    assert second.check('a')['allowed'] is False


# ── implementation details ──

class _FakeRedis:
    """The slice of redis-py the stores use: get/set(nx,ex), incrbyfloat, expire, scan_iter,
    and a pipeline that honors watch/multi/execute single-threaded (no concurrent writer exists)."""

    def __init__(self):
        self.store: dict = {}
        self.ttl: dict = {}

    def get(self, key):
        return self.store.get(key)

    def set(self, key, value, nx=False, ex=None, px=None):
        if nx and key in self.store:
            return None
        self.store[key] = value if isinstance(value, (bytes, str)) else str(value)
        return True

    def delete(self, key):
        self.store.pop(key, None)

    def expire(self, key, seconds):
        self.ttl[key] = seconds
        return True

    def scan_iter(self, match='*'):
        import fnmatch
        return [k for k in list(self.store) if fnmatch.fnmatchcase(k, match)]

    def pipeline(self):
        return _FakePipeline(self)


class _FakePipeline:
    def __init__(self, conn):
        self._conn = conn
        self._queued = []
        self._watching = None
        self._multi = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.reset()
        return False

    def watch(self, key):
        self._watching = key

    def get(self, key):
        return self._conn.get(key)

    def multi(self):
        self._multi = True

    def set(self, key, value, ex=None):
        self._queued.append(('set', key, value, ex))

    def incrbyfloat(self, key, amount):
        self._queued.append(('incrbyfloat', key, amount))

    def expire(self, key, seconds):
        self._queued.append(('expire', key, seconds))

    def execute(self):
        out = []
        for op in self._queued:
            if op[0] == 'set':
                self._conn.store[op[1]] = op[2]
                if op[3]:
                    self._conn.ttl[op[1]] = op[3]
                out.append(True)
            elif op[0] == 'incrbyfloat':
                new = float(self._conn.store.get(op[1], 0.0)) + op[2]
                self._conn.store[op[1]] = str(new)
                out.append(new)
            else:
                self._conn.expire(op[1], op[2])
                out.append(True)
        self._queued = []
        return out

    def reset(self):
        self._queued = []
