"""Round: do the thing once every N seconds while the shift runs.

Search: do the thing once every N seconds, round loop until the shift ends, sleep until the boundary and work
Documentation: round_runner

A round is "wake up every N seconds and do the work until the shift ends".
Written by hand, it is always the same four lines: sleep measured down to the end
of the shift; work; a failure to the log; sleep again. Copies of those four lines
drift apart silently — one forgets the sleep ceiling, another the floor, another
catches too little in `except` — and they diverge not on the day of the edit, but
a month later, when the shift stalls.

## ⚠ A failed round does not end the shift

A shift runs for hours, and in that time a foreign service may restart or have a
maintenance window. So we catch **every** `Exception`, not an enumerated list:
dropping the shift on a random `KeyError` from parsing a foreign response costs
more than a silent round until the next tick.

⚠⚠ `asyncio.CancelledError` is **not** caught — it descends from
`BaseException`, not `Exception`. That is not an accident but the shutdown
condition: stopping a shift arrives precisely as task cancellation, and swallowing
it would leave the process running forever.

## ⚠ The deadline is monotonic, not wall-clock

The end of the shift is computed with `time.monotonic()`. A system time change or
an NTP correction would shift it by an arbitrary amount, backward included — and
the shift would either end instantly or never end. A ready deadline comes from
`round_deadline`; call it instead of adding `time.time()` by hand.

## What is here, and what is not

Only the skeleton is here. The "this unit was already visited" mark lives in
`round_slot.py` (shared memory, survives the shift) and `round_mem.py` (process
memory, does not survive); walking the units in one pass — `round_pass.py`; the
daily quota — `round_day.py`.

**There is no shift here on purpose.** A shift is "who runs and how often", that
is, a set of rounds of a concrete project plus its own household: one has three
rounds and `asyncio.gather`, another twenty-one plus a socket holder and awaiting
service tasks. They share exactly one call: `round_deadline`. Details —
`clacoto-tools/docs/tool/round_runner.md`.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable

from clacoto_tools.datetime_.datetime_ import datetime_offset_hours
from clacoto_tools.logging_.logging_ import logger_exception
from clacoto_tools.setting_.setting_ import setting_get

# The word in square brackets before every log line of a round. Its meaning is
# one: in the shared server log, where several installations write, you filter
# your own lines by it. Changed once per process — `round_prefix_set`.
ROUND_PREFIX = 'round'

# Name of the timezone setting. The same one `datetime_now` of the shared layer
# reads: two names for one question would drift apart, and there would be no way
# to explain why the questionnaire schedule and the time display live in different
# zones.
ROUND_TIMEZONE_SETTING = 'timezone'

# Floor of the sleep. ⚠ The remainder to the deadline can be a fraction of a
# second, and without a floor the loop would spin tight, burning the CPU on empty
# passes.
ROUND_SLEEP_MIN_SEC = 1.0


def round_prefix(name: str = '') -> str:
    """Log word: read it when no argument, set and return it when there is one.

    Search: prefix of the round metric names, where do the round counters live, name of the round

    Args:
        name: the new word. Empty — read only.

    Returns:
        The word rounds put in square brackets.
    """
    global ROUND_PREFIX

    if str(name or '').strip():
        ROUND_PREFIX = str(name).strip()

    return ROUND_PREFIX


def round_prefix_set(name: str) -> str:
    """Name the installation in the log: `[app]`, `[shop]`, `[site]`.

    Search: set the round name prefix, name this round process, override the round prefix at start

    Args:
        name: the word without brackets.

    Returns:
        The same word — handy to write in one line with a check.

    ⚠ **Called once per process**, best of all at the level of the module that
    all the project's rounds already import (for a project that is its own
    adapter over the layer). Tie the call to the entry point and you will have to
    repeat it in each one: the worker has its own, the web application its own, a
    one-off script a third — a forgotten one gives an anonymous `[round]` in the
    log exactly where the lines will be searched for.
    """
    return round_prefix(name)


def round_deadline(hold_sec: float) -> float:
    """Moment the shift ends for `round_loop`: monotonic clock plus the hold.

    Search: deadline of the current shift, end time of the shift round, until when the round may work

    Args:
        hold_sec: how many seconds the shift is held.

    Returns:
        A value on the `time.monotonic()` scale.

    ⚠ A one-line function kept for the one mistake it rules out:
    `time.time() + hold_sec` looks the same and works the same — until the first
    clock correction. A monotonic value must not be compared with a calendar one,
    and the difference is invisible: both are `float`, both "seconds".
    """
    return time.monotonic() + float(hold_sec)


async def round_loop(deadline: float, tick_sec: float, name: str,
                     body: Callable[[], Awaitable[None]]) -> None:
    """Runs `body` until `deadline` with tick `tick_sec`; a round failure goes to the log.

    Search: loop every N seconds until the deadline, wake up and do the work each tick, round cycle with a body callback

    Args:
        deadline: moment on `time.monotonic()` after which the round ends
            (`round_deadline`).
        tick_sec: pause between passes.
        name: round name for the log — the failure is searched by it.
        body: the work itself. Whatever it returns, we do not look at; exceptions
            are caught here.

    Sleep first, then work: the shift has just come up, and there is no point in
    starting something heavy in its first second — while a restart that happened
    during the work would repeat it immediately.

    ⚠ The sleep is clipped to the remainder of the deadline: a tick larger than
    the remainder would end the shift late, and the next one is queued behind it.
    """
    while time.monotonic() < deadline:
        left = max(ROUND_SLEEP_MIN_SEC, deadline - time.monotonic())
        await asyncio.sleep(min(float(tick_sec), left))

        try:
            await body()
        except Exception as e:
            # Not just the text: "'NoneType' object has no attribute 'get'"
            # without frames does not show who exactly returned the wrong thing.
            logger_exception(f'[{ROUND_PREFIX}] round {name}: {e}', exc=e)


async def round_offset_loop(deadline: float, tick_sec: float, name: str,
                            body: Callable[[int], Awaitable[None]],
                            setting: str = '') -> None:
    """Same, but `body` gets the hour offset — re-read by every round.

    Search: round loop with a spread by setting, stagger the wake up so pods do not align, round with a jitter offset

    Args:
        deadline: moment on `time.monotonic()` after which the round ends.
        tick_sec: pause between passes.
        name: round name for the log.
        body: the work; it gets the offset as a whole number of hours.
        setting: name of the timezone setting. Empty — `ROUND_TIMEZONE_SETTING`.

    ⚠ The offset is read **every round**, not once per shift: the setting is
    edited on the fly, and a memorised value would mean a schedule on the old
    timezone until the end of the shift — that is, for hours.

    ⚠ A failure to read the setting does not leak through here: it happens inside
    `body` at the call site and is caught by the general `except` of `round_loop`.
    """
    key = str(setting or ROUND_TIMEZONE_SETTING)

    async def _with_offset() -> None:
        await body(datetime_offset_hours(await setting_get(key, '+0')))

    await round_loop(deadline, tick_sec, name, _with_offset)