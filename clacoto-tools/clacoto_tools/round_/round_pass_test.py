"""Tests for `round_pass`: the pass skeleton — gate, mark before the work, unit failure. Offline.

The slot and the day hours are stubbed: what is checked is the order inside the
skeleton, not Redis. The decisions checked here: the gate decides for everyone at
once; the day minutes are counted once per pass; the mark is set before the work at
the unit's own term; a failure at one unit drops the walk by default, and with
`keep_going` — only that unit.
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

import clacoto.round_.round_pass as mod


# ————— input check —————


def test_key_without_every_is_rejected(monkeypatch):
    """`key` given without `every`: nowhere to take the mark term — refused before the first row."""
    calls = []
    _wire(monkeypatch, marks=calls)

    with pytest.raises(ValueError, match='key.*every'):
        asyncio.run(mod.round_pass_run([{'id': 1}], work=_work(calls), key='slot:{id}'))

    assert calls == []


# ————— walk and gate —————


def test_rows_without_key_return_pairs(monkeypatch):
    """Without a slot: the answer — `(row, result)` pairs for all rows, in the original order."""
    calls = []
    _wire(monkeypatch, marks=calls)
    rows = [{'id': 1}, {'id': 2}]

    out = asyncio.run(mod.round_pass_run(rows, work=_work(calls)))

    assert out == [(rows[0], 'did:1'), (rows[1], 'did:2')]
    assert [c for c in calls if c[0] == 'work'] == [('work', rows[0]), ('work', rows[1])]


def test_none_rows_is_empty_pass(monkeypatch):
    """`rows=None` (the query returned nothing) — an empty pass, not a fall."""
    _wire(monkeypatch, marks=[])

    assert asyncio.run(mod.round_pass_run(None, work=_work([]))) == []


def test_gate_filters_without_running_work(monkeypatch):
    """A unit that did not pass the gate is not in the answer at all, and its work was never called."""
    calls = []
    _wire(monkeypatch, marks=calls)

    async def gate(row, minutes):
        calls.append(('gate', row['id']))
        return row['id'] == 2

    out = asyncio.run(mod.round_pass_run([{'id': 1}, {'id': 2}], work=_work(calls), gate=gate))

    assert [row for row, _ in out] == [{'id': 2}]
    assert ('gate', 1) in calls and ('work', {'id': 1}) not in calls


# ————— day minutes —————


def test_day_minutes_counted_once_per_pass(monkeypatch):
    """If minutes were counted twice, at the day boundary neighbouring units would live in different days."""
    marks = []
    stub = _wire(monkeypatch, marks=marks, minutes=601)
    asyncio.run(mod.round_pass_run([{'id': 1}, {'id': 2}], work=_work(marks)))

    assert stub.calls == [0]                 # one calculation for the whole pass
    assert all(m == 601 for m in stub.values)


def test_offset_hours_reach_the_minutes_calc(monkeypatch):
    """The offset reaches the day calculation — the gate and the work live on local time."""
    marks = []
    stub = _wire(monkeypatch, marks=marks, minutes=601)
    asyncio.run(mod.round_pass_run([{'id': 1}], work=_work(marks), offset_hours='+3'))

    assert stub.calls == ['+3']


# ————— slot: mark before the work —————


def test_mark_is_set_before_the_work_runs(monkeypatch):
    """The mark — before the work: a neighbouring tick will not start a second on top of the first."""
    events = []
    _wire(monkeypatch, marks=events)

    async def work(row, minutes):
        events.append(('work', row['id']))
        return 'ok'

    async def every(unit):
        return 600 * unit

    asyncio.run(mod.round_pass_run([{'id': 1}, {'id': 2}], work=work,
                             key='slot:{id}', every=every, what='letters'))

    assert events == [('mark', 'slot:{id}', 1, 600, 'letters'), ('work', 1),
                      ('mark', 'slot:{id}', 2, 1200, 'letters'), ('work', 2)]


def test_unit_default_and_custom_pick(monkeypatch):
    """The unit: `id` for a dict, the row itself for anything else; `unit_of` — as told."""
    marks = []
    _wire(monkeypatch, marks=marks)

    asyncio.run(mod.round_pass_run([{'id': 5}, 7], work=_quiet, key='k:{id}',
                                   every=_every_const))

    assert [m[2] for m in marks] == [5, 7]      # `id` for a dict, the row for anything else
    asyncio.run(mod.round_pass_run([{'site': 'a'}], work=_quiet, key='k:{id}',
                                   every=_every_const, unit_of=lambda row: row['site']))

    assert [m[2] for m in marks][-1] == 'a'     # with `unit_of` — as told


# ————— unit failure —————


def test_failure_aborts_pass_by_default(monkeypatch):
    """The default — drops: a failure at one usually means a failure at all, why collect the same error nine more times."""
    calls = []
    _wire(monkeypatch, marks=calls)

    async def work(row, minutes):
        calls.append(('work', row['id']))
        if row['id'] == 1:
            raise RuntimeError('db is down')

    with pytest.raises(RuntimeError, match='db is down'):
        asyncio.run(mod.round_pass_run([{'id': 1}, {'id': 2}], work=work))

    assert ('work', 2) not in calls          # the rest were not touched


def test_keep_going_logs_and_skips_only_that_unit(monkeypatch):
    """`keep_going=True`: the failure — to the log, the walk continues, the broken unit past the answer."""
    events, logs = [], []
    _wire(monkeypatch, marks=events, logs=logs)

    async def work(row, minutes):
        events.append(('work', row['id']))
        if row['id'] == 1:
            raise RuntimeError('markup changed')
        return 'ok'

    out = asyncio.run(mod.round_pass_run([{'id': 1}, {'id': 2}], work=work, keep_going=True,
                                  what='cleaning'))

    assert out == [({'id': 2}, 'ok')]
    assert ('work', 2) in events
    assert logs and 'cleaning' in logs[0][0] and 'unit #1' in logs[0][0]


def test_broken_unit_of_names_unit_as_question(monkeypatch):
    """`unit_of` fell on the row itself — the log still comes out: the unit as `?`."""
    logs = []
    _wire(monkeypatch, marks=[], logs=logs)

    def pick(row):
        raise KeyError('id')

    out = asyncio.run(mod.round_pass_run([{'no_id': 1}], work=_work([]), unit_of=pick,
                                  keep_going=True))

    assert out == []
    assert logs and 'unit #?' in logs[0][0]


def test_work_failure_without_what_has_no_stray_space(monkeypatch):
    """No activity name — no hanging space before the comma in the log either."""
    logs = []
    _wire(monkeypatch, marks=[], logs=logs)

    async def work(row, minutes):
        raise ValueError('minor thing')

    asyncio.run(mod.round_pass_run([{'id': 3}], work=work, keep_going=True))

    assert logs and 'pass, unit #3:' in logs[0][0]


def test_gate_failure_honours_keep_going_too(monkeypatch):
    """A gate failure — also a unit failure: with `keep_going` we skip it and go on."""
    logs = []
    _wire(monkeypatch, marks=[], logs=logs)

    async def gate(row, minutes):
        raise ConnectionError('gate did not answer')

    out = asyncio.run(mod.round_pass_run([{'id': 4}, {'id': 5}], work=_work([]), gate=gate,
                                  keep_going=True))

    assert out == []                      # the gate lets nobody in — but also does not drop
    assert len(logs) == 2


# ————— stubs —————


class _Stub:
    """`datetime_day_minutes`-substitute: remembers with which offsets it was called, and what it returned."""

    def __init__(self, value):
        self.value = value
        self.calls = []
        self.values = []

    def __call__(self, offset=None):
        self.calls.append(offset)
        self.values.append(self.value)
        return self.value


def _wire(monkeypatch, marks, logs=None, minutes=600):
    """The slot — into the events list, the log — into the lines list, the day — into the counter."""
    stub = _Stub(minutes)
    monkeypatch.setattr(mod, 'datetime_day_minutes', stub)

    def mark(key, unit=None, every=0, what=''):
        marks.append(('mark', key, unit, every, what))

    monkeypatch.setattr(mod, 'round_slot_mark', mark)
    sink = [] if logs is None else logs
    monkeypatch.setattr(mod, 'logger_exception',
                        lambda msg, exc=None, **kw: sink.append((msg, exc)))
    return stub


def _work(calls):
    async def work(row, minutes):
        calls.append(('work', row))
        return f"did:{row['id']}"

    return work


async def _every_const(unit):
    return 60


async def _quiet(row, minutes):
    return 'ok'