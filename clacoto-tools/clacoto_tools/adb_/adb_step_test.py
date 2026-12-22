"""Tests of the step as a whole: the target, the action, the before/after comparison, the report — offline, the device is a stand-in.

Only the functions that talk to adb are replaced (`adb_ui_nodes`, `adb_state_*`, `adb_input_*`, the shot);
the comparison (`adb_state_diff`) and the report output are real, so the decisions «did the screen
stir» and the wordings are checked on live logic, not on mocks.
"""
import pytest

import clacoto_tools.adb_.adb_step as step
from clacoto_tools.adb_.adb_state import adb_state_diff, adb_state_diff_text


# ————— the tap target —————

def test_point_parse_accepts_coordinate_forms():
    """The coordinate is accepted as a tuple, a list, and a string (space or comma)."""
    for target in ((540, 1200), [540, 1200], '540 1200', '540,1200', ('540', '1200')):
        assert step._point_parse(target) == (540, 1200), target


def test_point_parse_rejects_labels_and_garbage():
    """Everything that is not exactly two numbers — a label, not a coordinate; a silent tap on «Menu» at (0,0) is not allowed."""
    for target in ('Menu', '540', 'a b', '540 1200 9', '5.5 9', 12345, ''):
        assert step._point_parse(target) == (), target


def test_tap_by_label_resolves_point_and_reports_appearance(monkeypatch):
    """The label is found in the dump — we press its tap point; the new labels are visible in the comparison."""
    nodes = [_node(text='Menu', bounds=(500, 900, 580, 980), tap=(540, 940))]
    rec = _wire(monkeypatch, nodes=nodes, before=_state(['Home']), after=_state(['Home', 'Menu']))
    done = step.adb_step_tap('Menu')
    assert rec['tap'] == [(540, 940)]
    assert done['action'] == 'tap «Menu» → [540,940]'
    assert done['diff']['appeared'] == ['Menu'] and done['diff']['same'] is False
    assert rec['save'] == [done['after']]                   # the measurement is saved for the next step


def test_tap_by_coordinate_names_no_label(monkeypatch):
    """A coordinate without a label — we press as named, in the action only the point."""
    rec = _wire(monkeypatch, before=_state([]), after=_state([]))
    done = step.adb_step_tap('540 1200')
    assert rec['tap'] == [(540, 1200)]
    assert done['action'] == 'tap [540,1200]'


def test_tap_missing_label_raises_with_screen_map(monkeypatch):
    """The miss is predicted before the tap: the target is not found — an error with the map of what there is."""
    rec = _wire(monkeypatch, before=_state(['Home'], map_='on screen: Home'))
    with pytest.raises(RuntimeError) as err:
        step.adb_step_tap('No such button')
    assert 'is not on the screen' in str(err.value) and 'on screen: Home' in str(err.value)
    assert rec['tap'] == []                                 # we do not poke at an empty place


def test_tap_missing_label_empty_screen_says_so(monkeypatch):
    """The Map is empty too — the error says so, no point guessing about a black screen."""
    _wire(monkeypatch, before=_state([], map_=''))
    with pytest.raises(RuntimeError, match='neither labels nor targets'):
        step.adb_step_tap('Menu')


# ————— the actions —————

def test_tap_by_label_exact_rejects_substring(monkeypatch):
    """exact=True: a part of the label is not a target — the step is not made, the same RuntimeError with the map."""
    nodes = [_node(text='Send message', tap=(900, 300))]
    rec = _wire(monkeypatch, nodes=nodes, before=_state(['x']))
    with pytest.raises(RuntimeError):
        step.adb_step_tap('send', exact=True)
    assert rec['tap'] == []


def test_scroll_action_names_direction(monkeypatch):
    """The scroll: the direction in the action and in the input call."""
    rec = _wire(monkeypatch, before=_state(['a']), after=_state(['b']))
    done = step.adb_step_scroll('up')
    assert rec['scroll'] == ['up']
    assert done['action'] == 'scroll up'


def test_key_action_upper_cases_name(monkeypatch):
    """The key: the name in the report with a capital, in adb — as passed."""
    rec = _wire(monkeypatch, before=_state(['a']), after=_state(['b']))
    done = step.adb_step_key('back')
    assert rec['key'] == ['back']
    assert done['action'] == 'key BACK'


def test_text_action_quotes_value(monkeypatch):
    """The input: what is typed is visible in the step description — where the text went, when the screen is silent."""
    rec = _wire(monkeypatch, before=_state(['a']), after=_state(['a']))
    done = step.adb_step_text('hello')
    assert rec['text'] == ['hello']
    assert done['action'] == 'input «hello»'
    assert 'input «hello»' in step.adb_step_report(done)


def test_look_compares_with_last_saved_state(monkeypatch):
    """A measurement without an action compares with the last saved one: the same screen — an explicit `same`."""
    same = _state(['Home'])
    rec = _wire(monkeypatch, before=same, after=same)
    done = step.adb_step_look()
    assert done['action'] == 'measurement'
    assert done['diff']['same'] is True
    assert rec['save'] == [same]


