"""Pinpoint scenario editing tests — offline: the database is substituted, the operations count for real.

`browser_scenario_get`/`browser_scenario_save` — the only things not here; the step
list is cut and inserted by the module's real functions. What gets checked first of all is
what editing by hand pays with data for: a step number out of the list, a foreign field in a step, and
an operation that reached the database — that is a rewritten or lost step.
"""
import asyncio

import pytest

import clacoto_tools.browser.scenario.browser_scenario_edit as edit_mod
from clacoto_tools.browser.scenario.browser_scenario_edit import (browser_scenario_edit,
                                                     browser_scenario_steps_table)
from clacoto_tools.browser.scenario.browser_scenario_edit import _step_op


# ————— one operation upon the list —————

def test_set_merges_fields_and_keeps_the_rest():
    """The edit is pinpoint: we change the `selector`, the whole step stays in place."""
    steps = [{'action': 'goto', 'url': 'u'}, {'action': 'fill', 'selector': '#a', 'value': 'x'}]

    out = _step_op(steps, {'op': 'set', 'no': 2, 'step': {'selector': '#b'}})

    assert out[1] == {'action': 'fill', 'selector': '#b', 'value': 'x'}
    assert out[0] == {'action': 'goto', 'url': 'u'}


def test_set_of_foreign_field_refuses_and_leaves_the_step_intact():
    """A step never has a `comment`: silently accepting it, the edit would have returned a scenario
    that would not pass the schema on saving — and all this already after the write."""
    steps = [{'action': 'click', 'selector': '.a'}]

    with pytest.raises(ValueError, match='foreign fields'):
        _step_op(steps, {'op': 'set', 'no': 1, 'step': {'comment': 'later'}})

    assert steps == [{'action': 'click', 'selector': '.a'}]


def test_insert_goes_before_the_numbered_step():
    steps = [{'action': 'goto', 'url': 'u'}, {'action': 'click', 'selector': '.a'}]

    out = _step_op(steps, {'op': 'insert', 'no': 2,
                           'step': {'action': 'hover', 'selector': '.menu'}})

    assert [one['action'] for one in out] == ['goto', 'hover', 'click']


def test_insert_one_past_the_end_appends():
    """`no` = steps + 1 is "to the end": otherwise the only way to append a step —
    inserting before a made-up one."""
    steps = [{'action': 'goto', 'url': 'u'}]

    out = _step_op(steps, {'op': 'insert', 'no': 2, 'step': {'action': 'read_text', 'name': 'x'}})

    assert [one['action'] for one in out] == ['goto', 'read_text']


def test_insert_rejects_action_outside_registry():
    with pytest.raises(ValueError, match='not in the registry'):
        _step_op([{'action': 'goto', 'url': 'u'}],
                 {'op': 'insert', 'no': 1, 'step': {'action': 'screenshot'}})


def test_insert_rejects_unknown_field():
    with pytest.raises(ValueError, match='foreign fields'):
        _step_op([{'action': 'goto', 'url': 'u'}],
                 {'op': 'insert', 'no': 1, 'step': {'action': 'hover', 'xpath': '//a'}})


def test_rm_drops_the_step_and_leaves_the_order():
    steps = [{'action': 'goto', 'url': 'u'}, {'action': 'wait_ms', 'value': '500'},
             {'action': 'click', 'selector': '.a'}]

    out = _step_op(steps, {'op': 'rm', 'no': 2})

    assert [one['action'] for one in out] == ['goto', 'click']
    assert len(steps) == 3, "the caller's list must not change before its eyes"


def test_move_repositions_in_the_final_numbering():
    """`to` — a number in the RESULTING list: step 3 to place 1 and step 2 to place 3."""
    steps = [{'action': 'goto', 'url': 'u'}, {'action': 'click', 'selector': '.a'},
             {'action': 'click', 'selector': '.b'}]

    moved_first = _step_op(steps, {'op': 'move', 'no': 3, 'to': 1})

    assert [one['action'] for one in moved_first] == ['click', 'goto', 'click']
    assert moved_first[0]['selector'] == '.b' and moved_first[2]['selector'] == '.a'
    moved = _step_op(steps, {'op': 'move', 'no': 1, 'to': 3})
    assert [one['action'] for one in moved] == ['click', 'click', 'goto']


def test_move_onto_itself_changes_nothing():
    steps = [{'action': 'goto', 'url': 'u'}, {'action': 'click', 'selector': '.a'}]
    assert _step_op(steps, {'op': 'move', 'no': 2, 'to': 2}) == steps


def test_operation_outside_the_four_is_named():
    """`swap` is not an operation: the refusal must name the ones that exist, not keep silent."""
    with pytest.raises(ValueError, match=r"unknown operation 'swap'"):
        _step_op([{'action': 'goto', 'url': 'u'}], {'op': 'swap', 'no': 1})


@pytest.mark.parametrize('one', [
    {'op': 'rm', 'no': 0},                                          # there is no zero-th step
    {'op': 'rm', 'no': 4},                                          # and no fifth
    {'op': 'insert', 'no': 4, 'step': {'action': 'goto', 'url': 'u'}},   # insert — only at +1
    {'op': 'move', 'no': 1, 'to': 0},                               # "where to" out of the list
    {'op': 'move', 'no': 1, 'to': 3},                               # 2 steps, no place 3
])
def test_step_number_outside_the_list_is_refused(one):
    """A typo in a number — a refusal, not an edit of a neighboring step: for this, editing by hand
    is exactly what paid with lost steps."""
    with pytest.raises(ValueError, match='out of the list'):
        _step_op([{'action': 'goto', 'url': 'u'}, {'action': 'click', 'selector': '.a'}], one)


