"""Tests for `cronicle_shift`: shift ↔ Cronicle enumeration both ways — pure logic, no network.

The main things we watch: the step is an hour, the shift's right boundary is
open, a half hour enters the schedule only by its start, an empty schedule is a
refusal, not `{}`.
"""
import pytest

from clacoto_tools.cronicle_.cronicle_shift import cronicle_shift_minute, cronicle_shift_rows, cronicle_shift_timing


# ————— shift → schedule —————

def test_shift_maps_whole_hours_right_open():
    """"09:00 → 18:00" — hours 9…17: the boundary is open, the 18:00 run is not included."""
    assert cronicle_shift_timing([{'from': '09:00', 'to': '18:00'}]) == {
        'hours': [9, 10, 11, 12, 13, 14, 15, 16, 17], 'minutes': [0]}


def test_partial_hour_joins_only_by_its_start():
    """Shift "09:30 → 12:00": hour 9 starts before the shift and would fire earlier — out."""
    assert cronicle_shift_timing([{'from': '09:30', 'to': '12:00'}])['hours'] == [10, 11]


def test_shift_from_midnight():
    """Hour zero is an ordinary hour: "00:00 → 03:00" is hours 0, 1, 2."""
    assert cronicle_shift_timing([{'from': '00:00', 'to': '03:00'}])['hours'] == [0, 1, 2]


def test_overlapping_shifts_merge_into_one_hour_set():
    """Two shifts covered one hour twice — the run is still one: hours as a set."""
    assert cronicle_shift_timing([{'from': '09:00', 'to': '12:00'},
                                  {'from': '11:00', 'to': '14:00'}])['hours'] == \
        [9, 10, 11, 12, 13]


def test_two_shifts_day_and_night():
    """Several shifts fold into one enumeration of hours ascending."""
    assert cronicle_shift_timing([{'from': '22:00', 'to': '24:00'},
                                  {'from': '08:00', 'to': '09:00'}])['hours'] == [8, 22, 23]


def test_minute_goes_into_schedule_as_is():
    """The run minute is one for the whole enumeration, arrives in `minutes` as passed."""
    assert cronicle_shift_timing([{'from': '10:00', 'to': '11:00'}], minute=30) == \
        {'hours': [10], 'minutes': [30]}


def test_no_shifts_is_refusal_not_empty_timing():
    """An empty enumeration for Cronicle means "every minute" — it must not be passed."""
    for rows in ([], None, [{}]):
        with pytest.raises(ValueError, match='no shifts'):
            cronicle_shift_timing(rows)


def test_shift_shorter_than_hour_names_its_own_reason():
    """Shift "09:30 → 09:45" covers no hour start — a refusal about the length."""
    with pytest.raises(ValueError, match='shorter than an hour'):
        cronicle_shift_timing([{'from': '09:30', 'to': '09:45'}])


def test_broken_rows_are_skipped_valid_one_counts():
    """Garbage in rows (no field, no minutes, reverse order) — skipped; the valid one works."""
    assert cronicle_shift_timing([{'from': None, 'to': '10:00'},
                                  {'from': 'abc', 'to': '10:00'},
                                  {'from': '22:00', 'to': '02:00'},   # across midnight: stop <= start
                                  {'from': '10:00', 'to': '11:00'}])['hours'] == [10]


def test_garbage_only_rows_say_no_shifts():
    """If after rejecting rows not a single one remains — this is "no shifts", not "shorter than an hour"."""
    with pytest.raises(ValueError, match='no shifts'):
        cronicle_shift_timing([{'from': '22:00', 'to': '02:00'}, {'from': '9', 'to': '10'}])


# ————— schedule → shift —————

def test_hours_merge_into_single_shift():
    """Hours 9…17 read as one shift "09:00 → 18:00": the right boundary is the hour after."""
    assert cronicle_shift_rows({'hours': list(range(9, 18))}) == \
        [{'from': '09:00', 'to': '18:00'}]


def test_gap_splits_into_two_shifts():
    """A gap in hours — two shifts; the day ends with the mark `24:00`, not `00:00`."""
    assert cronicle_shift_rows({'hours': [0, 1, 22, 23]}) == \
        [{'from': '00:00', 'to': '02:00'}, {'from': '22:00', 'to': '24:00'}]


def test_full_day_is_one_shift_over_midnight():
    """All 24 hours — shift "00:00 → 24:00": the right edge of the day does not turn into zero."""
    assert cronicle_shift_rows({'hours': list(range(0, 24))}) == \
        [{'from': '00:00', 'to': '24:00'}]


def test_empty_timing_is_empty_not_a_full_day():
    """Empty enumeration — "every hour", not a day: nothing to show the ribbon, empty list."""
    assert cronicle_shift_rows({}) == []
    assert cronicle_shift_rows(None) == []
    assert cronicle_shift_rows({'hours': []}) == []
    assert cronicle_shift_rows({'hours': None}) == []


def test_hours_are_deduped_sorted_and_sanitized():
    """Repeats and garbage in the enumeration: digit strings accepted, a letter and hour 25 — not."""
    assert cronicle_shift_rows({'hours': ['10', 9, 9, ' x', 25]}) == \
        [{'from': '09:00', 'to': '11:00'}]


# ————— minute —————

def test_minute_first_of_the_list():
    """One minute — it is the one; several — the smallest; none — the start of the hour."""
    assert cronicle_shift_minute({'minutes': [30]}) == 30
    assert cronicle_shift_minute({'minutes': [45, 15]}) == 15
    assert cronicle_shift_minute({}) == 0
    assert cronicle_shift_minute(None) == 0


def test_minute_garbage_falls_back_to_hour_start():
    """Non-digits and values beyond the hour are thrown out — zero remains."""
    assert cronicle_shift_minute({'minutes': ['x', 120]}) == 0
    assert cronicle_shift_minute({'minutes': ['45']}) == 45


# ————— consistency of both ends —————

def test_round_trip_shifts_to_timing_to_shifts():
    """Shift → enumeration → shift must return the same ribbon the person set."""
    rows = [{'from': '09:00', 'to': '18:00'}, {'from': '22:00', 'to': '24:00'}]
    assert cronicle_shift_rows(cronicle_shift_timing(rows)) == rows


def test_round_trip_timing_keeps_hours_and_minute():
    """Reverse trip: an enumeration with minute 15 after the ribbon stays the same enumeration."""
    timing = {'hours': [2, 3], 'minutes': [15]}
    back = cronicle_shift_timing(cronicle_shift_rows(timing), minute=cronicle_shift_minute(timing))
    assert back == timing
