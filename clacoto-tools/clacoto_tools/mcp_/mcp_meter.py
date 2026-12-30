"""Billable usage per caller per period: the meter a product charges or caps against.

Search: meter api usage per caller, count billable units per day, quota exceeded mcp tool, records for billing
Documentation: mcp_kit

Where `mcp_limit` guards the speed of now, `mcp_meter` counts the spend of a period:
`mcp_meter_new(period_seconds).add(caller, units, kind)` is the ledger,
`mcp_meter_guard(meter, units_of=..., cap=...)` is the server guard that counts every tool
call — and, past `cap`, refuses it with the hours to the reset. `records()` is the seam a
billing module reads; the store shapes (memory / Redis) are `mcp_limit`'s, shared.
"""
from __future__ import annotations

import functools
import inspect
import time

from clacoto_tools.mcp_.mcp_auth import mcp_auth_caller
from clacoto_tools.mcp_.mcp_limit import McpLimitedError, mcp_limit_store_new_memory


def mcp_meter_new(period_seconds: float = 86400, store=None):
    """A usage meter: billable units counted per caller per fixed period.

    Search: count usage per caller per day, metering billable units quota, pages metered api

    Args:
        period_seconds: the accounting window (86400 — a day); keys are whole periods,
            so counts align to the epoch and survive restarts inside one period.
        store: shared with the limiter's shapes — memory or Redis counters.
    """
    return McpMeter(period_seconds=float(period_seconds),
                    store=store or mcp_limit_store_new_memory())


def mcp_meter_guard(meter, units_of=None, kind: str = 'calls', cap: float | None = None):
    """A server guard: count billable units per caller; over `cap`, refuse with the reset time.

    Search: meter mcp tool usage quota guard, quota exceeded mcp tool message, count pages per caller

    Args:
        meter: an `mcp_meter_new` object.
        units_of: `units_of(result, kwargs) -> number` — e.g. pages in a render result;
            None counts 1 per call.
        kind: the billable unit name shown in messages and records.
        cap: per-period allowance; None — count only, never refuse.
    """
    def guard(name, fn):
        def _meter_after(result, kwargs):
            units = float(units_of(result, kwargs)) if units_of else 1.0
            caller = _caller_id()
            if cap is not None:
                spent = meter.total(caller, kind) + units
                if spent > cap:
                    reset = meter.seconds_to_period_end()
                    raise McpLimitedError(f"Quota spent for '{kind}': this call needs {units:g} "
                                          f"of the {cap:g} per period (retry in {reset / 3600:.1f} h).")
            meter.add(caller, units, kind=kind)
            return result
        if inspect.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def _awrapped(*args, **kwargs):
                return _meter_after(await fn(*args, **kwargs), kwargs)
            return _awrapped
        @functools.wraps(fn)
        def _wrapped(*args, **kwargs):
            return _meter_after(fn(*args, **kwargs), kwargs)
        return _wrapped
    return guard


# ── the objects the builders return ──

class McpMeter:
    """Billable units per caller per period; `records()` is the seam a billing module reads."""

    def __init__(self, period_seconds: float, store):
        self.period_seconds = period_seconds
        self.store = store

    def add(self, caller_id: str, units: float, kind: str = 'calls') -> float:
        """Count `units` for this caller in the current period; answer the new total.

        Search: add billable units to caller total, meter usage increment
        """
        return self.store.incr(self._key(caller_id, kind), units, ttl=int(3 * self.period_seconds))

    def total(self, caller_id: str, kind: str = 'calls') -> float:
        """Units this caller spent in the current period."""
        return self.store.counter(self._key(caller_id, kind))

    def seconds_to_period_end(self) -> float:
        """How long until the counting window rolls over — the reset time for a message."""
        return self.period_seconds - (time.time() % self.period_seconds)

    def records(self, kind: str = 'calls') -> list[dict]:
        """Every caller's spend for the current period: `[{'caller', 'kind', 'period', 'units'}]`.

        Search: billing records from meter, list usage per caller

        ⚠ Memory store: only this process saw the calls. Redis store: scans its key space —
        a billing job can read another worker's counts, which is the point.
        """
        period = int(time.time() // self.period_seconds)
        out = []
        for key, units in self.store.counters():
            parts = key.split(':')
            if len(parts) > 3 and parts[0] == 'meter' and parts[1] == kind and int(parts[2]) == period:
                out.append({'caller': ':'.join(parts[3:]), 'kind': kind,
                            'period': period, 'units': units})
        return out

    def _key(self, caller_id: str, kind: str) -> str:
        return f'meter:{kind}:{int(time.time() // self.period_seconds)}:{caller_id}'



# ── implementation details ──

def _caller_id() -> str:
    caller = mcp_auth_caller() or {}
    return str(caller.get('id') or 'anonymous')