# ————— the step table —————

def test_table_numbers_steps_and_shows_the_target():
    """The numbers — from one, as the film and the panel show them: that is what edits are given against."""
    rows = browser_scenario_steps_table([
        {'action': 'goto', 'url': 'https://site/login'},
        {'action': 'fill', 'selector': '#login', 'value': '{{login}}', 'optional': True},
        {'action': 'click', 'selector': '.buy', 'submit': True, 'shot': 'order'},
    ])

    assert rows[0] == '  1  goto  https://site/login'
    assert rows[1] == '  2  fill  #login  = {{login}}  +optional'
    assert rows[2] == '  3  click  .buy  +submit,shot=order'


def test_table_target_prefers_the_element_over_the_address():
    """The target — one column: `selector` outranks `url`, `url` outranks `key`."""
    assert browser_scenario_steps_table([{'action': 'click', 'selector': '.a', 'url': 'u'}])[0] \
        == '  1  click  .a'
    assert browser_scenario_steps_table([{'action': 'press', 'key': 'Enter'}])[0] \
        == '  1  press  Enter'


def test_table_of_no_steps_is_empty():
    assert browser_scenario_steps_table([]) == []


# ————— the edit whole: reading, operations, saving —————

def test_edit_applies_ops_in_order_and_saves_the_scenario(monkeypatch):
    saved = _store(monkeypatch, {'name': 'order', 'site_id': 7, 'goal': 'checkout',
                                 'start_url': 'https://site', 'variables': {'a': 'b'},
                                 'status': 'active', 'device': 'mobile',
                                 'steps': [{'action': 'goto', 'url': 'u'},
                                           {'action': 'click', 'selector': '.a'},
                                           {'action': 'fill', 'selector': '#x', 'value': 'y'}]})

    got = asyncio.run(browser_scenario_edit(11, [
        {'op': 'set', 'no': 3, 'step': {'value': '{{login}}'}},
        {'op': 'rm', 'no': 1},
        {'op': 'insert', 'no': 1, 'step': {'action': 'goto', 'url': 'https://site'}},
    ]))

    assert [one['action'] for one in got['steps']] == ['goto', 'click', 'fill']
    assert got['steps'][2]['value'] == '{{login}}'
    assert saved['kwargs'] == {'site_id': 7, 'goal': 'checkout', 'start_url': 'https://site',
                               'variables': {'a': 'b'}, 'status': 'active', 'scenario_id': 11,
                               'device': 'mobile'}
    assert saved['name'] == 'order'
    assert saved['steps'] == got['steps'], 'exactly what was shown gets saved'


def test_edit_refuses_before_touching_the_database(monkeypatch):
    """⚠ An operation out of the list — a refusal BEFORE the write: the list in the database stays untouched,
    not half of the scenario."""
    saved = _store(monkeypatch, {'name': 'n', 'steps': [{'action': 'goto', 'url': 'u'}]})

    with pytest.raises(ValueError, match='out of the list'):
        asyncio.run(browser_scenario_edit(1, [{'op': 'rm', 'no': 1}, {'op': 'rm', 'no': 9}]))

    assert saved['calls'] == 0


def test_edit_of_missing_scenario_raises_key_error(monkeypatch):
    _store(monkeypatch, None)
    with pytest.raises(KeyError):
        asyncio.run(browser_scenario_edit(404, [{'op': 'rm', 'no': 1}]))


def test_edit_does_not_mutate_the_steps_it_read(monkeypatch):
    """The reader could have handed over its own dict's from the cache: editing in place would have changed the cache,
    not the database."""
    scenario = {'name': 'n', 'steps': [{'action': 'fill', 'selector': '#a', 'value': 'old'}]}
    _store(monkeypatch, scenario)

    asyncio.run(browser_scenario_edit(2, [{'op': 'set', 'no': 1, 'step': {'value': 'new'}}]))

    assert scenario['steps'][0]['value'] == 'old'


def test_edit_accepts_id_as_string(monkeypatch):
    """The CLI passes the number as a string from the arguments — the `int()` must stand before the database."""
    saved = _store(monkeypatch, {'name': 'n', 'steps': [{'action': 'goto', 'url': 'u'}]})

    asyncio.run(browser_scenario_edit('12', []))

    assert saved['scenario_id'] == 12 and saved['kwargs']['scenario_id'] == 12


# ————— the substituted store —————

def _store(monkeypatch, scenario):
    """`browser_scenario_get`/`browser_scenario_save` from the editing module: what was written —
    that is what you see; `scenario` = None means "no scenario"."""
    seen = {'calls': 0, 'steps': None, 'name': None, 'kwargs': None, 'scenario_id': None}

    async def fake_get(scenario_id):
        seen['scenario_id'] = scenario_id
        if scenario is None:
            raise KeyError(scenario_id)
        return scenario

    async def fake_save(name, steps, **kwargs):
        seen['calls'] += 1
        seen['name'], seen['steps'], seen['kwargs'] = name, steps, kwargs
        return 11

    monkeypatch.setattr(edit_mod, 'browser_scenario_get', fake_get)
    monkeypatch.setattr(edit_mod, 'browser_scenario_save', fake_save)
    return seen
