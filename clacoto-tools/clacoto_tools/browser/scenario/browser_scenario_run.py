"""Running a scenario: the steps execute here, in the container, where the pages live.

Search: run a scenario steps execute in the container, execute scenario steps where pages live, scenario execution
Documentation: browser_scenario

The container does not store scenarios and does not write the journal — it answers with the run's trace
to whoever asked. Storing and the journal are the caller's work, who already
has a database: a second consumer of the database would have given the container coupling where
it deliberately has none — a fallen database must not drop live sessions.

The trace is returned **always**, and on an error too: without it the answer "it did not work"
is useless, and with it one sees at which step and with what they stalled — from this the
self-healing agent will write the task for rewriting the scenario.
"""

import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from clacoto_tools.image_.image_film import image_film_same
from clacoto_tools.image_.image_uri import image_uri_make
from clacoto_tools.logging_.logging_ import logger_info

from clacoto_tools.browser.browser_api import browser_api_auth
from clacoto_tools.browser.browser_console import browser_console_stop
from clacoto_tools.browser.browser_pool import (
    browser_pool_session_close,
    browser_pool_session_get,
    browser_pool_session_open,
)
from clacoto_tools.browser.scenario.browser_scenario import (
    BrowserScenario,
    BrowserScenarioStep,
    browser_scenario_step_target,
    browser_scenario_variables_missing,
)
from clacoto_tools.browser.scenario.browser_scenario_mask import (browser_scenario_mask,
                                            browser_scenario_mask_data)
from clacoto_tools.browser.scenario.browser_scenario_net import (browser_scenario_net_new,
                                           browser_scenario_net_stop)
from clacoto_tools.browser.scenario.browser_scenario_step import browser_scenario_step_apply

router = APIRouter()

# The step's error text in the trace. Playwright's messages are multiline and with a "call log"
# of fifty lines — the journal has no use for it, the reason is always in the first lines.
BROWSER_SCENARIO_RUN_ERROR_LIMIT = 500


class BrowserScenarioRunRequest(BaseModel):
    """What is needed for a run: the scenario itself, where to spin it and with what values."""

    scenario: BrowserScenario
    session_id: str = Field('', description='Empty — start a temporary session for the run')
    variables: dict[str, str] = Field(default_factory=dict, description='Values; land in the journal')
    secrets: dict[str, str] = Field(default_factory=dict, description='Values; do NOT land in the journal')
    keep_session: bool = Field(False, description='Do not snuff the temporary session after the run')
    # The egress outward for the temporary tab — a string, not a number: the container has
    # no database, the one who leads the registry unfolds it.
    user_agent: str = Field('', max_length=400,
                            description='Whom the browser represents itself as')
    extra_headers: dict | None = Field(
        None, description='Headers coordinated with user_agent')
    proxy: str = Field('', max_length=500,
                       description='Egress of the temporary tab: socks5://user:pass@host:1080')
    # Whose bookmark the run belongs to: the temporary tab gets the site's label, and the site's
    # page shows only its own pages. A scenario without a site — 0.
    site_id: int = Field(0, ge=0, description='Site-bookmark label of the run')


@router.post('/browser/scenario/run', dependencies=browser_api_auth)
async def browser_scenario_run_post(data: BrowserScenarioRunRequest):
    """Runs the scenario through and answers with the trace.

    Search: run the scenario through and answer with trace, run scenario over the api, execute and return the trace

    The response code is about the request itself, not about the scenario's result: a wrong `session_id`
    is 404, a missing variable is 422, and a scenario that fell on the third step is 200
    with `status: error`. Otherwise the runs' journal would have to be assembled from HTTP codes.
    """
    try:
        return await browser_scenario_run(
            data.scenario,
            session_id=data.session_id,
            variables=data.variables,
            secrets=data.secrets,
            keep_session=data.keep_session,
            proxy=data.proxy,
            user_agent=data.user_agent,
            extra_headers=data.extra_headers,
            site_id=data.site_id,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail='session not found')
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e))


