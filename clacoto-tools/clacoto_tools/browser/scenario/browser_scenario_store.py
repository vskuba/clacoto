"""The scenarios' storage and their run from the project's side: find, save, execute.

Search: store browser scenario, save scenario, find scenario, run scenario, scenario journal, scenario film path.

The container (`browser_scenario_run`) does not store scenarios and does not write the journal — it
answers with a trace to whoever asked. Storing, the journal, and the status
label are this module's work: a second consumer of the database would have given the container coupling where
it deliberately has none — a fallen database must not drop live sessions.

Here too are the value layers on a run: the site's variables below, the scenario's own
values on top, what was passed at launch above all. The more specific wins; empty
passed values do not erase the saved ones.
"""

import json
import pathlib
import re
import time

from clacoto.browser.scenario.browser_scenario import (BROWSER_SCENARIO_PACE_MAX_MS,
                                       BROWSER_SCENARIO_PACE_MIN_MS,
                                       BrowserScenario,
                                       browser_scenario_variables_used)
from clacoto.browser.browser_upstream import (browser_upstream_request,
                                       BROWSER_UPSTREAM_SCENARIO_TIMEOUT)
from clacoto.browser.browser_site_variable import browser_site_variable_values
from clacoto.image_.image_film import image_film_gif
from clacoto.image_.image_uri import image_uri_bytes
from clacoto.logging_.logging_ import logger_info
from clacoto.mysql_.mysql_ import mysql_get_db_async
from clacoto.config_.config_root import config_root_project_root

# How long a found scenario lives in the process's memory: the executor calls it for
# every card, and a scenario edit is a rarity. After a save the cache is thrown
# out right away anyway, the TTL is only insurance for an edit made past the module.
BROWSER_SCENARIO_CACHE_TTL_SEC = 600.0

# Found scenarios: name → (row, moment of finding). The name is unique in the table,
# which is why one key suffices.
_CACHE: dict[str, tuple] = {}


async def browser_scenario_save(name: str, steps: list, site_id: int = 0, goal: str = '',
                                start_url: str = '', variables: dict | None = None,
                                status: str = 'draft', scenario_id: int = 0,
                                pace_min_ms: int | None = None,
                                pace_max_ms: int | None = None,
                                device: str = 'any') -> int:
    """To start over or rewrite a scenario; returns its number.

    Search: start over or rewrite a scenario return number, save a scenario, upsert a scenario

    The steps pass the container's schema check here, on saving: an error is better
    seen now, not in the first run. There are no secrets in `variables` — the values
    by default travel into the journal open; secrets live at the site
    (`browser_site_variable`).

    `pace_min_ms`/`pace_max_ms` — the pace: a pause before each step, random within
    these bounds (`browser_scenario_pace`). `None` — to leave as the existing
    one has it and take the layer's default for a new one.

    `device` — for which layout the steps are written (`BROWSER_SCENARIO_DEVICES`).
    ⚠ It does not steer the run: the container will execute what it is given, in whatever
    window. The field answers the question "whom to give this scenario to", and asks
    it the one who picks the scenario for the job.

    ⚠ Inverted bounds are straightened silently: that is a typo in a form, not
    a reason not to let a person save a scenario.

    Raises:
        ValueError: the steps did not pass the schema, the name is taken by another scenario, or the status
            is not owed to it.
    """
    scenario = _scenario_check(name, goal, steps, device)
    pace = _pace_values(pace_min_ms, pace_max_ms)
    async with mysql_get_db_async() as db:
        if scenario_id:
            await db.execute('SELECT id FROM browser_scenario WHERE id = %s', (int(scenario_id),))
            if not await db.fetchone():
                raise KeyError('scenario not found')
            await db.execute(
                'UPDATE browser_scenario'
                '   SET site_id = %s, name = %s, goal = %s, start_url = %s,'
                '       steps = %s, variables = %s, status = %s,'
                '       pace_min_ms = %s, pace_max_ms = %s, device = %s'
                ' WHERE id = %s',
                (site_id or None, name, goal, start_url,
                 json.dumps([s.model_dump() for s in scenario.steps], ensure_ascii=False),
                 json.dumps(variables or {}, ensure_ascii=False), status,
                 pace[0], pace[1], scenario.device, int(scenario_id)))

            browser_scenario_forget(name)

            return int(scenario_id)

        await db.execute(
            'SELECT 1 FROM browser_scenario WHERE name = %s LIMIT 1', (name,))
        if await db.fetchone():
            raise ValueError(f'a scenario named "{name}" already exists')
        await db.execute(
            'INSERT INTO browser_scenario (site_id, name, goal, start_url, steps,'
            '  variables, status, pace_min_ms, pace_max_ms, device) '
            'VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)',
            (site_id or None, name, goal, start_url,
             json.dumps([s.model_dump() for s in scenario.steps], ensure_ascii=False),
             json.dumps(variables or {}, ensure_ascii=False), status,
             pace[0], pace[1], scenario.device))
        browser_scenario_forget(name)

        return int(db.lastrowid)


