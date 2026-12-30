"""Checks for mcp_audit: one record per call, payload sizes without payloads, statuses, and a harmless broken sink."""
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import asyncio
import json
import time

import pytest

from clacoto_tools.mcp_.mcp_audit import (MCP_AUDIT_EVENTS, mcp_audit_guard,
                                        mcp_audit_sink_capture, mcp_audit_sink_logger)
from clacoto_tools.mcp_.mcp_error import McpToolError


def test_success_record_has_facts_and_sizes_only():
    """The line names caller, tool, time, duration and byte sizes — the payload never appears."""
    records, sink = mcp_audit_sink_capture()

    def note_read(note_id: str) -> dict:
        """Read."""
        return {'body': 'secret text'}

    result = mcp_audit_guard(sink=sink)('note_read', note_read)('n-1')

    assert result == {'body': 'secret text'}
    [record] = records
    assert set(record) == {'caller', 'tool', 'started', 'duration_ms',
                           'in_bytes', 'out_bytes', 'status', 'error_class'}
    assert (record['tool'], record['status'], record['error_class']) == ('note_read', 'ok', None)
    assert record['in_bytes'] > 0 and record['out_bytes'] > 0
    assert record['started'] == pytest.approx(time.time(), abs=5)
    dumped = json.dumps(record)
    assert 'n-1' not in dumped and 'secret text' not in dumped


def test_error_and_expected_share_the_status_error():
    """A crash and an `McpToolError` both audit as `error`, naming the exception class."""
    records, sink = mcp_audit_sink_capture()
    wrapped = _guarded_pair(sink)

    with pytest.raises(RuntimeError):
        wrapped['crash']()
    with pytest.raises(McpToolError):
        wrapped['refuse']()

    assert [(r['status'], r['error_class']) for r in records] == [
        ('error', 'RuntimeError'), ('error', 'McpToolError')]


def test_async_tool_is_recorded_too():
    """The guard wraps async functions without turning them sync: one record, ok."""
    records, sink = mcp_audit_sink_capture()

    async def note_fetch(note_id: str) -> dict:
        """Fetch."""
        return {'ok': True}

    async def scenario():
        return await mcp_audit_guard(sink=sink)('note_fetch', note_fetch)('n-1')

    asyncio.run(scenario())

    assert records[0]['status'] == 'ok'


def test_a_broken_sink_never_breaks_the_call():
    """The sink raising is the layer's observability rule in action: the call answers, the fault logs."""
    def sink(record):
        raise RuntimeError('journal on fire')

    def note_ping(x: str) -> dict:
        """Ping."""
        return {'x': x}

    result = mcp_audit_guard(sink=sink)('note_ping', note_ping)('go')

    assert result == {'x': 'go'}


def test_logger_sink_emits_one_json_line(caplog):
    """The default sink writes `mcp_audit {json}` into the installation journal."""
    def note_hush(x: str) -> dict:
        """Hush."""
        return {'x': x}

    with caplog.at_level(20):
        mcp_audit_guard(sink=mcp_audit_sink_logger())('note_hush', note_hush)('s')

    line = [r.getMessage() for r in caplog.records if 'mcp_audit' in r.getMessage()][0]
    record = json.loads(line.split('mcp_audit ', 1)[1])
    assert record['tool'] == 'note_hush' and record['status'] == 'ok'


def test_limit_refusal_arrives_as_limited():
    """The status a rate refusal marks on itself travels into the record."""
    from clacoto_tools.mcp_.mcp_limit import McpLimitedError
    records, sink = mcp_audit_sink_capture()

    def boom() -> dict:
        """Refuse."""
        raise McpLimitedError('slow down')

    with pytest.raises(McpLimitedError):
        mcp_audit_guard(sink=sink)('boom', boom)()

    assert [r['status'] for r in records] == ['limited']


def test_declared_statuses_are_the_documented_three():
    """The audit vocabulary is fixed: ok, error, limited."""
    assert MCP_AUDIT_EVENTS == ('ok', 'error', 'limited')


# ── implementation details ──

def _guarded_pair(sink):
    """Two tools through one audit guard: one crashes, one refuses the input."""
    guard = mcp_audit_guard(sink=sink)

    def crash() -> dict:
        """Boom."""
        raise RuntimeError('connection reset by peer')

    def refuse() -> dict:
        """No."""
        raise McpToolError('note not found')

    return {'crash': guard('crash', crash), 'refuse': guard('refuse', refuse)}
