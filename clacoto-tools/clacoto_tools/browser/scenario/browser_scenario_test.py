"""Tests of the scenario's schema and the pure functions over steps — offline, no browser and no database.

Here is what decides a run's fate before the first click: what the step's schema will accept,
how the pace's pauses and frames are cut, where the variables are substituted. `random`
is substituted so the rhythm is checkable; a live browser is not needed at all.
"""
import pytest

import clacoto_tools.browser.scenario.browser_scenario as scenario_mod
from clacoto_tools.browser.scenario.browser_scenario import (BROWSER_SCENARIO_ACTIONS,
                                                BROWSER_SCENARIO_DEVICES,
                                                BROWSER_SCENARIO_FIELDS_DEPTH,
                                                BROWSER_SCENARIO_STEP_TIMEOUT_MS,
                                                BrowserScenario, BrowserScenarioStep,
                                                browser_scenario_pace,
                                                browser_scenario_render,
                                                browser_scenario_split,
                                                browser_scenario_stages,
                                                browser_scenario_step_target,
                                                browser_scenario_variables_missing,
                                                browser_scenario_variables_used)


# ————— the actions' registry —————

def test_registry_lists_every_action_by_its_fields():
    """The registry is the only source of what a step is meaningless without."""
    assert BROWSER_SCENARIO_ACTIONS['goto'] == ('url',)
    assert BROWSER_SCENARIO_ACTIONS['fill'] == ('selector', 'value')
    assert BROWSER_SCENARIO_ACTIONS['extract_rows'] == ('selector', 'name', 'fields')
    # The pair "watching → capture": watching has no required fields, capturing — where to lay.
    assert BROWSER_SCENARIO_ACTIONS['net_watch'] == ()
    assert BROWSER_SCENARIO_ACTIONS['net_dump'] == ('name',)


def test_required_field_names_are_real_step_fields():
    """⚠ The check goes `getattr(step, field, '')`: a typo in a field's name would have meant
    a step that is impossible to pass — the schema would refuse always and for everyone."""
    fields = set(BrowserScenarioStep.model_fields)

    for action, required in BROWSER_SCENARIO_ACTIONS.items():
        assert all(one in fields for one in required), action


# ————— the step's schema —————

def test_action_outside_registry_is_rejected():
    """What is not in the registry, a scenario cannot do — the schema's refusal, not silence."""
    with pytest.raises(Exception, match='expected one of'):
        BrowserScenarioStep(action='screenshot')
    with pytest.raises(Exception, match='click'):
        BrowserScenarioStep(action='screenshot')  # the allowed list — in that same text


@pytest.mark.parametrize(('action', 'kwargs', 'missing'), [
    ('goto', {}, 'url'),
    ('click', {}, 'selector'),
    ('fill', {'selector': '#a'}, 'value'),
    ('press', {}, 'key'),
    ('extract', {'selector': '#a'}, 'name'),
])
def test_step_without_its_required_field_is_named(action, kwargs, missing):
    """A refusal must name the field: "the step is wrong" is no hint to the editor."""
    with pytest.raises(Exception, match=f'field {missing} is not filled'):
        BrowserScenarioStep(action=action, **kwargs)


def test_extract_rows_without_fields_is_rejected():
    """⚠ An empty list through `str()` gives "[]" — a non-empty string. If the required
    field's check turns stringly again, a collect without a single field would pass the
    schema and return records without content."""
    with pytest.raises(Exception, match='field fields is not filled'):
        BrowserScenarioStep(action='extract_rows', selector='.card', name='items', fields=[])


def test_fields_outside_extract_rows_are_rejected():
    """At the neighboring actions `fields` would silently do nothing — the author would think
    the collect is configured."""
    with pytest.raises(Exception, match='fields belong to extract_rows only'):
        BrowserScenarioStep(action='extract', selector='.a', name='x',
                            fields=[{'name': 'n', 'selector': 'b'}])


def test_fields_nesting_up_to_limit_accepted():
    """The allotted depth exactly — lawful: a list inside a record inside a record."""
    deep = _nest(BROWSER_SCENARIO_FIELDS_DEPTH)
    step = BrowserScenarioStep(action='extract_rows', selector='.card', name='rows',
                               fields=[deep])
    assert step.fields[0].fields[0].fields  # the tree reached the schema whole


