"""Tests of `async_`: the pause by flag and the task cancel from a foreign thread — offline.

No network, no external systems: the loop is the process's real `asyncio` loop, the threads are
real `threading`. What is checked is what in an application is visible only by freezes:
the waiter is released exactly by `clear` (and not earlier), the flag is set in the loop thread,
not in the caller's thread, the cancel reaches only the task registered under
its own name, and without initialization any call — a quiet empty operation.
"""
import asyncio
import sys
import threading
from pathlib import Path

import pytest

# pytest puts this file's directory into sys.path, and `import async_` stumbles
# over the neighbouring `async_.py`; we lay out the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself

import clacoto.async_.async_ as mod


# ————— helper —————


class _LoopSpy:
    """The event loop fake: instead of spinning a thread it remembers the placed callbacks."""

    def __init__(self):
        self.calls = []

    def call_soon_threadsafe(self, callback, *args):
        self.calls.append((callback, args))


@pytest.fixture(autouse=True)
def _isolate_module_state(monkeypatch):
    """Every test starts with an uninitialized module and leaves it the same.

    The state (`async_loop`, `waiting_event`, the task registry) lives in module
    variables for the whole process — without cleaning up the tests would poison each other.
    """
    monkeypatch.setattr(mod, 'async_loop', None)
    monkeypatch.setattr(mod, 'waiting_event', None)
    monkeypatch.setattr(mod, 'async_loop_tasks', {})


# ————— without initialization —————


def test_without_init_clear_and_cancel_are_silent():
    """The uninitialized module does not throw: the promised empty operations."""
    mod.async_waiting_clear()
    mod.async_loop_task_cancel('worker')


def test_without_init_is_active_reports_no_pause():
    """Without `async_loop_init` there is no pause — and this cannot be told apart from «the pause was never set»."""
    assert mod.async_waiting_is_active() is False


def test_without_init_waiting_start_returns_at_once():
    """Nothing to wait for: there is no waiting event — `waiting_start` must return, not hang."""
    async def scenario():
        await asyncio.wait_for(mod.async_waiting_start(), timeout=1)

    asyncio.run(scenario())


# ————— init and the pause flag —————


def test_init_stores_loop_and_registers_task_by_name():
    """`init` remembers the loop and puts the task into the registry under a name — by it they are reached from a foreign thread."""
    loop, task = _LoopSpy(), object()
    mod.async_loop_init(loop, task, 'worker')
    assert mod.async_loop is loop
    assert mod.async_loop_tasks == {'worker': task}


def test_init_arms_pause_flag():
    """The flag after init is down: `is_active` — True, the module considers the pause standing since the very init."""
    mod.async_loop_init(_LoopSpy(), object(), 'worker')
    assert mod.waiting_event is not None and not mod.waiting_event.is_set()
    assert mod.async_waiting_is_active() is True


def test_reinit_replaces_flag_and_accumulates_registry():
    """A repeated init (⚠ in the docstring): the loop is replaced, the flag is new and down, the old one hangs unset."""
    mod.async_loop_init(_LoopSpy(), 'task-a', 'a')
    old_flag = mod.waiting_event
    mod.async_loop_init(_LoopSpy(), 'task-b', 'b')
    assert list(mod.async_loop_tasks) == ['a', 'b']   # the registry is not zeroed
    assert mod.waiting_event is not old_flag
    assert not old_flag.is_set()                      # the one who waited on the old flag hangs forever
    assert mod.async_waiting_is_active() is True


# ————— waiting on a live loop —————


def test_waiter_holds_until_clear_releases_it():
    """The core of the module: the waiter stands until it is released, and is released exactly by `clear`."""
    async def scenario():
        mod.async_loop_init(asyncio.get_running_loop(), asyncio.current_task(), 'app')
        waiter = asyncio.ensure_future(mod.async_waiting_start())
        await asyncio.sleep(0)
        assert not waiter.done()
        assert mod.async_waiting_is_active() is True
        mod.async_waiting_clear()
        await asyncio.wait_for(waiter, timeout=2)
        assert mod.async_waiting_is_active() is False

    asyncio.run(scenario())


