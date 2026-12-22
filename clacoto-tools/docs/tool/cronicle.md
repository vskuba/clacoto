# Cronicle — schedule, event switch, run history, log retention, and shift conversion

> Read and switch Cronicle events through its API, clean old log archives, and translate human day shifts into Cronicle timing.

Search: cronicle api schedule and switch event, cronicle run history, cronicle log archive retention, day shift to cronicle timing, cronicle event disable

<!-- pattern_lint: allow name — the cronicle page is an established short name; the readme index is maintained by another card -->

## 1. What it is for

`cronicle_api` reads the schedule and run history and can switch an event or change its timing.
`cronicle_log` prunes rotated log archives while keeping the newest days and reports the size of
the job-data directory. `cronicle_shift` converts a day shift into Cronicle's hour and minute
enumeration, and reads a timing back into rows.

The API key is `CRONICLE_API_KEY`; the base URL is `CRONICLE_URL`. The key travels in the
`X-API-Key` header. Reading the schedule needs a valid user; switching an event needs the
`edit_events` privilege.

## 2. How to call

```python
from clacoto_tools.cronicle_.cronicle_api import cronicle_api_schedule, cronicle_api_enable, cronicle_api_history
from clacoto_tools.cronicle_.cronicle_log import cronicle_log_prune, cronicle_log_sizes
from clacoto_tools.cronicle_.cronicle_shift import cronicle_shift_timing

schedule = await cronicle_api_schedule(limit=100)
await cronicle_api_enable('event-id', False)
history = await cronicle_api_history(limit=50)
```

The API calls are async; run them inside an async function. `cronicle_shift_timing(rows, minute)`
returns the Cronicle timing for a list of shift rows and one run minute. `cronicle_log_prune(keep_days,
base_dir)` removes older archives; `cronicle_log_sizes` reports the current size of archives and run
history.

## 3. Worked example

Check whether an event is enabled, then switch it off:

```python
from clacoto_tools.cronicle_.cronicle_api import cronicle_api_schedule, cronicle_api_enable

for row in await cronicle_api_schedule(limit=100):
    if row['id'] == 'event-id':
        await cronicle_api_enable(row['id'], False)
```

A shift is written on whole hours. A half-hour shift is rounded inward: an hour enters the
schedule only when its start lies inside the shift. The boundary is right-open, so `09:00` to
`18:00` means hours 9 through 17.

## 4. Known problems

- An empty timing means "every minute" in Cronicle, not "never". To stop an event, switch it off;
  do not pass an empty timing.
- A key without `edit_events` reads the schedule but fails the switch with a refusal that looks
  like a broken button.
- Cronicle multiplies hours by minutes. A shift with different minutes per hour cannot be
  represented; the helper uses one minute for the whole schedule and rounds hours inward.
- The log directory is caller-supplied. A project that mounts Cronicle elsewhere must pass its
  own base directory.
- The job-data directory is not cleaned here; Cronicle's own maintenance owns it.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9b1e0a94
cronicle_api  d44ac398  unverified
cronicle_log  46e665bc  unverified
cronicle_shift a8251434  unverified
-->
