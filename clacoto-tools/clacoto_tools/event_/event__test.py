"""Tests for `event_`: subscription, broadcast, type isolation and handler errors — offline.

No network, no live subscriptions across tests: the registry is replaced with an empty
one, the handlers are coroutines writing to a local list. The real logic is checked:
who is subscribed where, what arrives in `Event`, what a handler error does.
"""
import asyncio
import sys
from collections import defaultdict
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import event_` trips over the
# sibling `event_.py`; we rearrange the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself

import pytest

import clacoto.event_.event_ as event_mod
from clacoto.event_.event_ import Event, event_emit, event_subscribe


# ————— subscription and broadcast —————

def test_handler_receives_event_type_and_payload():
    """A subscribed handler gets an `Event` with the same type and the same payload."""
    seen, handler = _sink()
    event_subscribe('file.saved', handler)

    async def main():
        event_emit('file.saved', {'path': '/tmp/x'})
        await asyncio.sleep(0.01)

    asyncio.run(main())
    assert [(e.type, e.payload) for e in seen] == [('file.saved', {'path': '/tmp/x'})]


def test_payload_omitted_becomes_empty_dict():
    """`payload=None` — an empty dict in the event, not None: the handler reads `.payload` without a check."""
    seen, handler = _sink()
    event_subscribe('tick', handler)

    async def main():
        event_emit('tick')
        await asyncio.sleep(0.01)

    asyncio.run(main())
    assert seen[0].payload == {}


def test_event_payload_not_shared_between_instances():
    """A fresh `dict` per `Event`: editing one event's payload is not visible in another."""
    first = Event(type='a')
    first.payload['k'] = 1
    assert Event(type='b').payload == {}


def test_only_matching_type_fires():
    """The event goes only to subscribers of its type; the foreign stays silent, the own gets the right `type`."""
    seen_a, handler_a = _sink()
    seen_b, handler_b = _sink()
    event_subscribe('a', handler_a)
    event_subscribe('b', handler_b)

    async def main():
        event_emit('a')
        await asyncio.sleep(0.01)

    asyncio.run(main())
    assert len(seen_a) == 1 and seen_a[0].type == 'a'
    assert seen_b == []


def test_emit_without_subscribers_is_noop_even_outside_loop():
    """No one has the type — a no-op; without a running loop it does not fail either (create_task is not called)."""
    seen, handler = _sink()
    event_subscribe('other', handler)
    event_emit('nobody')  # outside asyncio.run: create_task is not called, a working loop is not needed
    assert seen == []


@pytest.mark.filterwarnings("ignore:coroutine '_event_handler_run' was never awaited:RuntimeWarning")
def test_emit_with_subscribers_outside_loop_raises():
    """With subscribers, from synchronous code outside a loop, the call must fail — the docstring contract about a running loop."""
    _, handler = _sink()
    event_subscribe('sync.probe', handler)
    with pytest.raises(RuntimeError):
        event_emit('sync.probe')


def test_duplicate_subscribe_fires_same_handler_twice():
    """There is no unsubscribe: a second `event_subscribe` with the same handler — the event arrives twice."""
    seen, handler = _sink()
    event_subscribe('dup', handler)
    event_subscribe('dup', handler)

    async def main():
        event_emit('dup', {'n': 1})
        await asyncio.sleep(0.01)

    asyncio.run(main())
    assert [e.payload for e in seen] == [{'n': 1}, {'n': 1}]


def test_handlers_run_in_subscription_order():
    """Subscribers of one type run in subscription order."""
    marks = []

    async def first(event):
        marks.append('first')

    async def second(event):
        marks.append('second')

    event_subscribe('ordered', first)
    event_subscribe('ordered', second)

    async def main():
        event_emit('ordered')
        await asyncio.sleep(0.01)

    asyncio.run(main())
    assert marks == ['first', 'second']


def test_two_emits_deliver_two_events_in_order():
    """Each `event_emit` is its own event with its own payload; delivery order is kept."""
    seen, handler = _sink()
    event_subscribe('seq', handler)

    async def main():
        event_emit('seq', {'n': 1})
        event_emit('seq', {'n': 2})
        await asyncio.sleep(0.01)

    asyncio.run(main())
    assert [e.payload for e in seen] == [{'n': 1}, {'n': 2}]


# ————— handler errors —————

def test_handler_error_is_logged_and_neighbour_still_runs(monkeypatch):
    """A handler exception does not fly back to the caller and does not silence neighbours: it is written to the journal with the event type and the stack."""
    lines: list[str] = []
    monkeypatch.setattr(event_mod, 'logger_info', lambda msg, **kw: lines.append(msg))
    seen, good = _sink()
    event_subscribe('boom', _boom())
    event_subscribe('boom', good)

    async def main():
        event_emit('boom', {'n': 7})  # does not raise — the error is only in the journal
        await asyncio.sleep(0.01)

    asyncio.run(main())
    assert [e.payload for e in seen] == [{'n': 7}]
    assert len(lines) == 1
    assert "'boom'" in lines[0] and 'bad handler' in lines[0]
    assert 'ValueError' in lines[0]  # the full stack landed in the journal


def test_handler_run_awaits_handler_to_completion():
    """The private wrapper waits for the coroutine to finish — not fire-and-forget at the first await."""
    marks: list[str] = []

    async def sleepy(event: Event):
        await asyncio.sleep(0.01)
        marks.append(event.type)

    asyncio.run(event_mod._event_handler_run(sleepy, Event(type='t')))
    assert marks == ['t']


def test_handler_run_swallows_and_logs_failure(monkeypatch):
    """Direct call of the wrapper: the handler error does not break through outward, the journal sees it."""
    lines: list[str] = []
    monkeypatch.setattr(event_mod, 'logger_info', lambda msg, **kw: lines.append(msg))
    asyncio.run(event_mod._event_handler_run(_boom(), Event(type='crash')))
    assert lines and "'crash'" in lines[0] and 'ValueError' in lines[0]


# ————— stand-ins —————

@pytest.fixture(autouse=True)
def _fresh_registry(monkeypatch):
    """The subscription registry is empty for each test: module state does not leak between tests."""
    monkeypatch.setattr(event_mod, '_subscribers', defaultdict(list))


def _sink():
    """A stand-in handler: `(list of events, coroutine handler)`."""
    seen: list[Event] = []

    async def handler(event: Event):
        seen.append(event)

    return seen, handler


def _boom():
    """A crashing handler: raises `ValueError` on every event."""
    async def handler(event: Event):
        raise ValueError('bad handler')

    return handler