def test_single_clear_releases_every_waiter():
    """⚠ The event is one per process: the single `clear` releases all waiters — a contract, not an accident."""
    async def scenario():
        mod.async_loop_init(asyncio.get_running_loop(), None, 'app')
        waiters = [asyncio.ensure_future(mod.async_waiting_start()) for _ in range(2)]
        await asyncio.sleep(0)
        assert all(not w.done() for w in waiters)
        mod.async_waiting_clear()
        await asyncio.wait_for(asyncio.gather(*waiters), timeout=2)

    asyncio.run(scenario())


def test_pause_can_be_taken_again_after_release():
    """The pause cycle is not one-off: after the release `waiting_start` lowers the flag again and stands."""
    async def scenario():
        mod.async_loop_init(asyncio.get_running_loop(), None, 'app')
        waiter = asyncio.ensure_future(mod.async_waiting_start())
        await asyncio.sleep(0)
        mod.async_waiting_clear()
        await asyncio.wait_for(waiter, timeout=2)
        assert mod.async_waiting_is_active() is False

        waiter = asyncio.ensure_future(mod.async_waiting_start())
        await asyncio.sleep(0)
        assert not waiter.done()
        assert mod.async_waiting_is_active() is True
        mod.async_waiting_clear()
        await asyncio.wait_for(waiter, timeout=2)

    asyncio.run(scenario())


# ————— the signal from a foreign thread —————


def test_clear_schedules_wake_only_on_loop_thread():
    """`clear` from its own thread does not set the flag itself: the wake is put into the loop and set only there."""
    loop = _LoopSpy()
    mod.async_loop_init(loop, object(), 'worker')
    mod.async_waiting_clear()
    assert mod.async_waiting_is_active() is True      # the calling thread did not lift the pause
    assert len(loop.calls) == 1
    callback, args = loop.calls[0]
    callback(*args)                                   # as the loop thread would have done
    assert mod.async_waiting_is_active() is False


def test_clear_from_foreign_thread_releases_waiter():
    """The bread of the module: the loop spins in one thread, the signal came from another."""
    async def scenario():
        mod.async_loop_init(asyncio.get_running_loop(), asyncio.current_task(), 'app')
        waiter = asyncio.ensure_future(mod.async_waiting_start())
        await asyncio.sleep(0)
        assert not waiter.done()
        threading.Timer(0.05, mod.async_waiting_clear).start()
        await asyncio.wait_for(waiter, timeout=2)
        assert mod.async_waiting_is_active() is False

    asyncio.run(scenario())


# ————— cancelling the registered task —————


def test_cancel_stops_task_registered_under_name():
    """The task put into the registry is cancelled by its own name — and exactly it."""
    async def scenario():
        async def worker():
            await asyncio.sleep(30)

        mod.async_loop_init(asyncio.get_running_loop(), asyncio.ensure_future(worker()), 'worker')
        await asyncio.sleep(0)
        mod.async_loop_task_cancel('worker')
        task = mod.async_loop_tasks['worker']
        with pytest.raises(asyncio.CancelledError):
            await task
        assert task.cancelled()

    asyncio.run(scenario())


def test_cancel_from_foreign_thread_reaches_task():
    """The cancel from a foreign thread reaches the task through the loop's queue."""
    async def scenario():
        async def worker():
            await asyncio.sleep(30)

        task = asyncio.ensure_future(worker())
        mod.async_loop_init(asyncio.get_running_loop(), task, 'worker')
        await asyncio.sleep(0)
        threading.Timer(0.05, mod.async_loop_task_cancel, ('worker',)).start()
        try:
            await asyncio.wait_for(task, timeout=2)
        except asyncio.CancelledError:
            pass
        assert task.cancelled()

    asyncio.run(scenario())


def test_cancel_unknown_task_never_touches_the_loop():
    """An unknown name — a quiet empty operation: nothing is cancelled, the loop is not touched."""
    loop = _LoopSpy()
    mod.async_loop_init(loop, object(), 'known')
    mod.async_loop_task_cancel('unknown')
    assert loop.calls == []


# ————— closed loop (the module's errors) —————


def test_clear_after_loop_close_is_silent():
    """The signalling thread at the application's stop must not fall because the loop has outlived its time."""
    loop = asyncio.new_event_loop()
    loop.close()
    mod.async_loop_init(loop, None, 'app')
    mod.async_waiting_clear()


def test_cancel_after_loop_close_is_silent():
    class _Task:
        def cancel(self):
            pass

    loop = asyncio.new_event_loop()
    loop.close()
    mod.async_loop_init(loop, _Task(), 'app')
    mod.async_loop_task_cancel('app')