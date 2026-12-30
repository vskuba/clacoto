"""Checks for mcp_task: the job tool pair, progress reporting, cancellation, TTL and the RQ backend."""
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import json
import time

import pytest

import clacoto_tools.mcp_.mcp_task as mod
from clacoto_tools.mcp_.mcp_server import mcp_server_new
from clacoto_tools.mcp_.mcp_task import (MCP_TASK_PROGRESS_ARG, mcp_task_add,
                                        mcp_task_backend_memory, mcp_task_backend_rq,
                                        mcp_task_cancel, mcp_task_info, mcp_task_rq_run)
from clacoto_tools.mcp_.mcp_testing import mcp_testing_call, mcp_testing_tools


def test_add_registers_the_pair_with_the_receipt_schema():
    """Two tools appear: the job takes the function's own args (not `progress`) and answers a receipt."""
    server = mcp_server_new('demo', '1')

    mcp_task_add(server, _note_render, title='Render a note', name='note_render', ttl_seconds=60)

    tools = mcp_testing_tools(server)
    render, status = (next(t for t in tools if t['name'] == n) for n in ('note_render', 'note_render_status'))
    assert list(render['inputSchema']['properties']) == ['note_id']
    assert render['outputSchema']['type'] == 'object'  # a typed dict receipt, structured
    assert render['description'].startswith('Render a note into pages.')
    assert list(status['inputSchema']['properties']) == ['job_id']
    assert status['annotations']['readOnlyHint'] is True


def test_add_refuses_functions_without_progress_first():
    """Without the reserved argument there is no way to report — registration fails, nothing is added."""
    server = mcp_server_new('demo', '1')

    def render_all(note_id: str) -> dict:
        """Wrong shape."""
        return {}

    with pytest.raises(ValueError, match=MCP_TASK_PROGRESS_ARG):
        mcp_task_add(server, render_all, title='t')
    assert mcp_testing_tools(server) == []


def test_pair_runs_to_done_over_the_memory_backend():
    """Submit returns at once with a job id; the companion observes progress, then the result."""
    server = mcp_server_new('demo', '1')
    mcp_task_add(server, _note_render, title='Render a note', name='note_render',
                 backend=mcp_task_backend_memory(ttl_seconds=60))

    receipt = mcp_testing_call(server, 'note_render', {'note_id': 'n-1'})['structured']
    assert receipt['status'] == 'queued' and receipt['job_id']

    seen, final = _until_done(receipt['job_id'], 'note_render', server)

    assert final['status'] == 'done' and final['result'] == {'note': 'n-1', 'pages': 2}
    # The job reported as it went; a fast poller may only catch the last step.
    assert final['progress'] == {'percent': 80.0, 'message': 'typesetting'}


def test_errors_reach_the_client_as_a_sentence():
    """A raising job answers `error` with the one-line sentence; the pair itself stays callable."""
    server = mcp_server_new('demo', '1')
    mcp_task_add(server, _note_render, title='Render a note', name='note_render')

    receipt = mcp_testing_call(server, 'note_render', {'note_id': 'boom'})['structured']
    _, final = _until_done(receipt['job_id'], 'note_render', server)

    assert final['status'] == 'error'
    assert 'paper jam' in final['error']


def test_cancel_stops_a_waiting_job_at_its_next_progress():
    """Cancel flips queued/running only; the job learns of it cooperatively and lands cancelled."""
    backend = mcp_task_backend_memory()
    release = _Gate()

    def slow_job(progress, note_id: str) -> dict:
        """Waits to be cancelled."""
        release.opened.wait(5)
        progress(50, 'after cancel')
        return {'done': True}

    job_id = backend.submit(slow_job, {'note_id': 'n-1'})
    assert mcp_task_cancel(backend, job_id) is True

    release.release()
    final = _backend_until(backend, job_id, ('cancelled', 'done'))

    assert final['status'] == 'cancelled'
    assert mcp_task_cancel(backend, job_id) is False, 'a finished job cannot cancel twice'


def test_ttl_makes_answers_gone_not_invented():
    """After the TTL the record answers `gone` — not a stale done, not a fresh run."""
    backend = mcp_task_backend_memory(ttl_seconds=0.05)
    job_id = backend.submit(lambda progress: {'v': 1}, {})
    _backend_until(backend, job_id, ('done',))

    time.sleep(0.06)
    assert mcp_task_info(backend, job_id)['status'] == 'gone'


def test_rq_backend_enqueues_and_runs_against_a_fake_redis(monkeypatch):
    """The RQ shape: record in Redis, `enqueue(mcp_task_rq_run, job_id)`, worker path fills status/result."""
    conn = _FakeConn()
    queue = _FakeQueue()
    backend = mcp_task_backend_rq(ttl_seconds=60, conn=conn)
    import clacoto_tools.redis_.redis_queue as rq
    monkeypatch.setitem(rq._redis_queues_cache, 'mcp', queue)
    monkeypatch.setattr(mod, '_redis_conn', lambda: conn)  # the worker sees the same fake

    job_id = backend.submit(_note_render, {'note_id': 'n-1'})
    assert queue.enqueued == [(mod.mcp_task_rq_run, job_id)]
    assert backend.info(job_id)['status'] == 'queued'

    mcp_task_rq_run(job_id)
    done = backend.info(job_id)

    assert done['status'] == 'done' and done['result'] == {'note': 'n-1', 'pages': 2}
    assert done['progress']['percent'] == 80.0


def test_rq_backend_refuses_unimportable_functions():
    """A nested job cannot ride a queue — the backend says so before claiming a job id."""
    backend = mcp_task_backend_rq(conn=_FakeConn())

    def nested(progress, x: str) -> dict:
        """Nope."""
        return {}

    with pytest.raises(ValueError, match='module-level'):
        backend.submit(nested, {'x': 'a'})


def _note_render(progress, note_id: str) -> dict:
    """Render a note into pages.

    Search: synthetic job used by every test in this module
    """
    progress(10, 'loading')
    if note_id == 'boom':
        raise ValueError('paper jam')
    progress(80, 'typesetting')
    return {'note': note_id, 'pages': 2}


# ── implementation details ──

class _Gate:
    """A tiny start/stop for the cancellation scenario."""

    def __init__(self):
        import threading
        self.opened = threading.Event()

    def release(self):
        self.opened.set()


def _until_done(job_id, tool, server):
    """Poll the companion over the memory transport until the job settles, collecting states."""
    seen = []
    for _ in range(200):
        state = mcp_testing_call(server, f'{tool}_status', {'job_id': job_id})['structured']
        seen.append(state)
        if state['status'] in ('done', 'error', 'cancelled'):
            return seen, state
        time.sleep(0.01)
    raise AssertionError(f'job never settled: {seen}')


def _backend_until(backend, job_id, finals):
    for _ in range(200):
        state = backend.info(job_id)
        if state['status'] in finals:
            return state
        time.sleep(0.01)
    raise AssertionError(f'job never settled: {state}')


class _FakeConn:
    """The Redis slice mcp_task uses: hset(mapping), hgetall, expire — one dict."""

    def __init__(self):
        self.data: dict[str, dict] = {}

    def hset(self, key, field=None, value=None, mapping=None):
        row = self.data.setdefault(key, {})
        if mapping:
            row.update({k: str(v) for k, v in mapping.items()})
        if field is not None:
            row[field] = str(value)

    def hgetall(self, key):
        return dict(self.data.get(key, {}))

    def expire(self, key, seconds):
        return True


class _FakeQueue:
    def __init__(self):
        self.enqueued = []

    def enqueue(self, func, *args, **kwargs):
        self.enqueued.append((func, *args))
