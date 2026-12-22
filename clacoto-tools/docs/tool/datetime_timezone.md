# The project clock — one timezone for the code, the database and the schedule

> The container's clock, MySQL's `NOW()` and the browser's zone are three different
> times; the project's own timezone is stored in the `timezone` setting, and this module
> is the single door through which the code takes "now" and "shown" time.

Search: current time in the project timezone setting, naive datetime for mysql columns, minutes from the start of the local day, show stored utc time in the user zone

## 1. Purpose

`datetime_.py` answers two questions: "what time is it for this project right now" and
"how to show a stored timestamp to a human". `datetime_now` returns the moment in the
zone from the `timezone` setting as a naive value — the shape a MySQL `DATETIME` column
wants; `datetime_utc_now` returns naive UTC for columns the frontend shifts to the
browser zone itself.

## 2. How to run

```python
from clacoto_tools.datetime_.datetime_ import datetime_now, datetime_utc_now, datetime_offset_apply

now = await datetime_now(user_id=7)          # the project zone, for a DATETIME column
stamp = datetime_utc_now()                   # naive UTC, for `new Date(str + 'Z')`
shown = datetime_offset_apply(row['created_at'], '+3')   # stored UTC for a human
```

## 3. How it works

`datetime_now` reads the `timezone` setting through `setting_get` and hands the value to
`datetime_offset_now`, which shifts `datetime_utc_now` by the hours `datetime_offset_hours`
cuts out of the string: '+3', 'UTC+2', bare `3` all parse; junk and empty mean UTC.
`datetime_day_minutes` turns the same shift into minutes from local midnight (0–1439) —
the number schedule shifts are compared against. `datetime_offset_apply` shifts a stored
UTC value by the offset passed to it, and `datetime_local` does the same while reading the
offset (and user/node scopes) from the `timezone` setting itself.

## 4. Known problems

1. **Both sides of a comparison must use the same door.** A heartbeat row written from
   `datetime_now()` and a staleness check done with MySQL `NOW()` disagree by the zone
   difference, and the session reads either forever alive or instantly dead.
2. **The values are naive.** No `tzinfo` travels with them; the zone lives only in the
   setting, so a value handed to a foreign consumer carries no clue where it was cut.
3. **A half-hour offset is lost.** `datetime_offset_hours` returns whole hours — a zone
   like '+5:30' shifts by five.
4. **The local-day minutes are one agreed counting method.** Computing the same position
   from epoch seconds instead gives a different number the moment a half-hour offset
   shows up, and then the schedule fires at different times for different sites.
5. **Schedules should not read the setting per unit.** `datetime_day_minutes` takes the
   offset as an argument on purpose; reading it once per round and passing it down keeps
   the database out of the loop.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          63f9289c
datetime      c385e431
-->
