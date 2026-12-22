"""Tests of the `wait_turnstile` step — offline, no browser: the page is a substitute."""
import asyncio

import pytest

from clacoto_tools.browser.scenario import browser_scenario_step as step
from clacoto_tools.browser.scenario.browser_scenario import BROWSER_SCENARIO_ACTIONS, BrowserScenarioStep


def test_action_declared_in_schema():
    assert BROWSER_SCENARIO_ACTIONS['wait_turnstile'] == ('selector',)

    # Without a selector the step is senseless — the schema must refuse, not accept.
    with pytest.raises(Exception):
        BrowserScenarioStep(action='wait_turnstile')


@pytest.mark.parametrize(('value', 'grace', 'budget'), [
    ('', 15000, 240000),                    # empty — both defaults
    ('5000', 5000, 240000),                 # one number — that is grace
    ('5000,60000', 5000, 60000),
    (' 7000 , 90000 ', 7000, 90000),        # spaces do not matter
    ('5000,', 5000, 240000),                # an empty second part — the default
    ('abc', 15000, 240000),                 # junk — both defaults, not a refusal
    ('-5,z', 15000, 240000),                # a negative number — not a number
    ('90000,30000', 90000, 90000),          # the budget shorter than grace — we compare
])
def test_parse_value(value, grace, budget):
    assert step._turnstile_limits(value) == (grace, budget)


def test_quiet_token_without_human(monkeypatch):
    """The token is there at once — there is no human phase, nobody touches the widget."""
    monkeypatch.setattr(step, 'BROWSER_TURNSTILE_READ_MS', 1)
    monkeypatch.setattr(step, 'BROWSER_TURNSTILE_POLL_MS', 1)
    clicks = _no_clicks(monkeypatch)

    answer = asyncio.run(step._step_wait_turnstile(_Page(appears_at=0), 'sel', '10,5000'))

    assert 'human needed' not in answer and not clicks


def test_human_needed_and_token_came(monkeypatch):
    """Grace ended empty — in the trace "human needed", one click, the warm-HEAD heats up."""
    monkeypatch.setattr(step, 'BROWSER_TURNSTILE_READ_MS', 1)
    monkeypatch.setattr(step, 'BROWSER_TURNSTILE_POLL_MS', 1)
    clicks = _no_clicks(monkeypatch)
    page = _Page(appears_at=6)  # the token will be typed at the sixth read

    answer = asyncio.run(step._step_wait_turnstile(page, 'sel', '1,5000'))

    assert 'human needed' in answer and 'token after' in answer
    assert len(clicks) == 1
    warmed = [js for js in page.evals if 'HEAD' in js]
    assert warmed, 'the sticky egress must be kept warm at least once per human phase'


def test_human_did_not_make_it(monkeypatch):
    """The budget ran out, the fields are empty — a TimeoutError with a clear line into the run's trace."""
    monkeypatch.setattr(step, 'BROWSER_TURNSTILE_READ_MS', 1)
    monkeypatch.setattr(step, 'BROWSER_TURNSTILE_POLL_MS', 1)
    _no_clicks(monkeypatch)

    with pytest.raises(TimeoutError, match='captcha: the human did not make it'):
        asyncio.run(step._step_wait_turnstile(_Page(appears_at=10 ** 9), 'sel', '1,20'))


def test_extract_rows_substitutes_field_selectors(monkeypatch):
    """A variable reaches nested field selectors too, not only the step's own selector."""
    seen = {}

    async def fake_collect(rows, fields, timeout, depth):
        seen['rows'], seen['fields'] = rows, fields
        return []

    class FakePage:
        def locator(self, selector):
            return 'rows-locator'

    monkeypatch.setattr(step, 'browser_scenario_rows_collect', fake_collect)
    scenario_step = BrowserScenarioStep(
        action='extract_rows', selector='.{{kind}}', name='rows',
        fields=[{'name': 'title', 'selector': '.{{kind}}-title'},
                {'name': 'gallery', 'selector': '.gallery',
                 'fields': [{'name': 'pic', 'selector': 'img[alt={{alt}}]'}]}])
    asyncio.run(step.browser_scenario_step_apply(
        FakePage(), scenario_step, {'kind': 'card', 'alt': 'cover'}))
    assert seen['rows'] == 'rows-locator'
    title, gallery = seen['fields']
    assert title.selector == '.card-title'
    assert gallery.selector == '.gallery'
    assert gallery.fields[0].selector == 'img[alt=cover]'
    assert scenario_step.fields[0].selector == '.{{kind}}-title', 'the scenario stays before substitution'


class _Page:
    """A counting page: `input_value` by the selector answers with a token from the N-th read."""

    def __init__(self, appears_at):
        self.appears_at, self.reads, self.evals = appears_at, 0, []

    def locator(self, selector):
        return _Locator(self)

    async def evaluate(self, js, *args):
        self.evals.append(js)
        return ''


class _Locator:
    def __init__(self, page):
        self.page = page

    @property
    def first(self):
        return self

    async def input_value(self, timeout=0):
        self.page.reads += 1
        return 'x' * 120 if self.page.reads >= self.page.appears_at else ''


def _no_clicks(monkeypatch):
    """A click on the widget — onto the counter: `cloudflare_` itself is not needed in this test."""
    clicks = []

    async def fake_click(page):
        clicks.append(page)
        return True

    monkeypatch.setattr(step, 'cloudflare_widget_click', fake_click)
    return clicks