async def browser_scenario_list(site_id: int = 0) -> list:
    """The site's scenarios, fresh ones on top; an empty site — all.

    Search: site scenarios fresh on top, list scenarios of a site, show saved scenarios

    The steps and values come back parsed: the page edits them as an array and
    a dict, not as a JSON string, and the executor reads the same.
    """
    where, params = ('WHERE site_id = %s', [int(site_id)]) if site_id else ('', [])

    async with mysql_get_db_async() as db:
        await db.execute(
            'SELECT id, site_id, name, goal, start_url, status, steps, variables,'
            '       pace_min_ms, pace_max_ms, device, created_at, updated_at '
            f'FROM browser_scenario {where} ORDER BY id DESC', params)
        rows = await db.fetchall() or []

    items = []
    for row in rows:
        row = dict(row)
        for column in ('steps', 'variables'):
            row[column] = _json_load(row.get(column), [] if column == 'steps' else {})
        items.append(row)

    return items


async def browser_scenario_get(scenario_id: int) -> dict:
    """The scenario whole — the steps and the variable names it expects.

    Search: scenario whole steps and variable names, get a scenario by id, read a saved scenario

    Raises:
        KeyError: there is no scenario with such number — otherwise editing a nonexistent
            one would silently do nothing.
    """
    async with mysql_get_db_async() as db:
        await db.execute('SELECT * FROM browser_scenario WHERE id = %s', (int(scenario_id),))
        row = await db.fetchone()

    return _scenario_loaded(row)


async def browser_scenario_find(site_id: int, name: str) -> dict:
    """The site's scenario by name — the thing a card is tied to the handling by.

    Search: site scenario by name, find a scenario by name, look up a scenario

    By name, not by number: a card remembers the name, as it remembers the site's address — and by
    it the scenario is called too from tasks and schedule. A foreign site — same as
    there being no such: a scenario belongs to its own site.

    Raises:
        KeyError: there is no scenario with such name.
    """
    key = str(name or '')
    hit = _CACHE.get(key)
    if hit is None or time.monotonic() - hit[1] >= BROWSER_SCENARIO_CACHE_TTL_SEC:
        async with mysql_get_db_async() as db:
            await db.execute('SELECT * FROM browser_scenario WHERE name = %s', (key,))
            hit = (await db.fetchone(), time.monotonic())
        _CACHE[key] = hit

    row = dict(hit[0]) if hit[0] else {}
    if not row:
        raise KeyError('scenario not found')
    if int(row.get('site_id') or 0) != int(site_id):
        raise KeyError(f'the scenario "{name}" belongs to another site')

    return _scenario_loaded(row)


def browser_scenario_forget(name: str = '') -> None:
    """To forget the cache of found scenarios: the whole — without a name, one — by name.

    Search: forget the cache of found scenarios, clear scenario cache, invalidate scenario lookups
    """
    if name:
        _CACHE.pop(str(name), None)
    else:
        _CACHE.clear()


