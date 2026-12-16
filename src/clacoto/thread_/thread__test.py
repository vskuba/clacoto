"""`thread__test`: `thread_with_callback` — result and error via `context.after`, offline.

Strategy: neither threading nor asyncio is mocked — everything in the module is real,
a daemon thread, and the only observable is the `context.after(delay, fn)` call, the
handoff to the Tk UI thread. The fake context records calls but leaves execution to
the test; the worker is held on a gate until we can see it and join it — by the time
of the assertions the thread's finally has guaranteed to run, without a single
"waitFor and hope".
"""
import asyncio
import sys
import threading
import time
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import thread_` trips over
# the neighbouring `thread_.py`; we arrange the paths the same way the layer's own
# modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

from clacoto.thread_.thread_ import thread_with_callback


# ————— success —————


def test_result_reaches_callback_through_context_after():
    """The coroutine result reaches the callback via `after(100, ...)` exactly once."""
    events, ctx, got = _events(), _Ctx(), []
    before = {t.ident for t in threading.enumerate()}
    assert thread_with_callback(_gated_coro(events), got.append, ctx) is None
    assert events['started'].wait(5), 'coroutine never started executing'
    _finish(events, before)
    assert _delivered(ctx, got) == 'payload'


def test_none_result_still_reaches_callback():
    """The coroutine returned nothing — the callback gets None, not silence."""
    events, ctx, got = _events(), _Ctx(), []
    before = {t.ident for t in threading.enumerate()}
    thread_with_callback(_gated_coro(events, result=None), got.append, ctx)
    assert events['started'].wait(5)
    _finish(events, before)
    assert _delivered(ctx, got) is None


# ————— errors —————


def test_error_reaches_callback_as_object_and_is_printed(capsys):
    """The exception does not escape; it arrives as an object in the callback and is printed to stdout."""
    events, ctx, got = _events(), _Ctx(), []
    before = {t.ident for t in threading.enumerate()}
    thread_with_callback(_gated_coro(events, error=ValueError('boom')), got.append, ctx)
    assert events['started'].wait(5)
    _finish(events, before)
    result = _delivered(ctx, got)
    assert isinstance(result, ValueError) and result.args == ('boom',)
    out = capsys.readouterr().out
    assert '❌' in out and 'boom' in out


def test_bad_init_func_arrives_as_error_object():
    """init_func is not a coroutine, and init_func with a synchronous raise — the error reaches the callback as an object."""

    def not_coro():  # returns a non-awaitable — asyncio.run raises TypeError
        events['started'].set()
        while not events['gate'].is_set():
            time.sleep(0.002)
        return 5

    events, ctx, got = _events(), _Ctx(), []
    before = {t.ident for t in threading.enumerate()}
    thread_with_callback(not_coro, got.append, ctx)
    assert events['started'].wait(5)
    _finish(events, before)
    assert isinstance(_delivered(ctx, got), TypeError)

    def sync_boom():  # raise at the init_func() call site — also inside the try
        events['started'].set()
        while not events['gate'].is_set():
            time.sleep(0.002)
        raise RuntimeError('sync-boom')

    events, ctx, got = _events(), _Ctx(), []
    before = {t.ident for t in threading.enumerate()}
    thread_with_callback(sync_boom, got.append, ctx)
    assert events['started'].wait(5)
    _finish(events, before)
    assert isinstance(_delivered(ctx, got), RuntimeError)


# ————— context —————


def test_result_without_context_is_lost_silently():
    """No context — the callback is not called, the worker does not crash, the function returns None immediately."""
    events, got = _events(), []
    before = {t.ident for t in threading.enumerate()}
    assert thread_with_callback(_gated_coro(events), got.append, None) is None
    assert events['started'].wait(5)
    _finish(events, before)
    assert got == []


def test_context_without_after_method_does_not_crash_worker(capsys):
    """Context without an `after` method — the result is lost, the worker does not collapse with a traceback."""
    events, got = _events(), []
    before = {t.ident for t in threading.enumerate()}
    thread_with_callback(_gated_coro(events), got.append, object())
    assert events['started'].wait(5)
    _finish(events, before)
    assert got == []
    assert 'Traceback' not in capsys.readouterr().err


# ————— thread properties —————


def test_call_returns_before_coroutine_finishes():
    """Control returns immediately: with a half-second coroutine the call takes fractions of a second."""

    async def slow_coro():
        await asyncio.sleep(0.4)
        return 'payload'

    ctx, got = _Ctx(), []
    before = {t.ident for t in threading.enumerate()}
    t0 = time.monotonic()
    thread_with_callback(slow_coro, got.append, ctx)
    elapsed = time.monotonic() - t0
    assert elapsed < 0.3, f'function waited for the result ({elapsed:.2f} s)'
    assert ctx.calls == [] and got == []
    worker = _worker_since(before)
    worker.join(5.0)
    assert _delivered(ctx, got) == 'payload'


def test_worker_thread_is_daemon():
    """The thread is daemonic: the process will not wait for it on exit (the docstring contract)."""
    events = _events()
    ctx, got = _Ctx(), []
    before = {t.ident for t in threading.enumerate()}
    thread_with_callback(_gated_coro(events), got.append, ctx)
    assert events['started'].wait(5)
    worker = _worker_since(before)
    assert worker.daemon is True
    _finish(events, before)
    assert _delivered(ctx, got) == 'payload'


class _Ctx:
    """Fake Tk window: records after() calls but does not run them — timing is up to the test."""

    def __init__(self):
        self.calls = []

    def after(self, delay, func):
        self.calls.append((delay, func))


def _events():
    return {'started': threading.Event(), 'gate': threading.Event()}


async def _await_event(event):
    while not event.is_set():
        await asyncio.sleep(0.002)


def _gated_coro(events, result='payload', error=None):
    """Coroutine: report the start, sit on the gate, return `result` or raise `error`."""

    async def init_func():
        events['started'].set()
        await _await_event(events['gate'])
        if error is not None:
            raise error
        return result

    return init_func


def _worker_since(before):
    """Worker thread that appeared after the snapshot (must be alive: the coroutine sits on the gate)."""
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        for t in threading.enumerate():
            if t.ident not in before and t.name.startswith('Thread-'):
                return t
        time.sleep(0.002)
    raise AssertionError('worker thread is not visible in threading.enumerate')


def _finish(events, before):
    """Open the gate and wait for the end: after this the worker's finally has certainly run."""
    events['gate'].set()
    worker = _worker_since(before)
    worker.join(5.0)
    assert not worker.is_alive(), 'worker did not finish'


def _delivered(ctx, got):
    """Callback arrived exactly once with delay 100; run it by hand — return what it received."""
    assert [(d, callable(f)) for d, f in ctx.calls] == [(100, True)]
    ctx.calls[0][1]()
    assert len(got) == 1
    return got[0]