# ————— the shot in the report —————

def test_shot_saved_path_goes_into_report(monkeypatch):
    """The shot was asked for — the path in the report; not asked — the shooting is not touched at all."""
    rec = _wire(monkeypatch, before=_state(['a']), after=_state(['b']), capture='SHOT.png')
    done = step.adb_step_tap('7 8', shot='SHOT.png')
    assert done['shot'] == 'SHOT.png' and done['note'] == ''
    assert 'shot: SHOT.png' in step.adb_step_report(done)
    assert rec['shot'] == ['SHOT.png']

    rec2 = _wire(monkeypatch, before=_state(['a']), after=_state(['b']))
    assert step.adb_step_tap('7 8')['shot'] == '' and rec2['shot'] == []


def test_shot_failure_keeps_step_with_note(monkeypatch):
    """The shot fell — we do not lose the step: the action and the comparison are in place, the reason as a line in the report."""
    _wire(monkeypatch, before=_state(['a']), after=_state(['b']),
          capture=RuntimeError('no ai_vision'))
    done = step.adb_step_tap('7 8', shot='X')
    assert done['shot'] == '' and 'no ai_vision' in done['note']
    report = step.adb_step_report(done)
    assert 'the shot was not taken: no ai_vision' in report and 'tap [7,8]' in report


# ————— the report in words —————

def test_report_first_step_says_nothing_to_compare(monkeypatch):
    """The first step: there is no previous measurement — the empty comparison must be named, not swallowed."""
    done = {'action': 'measurement', 'before': {}, 'after': {'settled': False, 'map': ''},
            'diff': adb_state_diff({}, {}), 'shot': '', 'note': ''}
    lines = step.adb_step_report(done).splitlines()
    assert lines[0] == 'measurement'
    assert 'the screen did not freeze' in lines[1]         # taken on the fly
    assert 'there is nothing to compare with' in lines[2]
    assert lines[3] == 'the screen has neither labels nor targets'


def test_report_same_screen_states_miss_or_settle():
    """The screen did not stir — the same line about the miss: an indistinguishable success is the most dangerous."""
    state = _state(['Home'])
    done = {'action': 'tap «Button» → [1,2]', 'before': state,
            'after': dict(state), 'diff': adb_state_diff(state, state), 'shot': '', 'note': ''}
    assert adb_state_diff(done['before'], done['after'])['same'] is True
    assert 'the screen did not change' in step.adb_step_report(done)


def test_report_lists_changes_shot_note_and_map():
    """The full report: what appeared, the shot, the note — and the screen map as the last line."""
    before, after = _state(['A']), _state(['A', 'B'])
    done = {'action': 'key BACK', 'before': before, 'after': dict(after, map='MAP'),
            'diff': adb_state_diff(before, after), 'shot': 's.png', 'note': 'a note'}
    text = step.adb_step_report(done)
    assert 'appeared: B' in text and 'shot: s.png' in text and 'a note' in text
    assert text.splitlines()[-1] == 'MAP'
    assert adb_state_diff_text(adb_state_diff(before, after)) in text


def _node(text='', desc='', id_='x', bounds=(0, 0, 20, 20), tap=(10, 10)):
    """An element of the `adb_ui_nodes` kind — only the fields the search and the tap need."""
    return {'text': text, 'desc': desc, 'id': id_, 'bounds': bounds, 'tap': tap}


def _state(labels, settled=True, map_='M'):
    """A screen measurement of the `adb_state_read` kind: the fingerprint is a glue of the labels, as in the live one."""
    return {'package': 'com.app', 'activity': 'Main', 'map': map_, 'settled': settled,
            'labels': list(labels), 'fingerprint': '~'.join(labels)}


def _wire(monkeypatch, nodes=(), before=None, after=None, capture=None):
    """Replace the whole device side; return the journal of calls."""
    rec = {'tap': [], 'scroll': [], 'key': [], 'text': [], 'save': [], 'shot': []}
    monkeypatch.setattr(step, 'adb_ui_nodes', lambda serial='': list(nodes))
    monkeypatch.setattr(step, 'adb_state_read', lambda serial='', nodes=None: before)
    monkeypatch.setattr(step, 'adb_state_last', lambda serial='': before)
    monkeypatch.setattr(step, 'adb_state_settle', lambda serial='': after)
    monkeypatch.setattr(step, 'adb_state_save', lambda state, serial='': rec['save'].append(state))

    def shot(path, serial=''):
        rec['shot'].append(path)
        if isinstance(capture, Exception):
            raise capture
        return capture or path

    monkeypatch.setattr(step, 'adb_capture_save', shot)
    monkeypatch.setattr(step, 'adb_input_tap', lambda x, y, serial='': rec['tap'].append((x, y)))
    monkeypatch.setattr(step, 'adb_input_scroll', lambda d, serial='': rec['scroll'].append(d))
    monkeypatch.setattr(step, 'adb_input_key', lambda n, serial='': rec['key'].append(n))
    monkeypatch.setattr(step, 'adb_input_text', lambda v, serial='': rec['text'].append(v))
    return rec