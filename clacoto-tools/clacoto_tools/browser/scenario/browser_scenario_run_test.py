"""Tests of the run executor `browser_scenario_run` — offline, no browser.

The page, the session pool, and the step applying are substitutes: what gets checked is the run's order —
the steps' order, the stop on the first refusal, `optional` steps, the value layers, the masking
of secrets, the session's fate, and the film. The step's mechanism itself — in `browser_scenario_step_test.py`.
"""
import asyncio

import pytest

from clacoto_tools.browser.scenario.browser_scenario import BrowserScenario, BrowserScenarioStep


# ————— the steps' order —————

def test_steps_run_in_order_and_named_values_land_in_extract(monkeypatch):
    """The steps go in order; a named result lands in `extract` by name."""
    async def apply(page, step, values, state):
        return {'title': 'Hello', 'rows': [{'a': 1}, {'a': 2}]}.get(step.name, '')

    pool, applied = _wire(monkeypatch, apply=apply)
    scenario = _scenario(_goto(),
                         BrowserScenarioStep(action='extract', selector='.h', name='title'),
                         BrowserScenarioStep(action='extract', selector='.r', name='rows'))
    got = _run(scenario, session_id='s1', film=False)

    assert [step.action for step, _ in applied] == ['goto', 'extract', 'extract']
    assert got['status'] == 'ok' and got['error'] == '' and got['step_no'] == 0
    assert got['extract'] == {'title': 'Hello', 'rows': [{'a': 1}, {'a': 2}]}
    assert [r['index'] for r in got['steps']] == [1, 2, 3]
    assert got['url'] == 'https://site/page' and got['session_id'] == 's1'


def test_rows_step_shows_count_in_trace_but_full_data_in_extract(monkeypatch):
    """A list in the trace — only as a count, the records themselves — in `data`/`extract`: the journal is not doubled."""
    rows = [{'url': 'u'}] * 3

    async def apply(page, step, values, state):
        return rows

    _wire(monkeypatch, apply=apply)
    scenario = _scenario(BrowserScenarioStep(action='extract', selector='.r', name='items'))
    got = _run(scenario, session_id='s1', film=False)

    assert got['steps'][0]['value'] == 'records: 3'
    assert got['steps'][0]['data'] == rows
    assert got['extract']['items'] == rows


def test_first_failed_step_stops_the_run(monkeypatch):
    """A step's refusal cuts the run off: further the steps have nothing to count on."""
    async def apply(page, step, values, state):
        if step.action == 'fill':
            raise ValueError('no element')
        return ''

    pool, applied = _wire(monkeypatch, apply=apply)
    scenario = _scenario(_goto(),
                         BrowserScenarioStep(action='fill', selector='.f', value='x'),
                         _goto('https://site/y'))
    got = _run(scenario, session_id='s1', film=False)

    assert len(applied) == 2, 'the third step must not execute'
    assert got['status'] == 'error' and got['step_no'] == 2
    assert 'no element' in got['error']
    assert got['steps'][1]['ok'] is False and got['steps'][1]['index'] == 2


def test_optional_step_failure_does_not_stop_the_run(monkeypatch):
    """The banner may indeed not appear: an optional step's refusal is no breakdown, the run goes on."""
    async def apply(page, step, values, state):
        if step.action == 'click':
            raise RuntimeError('no banner')
        return ''

    pool, applied = _wire(monkeypatch, apply=apply)
    scenario = _scenario(_goto(),
                         BrowserScenarioStep(action='click', selector='.cookie', optional=True),
                         _goto('https://site/y'))
    got = _run(scenario, session_id='s1', film=False)

    assert len(applied) == 3 and got['status'] == 'ok' and got['step_no'] == 0
    assert got['steps'][1]['ok'] is True and got['steps'][1]['optional'] is True


def test_error_text_is_capped(monkeypatch):
    """A Playwright message with a call log must not stretch the journal: in the trace — a character cap."""
    async def apply(page, step, values, state):
        raise RuntimeError('E' * 5000)

    _wire(monkeypatch, apply=apply)
    got = _run(_scenario(_goto()), session_id='s1', film=False)

    assert len(got['steps'][0]['error']) == run.BROWSER_SCENARIO_RUN_ERROR_LIMIT


