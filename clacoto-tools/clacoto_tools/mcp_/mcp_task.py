"""Long-running MCP tools: answer with a job id at once, report progress on demand — every client understands it.

Search: mcp long running tool job id status, async mcp tool progress polling, task tool with companion status
Documentation: mcp_kit

The SDK ships the *types* of the Tasks extension but not its runtime: `mcp_types` carries
`Task`, `GetTaskResult` and the `task` params of the 2025-11-25 draft, yet its own
`methods.py` says it outright — `tasks/*` are "deliberately absent": no `tasks/get` handler,
no client call for one. So the kit implements the shape every MCP client already speaks:
the tool returns `{job_id, status}` immediately, and a companion tool `<name>_status(job_id)`
answers `{status, progress: {percent, message}, result, error}` for as long as the record
lives.

`mcp_task_add(server, func, ...)` registers **both** tools from one function whose first
argument is named `progress`: the function calls `progress(percent, message)` from inside
the job, the backend stores it, the companion reads it back. Two job backends:
`mcp_task_backend_memory()` runs the job in a thread of this process (tests, the local
bridge); `mcp_task_backend_rq()` hands it to the layer's RQ worker — the record is the same
hash layout in Redis, so a dashboard can read either.

Statuses: `queued`, `running`, `done`, `error`, `cancelled`, `gone` (the TTL passed — a late
poller learns the answer aged out, which is not the same as "the job never was").
`mcp_task_cancel(backend, job_id)` marks a live job cancelled; the running function learns
of it at its next `progress()` call — cooperative, not a thread kill.
"""
from __future__ import annotations

import importlib
import inspect
import json
import threading
import time
import uuid
from typing import Any

from clacoto_tools.mcp_.mcp_tool import mcp_tool_add

# The reserved first argument of every long-running tool function, and the Redis key shape.
MCP_TASK_PROGRESS_ARG = 'progress'
MCP_TASK_KEY_PREFIX = 'mcp:task:'


def mcp_task_backend_memory(ttl_seconds: float = 3600):
    """An in-process backend: jobs run in daemon threads, records die after the TTL.

    Search: in process background job backend, run mcp long task in thread
    """
    return _McpTaskMemory(ttl_seconds)


def mcp_task_backend_rq(queue_name: str = 'mcp', ttl_seconds: float = 3600, conn=None):
    """An RQ-backed backend: the job rides the layer's queue, the record rides Redis.

    Search: rq redis worker backend mcp task, long running tool with redis queue worker

    Args:
        queue_name: the layer's RQ queue (`redis_queue_get`) jobs go into.
        ttl_seconds: Redis TTL on the record; the answer lives at most this long.
        conn: redis client; None takes the layer's `redis_conn_get` at first use.

    ⚠ The job function must be importable by name in the worker (`module:function`) — a
    lambda or a nested function cannot survive enqueue; the backend says so at submit.
    """
    return _McpTaskRq(queue_name, ttl_seconds, conn)


