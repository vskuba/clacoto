"""Tests for `code_map_check`: findings over a ready model — no parsing, no file tree.

The checks look only at the model (`code_map_model`), so here the model is assembled
from dicts and the decisions themselves are checked: what to call a finding, what to stay silent about, what not to repeat.
Offline: no tree, no network, no live scenarios.
"""
from clacoto.code_.map.code_map_check import CODE_MAP_CHECK_LEVELS, code_map_check


def _step(kind, *, label='x', file='f.php', line=1, conds=(), caught=False, **extra):
    return dict(kind=kind, label=label, file=file, line=line, conds=list(conds), caught=caught, **extra)


def _key(name, *, family='request', op='read', safe=False, conds=(), shared=False, input_=True,
         file='f.php', line=5):
    return _step('key', label=name, file=file, line=line, conds=conds, op=op, family=family,
                 safe=safe, shared=shared, input=input_)


def _scenario(label, steps):
    return {'id': label, 'label': label, 'file': 'f.php', 'line': 1, 'steps': steps}


def _model(*scenarios):
    return {'scenarios': list(scenarios), 'keys': {}, 'endpoints': {}, 'funcs': []}


def test_dropped_check_is_a_crit_finding():
    found = code_map_check(_model(_scenario('P.pay', [_step('drop', label='validateSign', line=12)])))
    assert [(f['kind'], f['level'], f['scenario']) for f in found] == [('drop', 'crit', 'P.pay')]
    assert 'validateSign' in found[0]['text'] and found[0]['line'] == 12


def test_same_drop_line_counted_once():
    # The same call that entered the ribbon twice (via two expansions) — one finding.
    drop = _step('drop', label='checkSign', line=9)
    assert len(code_map_check(_model(_scenario('P.pay', [drop, dict(drop)])))) == 1


def test_unchecked_read_of_input_key_is_minor_unsafe():
    found = code_map_check(_model(_scenario('N.handle', [_key('token')])))
    assert [(f['kind'], f['level']) for f in found] == [('unsafe', 'minor')]
    assert 'token' in found[0]['text']


def test_guarded_read_makes_later_bare_read_quiet():
    # `!empty($n['cres'])` already checked the key — a later read of the same key is not a finding.
    steps = [_key('cres', conds=["if (!empty($notification['cres']))"]), _key('cres')]
    assert code_map_check(_model(_scenario('N.handle', steps))) == []


def test_safe_read_marks_pair_checked_for_the_rest_of_scenario():
    steps = [_key('sum', safe=True), _key('sum')]
    assert code_map_check(_model(_scenario('N.handle', steps))) == []


def test_check_does_not_cross_families():
    # A condition on the response's `threeD` does not check the request's `threeD`: a key is a pair (family, name).
    steps = [_key('threeD', family='response', safe=True), _key('threeD', family='request')]
    found = code_map_check(_model(_scenario('N.handle', steps)))
    assert [f['kind'] for f in found] == ['unsafe']


def test_own_dictionary_and_shared_key_are_not_input():
    steps = [_key('threshold', family='config', input_=False),      # own dict — a legitimate read
             _key('token', family='request', shared=True)]          # key passed to another scenario
    assert code_map_check(_model(_scenario('B.build', steps))) == []


def test_escape_is_one_line_per_scenario_with_sorted_names():
    steps = [_step('throw', label='LogicException', line=7), _step('throw', label='ApiException', line=3),
             _key('sum')]                                            # a throw — one row per scenario
    found = code_map_check(_model(_scenario('P.pay', steps)))
    assert [f['kind'] for f in found if f['kind'] == 'escape'] == ['escape']
    escape = next(f for f in found if f['kind'] == 'escape')
    assert 'ApiException, LogicException' in escape['text'] and 'places: 2' in escape['text']
    assert (escape['file'], escape['line']) == ('f.php', 7)           # the first throwing line


def test_caught_throw_does_not_escape():
    steps = [_step('throw', label='ApiException', caught=True), _step('throw', label='Error', caught=True)]
    assert code_map_check(_model(_scenario('P.pay', steps))) == []


def test_findings_come_heaviest_first():
    steps = [_key('token', line=1), _step('drop', label='validateSign', line=9)]
    found = code_map_check(_model(_scenario('P.pay', steps)))        # unsafe earlier in the ribbon
    assert [f['kind'] for f in found] == ['drop', 'unsafe']          # but the more critical one comes first
    assert all(f['level'] in CODE_MAP_CHECK_LEVELS for f in found)


def test_model_without_scenarios_has_no_findings():
    assert code_map_check(_model()) == []
