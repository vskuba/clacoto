"""`datetime__test`: parsing the offset, shifting the marks, and the minutes of the day — offline.

The database is not touched: `setting_get` is replaced with a double, and the clock — a fixed mark
through `datetime_utc_now`. The solution is checked, not the mock: what hours a string
of the form `'UTC+3'` gives, where a mark is shifted to, and what happens on junk and empty.
"""
import asyncio
import sys
from datetime import datetime, timedelta
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import datetime_` stumbles
# over the neighbouring `datetime_.py`; we lay out the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself

import clacoto.datetime_.datetime_ as mod

# Fixed «now»: Friday, 07:24 UTC.
BASE = datetime(2026, 5, 1, 7, 24)


# ————— parsing the offset —————


def test_offset_hours_parses_signed_strings():
    """Strings of the form '+3' / 'UTC-2' / '-2' give hours with a sign."""
    assert mod.datetime_offset_hours('+3') == 3
    assert mod.datetime_offset_hours('3') == 3
    assert mod.datetime_offset_hours('-2') == -2
    assert mod.datetime_offset_hours('UTC+3') == 3
    assert mod.datetime_offset_hours('UTC-2') == -2
    assert mod.datetime_offset_hours('+0') == 0


def test_offset_hours_accepts_numbers():
    """A number is accepted as a number: 3 and -2 without a string."""
    assert mod.datetime_offset_hours(3) == 3
    assert mod.datetime_offset_hours(-2) == -2
    assert mod.datetime_offset_hours(0) == 0


def test_offset_hours_garbage_and_empty_are_zero():
    """Junk, empty, and None — zero, that is UTC, not an exception."""
    for junk in (None, '', '   ', 'garbage', 'UTC', '+', 'Europe/Kyiv'):
        assert mod.datetime_offset_hours(junk) == 0, junk


def test_offset_hours_ignores_sub_hour_part():
    """The offset is counted in whole hours: the minutes from 'UTC+5:30' are dropped."""
    assert mod.datetime_offset_hours('UTC+5:30') == 5


# ————— the clock —————


def test_utc_now_asks_the_clock_for_utc_and_returns_naive(monkeypatch):
    """`datetime_utc_now` takes exactly UTC and removes the zone mark."""
    calls = []

    class FakeDT:
        @staticmethod
        def now(tz):
            calls.append(tz)
            return datetime(2026, 5, 1, 7, 24, tzinfo=tz)

    monkeypatch.setattr(mod, 'datetime', FakeDT)

    got = mod.datetime_utc_now()
    assert calls == [mod.py_timezone.utc]
    assert got == datetime(2026, 5, 1, 7, 24)
    assert got.tzinfo is None


def test_offset_now_shifts_utc_now_by_parsed_hours(monkeypatch):
    """The current time is shifted by the parsed hours, the sign is kept."""
    _frozen_clock(monkeypatch)
    assert mod.datetime_offset_now('+3') == BASE + timedelta(hours=3)
    assert mod.datetime_offset_now('UTC-2') == BASE - timedelta(hours=2)


def test_offset_now_garbage_offset_stays_utc(monkeypatch):
    """Junk in the offset — the same time as UTC: no shift."""
    _frozen_clock(monkeypatch)
    assert mod.datetime_offset_now('not a zone') == mod.datetime_utc_now()


# ————— the minutes of the local day —————


def test_day_minutes_counts_local_clock(monkeypatch):
    """07:24 UTC at '+3' — this is 10:24 local, that is the 624th minute."""
    _frozen_clock(monkeypatch)
    assert mod.datetime_day_minutes('+0') == 7 * 60 + 24
    assert mod.datetime_day_minutes('+3') == 10 * 60 + 24


def test_day_minutes_rolls_across_midnight(monkeypatch):
    """The roll over midnight is counted by the local hours, not the remainder from UTC."""
    _frozen_clock(monkeypatch)
    assert mod.datetime_day_minutes('-8') == 23 * 60 + 24    # yesterday, 23:24
    assert mod.datetime_day_minutes('+17') == 24             # tomorrow, 00:24


def test_day_minutes_boundaries_midnight_and_last_minute(monkeypatch):
    """The boundaries of the day: 0 at midnight, 1439 at 23:59."""
    _frozen_clock(monkeypatch, datetime(2026, 5, 1, 0, 0))
    assert mod.datetime_day_minutes('+0') == 0
    _frozen_clock(monkeypatch, datetime(2026, 5, 1, 23, 59))
    assert mod.datetime_day_minutes('+0') == 1439


def test_day_minutes_without_offset_is_utc(monkeypatch):
    """An empty offset — the day by UTC."""
    _frozen_clock(monkeypatch)
    assert mod.datetime_day_minutes() == 7 * 60 + 24
    assert mod.datetime_day_minutes(None) == 7 * 60 + 24


# ————— shifting the stored mark —————


def test_offset_apply_shifts_stored_utc_value():
    """The mark from the database is shifted by the setting's hours, in both directions."""
    assert mod.datetime_offset_apply(BASE, '+3') == BASE + timedelta(hours=3)
    assert mod.datetime_offset_apply(BASE, 'UTC-2') == BASE - timedelta(hours=2)
    assert mod.datetime_offset_apply(BASE, 1) == BASE + timedelta(hours=1)


def test_offset_apply_empty_value_stays_empty():
    """An empty column has no time — None passes through as is, without «now»."""
    assert mod.datetime_offset_apply(None, '+3') is None


def test_offset_apply_garbage_offset_leaves_value_intact():
    """Junk in the offset does not move the mark: the hours give zero."""
    assert mod.datetime_offset_apply(BASE, 'not a zone') == BASE


# ————— reading the setting —————


def test_now_reads_timezone_setting_and_shifts_by_it(monkeypatch):
    """`datetime_now` calls the `timezone` setting with the default '+0' and shifts the UTC."""
    box = []
    _frozen_clock(monkeypatch)
    _setting(monkeypatch, '+3', box)

    got = asyncio.run(mod.datetime_now(user_id=7, node_id=2))

    assert got == BASE + timedelta(hours=3)
    assert box == [('timezone', '+0', 7, 2)]


def test_now_garbage_setting_falls_back_to_utc(monkeypatch):
    """Junk in the setting — the time by UTC, not a fall."""
    _setting(monkeypatch, 'Europe/Kyiv', [])
    _frozen_clock(monkeypatch)

    assert asyncio.run(mod.datetime_now()) == BASE


def test_local_shifts_value_by_setting(monkeypatch):
    """`datetime_local` shifts the mark by the offset from the setting."""
    _setting(monkeypatch, 'UTC-2', [])

    assert asyncio.run(mod.datetime_local(BASE)) == BASE - timedelta(hours=2)


def test_local_none_passes_through_without_fabricating_now(monkeypatch):
    """An empty mark in `datetime_local` stays empty — «now» is not substituted."""
    _setting(monkeypatch, '+3', [])

    assert asyncio.run(mod.datetime_local(None)) is None


def _frozen_clock(monkeypatch, moment=BASE):
    """The clock stands: `datetime_utc_now` gives a fixed moment."""
    monkeypatch.setattr(mod, 'datetime_utc_now', lambda: moment)


def _setting(monkeypatch, value, box):
    """The setting fake: answers `value` and remembers how it was called."""
    async def fake(key, default=None, user_id=None, node_id=None):
        box.append((key, default, user_id, node_id))
        return value
    monkeypatch.setattr(mod, 'setting_get', fake)