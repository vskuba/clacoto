"""Tests for the `queue_` queue registry: creation, lazy demand, live registry — offline.

The module keeps an "name → queue.Queue" dict in a process variable, so every test is
isolated by a registry snapshot: whatever was tested is removed after, neighbours in
the process (e.g. `ai_thread`) are not locked up.
"""
import queue
import sys
import threading
from pathlib import Path

import pytest

# pytest puts this file's directory into sys.path, and `import queue_` trips over the
# sibling `queue_.py`; we rearrange the paths the same way `mysql__test` does.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself

from clacoto.queue_.queue_ import queue_get, queue_get_all, queue_init


# ————— queue_init —————

def test_queue_init_creates_every_named_queue():
    """A list of names at start — a real queue per name in the registry."""
    registry = queue_init(['inbox', 'outbox'])
    assert set(registry) == {'inbox', 'outbox'}
    assert all(isinstance(q, queue.Queue) for q in registry.values())
    registry['inbox'].put('item')
    assert registry['inbox'].get_nowait() == 'item'


def test_queue_init_keeps_existing_queue_and_pending_items():
    """A repeated init on a live name — no recreation: the same queue, its items stay in line."""
    inbox = queue_get('inbox')
    inbox.put('pending')
    queue_init(['inbox', 'fresh'])
    assert queue_get('inbox') is inbox
    assert inbox.get_nowait() == 'pending'


def test_queue_init_returns_whole_registry():
    """init hands back the whole registry — including ones created earlier via queue_get."""
    queue_get('earlier')
    registry = queue_init(['newcomer'])
    assert set(registry) == {'earlier', 'newcomer'}
    assert registry is queue_get_all()


def test_queue_init_empty_list_changes_nothing():
    """An empty list — the registry untouched, no new names appeared."""
    queue_get('keeper')
    registry = queue_init([])
    assert set(registry) == {'keeper'}


def test_queue_init_repeated_name_creates_one_queue():
    """A duplicate name in one list — one queue, not a second on top."""
    registry = queue_init(['dup', 'dup'])
    assert set(registry) == {'dup'}
    first = registry['dup']
    assert queue_init(['dup'])['dup'] is first


# ————— queue_get —————

def test_queue_get_creates_queue_on_first_demand():
    """queue_get without init: the name appears in the registry exactly after the first demand."""
    assert queue_get_all() == {}
    q = queue_get('lazy')
    assert set(queue_get_all()) == {'lazy'}
    assert queue_get_all()['lazy'] is q


def test_queue_get_repeats_same_object_for_same_name():
    """A second demand for the same name — the same object, not a fresh empty queue."""
    first = queue_get('stable')
    first.put('kept')
    second = queue_get('stable')
    assert second is first
    assert second.get_nowait() == 'kept'


def test_queue_init_and_queue_get_share_one_object_per_name():
    """A name created by init and asked by get — one object for the whole process."""
    from_init = queue_init(['shared'])['shared']
    assert queue_get('shared') is from_init


# ————— the whole registry —————

def test_queue_get_all_returns_live_registry():
    """get_all — the dict itself, not a copy: writing into it becomes the registry (the docstring contract)."""
    registry = queue_get_all()
    registry['injected'] = queue.Queue()
    assert queue_get('injected') is registry['injected']
    assert queue_get_all() is registry


# ————— the queues work, they are not stubs —————

def test_queue_roundtrip_keeps_fifo_order():
    """Order passes through the registry: what was put first comes out first."""
    q = queue_get('ordered')
    q.put('first')
    q.put('second')
    assert q.get_nowait() == 'first'
    assert q.get_nowait() == 'second'


def test_queue_get_nowait_raises_empty_when_idle():
    """An empty queue from the registry — the standard queue.Empty, without blocking."""
    q = queue_get('idle')
    with pytest.raises(queue.Empty):
        q.get_nowait()


def test_registry_queue_delivers_to_another_thread():
    """A registry queue is shared per process: put via queue_get, it comes out in another thread."""
    q = queue_get('worker_box')
    received: list[str] = []

    def _consumer():
        received.append(q.get(timeout=2))

    thread = threading.Thread(target=_consumer)
    thread.start()
    queue_get('worker_box').put('payload')
    thread.join(timeout=2)
    assert received == ['payload']


@pytest.fixture(autouse=True)
def _registry_isolated():
    """The registry during the test is clean, after the test — as it was: global state does not leak."""
    registry = queue_get_all()
    saved = dict(registry)
    registry.clear()
    yield
    registry.clear()
    registry.update(saved)