# ————— values and secrets —————

def test_missing_variables_raise_before_any_session_opens(monkeypatch):
    """A variable is missing — a refusal before the first step and before opening a tab: the login will not start."""
    pool, applied = _wire(monkeypatch)
    scenario = _scenario(BrowserScenarioStep(action='fill', selector='.login', value='{{user}}'))

    with pytest.raises(ValueError, match='user'):
        _run(scenario)

    assert pool.opened == [] and applied == []


def test_variables_and_secrets_reach_the_step_together(monkeypatch):
    """`variables` and `secrets` merge into one the step's values."""
    pool, applied = _wire(monkeypatch)
    scenario = _scenario(_goto())
    _run(scenario, session_id='s1', film=False,
         variables={'a': 'explicit'}, secrets={'b': 'secret'})

    assert applied[0][1] == {'a': 'explicit', 'b': 'secret'}


def test_secret_never_reaches_the_trace(monkeypatch):
    """A password does not ride in the journal: the goal — before the substitution, the error text masked."""
    async def apply(page, step, values, state):
        raise RuntimeError('Timeout waiting for fill("hunter2")')

    _wire(monkeypatch, apply=apply)
    scenario = _scenario(BrowserScenarioStep(action='fill', selector='input#pass',
                                            value='{{password}}'))
    got = _run(scenario, session_id='s1', film=False, secrets={'password': 'hunter2'})

    record = got['steps'][0]
    assert record['target'] == 'input#pass'
    assert 'hunter2' not in record['error'] and '***' in record['error']


def test_secret_masked_in_collected_data(monkeypatch):
    """A secret returned by collected records is masked both in `data` and in `extract`."""
    async def apply(page, step, values, state):
        return [{'login': 'ivan', 'pass': 'hunter2'}]

    _wire(monkeypatch, apply=apply)
    scenario = _scenario(BrowserScenarioStep(action='extract', selector='.r', name='d'))
    got = _run(scenario, session_id='s1', film=False, secrets={'password': 'hunter2'})

    assert got['steps'][0]['data'] == [{'login': 'ivan', 'pass': '***'}]
    assert got['extract']['d'] == [{'login': 'ivan', 'pass': '***'}]


# ————— the session's fate —————

def test_own_session_is_closed_after_the_run(monkeypatch):
    """The run snuffs its own temporary tab after itself."""
    pool, _ = _wire(monkeypatch)
    got = _run(_scenario(_goto()), film=False)

    assert got['session_kept'] is False and pool.closed == ['own-1']
    assert pool.opened[0]['name'].startswith('scenario:')


def test_keep_session_leaves_own_session_alive(monkeypatch):
    """`keep_session` — the tab lives after the run: the next trip will continue on it."""
    pool, _ = _wire(monkeypatch)
    got = _run(_scenario(_goto()), film=False, keep_session=True)

    assert got['session_kept'] is True and pool.closed == []


def test_foreign_session_is_never_closed(monkeypatch):
    """Someone else's session — the one a person opened — the run never touches."""
    page = _Page()
    pool = _Pool(entries={'s1': {'session_id': 's1', 'page': page}})
    _wire(monkeypatch, pool=pool)
    got = _run(_scenario(_goto()), session_id='s1', film=False)

    assert got['session_kept'] is True and pool.closed == [] and pool.entries


def test_unknown_session_raises_keyerror(monkeypatch):
    pool, _ = _wire(monkeypatch)
    with pytest.raises(KeyError):
        _run(_scenario(_goto()), session_id='no-such')


def test_closed_page_raises_runtime_error(monkeypatch):
    pool = _Pool(entries={'s1': {'session_id': 's1', 'page': _Page(closed=True)}})
    _wire(monkeypatch, pool=pool)
    with pytest.raises(RuntimeError, match='closed'):
        _run(_scenario(_goto()), session_id='s1')


