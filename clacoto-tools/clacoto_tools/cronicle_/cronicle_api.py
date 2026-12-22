"""Cronicle REST API: schedule, event switch and run history.

Search: cronicle scheduler api, see what is scheduled and switch an event off, cronicle run history
Documentation: cronicle

We already have a scheduler — it comes to us (`POST /cronjob`), but until now
we did not go to it: viewing what is scheduled and switching an event off was
possible only in its own panel, on another port and under another login. This
module closes the reverse side.

## Key

Cronicle admits by `X-API-Key`. The key is created in its panel (Admin → API
Keys) and put into `.env` as `CRONICLE_API_KEY`; the address is `CRONICLE_URL`,
by default the service name in the compose network.

⚠ The key travels as a **header**, not an address parameter: `?api_key=…`
settles in proxy logs and request history whole, a header does not.

⚠⚠ The key needs exactly one checkbox — **`edit_events`**, and only for the
switch. Verified against Cronicle sources (`lib/api/event.js`): `get_schedule`
and `get_history` check only a valid user (`requireValidUser`), they have no
privilege at all; `update_event` requires `edit_events`.

⚠ A "get_schedule" checkbox **does not exist** in Cronicle — looking for it in
the list is useless. A key without `edit_events` still reads the schedule
silently and correctly, but answers the switch with a refusal: it looks like a
broken button, not a missing privilege.

## What is not here

Deleting events. Creating is here (`cronicle_api_create`), but the installation's
schedule is a subject edited deliberately and rarely, and there is no reason to
delete in passing from someone else's panel: a spoiled schedule does not show up
quietly, it shows up as a run that did not happen.
"""

import datetime

import httpx

from clacoto_tools.config_.config_ import config_get

# Where to go. Service name in the compose network: outside, each installation
# has its own port; inside, it is always the same one.
CRONICLE_API_URL = 'http://cronicle:3012'

# Ceiling of one request. Cronicle answers from memory and fast; long waits
# here mean it is down — and the page must say so immediately.
CRONICLE_API_TIMEOUT = 8.0

# How many runs we pull from history at once. History is common to all events
# and sorted freshest first; a hundred covers a day of the installation with margin.
CRONICLE_API_HISTORY = 100


def cronicle_api_base() -> str:
    """Cronicle address: `CRONICLE_URL` from the environment or the service name.

    Search: cronicle address from the environment, where does the cronicle server live, cronicle url of the service
    """
    return str(config_get('CRONICLE_URL') or CRONICLE_API_URL).rstrip('/')


def cronicle_api_key() -> str:
    """API key from the environment; empty — no key and no reason to go.

    Search: cronicle api key from the environment, is there a key to go to cronicle, key presence before the first request
    """
    return str(config_get('CRONICLE_API_KEY') or '')


async def cronicle_api_schedule(limit: int = 100) -> list:
    """Schedule: scheduler events with their own switch state.

    Search: cronicle schedule events with enabled state, list of scheduler events, what does cronicle run

    Args:
        limit: how many events to return.

    Returns:
        list: events as Cronicle gives them — `id`, `title`, `enabled`,
        `timing`, `category`, `plugin`, `target`.

    Raises:
        RuntimeError: no key, Cronicle did not answer or answered with a refusal.
    """
    answer = await _cronicle_api_call('get', 'get_schedule', {'limit': limit})
    return list(answer.get('rows') or [])


async def cronicle_api_enable(event_id: str, enabled: bool) -> dict:
    """Switch an event on or off.

    Search: switch a cronicle event on or off, disable a scheduled job, enable an event in the scheduler

    Args:
        event_id: Cronicle event identifier.
        enabled: True — switch on, False — switch off.

    Returns:
        dict: Cronicle response without the service `code`.

    ⚠ A switched-off event stays in the schedule and does not run — this is a
    pause, not a deletion. The switch does not stop a run going right now.
    """
    return await _cronicle_api_call('post', 'update_event',
                                    {'id': str(event_id),
                                     'enabled': 1 if enabled else 0})


