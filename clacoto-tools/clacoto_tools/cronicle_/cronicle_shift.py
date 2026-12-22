"""Day shifts ↔ Cronicle schedule: the same thing said in two languages.

Search: day shifts to cronicle schedule, nine to six written as cron enumerations, shift ribbon and scheduler agreement
Documentation: cronicle

A person sets the schedule in **shifts** — "from nine to six", a ribbon on the
day scale. Cronicle stores it as an **enumeration** —
`{'hours': [9, 10, …], 'minutes': [0]}`. Both records are about the same thing,
and the translation between them must be one for both ends: were reading to
diverge from writing, the ribbon would show not what the scheduler executes,
and this would be learned not from a refusal but from a run that happened at
the wrong time.

## ⚠⚠ The step is an hour, and it is not our choice

Cronicle multiplies `hours` by `minutes`: `{'hours': [9, 10], 'minutes': [0, 30]}`
is four runs, not two. So the shift "09:30 → 11:00" cannot be written as an
enumeration — the minutes are the same for all hours. Therefore shifts here
land on **whole hours**, and the run minute is one for the whole schedule.

A half-hour shift is not discarded but honestly rounded inward: an hour enters
the schedule **only if its start falls inside the shift**. The reason is not
convenience but that the run happens at the start of the hour: hour 9 with the
shift "09:30 → 12:00" would fire at 09:00, that is, before its start.

## ⚠ The shift boundary is right-open

`from 09:00 to 18:00` means hours 9…17, not 9…18. This is the same rule the
profile shifts live by (`from <= minute < to`), and a second one here would be
a divergence out of nowhere: a person sees one ribbon and expects one behavior
from it.

## ⚠⚠ There are no empty shifts — there is a switched-off event

An empty `timing` in Cronicle means **"every minute"**, not "never". So empty
shifts do not reach here: there is nothing to translate them with, and such a
thing must be quenched with the event switch. The check stands with the caller,
and here it is a refusal, because a silent `{}` would mean running the browser
sixty times an hour.
"""

# The minute at which the run happens within the hour. ⚠ One for the whole
# schedule: Cronicle's `minutes` multiply with `hours`, and a second minute
# would double the number of runs in all shifts at once.
CRONICLE_SHIFT_MINUTE = 0

# How many minutes in a day and in an hour — so as not to count in one's head on the spot.
CRONICLE_SHIFT_DAY = 24 * 60
CRONICLE_SHIFT_HOUR = 60


def cronicle_shift_timing(rows: list, minute: int = CRONICLE_SHIFT_MINUTE) -> dict:
    """Shifts → Cronicle schedule.

    Search: shifts to cronicle schedule, convert working hours into run minutes, encode a day shift for the scheduler

    Args:
        rows: shifts of the form `[{'from': '09:00', 'to': '18:00'}, …]`.
        minute: at which minute of the hour to run.

    Returns:
        dict: `{'hours': [...], 'minutes': [minute]}` — hours ascending,
        without repeats.

    Raises:
        ValueError: no shifts, or not a single hour fell into them. An empty
            `timing` for Cronicle means "every minute", and it cannot be
            passed silently.

    ⚠ Overlapping shifts merge on their own: hours lie as a set, and one hour
    does not become two runs because two shifts covered it.
    """
    hours = set()
    # ⚠ We count **parsed** shifts separately from hours: "no shifts given" and
    # "shifts given, but no hour starts inside them" are different troubles,
    # and to a person with the ribbon in hand they look different. One refusal
    # for both cases would send them looking for a missing shift they see on
    # the screen.
    said = 0

    for row in rows or []:
        start = _minutes(row.get('from'))
        stop = _minutes(row.get('to'))

        if start is None or stop is None or stop <= start:
            continue

        said += 1

        for hour in range(0, 24):
            if start <= hour * CRONICLE_SHIFT_HOUR < stop:
                hours.add(hour)

    if not hours and said:
        raise ValueError('the shift is shorter than an hour and covers no hour '
                         'start: the run happens at the start of the hour, and '
                         'such a shift gets nothing — stretch it to a whole hour')

    if not hours:
        raise ValueError('no shifts: Cronicle reads an empty schedule as '
                         '"every minute", not "never" — such an event is '
                         'switched off, not cleared')

    return {'hours': sorted(hours), 'minutes': [int(minute)]}


def cronicle_shift_rows(timing: dict) -> list:
    """Cronicle schedule → shifts for the ribbon.

    Search: cronicle schedule to shifts for the ribbon, decode run minutes into hours, what hours does this event work

    Args:
        timing: `{'hours': [...], 'minutes': [...]}` as Cronicle gives it.

    Returns:
        list: shifts `[{'from': '09:00', 'to': '18:00'}, …]`, ascending.
        Empty — the schedule is not expressible as shifts (see ⚠ below).

    ⚠⚠ An empty or hour-less `timing` is returned as an **empty list**, not a
    shift over the whole day. In Cronicle this is "every hour" (and when empty
    — every minute too), and drawing it as a shift would show a person a
    schedule they did not set — and the next ribbon save would cement it.

    ⚠ Adjacent hours merge into one shift: 9…17 reads as "09:00 → 18:00", that
    is, exactly as it was set. Without merging the ribbon would show nine
    shifts where a person drew one.
    """
    hours = sorted({int(one) for one in (timing or {}).get('hours') or []
                    if str(one).strip().isdigit() and 0 <= int(one) <= 23})

    if not hours:
        return []

    rows = []
    start = previous = hours[0]

    for hour in hours[1:]:
        if hour == previous + 1:
            previous = hour
            continue
        rows.append(_row(start, previous))
        start = previous = hour

    rows.append(_row(start, previous))

    return rows


def cronicle_shift_minute(timing: dict) -> int:
    """At which minute of the hour the run stands. No enumeration — zero, the start of the hour.

    Search: minute of the hour a cronicle run stands on, at what minute the event fires, enumeration minute part
    """
    minutes = [int(one) for one in (timing or {}).get('minutes') or []
               if str(one).strip().isdigit() and 0 <= int(one) <= 59]

    return min(minutes) if minutes else CRONICLE_SHIFT_MINUTE


def _row(first: int, last: int) -> dict:
    """Hour span → shift. ⚠ The right boundary is the start of the hour
    **after** the last: hours 9…17 are "09:00 → 18:00", the boundary is open."""
    return {'from': _text(first * CRONICLE_SHIFT_HOUR),
            'to': _text(min((last + 1) * CRONICLE_SHIFT_HOUR,
                            CRONICLE_SHIFT_DAY))}


def _text(minutes: int) -> str:
    """Minutes of the day → `HH:MM`. ⚠ `24:00` stays itself: it is the end of
    the day, while `00:00` on the right boundary would read as a zero-length shift."""
    return f'{minutes // 60:02d}:{minutes % 60:02d}'


def _minutes(text) -> int:
    """`HH:MM` → minutes of the day. Not parsed — `None`, the caller decides."""
    said = str(text or '').strip()

    if ':' not in said:
        return None

    hour, _, minute = said.partition(':')

    if not hour.strip().isdigit() or not minute.strip().isdigit():
        return None

    got = int(hour) * CRONICLE_SHIFT_HOUR + int(minute)

    return got if 0 <= got <= CRONICLE_SHIFT_DAY else None
