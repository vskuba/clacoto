"""Tests for `round_mem`: the pace in a process dict — first pass, term, composite key.

No substitutions except the clock: the module is just two lines of pure comparison.
We check decisions, not syntax: an empty key is always "due", a mark before the work
holds the pace, a composite key of one activity does not eat the pace of a neighbour.
"""

# importing `round_` stumbles over the neighbouring `round_.py` when pytest puts
# the directory into `sys.path`; we unfold the paths the way `mysql_/mysql__test.py` does.
import sys
from pathlib import Path

_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — itself lays out hooks/, scripts/ and src/ on the path

import time

from clacoto.round_.round_mem import round_mem_due, round_mem_mark


# ————— first pass and term —————


def test_unknown_key_is_always_due():
    """No key — no passes: the first is always "due", at any term."""
    assert round_mem_due({}, 'letter', 3600) is True
    assert round_mem_due({}, None, 999) is True          # None can be a key too


def test_fresh_mark_holds_the_tempo():
    """Just marked — the pace holds, a repeat pass does not get through."""
    mem = {}
    round_mem_mark(mem, 'letter')

    assert round_mem_due(mem, 'letter', 60) is False


def test_expired_term_is_due_again():
    """Mark older than the term — due again; the term is read from the same dict."""
    mem = {'feed': time.time() - 61}

    assert round_mem_due(mem, 'feed', 60) is True


def test_term_boundary_counts_as_due():
    """Exactly `every` — already due: the comparison is `>=`, otherwise the round would lie by a whole tick."""
    mem = {'feed': time.time() - 60.0}

    assert round_mem_due(mem, 'feed', 60) is True


def test_remark_moves_the_deadline():
    """The mark is set before the work and counts the term from itself, not from the past time."""
    mem = {'feed': time.time() - 65}                # the 60 term is already expired
    assert round_mem_due(mem, 'feed', 60) is True

    round_mem_mark(mem, 'feed')                     # mark before the work —
    assert round_mem_due(mem, 'feed', 60) is False  # and the term moved from it anew


# ————— zero and missing term —————


def test_zero_term_is_always_due():
    """Term 0 (and `None`, and the string `'0'`) — no pace: we let every tick through."""
    mem = {'a': time.time()}

    assert round_mem_due(mem, 'a', 0) is True
    assert round_mem_due(mem, 'a', None) is True
    assert round_mem_due(mem, 'a', '0') is True


# ————— key: composite and independent —————


def test_composite_keys_keep_separate_tempos():
    """A `(site, activity)` pair — a pace of its own per activity: the fast does not eat the slow."""
    mem = {}
    round_mem_mark(mem, ('site-a', 'fast'))

    assert round_mem_due(mem, ('site-a', 'fast'), 60) is False
    assert round_mem_due(mem, ('site-a', 'slow'), 60) is True
    assert round_mem_due(mem, ('site-b', 'fast'), 60) is True


def test_mark_stores_calendar_time_and_key_types_survive():
    """The mark — the current calendar time; anything hashable lives as a key."""
    mem = {}
    before = time.time()
    for key in (7, 'a', ('a', 1), frozenset({'x'})):
        round_mem_mark(mem, key)
        assert before <= mem[key] <= time.time()

    assert set(mem) == {7, 'a', ('a', 1), frozenset({'x'})}