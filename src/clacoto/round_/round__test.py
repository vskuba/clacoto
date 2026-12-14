"""Tests for `round_.round_`: the round skeleton — tick, deadline, round failure, cancellation. Offline.

Clock and sleep are stubs: monotonic time runs on a counter, `asyncio.sleep` moves
it too. So exactly the rules of the skeleton are visible — sleep first, then work;
sleep no lower than the floor and no longer than the remainder to the deadline; a
failed round does not drop the shift; cancellation drops it on purpose.
"""

# importing `round_` stumbles over the neighbouring `round_.py` when pytest puts
# the directory into `sys.path`; we unfold the paths the way `mysql_/mysql__test.py` does.
import sys
from pathlib import Path

_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — itself lays out hooks/, scripts/ and src/ on the path

import asyncio

import pytest

import clacoto.round_.round_ as mod


# ————— the log word —————


def test_prefix_reads_and_strips(monkeypatch):
    """Empty argument — read only; with an argument — strips spaces, sets, returns."""
    monkeypatch.setattr(mod, 'ROUND_PREFIX', 'round')

    assert mod.round_prefix() == 'round'
    assert mod.round_prefix('  dating  ') == 'dating'
    assert mod.round_prefix('') == 'dating'      # empty — does not touch
    assert mod.round_prefix('   ') == 'dating'   # spaces — also empty
    assert mod.round_prefix_set('persona') == 'persona'


def test_log_line_carries_prefix_and_round_name(monkeypatch):
    """Failure line: `[word] round name: text` — the failure is searched by it in the shared log."""
    lines = _wire(monkeypatch, deadline=1, tick=1, body=_body_raise_once())

    assert len(lines) == 1
    assert lines[0][0].startswith('[round] round my_round:')
    assert isinstance(lines[0][1], RuntimeError)


# ————— deadline —————


def test_deadline_is_monotonic_plus_hold(monkeypatch):
    """Deadline — monotonic clock plus the hold; a hold line is fine too."""
    clock = _clock(monkeypatch, start=1000.0)

    assert mod.round_deadline(120) == pytest.approx(1120.0)
    assert mod.round_deadline('90') == pytest.approx(1090.0)


# ————— skeleton: ticks, boundaries, order —————


def test_ticks_until_deadline_then_stops(monkeypatch):
    """Tick 2 s to a deadline of 10 — five passes, and at the deadline the round ends itself."""
    clock = _clock(monkeypatch)
    seen = []

    async def body():
        seen.append(clock.t)

    _run(mod.round_loop(10.0, 2.0, 'r', body))

    assert seen == [2.0, 4.0, 6.0, 8.0, 10.0]
    assert clock.t == 10.0


def test_sleeps_before_first_work(monkeypatch):
    """Sleep first, then work: something heavy does not start in the first second of the shift."""
    clock = _clock(monkeypatch)
    calls = []

    async def body():
        calls.append(list(clock.events))

    _run(mod.round_loop(3.0, 3.0, 'r', body))

    assert clock.events == [('sleep', 3.0)]
    assert calls and calls[0][0][0] == 'sleep'


def test_last_sleep_clipped_to_remaining(monkeypatch):
    """Tick larger than the remainder: the last sleep is cut to the deadline — the shift does not overfly."""
    clock = _clock(monkeypatch)
    seen = []

    async def body():
        seen.append(clock.t)

    _run(mod.round_loop(10.0, 3.0, 'r', body))

    assert [s for kind, s in clock.events if kind == 'sleep'] == [3.0, 3.0, 3.0, 1.0]
    assert seen == [3.0, 6.0, 9.0, 10.0]


def test_sleep_never_below_min_floor(monkeypatch):
    """Remainder — a fraction of a second: the sleep is still no lower than `ROUND_SLEEP_MIN_SEC`, no CPU spinning."""
    clock = _clock(monkeypatch)
    seen = []

    async def body():
        seen.append(clock.t)

    _run(mod.round_loop(0.2, 30.0, 'r', body))

    assert [s for kind, s in clock.events if kind == 'sleep'] == [mod.ROUND_SLEEP_MIN_SEC]
    assert seen == [mod.ROUND_SLEEP_MIN_SEC]      # one pass, then the deadline is passed