async def browser_scenario_remove(scenario_id: int) -> None:
    """To delete a scenario together with its journal (cascade by the foreign key).

    Search: delete a scenario with its journal cascade, remove a scenario, delete scenario and runs
    """
    async with mysql_get_db_async() as db:
        await db.execute('SELECT name FROM browser_scenario WHERE id = %s', (int(scenario_id),))
        row = await db.fetchone()
        if row:
            await db.execute('DELETE FROM browser_scenario WHERE id = %s', (int(scenario_id),))
            browser_scenario_forget(row['name'])


async def browser_scenario_runs(scenario_id: int = 0, limit: int = 50,
                                offset: int = 0, site_id: int = 0,
                                with_film: bool = False) -> list:
    """The journal of runs, fresh ones on top: status, step, error, trace, film.

    Search: journal of runs fresh on top, list scenario runs, run history of a scenario

    Args:
        scenario_id: whose runs; zero — of all scenarios.
        limit, offset: the sampling window.
        site_id: only this site's scenarios; zero — any.
        with_film: only the runs with a film — that is, works whole.

    ⚠⚠ `with_film` selects IN THE QUERY, and that is no optimization. A long scenario
    is run a step per trip, and a record for EVERY step lands in the journal:
    seventy-one per an order's card. A caller that took the last "limit × 8"
    records and filtered them at its own end, saw works only for
    the last half hour — everything else was pushed out by the segments. A live measurement: 97
    records in twenty minutes, of them three with a film.

    ⚠⚠ The trace and the collected come whole, and on a long scenario that is tens
    of kilobytes per row. They are rarely read as a list (the history is viewed by film), but
    there is deliberately no separate "light" query here: two samples over one
    table diverge in field makeup, and a consumer would one day get not what
    it waited for.

    ⚠ The runs of ALL scenarios (`scenario_id = 0`) are needed for the history: a person
    looks at what was happening on the site, not going over scenarios one by one.
    """
    where, args = [], []
    if scenario_id:
        where.append('r.scenario_id = %s')
        args.append(int(scenario_id))
    if site_id:
        where.append('s.site_id = %s')
        args.append(int(site_id))
    if with_film:
        where.append("r.film <> ''")

    clause = f' WHERE {" AND ".join(where)}' if where else ''
    async with mysql_get_db_async() as db:
        await db.execute(
            'SELECT r.id, r.scenario_id, r.session_id, r.status, r.step_no,'
            '       r.error, r.trace, r.extract, r.duration_ms, r.total_ms,'
            '       r.created_at, r.film, r.film_frames, s.name AS scenario_name'
            '  FROM browser_scenario_run r'
            '  JOIN browser_scenario s ON s.id = r.scenario_id'
            f'{clause} ORDER BY r.id DESC LIMIT %s, %s',
            (*args, int(offset), int(limit)))
        rows = await db.fetchall() or []

    return [dict(row) for row in rows]


# Where the runs' films lie.
#
# ⚠⚠ In the project's data catalog, not next to the code: these are data, they are not put
# into the repository and are cleaned separately. The file name — the run's number: it is unique by
# construction, and there are no two films with one name even during concurrent
# runs.
BROWSER_SCENARIO_FILM_DIR = 'data/browser/film'

# What a film's name shape can be. ⚠ We set the name (the run's number), and anything not
# resembling it is a refusal: a string from the database later hands out a file, and a foreign
# shape here would have cost someone else's file.
BROWSER_SCENARIO_FILM_OK = re.compile(r'^\d+\.gif$')

# How a film's frame is signed. ⚠ By a template, not a gluing in place: the signature
# lands in the picture, and its wording has to be changed in one place, not
# hunted through the code for where a string got assembled.
BROWSER_SCENARIO_FILM_LABEL = 'Step {no}'


async def browser_scenario_store_film_path(run_id: int) -> str:
    """The run's film file; no film — an empty string.

    Search: run film path, scenario film file, gif path for run, film file location.

    ⚠ The path is assembled HERE, not stored whole in the database: the database keeps the name
    (`<number>.gif`), and moving the catalog does not require rewriting the journal.
    """
    async with mysql_get_db_async() as db:
        await db.execute('SELECT `film` FROM `browser_scenario_run`'
                         ' WHERE `id` = %s', (int(run_id),))
        row = await db.fetchone()

    name = str((row or {}).get('film') or '')
    if not BROWSER_SCENARIO_FILM_OK.match(name):
        return ''

    whole = pathlib.Path(config_root_project_root()) / BROWSER_SCENARIO_FILM_DIR / name

    return str(whole) if whole.is_file() else ''


