"""The project clock: the timezone from settings applied to UTC, naive values for DATETIME columns.

Search: current time in the project timezone setting, naive utc now, minutes from the start of the local day
Documentation: datetime_timezone

`datetime_now` reads the `timezone` setting through `setting_get`; the rest of the
module is the offset arithmetic behind it — parsing '+3' and 'UTC-2' into hours, the
local-day clock position schedules compare against, and the shift that shows a stored
UTC value in the zone a human expects.
"""
import re
from datetime import datetime, timedelta, timezone as py_timezone
from typing import Any

from clacoto_tools.setting_.setting_ import setting_get


async def datetime_now(
        user_id: int | None = None,
        node_id: int | None = None
) -> datetime:
    """
    The current time in the time zone from the `timezone` setting ('+3', 'UTC+3', '-2').

    Search: current time in the project timezone setting, now for a mysql datetime column, session timezone clock

    Returns a naive datetime — exactly in that form the value goes into MySQL DATETIME columns.
    Both sides of the comparison (the heartbeat record and the «is it stale» check) must
    take the time from here: datetime.now() in the container and NOW() in MySQL give the time of their
    own time zones, and when they diverge from it a session is either forever «alive» or instantly
    «dead».
    """
    offset = await setting_get('timezone', '+0', user_id, node_id)

    return datetime_offset_now(offset)


def datetime_utc_now() -> datetime:
    """
    The current UTC time as a naive datetime.

    Search: current utc time as a naive datetime, time for columns the browser shifts to its zone, naive utc now for new Date parsing

    For the columns that the frontend reads via `new Date(str + 'Z')` — it translates the value
    into the browser's zone itself. datetime.now() is not fit there: it will return
    the container's zone, matching UTC only by a coincidence of the image's settings.
    """
    return datetime.now(py_timezone.utc).replace(tzinfo=None)


def datetime_offset_now(offset: Any | None) -> datetime:
    """The current time shifted by an hourly offset of the form '+3' / 'UTC-2'; junk = UTC.

    Search: current time shifted by an hourly offset, now with a +3 offset from a setting, local clock from a numeric offset
    """
    return datetime_utc_now() + timedelta(hours=datetime_offset_hours(offset))


def datetime_offset_hours(offset: Any | None) -> int:
    """The hours from an offset of the form '+3' / 'UTC-2' / 3; junk and empty — zero.

    Search: parse an hourly offset from a +3 or UTC-2 string, offset in hours from a setting value, timezone offset to integer hours
    """
    match = re.search(r'([+-]?\d+)', str(offset or ''))

    return int(match.group(1)) if match else 0


def datetime_day_minutes(offset: Any | None = None) -> int:
    """The minutes from the start of the **local** day: 0 at midnight, 1439 at 23:59.

    Search: minutes from the start of the local day, clock position for schedule shifts, local midnight to 23:59 in minutes

    Args:
        offset: an hourly offset of the form '+3' / 'UTC-2' / 3; empty and junk — UTC.

    Returns:
        A number from 0 to 1439 — against it the schedules' shifts are checked.

    ⚠ **The counting method is one per project, and this is not a fuss.** Copies counted in two
    ways — `tm_hour * 60 + tm_min` from `time.gmtime` and whole seconds from the epoch,
    — and they agreed only while the offset was whole in hours. Once one copy lagged,
    one booking was raised by one clock and a neighbour by another; from the outside this
    looks like «the schedule does not work», and differently for different sites.

    ⚠ The offset is taken as a ready number or string, not from a setting: when there are
    many labels, the setting is read once and handed out — otherwise one query to the database
    would go for each label.
    """
    local = datetime_offset_now(offset)

    return local.hour * 60 + local.minute


def datetime_offset_apply(value: datetime | None, offset: Any | None) -> datetime | None:
    """
    The stored UTC time in the setting's time zone — for showing to a human.

    Search: stored utc time shown in the user timezone, shift created_at from the database by the offset, datetime with a timezone setting applied

    Needed where the time is not taken «now» but read from the database: `created_at` of traces,
    `started_at` of runs, journal marks. MySQL in the container lives by UTC, and
    without the shift a human sees a label hours before the event happened,
    — and he compares it with the clock on the wall.

    `None` is passed through as is: an empty column has no time that could
    be shifted, and substituting «now» instead of it would be a lie.
    """
    if value is None:
        return None

    return value + timedelta(hours=datetime_offset_hours(offset))


async def datetime_local(value: datetime | None,
                         user_id: int | None = None,
                         node_id: int | None = None) -> datetime | None:
    """
    The same as `datetime_offset_apply`, but the offset is taken from the setting itself.

    Search: value in the user timezone reading the setting itself, one-off utc to local display, datetime shifted by the timezone setting

    Handy for one-off displays; when there are many labels it is cheaper to read the setting
    once and call `datetime_offset_apply` — otherwise one query would go for each label.
    """
    return datetime_offset_apply(value, await setting_get('timezone', '+0', user_id, node_id))