async def browser_scenario_run(scenario: BrowserScenario, session_id: str = '',
                               variables: dict | None = None, secrets: dict | None = None,
                               keep_session: bool = False, proxy: str = '',
                               user_agent: str = '',
                               extra_headers: dict | None = None,
                               film: bool = True, site_id: int = 0) -> dict:
    """Executes the steps in order and returns the run's trace.

    Search: execute steps in order and return the trace, run the scenario steps, execute a scenario, drive a real browser through a sign-in and save page answers, sign in to a site in a real browser and extract page answers, fill a login form click through and save the page results, drive a browser through a sign-in and extract page text

    `user_agent` and `extra_headers` — whom the temporary tab represents itself as.
    ⚠ A ready session (`session_id` given) already has them set on opening and here they
    do not apply: Playwright does not change a context's headers along the way.

    `proxy` — the egress outward for the **temporary** tab the run
    starts itself (`session_id` empty). A ready session already has its own egress, and substituting it
    is impossible: it was set when the session opened.

    ⚠ **Without this a login scenario would walk from the shared address.** A run with an empty
    `session_id` is an ordinary thing (sending, a star, a correspondent's card), and
    inside it logs in under an account. Sites counting logins by IP would pile
    all such logins onto one server address.

    `site_id` — the label of the site-bookmark whose run this is: it is laid onto the temporary
    tab, and the site's page shows only its own pages. Without a label the tab
    counts as nobody's and lands only in the pool's common list.

    The first fallen step stops the run: the following steps count on the previous
    one having worked, and to continue would mean getting an avalanche of errors instead of
    one real one. The exception — steps with `optional`: a consent banner may indeed not
    appear, and its absence is not a breakdown.

    `film` — whether to shoot the run's film: a frame after each step that changed
    something on the screen. The frames come in `frames` as `data:` strings and
    are folded into a GIF (`image_film_gif`) by whoever needs it.

    ⚠⚠ It shoots by the RUN itself, not the caller: the page is at hand for it, and a frame
    costs one call. From the outside the same frame would cost an HTTP trip per each
    step — forty trips per scenario.

    ⚠ Identical ones do not pile in a row: half of the steps change nothing on the screen,
    and a film without this check would become a strip of forty similar frames.
    """
    variables = variables or {}
    secrets = secrets or {}
    values = {**variables, **secrets}

    missing = browser_scenario_variables_missing(scenario, values)
    if missing:
        raise ValueError(f'variables not passed: {", ".join(missing)}')

    entry, own_session = await _session_take(session_id, scenario.name, proxy,
                                             user_agent, extra_headers, site_id)
    page = entry['page']
    # The watchers are a state of the SESSION, not of one trip.
    #
    # ⚠⚠ Earlier it was started here, per run, and that broke a long
    # scenario: it is run a step per trip, and `net_watch` with `net_dump`
    # landed in DIFFERENT calls. The second started an empty state, the capture
    # returned zero records — the order's confirmation vanished, and the card
    # went into `dry` with a live order. Caught live.
    #
    # ⚠ The listener lives on the page, and the page lives in the session — the state
    # is obliged to live there too. It is taken down together with the session
    # (`browser_pool_session_close`), not at the trip's end: otherwise the next
    # trip of the same work would stay without watching.
    #
    # ⚠ One's own temporary session (`own_session` without `keep_session`) is snuffed in
    # `finally` wholly — the state leaves with it.
    #
    # ⚠ The key is `scenario_watch`, not `watch`: under `watch` the session already hosts
    # the DOM watching (`browser_watch.py`), and a shared key would have overwritten it.
    state = entry.setdefault(
        'scenario_watch', {'net': browser_scenario_net_new(), 'console': None})
    started = time.monotonic()
    steps: list[dict] = []
    extract: dict = {}   # a string for `extract`, a list of records for the row-by-row collect
    status = 'ok'
    error = ''
    failed_no = 0
    final_url = ''
    reel: list = []
    # ⚠ The step numbers the frames answer to: a frame is not shot on every
    # step, and the frames' order does not equal the steps' (see `_film_take`).
    marks: list = []

    try:
        for index, step in enumerate(scenario.steps, start=1):
            record = await _step_run(page, step, index, values, secrets, state)
            steps.append(record)

            # ⚠ A frame is shot even for a fallen step: it is exactly the frame that shows what
            # the scenario broke on — and that is the film's main question.
            if film:
                await _film_take(page, reel, marks, index)

            if record['name'] and record['ok']:
                # `data` is there only for a records collect — there are the records, and in `value`
                # lies their count for the trace. Other steps have no data, and the
                # value itself goes into play.
                extract[record['name']] = (record['data'] if record['data'] is not None
                                           else record['value'])

            if not record['ok']:
                status = 'error'
                error = record['error']
                failed_no = index
                break

        # The address is taken before closing the session: a closed page can no longer be asked,
        # and "where did we end up" is half of the answer whether the scenario worked.
        final_url = page.url
        entry['used_at'] = time.time()
    finally:
        # ⚠⚠ The watching is REMOVED ONLY together with the session. A long scenario
        # goes several trips over one session, and removing it here would have
        # cut it on the very first: `net_watch` is set in one trip, `net_dump`
        # is done in another.
        if own_session and not keep_session:
            browser_scenario_net_stop(page, state['net'])
            browser_console_stop(state['console'])
            await browser_pool_session_close(entry['session_id'])

    logger_info(f'[browser] scenario "{scenario.name}": {status}, steps {len(steps)} of {len(scenario.steps)}')

    return {
        # ⚠ Frames as `data:` strings, like the layer's other pictures: the answer travels over
        # HTTP, and you cannot put bytes into JSON (`browser_capture.py`).
        'frames': [image_uri_make(shot) for shot in reel],
        # ⚠ The step number per each frame, the same order: by them the film
        # is signed. An empty list for a run without frames is not absent
        # data, but absent frames.
        'frame_steps': list(marks),
        'status': status,
        'session_id': entry['session_id'],
        'session_kept': not own_session or keep_session,
        'url': final_url,
        'step_no': failed_no,
        'error': error,
        'steps': steps,
        'extract': extract,
        'duration_ms': round((time.monotonic() - started) * 1000),
    }