async def browser_scenario_history_clear(site_id: int = 0) -> dict:
    """To remove runs with films: the journal records and the GIF files themselves.

    Search: remove runs with films and gif files, clear run history, delete runs and their films

    Args:
        site_id: whose runs we clean; `0` — all there are.

    Returns:
        `{'runs': how many records were removed, 'films': how many files deleted}`.

    ⚠⚠ Only the runs WITH a film get cleaned — exactly what the history shows.
    The rest of the journal records are segments: a long scenario is run a step per
    trip, and there are seventy-one per one card. A measurement on a live database: 2926
    records, 11 of them with a film. A person who pressed "clear the history"
    removes what they see, not six hundred lines they do not know about:
    the steps' trace is needed for parsing refusals and lives its own life.

    ⚠⚠ The file is deleted BEFORE the record, not after. The reverse order on a database
    failure would have left an orphan: the record is there, no file, and the history would show
    a broken picture. The orphan the other way (a file without a record) is harmless — nobody
    will refer to it.

    ⚠ The file name is checked by the same `BROWSER_SCENARIO_FILM_OK` as when
    handing out: the database keeps a string, and we delete a file by it, and a foreign
    shape here would have cost someone else's file.
    """
    rows = await _history_rows(site_id)
    films = _history_films_drop(rows)
    await _history_runs_drop([row['id'] for row in rows])

    logger_info(f'[browser] history cleaned: runs {len(rows)}, '
                f'films {films}')

    return {'runs': len(rows), 'films': films}


async def browser_scenario_film_save(run_id: int, frames: list,
                                     steps: list | None = None) -> dict:
    """To glue the frames into a run's film and write it next to the run.

    Search: glue frames into a run film and write it, save the run film, make a gif of the run

    Args:
        run_id: the run the film belongs to. It is also the file name: the number
            is unique by construction, and there are no two films with one name.
        frames: frames as `data:` strings, as the container hands them out.
        steps: the step number per each frame, the same order (`frame_steps` from
            the run's answer). Empty — the frames will be signed by their own order.

    Returns:
        `{'film', 'frames'}`; no film came out — zeros.

    ⚠⚠ It is called by THE ONE WHO LEADS THE SCENARIO WHOLE. The run itself cannot
    do this: it is also run stepwise — in segments of one step, in order
    to tell about each one — and for the storage each such call is a separate
    run. A film assembled there would consist of one frame, and there would
    be seventy-one of them per card. Caught live.

    ⚠ A refusal does not drop the work and does not edit the run's status: the film is
    a witness of it, not it itself.
    """
    return await _film_save(int(run_id), frames or [], steps or [])


async def browser_scenario_total(run_id: int, total_ms: int) -> None:
    """To mark how long the WORK WHOLE ran, of which this run was a part.

    Search: mark how long the whole work ran, total work duration, record the overall run time

    Args:
        run_id: the run the work ended on — the film is hung onto it too.
        total_ms: the whole work's duration in milliseconds.

    ⚠⚠ It is called by the one who leads the scenario IN SEGMENTS. A long scenario is run
    a step per trip, in order to tell about each one, and for the storage every trip is
    a separate run. Their own `duration_ms` is honest, but tiny: a measurement on
    a live card gave 357 ms for a minute-long work. The tie "these seventy
    records — one work" is not in the database, it exists only at the leader's — so he
    brings the total.

    ⚠ `duration_ms` is NOT touched meanwhile: slow steps are searched by it, and
    a sum-rewritten one would show the innocent as guilty.

    ⚠ A run launched whole has no reason to call this: the work is it itself.
    The display takes `total_ms`, and on zero — `duration_ms`.
    """
    if not run_id or int(total_ms) <= 0:
        return

    async with mysql_get_db_async() as db:
        await db.execute(
            'UPDATE `browser_scenario_run` SET `total_ms` = %s WHERE `id` = %s',
            (int(total_ms), int(run_id)))


