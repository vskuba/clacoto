"""Checks for mcp_meter: per-caller ledgers, the guard's quota refusal, the billing seam."""
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import time

import pytest

from clacoto_tools.mcp_.mcp_error import McpToolError
from clacoto_tools.mcp_.mcp_limit import McpLimitedError, mcp_limit_store_new_redis
from clacoto_tools.mcp_.mcp_meter import mcp_meter_guard, mcp_meter_new


def test_meter_totals_and_records_per_caller_and_kind():
    """Counts add per caller and kind; `records()` is the row set billing reads."""
    meter = mcp_meter_new(period_seconds=3600)

    assert meter.add('a', 3, kind='pages') == 3.0
    assert meter.add('a', 2, kind='pages') == 5.0
    assert meter.total('a', 'pages') == 5.0 and meter.total('b', 'pages') == 0.0
    period = int(time.time() // 3600)
    assert meter.records(kind='pages') == [{'caller': 'a', 'kind': 'pages',
                                            'period': period, 'units': 5.0}]
    assert meter.seconds_to_period_end() <= 3600


def test_meter_guard_counts_after_success_and_caps_before_the_next():
    """Units come from the result; past the cap the guard raises the limited error."""
    meter = mcp_meter_new(period_seconds=3600)
    wrapped = mcp_meter_guard(meter, units_of=lambda result, kwargs: result['pages'],
                              kind='pages', cap=10)('render', lambda pages: {'pages': pages})

    assert wrapped(4)['pages'] == 4 and wrapped(4)['pages'] == 4
    assert meter.total('anonymous', 'pages') == 8.0
    with pytest.raises(McpLimitedError, match='Quota spent') as caught:
        wrapped(4)

    assert caught.value.audit_status == 'limited'
    assert issubclass(McpLimitedError, McpToolError)


def test_meter_guard_counts_async_tools_too():
    """The guard keeps an async function async and meters its awaited answer."""
    import asyncio
    meter = mcp_meter_new(period_seconds=3600)

    async def render(pages: int) -> dict:
        return {'pages': pages}

    wrapped = mcp_meter_guard(meter, units_of=lambda r, kw: r['pages'], kind='pages')('render', render)

    asyncio.run(wrapped(2))

    assert meter.total('anonymous', 'pages') == 2.0


def test_meter_over_redis_store_counts_across_objects():
    """The Redis counter path (INCRBYFLOAT+EXPIRE) shares the ledger between meter objects."""
    conn = _FakeRedis()
    store = mcp_limit_store_new_redis(conn)
    meter = mcp_meter_new(period_seconds=60, store=store)
    other = mcp_meter_new(period_seconds=60, store=store)

    assert meter.add('a', 2, kind='tokens') == 2.0
    assert other.add('a', 3, kind='tokens') == 5.0
    assert any('tokens' in key for key in conn.store)


# ── implementation details ──

class _FakeRedis:
    """The commands the counter path uses over a plain dict."""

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

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def watch(self, key):
        pass

    def get(self, key):
        return self._conn.get(key)

    def multi(self):
        pass

    def incrbyfloat(self, key, amount):
        self._queued.append((key, amount))

    def expire(self, key, seconds):
        self._conn.expire(key, seconds)

    def execute(self):
        out = []
        for key, amount in self._queued:
            new = float(self._conn.store.get(key, 0.0)) + amount
            self._conn.store[key] = str(new)
            out.append(new)
        self._queued = []
        return out