async def cronicle_api_timing(event_id: str, timing: dict) -> dict:
    """Rewrite an event's schedule — when it should run.

    Search: rewrite an event schedule in cronicle, change when a job runs, set the timing of a cronicle event

    Args:
        event_id: Cronicle event identifier.
        timing: scheduler dictionary, `{'hours': [2], 'minutes': [0]}`.
            A key omitted or empty — "any value", that is, a wildcard.

    Returns:
        dict: Cronicle response without the service `code`.

    Raises:
        ValueError: the schedule is empty. See ⚠⚠ below — this is not nitpicking.

    ⚠⚠ **An empty `timing` means "every minute", not "never".** In Cronicle an
    omitted field reads as a wildcard, and `{}` is the schedule "every minute,
    around the clock". Were we to pass it silently, an event a person wanted to
    stop would run sixty times an hour. So empty here is a refusal, and an
    event is stopped with the **switch** (`cronicle_api_enable`).

    ⚠ The API key must have the `edit_events` privilege: without it Cronicle
    answers `update_event` with a refusal, while still reading the schedule
    silently and correctly — that is, the page looks working right up to the
    first save.

    ⚠ Fields not named here, the event keeps as they were: `update_event`
    edits what is passed, it does not replace the whole record.
    """
    if not timing or not any((timing or {}).values()):
        raise ValueError('Cronicle reads an empty schedule as "every minute", '
                         'not "never": an event is stopped with the switch, '
                         'not by clearing the schedule')

    return await _cronicle_api_call('post', 'update_event',
                                    {'id': str(event_id), 'timing': timing})


async def cronicle_api_create(title: str, params: dict, timing: dict,
                              like: dict = None, **extra) -> str:
    """Create an event in the schedule; return its identifier.

    Search: create a cronicle event, new scheduled job with params and timing, add an event to the schedule

    Args:
        title: event name — it is searched by it in the feed and in history.
        params: plugin settings (for `urlplug` — `method`, `url`, `headers`,
            `data`, `timeout`, `success_match`).
        timing: when to run, as a Cronicle dictionary: `{'hours': [2],
            'minutes': [0]}` — every day at 02:00 UTC.
        like: sample event (from `cronicle_api_schedule`) whose `category`,
            `plugin`, `target` are taken. Empty — they must be given in `extra`.
        extra: other event fields — `timeout`, `catch_up`, `retries`,
            `max_children`, `notes`, `enabled`.

    Returns:
        str: identifier of the created event.

    Raises:
        RuntimeError: Cronicle refused — the refusal text inside.

    ## ⚠⚠ Create from a SAMPLE of a neighboring event, not from memory

    `category`, `plugin` and `target` are identifiers of the **specific
    installation**: the category is created in its panel, the target ("allgrp",
    "main") depends on how its cluster is assembled. Guessed values Cronicle
    accepts silently, and the event never runs once — and this is learned from
    work that did not happen, not from a refusal.

    So `like` is the normal way, not a convenience:

    ```python
    rows = await cronicle_api_schedule()
    like = next(e for e in rows if e['title'] == 'neighbor_in_installation')
    await cronicle_api_create('my_event', params, {'hours': [2]}, like=like)
    ```

    ⚠ The key needs the `create_events` privilege — separate from `edit_events`,
    which the switch gets by with. The refusal arrives as Cronicle text, not an
    httpx exception.

    ⚠ `enabled` defaults to **on**: an event is created so that it runs.
    Need a pause — pass `enabled=0` and switch it on by hand later.
    """
    sample = like or {}
    body = {
        'title': str(title),
        'enabled': 1,
        'category': sample.get('category') or 'general',
        'plugin': sample.get('plugin') or 'urlplug',
        'target': sample.get('target') or 'allgrp',
        'timing': dict(timing or {}),
        'params': dict(params or {}),
        **extra,
    }

    answer = await _cronicle_api_call('post', 'create_event', body)
    return str(answer.get('id') or '')


async def cronicle_api_history(limit: int = CRONICLE_API_HISTORY) -> list:
    """Completed runs, freshest on top.

    Search: cronicle completed runs, run history freshest first, did the job run and with what result

    Args:
        limit: how many runs to return.

    Returns:
        list: runs — `id`, `event`, `event_title`, `code` (0 — success),
        `time_start`, `elapsed`, `description`.
    """
    answer = await _cronicle_api_call('get', 'get_history', {'limit': limit})
    return list(answer.get('rows') or [])


