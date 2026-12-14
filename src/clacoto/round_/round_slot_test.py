"""Tests for `round_slot`: the mark in shared memory — key, term, doubt, release. Offline.

Redis is stubbed with `get`/`ttl` tables and a list of `setex`/`delete` calls: a live
shared memory is not needed here, what matters are the layer's decisions — the mark's
self-expiry, the term check against the setting today (`every`), "not due" when it is
unavailable, and that mark never drops the walk.
"""

# importing `round_` stumbles over the neighbouring `round_.py` when pytest puts
# the directory into `sys.path`; we unfold the paths the way `mysql_/mysql__test.py` does.
import sys
from pathlib import Path

_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — itself lays out hooks/, scripts/ and src/ on the path

import pytest

import clacoto.round_.round_slot as mod


# ————— key —————


def test_key_substitutes_unit_only_where_marked():
    """A template with `{id}` is substituted, a key without the mark stays as is."""
    assert mod.round_slot_key('slot:site{id}', 7) == 'slot:site7'
    assert mod.round_slot_key('slot:site{id}', 'a-b') == 'slot:sitea-b'
    assert mod.round_slot_key('common:key', 7) == 'common:key'
    assert mod.round_slot_key('a{id}b{id}', 1) == 'a1b1'
    assert mod.round_slot_key('plain') == 'plain'


# ————— due / not due without a term —————


def test_no_mark_is_due(monkeypatch):
    """No mark — `get` is empty, `ttl` is never reached: due at the nearest tick."""
    fake = _wire(monkeypatch, gets={}, ttls={})

    assert mod.round_slot_due('slot:{id}', 7) is True
    assert fake.ttl_calls == []                   # the first question — is there a mark


def test_mark_holds_without_every(monkeypatch):
    """Without `every` the answer is the old one — "is there a mark": whether the key lives or not."""
    _wire(monkeypatch, gets={'slot:7': b'60'}, ttls={'slot:7': 30})

    assert mod.round_slot_due('slot:{id}', 7) is False


def test_due_reads_own_term_from_mark(monkeypatch):
    """The term lives as the value of the mark: marked for 60, 30 passed — with `every=60` not due."""
    _wire(monkeypatch, gets={'slot:7': b'60'}, ttls={'slot:7': 30})

    assert mod.round_slot_due('slot:{id}', 7, every=60) is False


def test_shortened_setting_takes_effect_immediately(monkeypatch):
    """Corrected 60 to 20 — if the last pass is further than 20 minutes ago, the round goes at once."""
    _wire(monkeypatch, gets={'slot:7': b'60'}, ttls={'slot:7': 30})   # 30 passed

    assert mod.round_slot_due('slot:{id}', 7, every=20) is True
    assert mod.round_slot_due('slot:{id}', 7, every=30) is True       # exactly on time — due
    assert mod.round_slot_due('slot:{id}', 7, every=45) is False


def test_extended_setting_delays_next_visit(monkeypatch):
    """Corrected 20 to 60: the old mark lives out its ttl and holds — the new tempo from the new pass."""
    _wire(monkeypatch, gets={'slot:7': b'20'}, ttls={'slot:7': 15})   # set for 20, 5 passed

    assert mod.round_slot_due('slot:{id}', 7, every=60) is False      # the old ttl still lives
    _wire(monkeypatch, gets={}, ttls={})                              # the ttl went out

    assert mod.round_slot_due('slot:{id}', 7, every=60) is True       # after that — by the new term


# ————— extreme ttl values —————


def test_race_between_get_and_ttl_is_due(monkeypatch):
    """The key went out between `get` and `ttl` (`-2`) — we answer "due", not crumble on `None`."""
    _wire(monkeypatch, gets={'slot:7': b'60'}, ttls={'slot:7': -2})

    assert mod.round_slot_due('slot:{id}', 7, every=60) is True


def test_mark_without_expiry_holds(monkeypatch):
    """`ttl=-1` (a key without a term) — the mark is there, and it holds."""
    _wire(monkeypatch, gets={'slot:7': b'1'}, ttls={'slot:7': -1})

    assert mod.round_slot_due('slot:{id}', 7) is False
    assert mod.round_slot_due('slot:{id}', 7, every=60) is False


def test_legacy_unit_mark_holds_by_presence(monkeypatch):
    """An old mark `'1'` without a term: with `every` it is not "visited long ago" but live."""
    _wire(monkeypatch, gets={'slot:7': b'1'}, ttls={'slot:7': 1})

    assert mod.round_slot_due('slot:{id}', 7, every=60) is False


# ————— doubt: the memory is unavailable —————


def test_redis_down_answers_not_due_by_default(monkeypatch):
    """The database is silent — by default "not due": an extra pass costs more than a missed one."""
    _wire(monkeypatch, fail='get')

    assert mod.round_slot_due('slot:{id}', 7) is False


def test_redis_down_unknown_true_is_due(monkeypatch):
    """Where the price is flipped, `unknown=True` decides the doubt toward the pass."""
    _wire(monkeypatch, fail='get')

    assert mod.round_slot_due('slot:{id}', 7, unknown=True) is True


