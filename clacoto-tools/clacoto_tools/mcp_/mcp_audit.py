"""One audit line per MCP tool call — who, what, how long, how big, how it ended; never the payload.

Search: audit mcp tool calls log, who called which mcp tool and when, call record without arguments content
Documentation: mcp_kit

The record carries the facts a security or support question needs, and nothing an agent
pasted into a tool: caller id, tool name, start time, duration, **sizes** of input and
output in bytes, and the outcome — `ok`, `error` or `limited`. Argument contents and result
bodies deliberately never appear here; those belong to the product's own storage, with its
own rules.

`mcp_audit_guard()` is the object for `mcp_server_new(guards=[...])`; the sink defaults to
the installation logger and accepts any callable — tests, a queue to the billing store, an
append-only file. The layer's observability rule holds here: **an audit failure must not
break the call** — a sink that raises is logged once and forgotten.
"""
from __future__ import annotations

import functools
import inspect
import json
import time

from clacoto_tools.logging_.logging_ import logger, logger_exception
from clacoto_tools.mcp_.mcp_auth import mcp_auth_caller
from clacoto_tools.mcp_.mcp_limit import MCP_LIMIT_STATUS

MCP_AUDIT_EVENTS = ('ok', 'error', MCP_LIMIT_STATUS)


def mcp_audit_guard(sink=None) -> callable:
    """A server guard: one record per call, handed to `sink(record)`.

    Search: audit guard for mcp server tools, log every mcp tool call, who called mcp tool record

    Args:
        sink: `callable(record: dict)`; None — `mcp_audit_sink_logger()`. A broken sink
            logs its own failure and the tool call continues untouched.

    Returns:
        callable: the guard — `guard(name, fn)` returns the watched function.
    """
    emit = sink or mcp_audit_sink_logger()

    def guard(name, fn):
        def _report(started_wall: float, started_mono: float, status: str, sizes, error_class):
            record = {'caller': _caller_id(), 'tool': name, 'started': started_wall,
                      'duration_ms': round((time.monotonic() - started_mono) * 1000, 1),
                      'in_bytes': sizes[0], 'out_bytes': sizes[1], 'status': status,
                      'error_class': error_class}
            try:
                emit(record)
            except Exception as audit_exc:  # noqa: BLE001 — the call is more important than its receipt
                logger_exception('mcp audit sink failed', audit_exc)

        def _status_of(exc: BaseException) -> str:
            return exc.audit_status if isinstance(exc, Exception) and \
                getattr(exc, 'audit_status', None) else 'error'

        if inspect.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def _awrapped(*args, **kwargs):
                started_wall, started_mono = time.time(), time.monotonic()
                sizes = [_payload_bytes(args, kwargs), 0]
                try:
                    result = await fn(*args, **kwargs)
                except BaseException as exc:  # noqa: BLE001 — record, then let it travel on
                    sizes[1] = _exc_bytes(exc)
                    _report(started_wall, started_mono, _status_of(exc), sizes, type(exc).__name__)
                    raise
                sizes[1] = _payload_bytes((result,), {})
                _report(started_wall, started_mono, 'ok', sizes, None)
                return result
            return _awrapped

        @functools.wraps(fn)
        def _wrapped(*args, **kwargs):
            started_wall, started_mono = time.time(), time.monotonic()
            sizes = [_payload_bytes(args, kwargs), 0]
            try:
                result = fn(*args, **kwargs)
            except BaseException as exc:  # noqa: BLE001
                sizes[1] = _exc_bytes(exc)
                _report(started_wall, started_mono, _status_of(exc), sizes, type(exc).__name__)
                raise
            sizes[1] = _payload_bytes((result,), {})
            _report(started_wall, started_mono, 'ok', sizes, None)
            return result
        return _wrapped
    return guard


def mcp_audit_sink_logger(level: int = 20) -> callable:
    """The default sink: one compact JSON line per call into the installation journal.

    Search: audit records into application log, mcp call log line json
    """
    def sink(record: dict) -> None:
        logger.log(level, 'mcp_audit ' + json.dumps(record, separators=(',', ':'), default=str))
    return sink


def mcp_audit_sink_capture() -> tuple[list, callable]:
    """A test seam: `(records, sink)` — the sink appends, the list is the evidence.

    Search: capture audit records in a test, audit sink list
    """
    records: list[dict] = []
    return records, records.append


# ── implementation details ──

def _caller_id() -> str:
    caller = mcp_auth_caller() or {}
    return str(caller.get('id') or 'anonymous')


def _payload_bytes(args, kwargs) -> int:
    """The size of what was handed in or back — the JSON dump length, contents not kept."""
    try:
        return len(json.dumps({'a': args, 'k': kwargs}, default=str))
    except (TypeError, ValueError):
        return -1


def _exc_bytes(exc: BaseException) -> int:
    return len(str(exc))