def test_fields_nesting_deeper_than_limit_rejected():
    """Deeper — a refusal at parsing, not a thousand page calls at the run."""
    with pytest.raises(Exception, match='nested deeper'):
        BrowserScenarioStep(action='extract_rows', selector='.card', name='rows',
                            fields=[_nest(BROWSER_SCENARIO_FIELDS_DEPTH + 1)])


@pytest.mark.parametrize(('action', 'value', 'needs'), [
    ('wait_ms', '1500', None),
    ('wait_ms', '-1500', None),      # the sign is allowed: a scroll up, a rollback
    ('wait_ms', '', 'is not filled'),  # a required field — the schema will not let it through
    ('wait_ms', '2s', 'must be a number'),
    ('wait_ms', 'seconds', 'must be a number'),
    ('scroll', '900', None),
    ('scroll', '-900', None),
    ('scroll', 'down', 'must be a number'),
    ('wait_stable', '', None),        # empty — the calm's default, that is lawful
    ('wait_stable', '2000', None),
    ('wait_stable', '2s', 'must be a number'),  # it would pass the schema and fall at the run
])
def test_timed_actions_need_a_number(action, value, needs):
    extra = {'selector': '.a'} if action == 'scroll' else {}
    if needs is None:
        assert BrowserScenarioStep(action=action, value=value, **extra).value == value
    else:
        with pytest.raises(Exception, match=needs):
            BrowserScenarioStep(action=action, value=value, **extra)


def test_step_timeout_limits_are_enforced():
    """The step's term in the fork 0.1–120 s: below — a race, above — the scenario hangs for minutes."""
    assert BrowserScenarioStep(action='click', selector='.a').timeout_ms \
        == BROWSER_SCENARIO_STEP_TIMEOUT_MS == 10000
    for bad in (50, 120_001):
        with pytest.raises(Exception):
            BrowserScenarioStep(action='click', selector='.a', timeout_ms=bad)


# ————— the scenario's schema —————

def test_scenario_device_must_be_known():
    """The print and the scenario are a pair: "tablet" means a card must not be picked under anything else."""
    assert BrowserScenario(name='n', steps=[{'action': 'goto', 'url': 'u'}],
                           device='mobile').device == 'mobile'
    assert 'any' in BROWSER_SCENARIO_DEVICES
    # An empty field — the same `any`: the form can arrive without a string.
    assert BrowserScenario(name='n', steps=[{'action': 'goto', 'url': 'u'}],
                           device='').device == 'any'
    with pytest.raises(Exception, match='device not in the list'):
        BrowserScenario(name='n', steps=[{'action': 'goto', 'url': 'u'}], device='tablet')


def test_scenario_without_name_or_steps_is_rejected():
    """An empty scenario is nothing to run, a nameless one is nothing to find with."""
    with pytest.raises(Exception):
        BrowserScenario(name='n', steps=[])
    with pytest.raises(Exception):
        BrowserScenario(name='', steps=[{'action': 'goto', 'url': 'u'}])


# ————— the split: the sending and the frames —————

def test_split_without_submit_is_all_rehearsal():
    assert browser_scenario_split([{'action': 'goto'}, {'action': 'click', 'selector': '.a'}]) \
        == ([{'action': 'goto'}, {'action': 'click', 'selector': '.a'}], [])
    assert browser_scenario_split([]) == ([], [])


def test_split_cuts_at_first_submit_and_takes_the_tail():
    """Everything after the first irreversible step — is also the sending: a "thank you" page without
    a press is meaningless."""
    steps = [{'action': 'goto'}, {'action': 'fill', 'selector': '.a'},
             {'action': 'click', 'selector': '.buy', 'submit': True},
             {'action': 'wait_text', 'value': 'order'}]

    before, submitting = browser_scenario_split(steps)

    assert [one['action'] for one in before] == ['goto', 'fill']
    assert [one['action'] for one in submitting] == ['click', 'wait_text']


def test_split_reads_model_steps_too():
    """The steps arrive both as dicts (after an edit) and as models (straight from the schema)."""
    steps = [BrowserScenarioStep(action='goto', url='u'),
             BrowserScenarioStep(action='click', selector='.buy', submit=True)]

    before, submitting = browser_scenario_split(steps)

    assert len(before) == 1 and len(submitting) == 1