# Whether to shoot the run's film: a frame after each step that changed something.
#
# ⚠⚠ It shoots by the CONTAINER itself, not the caller. A frame here costs one request to
# the page that is already at hand; for the caller it would have cost an HTTP trip per
# each step — forty trips per scenario.
#
# ⚠ Identical ones do not pile in a row: half of the steps change nothing on the screen
# (pauses, readings, computations), and without a check the film turns into a
# strip of forty nearly identical frames.
BROWSER_SCENARIO_FILM_MAX = 24


async def _film_take(page, film: list, marks: list, step_no: int,
                     quality: int = 55) -> None:
    """To shoot a step's frame into the film, if the step changed something on the page.

    ⚠⚠ The page WHOLE (`full_page`). The viewport shows only the top: the form
    is visible, but the buttons, the totals, and what is below the edge — are not. They parse the work
    by the film, and a cut frame answers half of the question.

    ⚠ Playwright's `captureBeyondViewport` shoots a long page WITHOUT
    scrolling: the scenario does not stumble on it, and a frame after each step
    is safe.

    ⚠⚠ A shot's refusal does not drop the run and does not even land in the trace: the film is
    a witness of the work, not the work itself. The page could have left to another
    address, closed, hung — the run will sort that out itself, with its own steps.

    ⚠ Next to the frame the STEP NUMBER is laid, after which it was shot. The frame
    is shot only when the step changed something, and the frame's sequential
    number does not equal a step: the third frame is usually the seventh step. Without this pair
    there is nothing to sign the film with, and the signature is the very thing it is watched for.
    """
    if len(film) >= BROWSER_SCENARIO_FILM_MAX:
        return

    try:
        shot = await page.screenshot(type='jpeg', quality=quality,
                                     full_page=True, timeout=8000)
    except Exception:  # noqa: BLE001 — the frame is not worth the run
        return

    if shot and not image_film_same(film[-1] if film else b'', shot):
        film.append(shot)
        marks.append(int(step_no))


async def _session_take(session_id: str, name: str, proxy: str = '',
                        user_agent: str = '',
                        extra_headers: dict | None = None,
                        site_id: int = 0) -> tuple[dict, bool]:
    """The run's session and the "did we start it" flag.

    We snuff our own session after the run, someone else's — never: scenarios are often spun on
    a page a person is watching at the moment in a live window.

    ⚠ `proxy`, `user_agent` and `extra_headers` act only on a **own**
    tab: a ready session's egress and print are set on opening, and changing
    them on the fly Playwright cannot — those are context properties, not request ones.

    ⚠⚠ The print's parameters the function body used, and the signature did not
    declare them: the edit was appended half-way, and the run fell
    `TypeError: _session_take() takes from 2 to 3 positional arguments but 5
    were given`. Outward this came out as the container's empty answer and a line
    "Expecting value: line 1 column 1" in the card — by it the reason is unknowable.
    """
    if session_id:
        entry = browser_pool_session_get(session_id)
        if entry is None:
            raise KeyError(session_id)
        if entry['page'].is_closed():
            raise RuntimeError('the session page is closed')
        return entry, False

    session = await browser_pool_session_open(
        name=f'scenario: {name}'[:100], proxy=proxy,
        user_agent=user_agent, extra_headers=extra_headers, site_id=site_id)
    return browser_pool_session_get(session['session_id']), True


async def _step_run(page, step: BrowserScenarioStep, index: int, values: dict,
                    secrets: dict, state: dict | None = None) -> dict:
    """One step with a measurement and an error parsing. It does not let exceptions outward:
    a fallen step is a trace line, not a run breakdown."""
    started = time.monotonic()
    value = ''
    ok = True
    error = ''

    try:
        value = await browser_scenario_step_apply(page, step, values, state)
    except Exception as e:
        ok = bool(step.optional)
        error = browser_scenario_mask(str(e), secrets).strip()[:BROWSER_SCENARIO_RUN_ERROR_LIMIT]

    # The trace and the collected data — apart. Both fields leave into the database, but into different
    # columns (`trace` and `extract`), and a list of five hundred records put into both
    # would have doubled the journal row's volume. In the trace stays the records' count: by it one sees
    # whether the step worked or returned empty, and the records themselves lie nearby, in `extract`.
    data = value if isinstance(value, list) else None
    shown = f'records: {len(value)}' if isinstance(value, list) else value

    return {
        'index': index,
        'action': step.action,
        # The goal — before the substitution: the journal must keep `{{password}}`, not the password.
        'target': browser_scenario_step_target(step),
        'name': step.name,
        'ok': ok,
        'optional': step.optional,
        'error': error,
        'value': browser_scenario_mask(shown, secrets),
        'data': browser_scenario_mask_data(data, secrets),
        'ms': round((time.monotonic() - started) * 1000),
    }