def test_watch_state_lives_on_the_session_not_the_run(monkeypatch):
    """The watchers' state — on the session: the second trip sees the same net-capture state."""
    pool = _Pool(entries={'s1': {'session_id': 's1', 'page': _Page()}})
    _wire(monkeypatch, pool=pool)
    _run(_scenario(_goto()), session_id='s1', film=False)
    first = pool.entries['s1']['scenario_watch']
    _run(_scenario(_goto()), session_id='s1', film=False)

    assert pool.entries['s1']['scenario_watch'] is first, 'the second trip started its own state'


# ————— the film —————

def test_film_off_takes_no_shots(monkeypatch):
    pool = _Pool(entries={'s1': {'session_id': 's1', 'page': _Page()}})
    _wire(monkeypatch, pool=pool)
    got = _run(_scenario(_goto(), _goto()), session_id='s1', film=False)

    assert pool.entries['s1']['page'].calls == 0
    assert got['frames'] == [] and got['frame_steps'] == []


def test_identical_shots_are_not_repeated_and_marks_answer_for_the_label(monkeypatch):
    """Identical frames do not pile up; `frame_steps` — the steps' numbers, not the frames' order."""
    page = _Page(shots=[b'A', b'A', b'B'])
    pool = _Pool(entries={'s1': {'session_id': 's1', 'page': page}})
    _wire(monkeypatch, pool=pool)
    got = _run(_scenario(_goto(), _goto(), _goto()), session_id='s1', film=True)

    assert got['frame_steps'] == [1, 3], 'the third frame is not the third step'
    assert got['frames'] == ["<b'A'>", "<b'B'>"]


def test_shot_failure_does_not_break_the_run(monkeypatch):
    """The shot fell — the run goes on and answers as if nothing happened: the film is a witness."""
    page = _Page(shot_fail=True)
    pool = _Pool(entries={'s1': {'session_id': 's1', 'page': page}})
    _wire(monkeypatch, pool=pool)
    got = _run(_scenario(_goto(), _goto()), session_id='s1', film=True)

    assert got['status'] == 'ok' and got['frames'] == []


def test_film_stops_at_the_cap(monkeypatch):
    """Past the cap a frame is not shot even by request: a strip is no dearer than a strip."""
    monkeypatch.setattr(run, 'BROWSER_SCENARIO_FILM_MAX', 2)
    page = _Page()
    pool = _Pool(entries={'s1': {'session_id': 's1', 'page': page}})
    _wire(monkeypatch, pool=pool)
    got = _run(_scenario(*[_goto()] * 5), session_id='s1', film=True)

    assert page.calls == 2 and len(got['frames']) == 2


def test_shot_of_a_failed_step_makes_the_film(monkeypatch):
    """A fallen step's frame is in the film: its main question is what all stalled on."""
    async def apply(page, step, values, state):
        if step.action == 'click':
            raise RuntimeError('no button')
        return ''

    page = _Page(shots=[b'A', b'B'])
    pool = _Pool(entries={'s1': {'session_id': 's1', 'page': page}})
    _wire(monkeypatch, apply=apply, pool=pool)
    got = _run(_scenario(_goto(), BrowserScenarioStep(action='click', selector='.go')),
               session_id='s1', film=True)

    assert got['status'] == 'error' and got['frame_steps'] == [1, 2]


def test_post_maps_session_and_variable_errors_to_http_codes(monkeypatch):
    """The code — about the request, not the result: no session — 404, no variable — 422, closed — 409."""
    async def raiser(scenario, **kw):
        raise raiser.exc

    monkeypatch.setattr(run, 'browser_scenario_run', raiser)
    for exc, code in [(KeyError('s'), 404), (ValueError('no x'), 422),
                      (RuntimeError('closed'), 409)]:
        raiser.exc = exc
        with pytest.raises(run.HTTPException) as e:
            asyncio.run(run.browser_scenario_run_post(_request(session_id='s')))
        assert e.value.status_code == code