def test_setting_read_failure_also_decides_by_unknown(monkeypatch):
    """A failure on the second question (the term when `every` is given) — the same pair of decisions."""
    _wire(monkeypatch, gets={'slot:7': b'60'}, ttls={'slot:7': 30}, fail='ttl')

    assert mod.round_slot_due('slot:{id}', 7, every=60) is False
    assert mod.round_slot_due('slot:{id}', 7, every=60, unknown=True) is True


# ————— how long to wait —————


def test_left_without_mark_is_zero(monkeypatch):
    """No key — nothing to wait for, zero (the same answer as "due")."""
    _wire(monkeypatch, gets={}, ttls={})

    assert mod.round_slot_left('slot:{id}', 7) == 0


def test_left_honours_own_term_when_asked(monkeypatch):
    """With `every` the remainder is measured from the new term: a mark for 60, ttl 40, term 30 — 10 left."""
    _wire(monkeypatch, gets={'slot:7': b'60'}, ttls={'slot:7': 40})

    assert mod.round_slot_left('slot:{id}', 7) == 40              # without the argument — a pure ttl
    assert mod.round_slot_left('slot:{id}', 7, every=30) == 10
    assert mod.round_slot_left('slot:{id}', 7, every=15) == 0     # no negative remainder


def test_left_without_expiry_is_zero(monkeypatch):
    """A key without a term: cannot be set, but the time is not returned either — zero."""
    _wire(monkeypatch, gets={'slot:7': b'1'}, ttls={'slot:7': -1})

    assert mod.round_slot_left('slot:{id}', 7) == 0


def test_left_of_failed_ask_is_minus_one(monkeypatch):
    """The ask did not work out — `-1`: not to be confused with zero ("go now")."""
    _wire(monkeypatch, fail='ttl')

    assert mod.round_slot_left('slot:{id}', 7) == -1


def test_left_and_due_agree_under_every(monkeypatch):
    """The gate and the counter count one term: the remainder is zero — and on the tick it is due."""
    _wire(monkeypatch, gets={'slot:7': b'60'}, ttls={'slot:7': 5})

    assert mod.round_slot_left('slot:{id}', 7, every=60) == 5
    assert mod.round_slot_due('slot:{id}', 7, every=60) is False
    assert mod.round_slot_left('slot:{id}', 7, every=55) == 0
    assert mod.round_slot_due('slot:{id}', 7, every=55) is True


# ————— setting and releasing —————


def test_mark_stores_term_as_value_and_ttl(monkeypatch):
    """The hold = the term, the value = the same term as a string: the mark knows how long it was set for."""
    fake = _wire(monkeypatch, gets={}, ttls={})

    mod.round_slot_mark('slot:{id}', 7, 120, 'letters')

    assert fake.marks == [('slot:7', 120, '120')]


def test_mark_floor_is_one_second(monkeypatch):
    """A zero and a negative term the memory will not take: the floor is 1."""
    fake = _wire(monkeypatch, gets={}, ttls={})

    mod.round_slot_mark('slot:7', None, 0)
    mod.round_slot_mark('slot:8', None, -5)
    mod.round_slot_mark('slot:9', None, 12.9)

    assert [(k, t) for k, t, _ in fake.marks] == [('slot:7', 1), ('slot:8', 1), ('slot:9', 12)]


def test_mark_failure_is_logged_not_raised(monkeypatch):
    """Could not set — a log line and we go on: the pass matters more than the mark."""
    logs = []
    _wire(monkeypatch, fail='setex', logs=logs)

    mod.round_slot_mark('slot:{id}', 7, 60, 'letters')    # does not fly

    assert logs and 'letters' in logs[0] and 'could not be set' in logs[0]


def test_release_deletes_marked_key(monkeypatch):
    """The pass was in vain — the slot is released by the same key template."""
    fake = _wire(monkeypatch, gets={}, ttls={})

    mod.round_slot_release('slot:{id}', 7, 'letters')

    assert fake.deleted == ['slot:7']


def test_release_failure_is_silent(monkeypatch):
    """Could not release — we keep quiet: the mark goes out by its term itself, the walk is not dropped."""
    logs = []
    _wire(monkeypatch, fail='delete', logs=logs)

    mod.round_slot_release('slot:{id}', 7, 'letters')    # does not fly

    assert logs and 'could not be released' in logs[0]


# ————— stubs —————


class _Redis:
    """Redis substitute: `get`/`ttl` from tables, `setex`/`delete` — into call lists."""

    def __init__(self, gets=None, ttls=None, fail=None):
        self.gets, self.ttls, self.fail = gets or {}, ttls or {}, fail
        self.marks, self.deleted = [], []
        self.ttl_calls = []

    def _boom(self, op):
        if self.fail == op:
            raise ConnectionError('redis down')

    def get(self, key):
        self._boom('get')
        return self.gets.get(key)

    def ttl(self, key):
        self.ttl_calls.append(key)
        self._boom('ttl')
        return self.ttls.get(key, -2)

    def setex(self, key, ttl, value):
        self._boom('setex')
        self.marks.append((key, ttl, value))

    def delete(self, *keys):
        self._boom('delete')
        self.deleted.extend(keys)


def _wire(monkeypatch, gets=None, ttls=None, fail=None, logs=None):
    fake = _Redis(gets, ttls, fail)
    sink = [] if logs is None else logs
    monkeypatch.setattr(mod, 'redis_conn_get', lambda: fake)
    monkeypatch.setattr(mod, 'logger_info', lambda msg, **kw: sink.append(msg))
    return fake