def test_stages_cut_on_shot_and_carry_caption_with_selector():
    """A step with `shot` enters its OWN segment: "filled → shot" reads exactly so."""
    steps = [{'action': 'goto'},
             {'action': 'fill', 'selector': '.name', 'value': 'x', 'shot': 'data',
              'shot_selector': 'form'},
             {'action': 'click', 'selector': '.next', 'shot': 'delivery'},
             {'action': 'click', 'selector': '.pay'}]

    stages = browser_scenario_stages(steps)

    assert [len(batch) for batch, _, _ in stages] == [2, 1, 1]
    assert stages[0][1:] == ('data', 'form')
    # A selector without a sign — an empty string, that is "the page whole".
    assert stages[1][1:] == ('delivery', '')
    assert stages[-1][1:] == ('', '')  # the tail is signed by the caller


# ————— the pace —————

def test_pace_inserts_optional_pause_between_steps(monkeypatch):
    """A pause — a step `wait_ms` with the `optional` flag: the rhythm is seen by the site, seen by the trace too,
    and its refusal is no reason not to place an order."""
    _fixed_pace(monkeypatch, 900)
    steps = [{'action': 'goto', 'url': 'u'}, {'action': 'fill', 'selector': '.a'}]

    paced = browser_scenario_pace(steps)

    assert [one['action'] for one in paced] == ['goto', 'wait_ms', 'fill']
    assert paced[1] == {'action': 'wait_ms', 'value': '900', 'optional': True}
    assert steps[1] == {'action': 'fill', 'selector': '.a'}, 'the source list untouched'


def test_pace_skips_pause_next_to_another_wait(monkeypatch):
    """⚠ A pause before a pause — three lines in the trace where the meaning is one. Someone else's
    wait is recognized from BOTH sides: checking one left half of the extras."""
    _fixed_pace(monkeypatch, 900)
    steps = [{'action': 'click', 'selector': '.a'},
             {'action': 'wait_ms', 'value': '4000'},
             {'action': 'click', 'selector': '.b'}]

    assert [one['action'] for one in browser_scenario_pace(steps)] \
        == ['click', 'wait_ms', 'click']


@pytest.mark.parametrize('wait', ['wait_url', 'wait_text', 'wait_turnstile'])
def test_pace_keeps_pause_before_event_waits(monkeypatch, wait):
    """`wait_url` and `wait_text` await an event that may indeed not be instant —
    a human delay before them is meaningful, unlike `wait_ms`."""
    _fixed_pace(monkeypatch, 900)
    steps = [{'action': 'click', 'selector': '.a'}, {'action': wait, 'url': '/x', 'value': 'x'}]

    assert [one['action'] for one in browser_scenario_pace(steps)] \
        == ['click', 'wait_ms', wait]


def test_pace_adds_nothing_before_first_step_or_to_a_short_run(monkeypatch):
    """There is nothing to wait for before the first step; one step needs no pause at all."""
    _fixed_pace(monkeypatch, 900)
    assert browser_scenario_pace([{'action': 'goto', 'url': 'u'}]) \
        == [{'action': 'goto', 'url': 'u'}]
    assert browser_scenario_pace([]) == []


def test_pace_spread_is_random_not_fixed(monkeypatch):
    """An even 800 ms between steps — as much a machine's tell as zero."""
    drawn = _fixed_pace(monkeypatch, 900)
    browser_scenario_pace([{'action': 'goto', 'url': 'u'}, {'action': 'click', 'selector': '.a'},
                           {'action': 'click', 'selector': '.b'}])

    assert drawn == [(scenario_mod.BROWSER_SCENARIO_PACE_MIN_MS,
                      scenario_mod.BROWSER_SCENARIO_PACE_MAX_MS)] * 2, \
        'the bounds are taken as is, once per pause'


def test_pace_zero_means_off_and_swapped_bounds_are_fixed(monkeypatch):
    """A zero ceiling — the pace is off; inverted bounds — a typo in a setting,
    it is straightened silently."""
    drawn = _fixed_pace(monkeypatch, 700)
    steps = [{'action': 'goto', 'url': 'u'}, {'action': 'click', 'selector': '.a'}]

    assert browser_scenario_pace(steps, low=0, high=0) == steps
    assert drawn == [], 'with the pace off a random number is not drawn'

    browser_scenario_pace(steps, low=1500, high=300)
    assert drawn == [(300, 1500)]