async def browser_scenario_execute(scenario: dict, session_id: str = '', variables: dict | None = None,
                                   secrets: dict | None = None, keep_session: bool = False,
                                   proxy: str = '', user_agent: str = '',
                                   extra_headers: dict | None = None,
                                   film: bool = False, base: str = '') -> dict:
    """One run of a saved scenario: hand it to the container, write the journal, fix the label.

    Search: one run of a saved scenario hand to container, execute a saved scenario, run and journal a scenario

    Returns the container's answer as is: the request code is beside the point here, a scenario
    that fell on the third step is `status: "error"` with a trace, not an HTTP error.

    ⚠ `proxy` acts only on a **temporary** tab (`session_id` empty): a ready
    session's egress is set on opening, and changing it on the fly Playwright cannot.
    A string, not a number: the container has no database, the one who leads
    it unfolds the registry.

    The secrets — a separate bag not for form's sake: the container masks them in the trace and
    in the error texts, and `variables` land in the journal as is. A password put
    not into that bag would have left into the journal in plain text — the very thing it is encrypted against.

    ⚠ `scenario` — a string from `browser_scenario_get()` or `browser_scenario_find()`:
    with parsed steps and values, as the storage hands them out.

    ⚠⚠ `film` — whether to fold the run's frames into a film next to it. The default is
    `False`, and that is not caution for caution's sake: an order's scenario is run
    **in segments** one stage at a time, and for the storage each segment is a separate
    run. The film would have come out of one frame, and the records — seventy-one per
    card. The one who leads the scenario whole collects frames himself and lays them
    as one film (`browser_scenario_film_save`).

    ⚠ For a one-off run (the "Scenarios" page, a data collect) setting `True`
    is worth it: a history without a film answers "the scenario ran", but not "what it
    saw meanwhile" — and they look at it exactly for the latter.
    """
    row = scenario
    scenario_model = BrowserScenario(name=row['name'], goal=row.get('goal', ''),
                                     steps=_json_load(row.get('steps'), []))
    site_plain, site_secret = ({}, {})
    if row.get('site_id'):
        site_plain, site_secret = await browser_site_variable_values(int(row['site_id']))

    result = await browser_upstream_request(
        'POST', '/browser/scenario/run',
        {
            'scenario': scenario_model.model_dump(),
            'session_id': session_id,
            # Three layers, from general to specific: the site's variables, the scenario's own
            # values, what was passed at launch. The more specific wins.
            'variables': {**site_plain, **_variables_default(row), **_filled(variables)},
            'secrets': {**site_secret, **_filled(secrets)},
            'keep_session': keep_session,
            'proxy': proxy,
            # Who the tab represents itself as. ⚠ Taken **together**: a string without
            # coordinated headers is worse than an honest default (`useragent_`).
            'user_agent': user_agent,
            'extra_headers': extra_headers or None,
        }, timeout=BROWSER_UPSTREAM_SCENARIO_TIMEOUT, base=base)

    # ⚠⚠ The run's number goes into the answer, and that is no formality: by it
    # the caller lays the film (`browser_scenario_film_save`). The run itself does not
    # assemble it — it is also run stepwise, in segments of one step, and the film
    # would have come out of one frame, and the records — seventy-one per card.
    result['run_id'] = await _run_save(int(row['id']), result)

    # A broken scenario is marked right away: by the label it is seen what to fix, without reading the journal
    status = 'broken' if result.get('status') == 'error' else 'active'
    if row.get('status') != status:
        async with mysql_get_db_async() as db:
            await db.execute('UPDATE browser_scenario SET status = %s WHERE id = %s',
                             (status, int(row['id'])))
        browser_scenario_forget(row['name'])

    # ⚠ The film is laid AFTER the run's record: its name is the run's number, and without
    # a recorded run there is nowhere to lay it. A refusal here stays silent: the film is
    # a witness of the work, not the work itself.
    if film and result.get('frames'):
        await _film_save(int(result['run_id']), result['frames'],
                         result.get('frame_steps') or [])

    return result