def mcp_task_add(server, func, *, title: str, backend=None, name: str | None = None,
                 ttl_seconds: float = 3600, read_only: bool = False,
                 destructive: bool = False, idempotent: bool = False, open_world: bool = False,
                 status_title: str | None = None) -> tuple[str, str]:
    """Register `func` as a long-running tool plus its companion `<name>_status`.

    Search: add long running mcp tool with status companion, register mcp job tool pair

    Args:
        server: the `MCPServer` from `mcp_server_new`.
        func: the job; its first argument must be named `progress`, the rest are the tool
            arguments (annotated — they build the schema), and the docstring's first
            paragraph is the tool description: say there that the answer arrives by polling.
        title: human name of the job tool; `status_title` defaults to "<title> — status".
        backend: `mcp_task_backend_memory()` by default.
        name: tool name; the companion takes `<name>_status`.
        ttl_seconds: how long the answer stays fetchable.
        read_only/destructive/idempotent/open_world: annotation hints for the job tool
            (the companion is always read-only).
        status_title: human name of the companion tool.

    Returns:
        tuple[str, str]: the two registered tool names.
    """
    tool_name = name or func.__name__
    status_name = f'{tool_name}_status'
    store = backend or mcp_task_backend_memory(ttl_seconds)
    signature = inspect.signature(func)
    params = list(signature.parameters.values())
    if not params or params[0].name != MCP_TASK_PROGRESS_ARG:
        raise ValueError(f"Tool '{tool_name}': a long-running function must take `progress` "
                         'as its first argument — the job reports through it.')
    public = params[1:]

    def submit(**arguments) -> dict[str, str]:
        """Filled from the job function's docstring at registration."""
        return {'job_id': store.submit(func, arguments), 'status': 'queued'}

    submit.__name__ = tool_name
    submit.__qualname__ = tool_name
    submit.__doc__ = func.__doc__
    # The schema the agent sees is the job function minus `progress`, and the answer of
    # this tool is the job receipt — not the job result the function annotation promises.
    submit.__signature__ = signature.replace(parameters=public, return_annotation=dict[str, str])
    submit.__annotations__ = {p.name: p.annotation for p in public}
    submit.__annotations__['return'] = dict[str, str]

    def status(job_id: str) -> dict[str, Any]:
        """Read back a long-running job's state, progress and finished answer."""
        return store.info(job_id)
    status.__name__ = status_name
    status.__qualname__ = status_name
    status.__doc__ = (f'Read the state of a `{tool_name}` job. Poll every few seconds while '
                      'the status is "running". Answers {status, progress, result, error}; '
                      '"gone" means the answer aged out and cannot be recovered.')

    mcp_tool_add(server, submit, title=title, read_only=read_only, destructive=destructive,
                 idempotent=idempotent, open_world=open_world, name=tool_name)
    mcp_tool_add(server, status, title=status_title or f'{title} — status',
                 read_only=True, name=status_name)
    return tool_name, status_name


def mcp_task_cancel(backend, job_id: str) -> bool:
    """Mark a live job cancelled; the running function learns at its next `progress()` call.

    Search: cancel mcp background job, stop long running task job id

    Returns:
        bool: False when the job is unknown, already finished or already cancelled.
    """
    return backend.cancel(job_id)


def mcp_task_info(backend, job_id: str) -> dict:
    """The companion's answer read straight from the backend (no tool round).

    Search: read mcp job status from backend, long task record dict
    """
    return backend.info(job_id)


def mcp_task_rq_run(job_id: str) -> None:
    """What the RQ worker runs: load the record, import the function, drive it with progress.

    Search: rq worker runs mcp long job, execute queued task redis record

    Enqueued by name from `_McpTaskRq.submit` — nothing imports this into worker code.
    """
    conn = _redis_conn()
    record = _hash_all(conn, job_id)
    if not record or record.get('status') == 'cancelled':
        return
    if record.get('status') == 'cancelling':
        _finish(conn, job_id, 'cancelled')
        return
    conn.hset(job_id, 'status', 'running')
    try:
        func = importlib.import_module(record['func'].partition(':')[0])
        for part in record['func'].partition(':')[2].split('.'):
            func = getattr(func, part)
        value = func(_rq_progress(conn, job_id), **json.loads(record['kwargs']))
        _finish(conn, job_id, 'done', result=value)
    except _McpTaskCancelled:
        _finish(conn, job_id, 'cancelled')
    except BaseException as exc:  # noqa: BLE001 — the one-line sentence is the client's answer
        _finish(conn, job_id, 'error', error=_error_sentence(exc))


# ── implementation details ──

class _McpTaskCancelled(Exception):
    """Raised into the job function when its record was cancelled mid-run."""


def _unfold(record: dict, expired: bool = False) -> dict:
    """Storage shape to client shape: status, progress block, result, error."""
    if not record or expired:
        return {'status': 'gone', 'progress': None, 'result': None,
                'error': 'No such job, or its answer has aged out.'}
    percent = record.get('percent')
    return {'status': record.get('status', 'queued'),
            'progress': None if percent is None else
            {'percent': percent, 'message': record.get('message', '')},
            'result': record.get('result'), 'error': record.get('error')}