# ————— the variables —————

def test_variables_used_lists_names_in_order_without_repeats():
    scenario = BrowserScenario(name='n', steps=[
        {'action': 'goto', 'url': 'https://site/{{path}}'},
        {'action': 'fill', 'selector': '#login', 'value': '{{login}}'},
        {'action': 'fill', 'selector': '#pw', 'value': '{{password}}'},
        {'action': 'fill', 'selector': '{{login}} input', 'value': 'x'},
        {'action': 'press', 'key': '{{button}}'},
    ])

    assert browser_scenario_variables_used(scenario) == ['path', 'login', 'password', 'button']


def test_variables_used_reads_marks_with_spaces_and_none_at_all():
    assert browser_scenario_variables_used(
        BrowserScenario(name='n', steps=[{'action': 'wait_text', 'value': '{{ a }}{{a }}'}])) \
        == ['a']
    assert browser_scenario_variables_used(
        BrowserScenario(name='n', steps=[{'action': 'wait_ms', 'value': '200'}])) == []


def test_variables_missing_names_what_blocks_the_run():
    """A check before the first step: otherwise a login would have opened the form and only
    at the password said that it was not passed."""
    scenario = BrowserScenario(name='n', steps=[
        {'action': 'fill', 'selector': '#login', 'value': '{{login}}'},
        {'action': 'fill', 'selector': '#pw', 'value': '{{password}}'}])

    assert browser_scenario_variables_missing(scenario, {'login': 'a'}) == ['password']
    assert browser_scenario_variables_missing(scenario, {'login': 'a', 'password': 'b'}) == []


def test_variables_used_and_missing_read_nested_field_selectors():
    """A `{{variable}}` in an extract_rows field selector is used and must be passed like the step's own."""
    scenario = BrowserScenario(name='n', steps=[{
        'action': 'extract_rows', 'selector': '.{{kind}}', 'name': 'rows',
        'fields': [{'name': 'title', 'selector': '.{{field}}'},
                   {'name': 'gallery', 'selector': '.gallery',
                    'fields': [{'name': 'pic', 'selector': 'img[alt={{alt}}]'}]}]}])
    assert browser_scenario_variables_used(scenario) == ['kind', 'field', 'alt']
    assert browser_scenario_variables_missing(scenario, {'kind': 'card', 'field': 't'}) == ['alt']


def test_render_substitutes_known_and_keeps_unknown():
    """An unknown name stays as is — about it `..._missing` already spoke."""
    assert browser_scenario_render('a{{ b }}c{{x}}', {'b': 1}) == 'a1c{{x}}'
    assert browser_scenario_render('', {'b': 1}) == ''
    assert browser_scenario_render('plain selector', {}) == 'plain selector'
    # Curly braces on their own (CSS, JSON) are untouched: the substitution is by name only.
    assert browser_scenario_render('.a{color:red}', {'a': 'X'}) == '.a{color:red}'


def test_step_target_points_at_the_page_not_at_the_value():
    """The goal goes into the journal BEFORE the substitution: at `fill` the journal must show the field,
    not what was typed into it (`{{password}}` in `value`)."""
    assert browser_scenario_step_target(
        BrowserScenarioStep(action='fill', selector='#pw', value='{{password}}')) == '#pw'
    assert browser_scenario_step_target(
        BrowserScenarioStep(action='goto', url='https://site/login')) == 'https://site/login'
    assert browser_scenario_step_target(
        BrowserScenarioStep(action='press', key='Enter')) == 'Enter'
    assert browser_scenario_step_target(
        BrowserScenarioStep(action='wait_text', value='order accepted')) == 'order accepted'


# ————— the substitute —————

def _nest(depth):
    """A field nested `depth` levels: `{name, selector, fields: [...]}`."""
    if depth <= 1:
        return {'name': f'f{depth}', 'selector': '.x'}
    return {'name': f'f{depth}', 'selector': '.x', 'fields': [_nest(depth - 1)]}


def _fixed_pace(monkeypatch, value):
    """`random.randint` on a counter: it is seen what bounds gave and how many draws."""
    drawn = []

    def fake_randint(low, high):
        drawn.append((low, high))
        return value

    monkeypatch.setattr(scenario_mod.random, 'randint', fake_randint)
    return drawn
