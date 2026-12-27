"""Job schedules: parse `every 5 min`, `every 2 h`, `daily 05:00` and find the next start.

Search: job schedule parser, every N minutes schedule, daily time schedule, next scheduled run,
missed schedule start once.

Documentation: token_api

A missing or empty schedule means the job runs only on request. A scheduled job stores its next
due time as epoch seconds; when the service wakes after many missed slots, the tick runs the job
once and advances to the next occurrence strictly after now, so a missed start is made up once.
"""
import math
import re
import time
from datetime import datetime, timedelta

JOB_SCHEDULE_MAX_MIN = 1440
JOB_SCHEDULE_MAX_HOURS = 24
_JOB_SCHEDULE_EVERY = re.compile(r'^every\s+(\d+)\s+(min|h)$')
_JOB_SCHEDULE_DAILY = re.compile(r'^daily\s+(\d{1,2}):(\d{1,2})$')


def job_schedule_parse(schedule) -> dict | None:
    """Parse one schedule into a dict; None for empty (only on request).

    Search: parse job schedule, validate every min daily schedule.

    Returns:
        None for empty; otherwise `{kind, text, seconds}` for `every` or
        `{kind, text, hour, minute}` for `daily`.

    Raises:
        ValueError: the schedule is not one of the accepted forms or is out of range.
    """
    if schedule is None or schedule == '':
        return None
    if not isinstance(schedule, str):
        raise _JobScheduleError('schedule must be text')
    text = ' '.join(schedule.strip().split())
    if not text:
        return None
    match = _JOB_SCHEDULE_EVERY.match(text)
    if match:
        number = int(match.group(1))
        unit = match.group(2)
        if unit == 'min':
            if not 1 <= number <= JOB_SCHEDULE_MAX_MIN:
                raise _JobScheduleError(
                    f'schedule every {number} min must be between 1 and {JOB_SCHEDULE_MAX_MIN}')
            seconds = number * 60
        else:
            if not 1 <= number <= JOB_SCHEDULE_MAX_HOURS:
                raise _JobScheduleError(
                    f'schedule every {number} h must be between 1 and {JOB_SCHEDULE_MAX_HOURS}')
            seconds = number * 3600
        return {'kind': 'every', 'text': f'every {number} {unit}', 'seconds': seconds}
    match = _JOB_SCHEDULE_DAILY.match(text)
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2))
        if not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise _JobScheduleError('schedule daily time must be HH:MM between 00:00 and 23:59')
        return {'kind': 'daily', 'text': f'daily {hour:02d}:{minute:02d}',
                'hour': hour, 'minute': minute}
    raise _JobScheduleError(
        'schedule must be "every N min", "every N h" or "daily HH:MM", or empty')


def job_schedule_next(schedule, after: float) -> float | None:
    """The first scheduled start strictly after `after`; None when the job has no schedule.

    Search: next job run time, when the schedule next fires.
    """
    parsed = job_schedule_parse(schedule)
    if parsed is None:
        return None
    if parsed['kind'] == 'every':
        return float(after) + float(parsed['seconds'])
    return _job_schedule_daily_next(parsed['hour'], parsed['minute'], float(after))


def job_schedule_after_due(schedule, due: float, now: float) -> float | None:
    """The next start strictly after `now` given a due time at or before now (missed once).

    Search: advance job schedule past missed starts, skip missed job slots.

    For an interval schedule the next start stays on the original grid (due + k interval); all
    missed slots collapse into the one run already being made up. A daily schedule moves to the
    next local day/time after now.
    """
    parsed = job_schedule_parse(schedule)
    if parsed is None:
        return None
    if parsed['kind'] == 'every':
        interval = float(parsed['seconds'])
        steps = math.floor((float(now) - float(due)) / interval) + 1
        if steps < 1:
            steps = 1
        return float(due) + steps * interval
    return _job_schedule_daily_next(parsed['hour'], parsed['minute'], float(now))


def job_schedule_now() -> float:
    """The wall clock for a scheduler; kept in one place for tests to patch.

    Search: job scheduler clock, current time for job schedule.
    """
    return time.time()


class _JobScheduleError(ValueError):
    """A private schedule error: parsing turns it into a field reason."""


def _job_schedule_daily_next(hour: int, minute: int, after: float) -> float:
    """The next local wall-clock `hour:minute` strictly after the epoch `after`."""
    current = datetime.fromtimestamp(float(after))
    target = current.replace(hour=int(hour), minute=int(minute), second=0, microsecond=0)
    if target <= current:
        target = target + timedelta(days=1)
    return target.timestamp()