def cronicle_api_last_ok_today(history: list, offset_minutes: int = 0) -> dict:
    """Last successful run **today** per event.

    Search: last successful run of each event today, did the job pass today, which events succeeded today

    Args:
        history: what `cronicle_api_history` returned.
        offset_minutes: display timezone shift relative to UTC — the same one
            the installation shows time to people with (the `timezone` setting).

    Returns:
        dict: `event_id` → run. An event without a successful run today is
        absent from the answer entirely.

    ⚠⚠ "Today" is counted in the display timezone, not UTC. An installation
    with timezone +3 at midnight UTC has already been living the next day for
    three hours: the verdict "no runs today" would diverge from what a person
    sees on the screen.

    ⚠ Runs arrive freshest on top, so the first found one is the last;
    re-sorting is unnecessary.
    """
    shift = datetime.timedelta(minutes=offset_minutes)
    today = (datetime.datetime.now(datetime.timezone.utc) + shift).date()

    out = {}
    for row in history:
        event = str(row.get('event') or '')
        if not event or event in out or int(row.get('code') or 0) != 0:
            continue
        started = row.get('time_start')
        if not started:
            continue
        when = (datetime.datetime.fromtimestamp(float(started),
                                                datetime.timezone.utc) + shift)
        if when.date() == today:
            out[event] = row
    return out


def _cronicle_api_port_hint() -> str:
    """Port hint when the connection did not come up — or empty.

    ⚠⚠ The most likely cause of failure, and it is not obvious: `CRONICLE_URL`
    was given the port **published outside**, not the internal-network one.
    Outside, the installation has its own (`3013`, so as not to argue with the
    tunnel to prod); inside the compose network the container always listens on
    `3012`. The "ConnectError" message is silent about this, and people start
    looking for a fallen scheduler, while it is alive.
    """
    base = cronicle_api_base()
    if base == CRONICLE_API_URL or ':3012' in base:
        return ''
    return (f' Check the port: inside the compose network Cronicle listens on 3012,'
            f' while the externally published port does not answer from inside.'
            f' Remove CRONICLE_URL — the default {CRONICLE_API_URL} is correct.')


async def _cronicle_api_call(method: str, path: str, payload: dict) -> dict:
    """One request to Cronicle; refusal — an exception with its own text.

    ⚠ Cronicle answers **200 even on refusal**: the trouble lies in the body,
    in the `code` field (zero — success) and `description`. Checking by HTTP
    status would let "no key" pass as a successful empty answer.

    ⚠⚠ `code` can be both a number and a string — see the parsing below.
    """
    key = cronicle_api_key()
    if not key:
        raise RuntimeError('Cronicle key is not set: add CRONICLE_API_KEY '
                           'to .env (create it in the Cronicle panel, Admin → API Keys)')

    url = f'{cronicle_api_base()}/api/app/{path}/v1'
    headers = {'X-API-Key': key}
    try:
        async with httpx.AsyncClient(timeout=CRONICLE_API_TIMEOUT) as http:
            if method == 'get':
                answer = await http.get(url, params=payload, headers=headers)
            else:
                answer = await http.post(url, json=payload, headers=headers)
    except httpx.HTTPError as err:
        raise RuntimeError(f'Cronicle unreachable ({cronicle_api_base()}): '
                           f'{type(err).__name__}.{_cronicle_api_port_hint()}') from err

    try:
        body = answer.json()
    except ValueError:
        raise RuntimeError(f'Cronicle replied with non-JSON ({answer.status_code})')

    # ⚠⚠ The refusal code can be a STRING: `session` — no key, `api` — missing
    # parameter, `format` — body not parsed. Comparing via `int()` crashed on
    # them with `ValueError: invalid literal for int()` — that is, instead of
    # "Cronicle said what is missing" the caller got a response-parsing failure
    # and went looking for it in their own code. Success is zero or its
    # absence, everything else is a refusal.
    code = body.get('code')
    if code not in (0, '0', None, ''):
        raise RuntimeError(f"Cronicle refused ({code}): "
                           f"{body.get('description') or 'no explanation'}")

    body.pop('code', None)
    return body