# ————— failures and cancellation —————


def test_failure_logged_and_next_tick_continues(monkeypatch):
    """A failed round — to the log, the shift goes on: the next tick calls `body` again."""
    lines = _wire(monkeypatch, deadline=3, tick=1, body=_body_raise_once())

    assert len(lines) == 1                       # dropped once — and written once


def test_failure_reaches_logger_with_frames(monkeypatch):
    """The exception flies to the log too (`exc=`) — without frames "NoneType …" is helpless."""
    boom = KeyError('answer')
    lines = _wire(monkeypatch, deadline=1, tick=1,
                  body=_body_raise_once(boom))

    assert lines[0][0] == f"[round] round my_round: {boom}"
    assert lines[0][1] is boom


def test_cancellation_is_not_swallowed(monkeypatch):
    """`CancelledError` is not a round failure but a shutdown: it must go out."""
    lines = []
    monkeypatch.setattr(mod, 'logger_exception', lambda msg, exc=None, **k: lines.append((msg, exc)))
    clock = _clock(monkeypatch)

    async def body():
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        _run(mod.round_loop(10.0, 1.0, 'r', body))

    assert lines == []                           # a shutdown is not written as a failure


# ————— round with an hour offset —————


def test_offset_loop_reloads_setting_every_tick(monkeypatch):
    """The offset is re-read by every round: a timezone edit is visible at once, not in an hour."""
    _clock(monkeypatch)
    values = ['+3', '+2']
    asked = []
    got = []

    async def setting(key, default=None):
        asked.append((key, default))
        return values.pop(0)

    async def body(hours):
        got.append(hours)

    async def main():
        await mod.round_offset_loop(2.0, 1.0, 'r', body)

    monkeypatch.setattr(mod, 'setting_get', setting)
    _run(main())

    assert asked == [('timezone', '+0')] * 2     # the setting name and default — the layer's
    assert got == [3, 2]                         # every round — its own, not the first


def test_offset_loop_custom_setting_key(monkeypatch):
    """A custom timezone setting name reaches the read, and is not replaced by the common one."""
    _clock(monkeypatch)
    asked = []

    async def setting(key, default=None):
        asked.append(key)
        return '+0'

    async def body(hours):
        pass

    async def main():
        await mod.round_offset_loop(1.0, 1.0, 'r', body, setting='site_tz')

    monkeypatch.setattr(mod, 'setting_get', setting)
    _run(main())

    assert asked == ['site_tz']


# ————— stubs —————


class _Clock:
    """Monotonic clock with sleep: `sleep` does not wait but moves time; events go to a log."""

    def __init__(self, start=0.0):
        self.t = start
        self.events = []

    def monotonic(self):
        return self.t

    async def sleep(self, sec):
        self.events.append(('sleep', sec))
        self.t += sec


def _clock(monkeypatch, start=0.0):
    clock = _Clock(start)
    monkeypatch.setattr(mod, 'time', clock)
    monkeypatch.setattr(mod, 'asyncio', clock)
    return clock


def _run(coro):
    """A race without real waiting: sleep is already replaced, no event loop needed."""
    return asyncio.run(coro)


def _body_raise_once(exc=None):
    """Work that falls on the first pass and works silently afterwards."""
    state = {'n': 0}

    async def body():
        state['n'] += 1
        if state['n'] == 1:
            raise exc or RuntimeError('boom')

    return body


def _wire(monkeypatch, deadline, tick, body):
    """Clock + log: returns the list of failures `(text, exception)`."""
    _clock(monkeypatch)
    lines = []
    monkeypatch.setattr(mod, 'logger_exception', lambda msg, exc=None, **k: lines.append((msg, exc)))
    _run(mod.round_loop(deadline, tick, 'my_round', body))
    return lines