async def _history_rows(site_id: int) -> list:
    """The runs with films — the very ones the history shows.

    ⚠ The site belongs to the SCENARIO, not to the run: the run knows only its own scenario,
    and without a join a cleaning by site would have taken someone else's.
    """
    where = ["r.`film` <> ''"]
    args: list = []
    if site_id:
        where.append('s.`site_id` = %s')
        args.append(int(site_id))

    async with mysql_get_db_async() as db:
        await db.execute(
            'SELECT r.`id`, r.`film` FROM `browser_scenario_run` r'
            '  JOIN `browser_scenario` s ON s.`id` = r.`scenario_id`'
            f'  WHERE {" AND ".join(where)}', args)

        return [dict(row) for row in await db.fetchall() or []]


def _history_films_drop(rows: list) -> int:
    """To delete the films' files; return how many made it.

    ⚠ One file's refusal does not stop the rest: the rights could have slid on
    one of a hundred, and to drop because of it means to clean nothing.
    """
    root = pathlib.Path(config_root_project_root()) / BROWSER_SCENARIO_FILM_DIR
    gone = 0
    for row in rows:
        name = str(row.get('film') or '')
        if not BROWSER_SCENARIO_FILM_OK.match(name):
            continue
        try:
            (root / name).unlink()
            gone += 1
        except FileNotFoundError:
            pass
        except OSError as fault:
            logger_info(f'[browser] film {name} did not delete: {fault}')

    return gone


async def _history_runs_drop(ids: list) -> None:
    """To remove the run records by one query; an empty list — nothing."""
    if not ids:
        return

    async with mysql_get_db_async() as db:
        await db.execute(
            'DELETE FROM `browser_scenario_run` WHERE `id` IN (%s)'
            % ','.join(['%s'] * len(ids)), ids)


def _pace_values(low, high) -> tuple:
    """The pace bounds for the record: `(low, high)`, both within the column's bounds.

    ⚠ `None` on both — the layer's defaults: that is how a new scenario is started, and zero
    here would be worse — it means "no pauses", that is a non-human rhythm by
    default.

    ⚠ Inverted bounds are straightened: a typo in a form is not a reason not to let
    saving happen.

    ⚠ The ceiling — 60 000 ms: as much as the `SMALLINT UNSIGNED` column has
    (65 535). More than a minute between steps — that is no longer a rhythm, but a stop.
    """
    if low is None and high is None:
        return BROWSER_SCENARIO_PACE_MIN_MS, BROWSER_SCENARIO_PACE_MAX_MS

    low = max(0, min(60000, int(low or 0)))
    high = max(0, min(60000, int(high or 0)))

    return (high, low) if low > high else (low, high)


def _scenario_check(name: str, goal: str, steps: list,
                    device: str = 'any') -> BrowserScenario:
    """Checks the steps by the container's schema: an error is better seen on saving."""
    try:
        return BrowserScenario(name=name, goal=goal, steps=steps,
                               device=device or 'any')
    except Exception as e:
        raise ValueError(f'the scenario fails the schema check: {e}')


def _scenario_loaded(row: dict | None) -> dict:
    """A database row into a scenario with parsed JSON columns and a list of substitutions."""
    if not row:
        raise KeyError('scenario not found')
    row['id'] = int(row['id'])
    row['steps'] = _json_load(row.get('steps'), [])
    row['variables'] = _json_load(row.get('variables'), {})
    try:
        row['variables_used'] = browser_scenario_variables_used(BrowserScenario(
            name=row['name'], goal=row.get('goal', ''), steps=row['steps']))
    except Exception:
        row['variables_used'] = []

    return row


def _variables_default(row: dict) -> dict:
    """The defaults from the database, cast to strings."""
    values = _json_load(row.get('variables'), {})

    return {str(k): str(v) for k, v in values.items()} if isinstance(values, dict) else {}