class _McpTaskMemory:
    """Threads and dicts: one process, no Redis — exact enough for tests and a local bridge."""

    def __init__(self, ttl_seconds: float):
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}

    def submit(self, func, kwargs: dict) -> str:
        job_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._jobs[job_id] = {'status': 'queued', 'percent': 0.0, 'message': '',
                                  'expire': time.time() + self.ttl_seconds, 'cancel': False}
        threading.Thread(target=self._run, args=(job_id, func, kwargs), daemon=True).start()
        return job_id

    def info(self, job_id: str) -> dict:
        with self._lock:
            record = self._jobs.get(job_id)
            if not record:
                return _unfold({})
            return _unfold(dict(record), expired=time.time() > record['expire'])

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job['status'] not in ('queued', 'running'):
                return False
            job['cancel'] = True
            job['status'] = 'cancelling'
            return True

    def _run(self, job_id, func, kwargs) -> None:
        progress = self._progress_of(job_id)
        self._set(job_id, status='running')
        try:
            value = func(progress, **kwargs)
            self._set(job_id, status='done', result=value)
        except _McpTaskCancelled:
            self._set(job_id, status='cancelled')
        except BaseException as exc:  # noqa: BLE001
            self._set(job_id, status='error', error=_error_sentence(exc))

    def _progress_of(self, job_id):
        def progress(percent: float, message: str = '') -> None:
            job = self._set(job_id, percent=float(percent), message=str(message))
            if job.get('cancel'):
                raise _McpTaskCancelled()
        return progress

    def _set(self, job_id, **fields) -> dict:
        with self._lock:
            job = self._jobs.setdefault(job_id, {'status': 'queued',
                                                 'expire': time.time() + self.ttl_seconds})
            job.update(fields)
            return job


class _McpTaskRq:
    """The same record shape as a Redis hash; the work itself goes to the layer's RQ queue."""

    def __init__(self, queue_name: str, ttl_seconds: float, conn=None):
        self.queue_name = queue_name
        self.ttl_seconds = ttl_seconds
        self._conn = conn

    def submit(self, func, kwargs: dict) -> str:
        ref = f'{func.__module__}:{func.__qualname__}'
        if '<lambda>' in ref or '<locals>' in ref:
            raise ValueError(f'mcp_task: {ref} cannot run in a worker — pass a module-level function.')
        job_id = MCP_TASK_KEY_PREFIX + uuid.uuid4().hex[:12]
        conn = self._connection()
        conn.hset(job_id, mapping={'status': 'queued', 'percent': '0', 'message': '',
                                   'func': ref, 'kwargs': json.dumps(kwargs)})
        conn.expire(job_id, int(self.ttl_seconds * 2))
        from clacoto_tools.redis_.redis_queue import redis_queue_get
        redis_queue_get(self.queue_name).enqueue(mcp_task_rq_run, job_id)
        return job_id

    def info(self, job_id: str) -> dict:
        record = _hash_all(self._connection(), job_id)
        if not record:
            return _unfold({})
        error = record.get('error')
        if record.get('status') == 'cancelled' and not error:
            error = 'The job was cancelled.'
        return _unfold({'status': record.get('status'), 'percent': _float(record.get('percent')),
                        'message': record.get('message', ''),
                        'result': _json_or(record.get('result')), 'error': error})

    def cancel(self, job_id: str) -> bool:
        conn = self._connection()
        record = _hash_all(conn, job_id)
        if not record or record.get('status') not in ('queued', 'running'):
            return False
        conn.hset(job_id, 'status', 'cancelling')
        return True

    def _connection(self):
        if self._conn is None:
            self._conn = _redis_conn()
        return self._conn


def _redis_conn():
    from clacoto_tools.redis_.redis_ import redis_conn_get
    return redis_conn_get()


def _hash_all(conn, job_id: str) -> dict:
    raw = conn.hgetall(job_id) or {}
    return {(k.decode() if isinstance(k, bytes) else k):
            (v.decode() if isinstance(v, bytes) else v) for k, v in raw.items()}


def _finish(conn, job_id: str, status: str, result=None, error: str | None = None) -> None:
    fields = {'status': status}
    if result is not None:
        fields['result'] = json.dumps(result, default=str)
    if error:
        fields['error'] = error
    conn.hset(job_id, mapping=fields)


def _rq_progress(conn, job_id: str):
    def progress(percent: float, message: str = '') -> None:
        conn.hset(job_id, mapping={'percent': str(float(percent)), 'message': str(message)})
        if _hash_all(conn, job_id).get('status') == 'cancelling':
            raise _McpTaskCancelled()
    return progress


def _error_sentence(exc: BaseException) -> str:
    from clacoto_tools.mcp_.mcp_error import mcp_error_sentence
    return mcp_error_sentence(exc)


def _json_or(raw):
    try:
        return json.loads(raw) if raw is not None else None
    except ValueError:
        return raw


def _float(raw):
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None