def test_post_passes_through_failed_scenario_as_plain_ok(monkeypatch):
    """A scenario that fell on a step — an ordinary answer: the journal is assembled from the body, not the code."""
    async def result(scenario, **kw):
        return {'status': 'error', 'steps': [], 'error': 'step stood', 'step_no': 2}

    monkeypatch.setattr(run, 'browser_scenario_run', result)
    got = asyncio.run(run.browser_scenario_run_post(_request()))

    assert got['status'] == 'error' and got['step_no'] == 2


@pytest.fixture(autouse=True, scope='module')
def _fastapi_modules():
    """fastapi (~60 MB RSS, logfire and requests behind it) at run time, not at collection:
    every xdist worker collects every file, so a collection-time import lands in all workers
    at once. With `--dist loadfile` only the worker that owns this file pays. The router
    module builds its routes at import, so it comes here too."""
    global run
    import clacoto_tools.browser.scenario.browser_scenario_run as run
    yield


class _Page:
    """A substitute page: address, screenshots' count, frames by a plan."""

    def __init__(self, url='https://site/page', shots=None, shot_fail=False, closed=False):
        self.url = url
        self.closed = closed
        self.shots = list(shots) if shots else []
        self.shot_fail = shot_fail
        self.calls = 0

    def is_closed(self):
        return self.closed

    async def screenshot(self, **kw):
        self.calls += 1
        if self.shot_fail:
            raise RuntimeError('the page is unavailable')
        return self.shots.pop(0) if self.shots else bytes([self.calls])


class _Pool:
    """A substitute session pool: opening, finding, closing — with a record of calls."""

    def __init__(self, entries=None):
        self.entries = entries or {}
        self.opened, self.closed = [], []

    async def open(self, name='', proxy='', user_agent='', extra_headers=None, site_id=0):
        self.opened.append({'name': name, 'proxy': proxy, 'user_agent': user_agent,
                            'extra_headers': extra_headers, 'site_id': site_id})
        sid = 'own-1'
        self.entries[sid] = {'session_id': sid, 'page': _Page()}
        return {'session_id': sid}

    def get(self, session_id):
        return self.entries.get(session_id)

    async def close(self, session_id):
        self.closed.append(session_id)
        self.entries.pop(session_id, None)


def _scenario(*steps, name='test'):
    return BrowserScenario(name=name, steps=list(steps))


def _goto(url='https://site/x'):
    return BrowserScenarioStep(action='goto', url=url)


def _extract(name='v', value='value', **kw):
    return BrowserScenarioStep(action='extract', selector='.t', name=name, **kw)


def _wire(monkeypatch, pool=None, apply=None):
    """Puts the substitutes into the run module; returns (the pool, the list of applied steps)."""
    pool = pool or _Pool()
    pool.entries.setdefault('s1', {'session_id': 's1', 'page': _Page()})
    applied = []

    async def fake_apply(page, step, values, state):
        applied.append((step, dict(values)))
        return await apply(page, step, values, state) if apply else ''

    monkeypatch.setattr(run, 'browser_pool_session_open', pool.open)
    monkeypatch.setattr(run, 'browser_pool_session_get', pool.get)
    monkeypatch.setattr(run, 'browser_pool_session_close', pool.close)
    monkeypatch.setattr(run, 'browser_scenario_step_apply', fake_apply)
    monkeypatch.setattr(run, 'image_film_same', lambda a, b: a == b and bool(a))
    monkeypatch.setattr(run, 'image_uri_make', lambda raw: f'<{raw!r}>')
    # The takers are not needed outward: the substitute had no listener.
    monkeypatch.setattr(run, 'browser_scenario_net_stop', lambda page, net: None)
    monkeypatch.setattr(run, 'browser_console_stop', lambda state: None)
    return pool, applied


def _run(scenario, **kw):
    return asyncio.run(run.browser_scenario_run(scenario, **kw))


# ————— the HTTP wrapper —————

def _request(**kw):
    return run.BrowserScenarioRunRequest(scenario=_scenario(_goto()), **kw)