def _filled(values: dict | None) -> dict:
    """The passed values without empty ones: an empty one must not erase the site's value.

    An empty string cannot be a meaningful password: it comes from an unfilled
    field, not from an intention. A real absence of a variable is caught by the container's
    check (`browser_scenario_variables_missing`), not here.
    """
    return {name: value for name, value in (values or {}).items() if str(value or '') != ''}


def _json_load(value, default):
    """A JSON column arrives sometimes as a structure, sometimes as a string — depends on the driver."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return default

    return value if value is not None else default


async def _film_save(run_id: int, frames: list, steps: list | None = None) -> dict:
    """To glue the run's frames into a GIF and write its name onto the run.

    Args:
        run_id: the run's number — also the file name.
        frames: frames as `data:` strings, as the container gave them.

    Returns:
        `{'film', 'frames'}`; no film came out — zeros.

    ⚠⚠ It is glued by THIS side, not the container. The container has neither a database nor
    the project's data catalog: it hands out frames and forgets them. Here there are
    both the run's number, under which the film will land.

    ⚠ A refusal does not drop the run and does not edit its status: the film is a witness of
    the work, not the work itself. A scenario that passed successfully must not
    become a failure because of an unassembled GIF.
    """
    # ⚠ A broken frame is thrown out TOGETHER with its own signature: otherwise the
    # signatures slide, and the frame of the seventh step is signed by the fourth — worse than
    # no signature at all.
    pairs = [(image_uri_bytes(one), _film_label(steps, at))
             for at, one in enumerate(frames or [])]
    pairs = [one for one in pairs if one[0]]
    if len(pairs) < 2:
        return {'film': '', 'frames': 0}

    shots = [one for one, _ in pairs]
    name = f'{int(run_id)}.gif'
    whole = pathlib.Path(config_root_project_root()) / BROWSER_SCENARIO_FILM_DIR / name
    try:
        got = image_film_gif(shots, str(whole),
                             labels=[label for _, label in pairs])
    except Exception as fault:  # noqa: BLE001 — the film is not worth the run
        logger_info(f'[browser] the run {run_id} film did not assemble: {fault}')

        return {'film': '', 'frames': 0}

    if got.get('error'):
        return {'film': '', 'frames': 0}

    async with mysql_get_db_async() as db:
        await db.execute(
            'UPDATE `browser_scenario_run` SET `film` = %s, `film_frames` = %s'
            '  WHERE `id` = %s', (name, int(got['frames']), int(run_id)))

    return {'film': name, 'frames': int(got['frames'])}


def _film_label(steps, at: int) -> str:
    """A frame's signature: "step N", if the step number is known, otherwise empty.

    ⚠ Empty is no trouble: the film will sign the frame by its order ("frame 3"). The
    step number knows only the one who shot it, and it comes as a separate list —
    the frames are not shot on every step, and the frame's order does not equal the step's.
    """
    no = steps[at] if steps and at < len(steps) else 0

    return BROWSER_SCENARIO_FILM_LABEL.format(no=int(no)) if no else ''


async def _run_save(scenario_id: int, result: dict) -> int:
    """Lays the trace into the journal as one line; returns the record's number.

    There are no secrets in it — the container masks them before the answer.

    ⚠ The number is needed by the film: it lies as a file with this name (`_film_save`), and
    inventing a second key for it would mean starting up a way to diverge from
    the journal.
    """
    async with mysql_get_db_async() as db:
        await db.execute(
            'INSERT INTO browser_scenario_run '
            '(scenario_id, session_id, status, step_no, error, trace, extract, duration_ms) '
            'VALUES (%s, %s, %s, %s, %s, %s, %s, %s)',
            (
                int(scenario_id),
                str(result.get('session_id', ''))[:32],
                'error' if result.get('status') == 'error' else 'ok',
                int(result.get('step_no', 0) or 0),
                str(result.get('error', '')),
                json.dumps(result.get('steps', []), ensure_ascii=False),
                json.dumps(result.get('extract', {}), ensure_ascii=False),
                int(result.get('duration_ms', 0) or 0),
            )
        )
        await db.execute('SELECT LAST_INSERT_ID() AS id')

        return int((await db.fetchone())['id'])
