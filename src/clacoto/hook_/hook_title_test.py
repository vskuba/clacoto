"""Tests of the chosen hook names: the setting, the drawn text, the dispatched answer, the looks."""

import pytest

from clacoto.hook_.hook_title import hook_title, hook_title_colour, hook_title_colour_error, hook_title_error
from clacoto.widget_.widget_terminal import widget_terminal_retitle, widget_terminal_title

ORANGE, END = '\x1b[1m\x1b[38;5;208m', '\x1b[0m'
TWO_STEPS = (f'{ORANGE}TOOL SEARCH{END}  step 1/2  [FOUND]  "TOOL SEARCH"\n    cct run\n\n'
             f'{ORANGE}TOOL SEARCH{END}  step 2/2  [NOT FOUND]  "b"')


def test_the_chosen_name_is_read_and_a_broken_one_ignored(monkeypatch):
    """A good entry is the name; a broken, blank or missing one leaves the hook its own."""
    _set(monkeypatch, {'clacoto/a': 'FIND IT', 'clacoto/b': 'lower', 'clacoto/c': '  '})
    assert [hook_title('clacoto/' + one) for one in 'abcd'] == ['FIND IT', '', '', '']


@pytest.mark.parametrize('value, part', [
    ({'clacoto/a': 'FIND IT'}, ''), ('{"clacoto/a": "X1"}', ''), ({}, ''),
    ({'clacoto/a': 'lower'}, 'capital letters'), ({'clacoto/a': 'X' * 25}, '1-24'),
    ({'clacoto/a': '   '}, 'capital letters'), ({'a': 'X'}, 'package/hook'),
    ([], 'JSON object'), ('{', 'JSON object')])
def test_the_setting_is_checked(value, part):
    """Every wrong form is refused with its reason, a good one is accepted."""
    error = hook_title_error(value)
    assert part in error if part else error == ''


def test_every_block_is_renamed_and_nothing_else():
    """The name changes on each line it opens; the same words inside quotes stay."""
    assert widget_terminal_title(TWO_STEPS) == 'TOOL SEARCH'
    assert widget_terminal_retitle(TWO_STEPS, 'FIND') == TWO_STEPS.replace(
        ORANGE + 'TOOL SEARCH', ORANGE + 'FIND')
    plain = 'SHARED TMP [DENY] "a"\nwhy'
    assert widget_terminal_retitle(plain, 'TMP') == 'TMP [DENY] "a"\nwhy'
    assert widget_terminal_retitle('no name here', 'TMP') == 'no name here'


def test_the_person_reads_the_chosen_name_and_the_agent_text_stays(monkeypatch):
    """systemMessage is renamed, the agent's reason only when it is the very same text."""
    from clacoto.clacoto.clacoto_hook import _clacoto_hook_widget_retitle
    _set(monkeypatch, {'clacoto/recipe_show': 'FIND'})
    entry = {'module': 'clacoto.hook_.claude_hook.x'}
    answer = {'systemMessage': TWO_STEPS, 'permissionDecisionReason': 'TOOL SEARCH [X] agent'}
    _clacoto_hook_widget_retitle('recipe_show', entry, answer)
    assert answer['systemMessage'].count(ORANGE + 'FIND') == 2
    assert answer['permissionDecisionReason'] == 'TOOL SEARCH [X] agent'
    block = {'decision': 'block', 'reason': f'{ORANGE}CARDS{END} [BLOCK] "two cards"'}
    _clacoto_hook_widget_retitle('recipe_show', entry, block)
    assert block['reason'] == f'{ORANGE}FIND{END} [BLOCK] "two cards"'
    broken = {'systemMessage': f'{ORANGE}RECIPE SHOW{END} [BROKEN] "x"'}
    before = dict(broken)
    _clacoto_hook_widget_retitle('recipe_show', entry, broken)
    assert broken == before


def test_the_chosen_colour_paints_every_name_and_nothing_else(monkeypatch):
    """The colour changes on each line the name opens, with or without a new name; plain text stays plain."""
    from clacoto.clacoto.clacoto_hook import _clacoto_hook_widget_retitle
    blue = ORANGE.replace('208', '75')
    painted = widget_terminal_retitle(TWO_STEPS, '', 'blue')
    assert painted == TWO_STEPS.replace(ORANGE, blue)
    assert widget_terminal_title(painted) == 'TOOL SEARCH'
    assert widget_terminal_retitle(painted, 'FIND', 'orange') == TWO_STEPS.replace(ORANGE + 'TOOL SEARCH', ORANGE + 'FIND')
    assert widget_terminal_retitle(TWO_STEPS, '', 'no colour') == TWO_STEPS
    assert widget_terminal_retitle('SHARED TMP [DENY] "a"', '', 'blue') == 'SHARED TMP [DENY] "a"'
    _set(monkeypatch, {}, {'clacoto/recipe_show': 'blue'})
    answer = {'systemMessage': TWO_STEPS}
    _clacoto_hook_widget_retitle('recipe_show', {'module': 'clacoto.hook_.x'}, answer)
    assert answer['systemMessage'] == painted


def test_the_colour_setting_is_read_and_checked(monkeypatch):
    """A known colour is taken, an unknown one leaves orange and is refused with the list."""
    _set(monkeypatch, {}, {'clacoto/a': 'blue', 'clacoto/b': 'red', 'clacoto/c': 5})
    assert [hook_title_colour('clacoto/' + one) for one in 'abcd'] == ['blue', '', '', '']
    assert hook_title_colour_error({'clacoto/a': 'blue'}) == hook_title_colour_error('{}') == ''
    assert 'one of pink, yellow' in hook_title_colour_error({'clacoto/a': 'red'})
    assert 'package/hook' in hook_title_colour_error({'a': 'blue'})
    assert 'JSON object' in hook_title_colour_error([])


def test_a_look_carries_both_names(monkeypatch):
    """The page gets the shown name and the hook's own one, and the renamed sample."""
    from clacoto.clacoto.clacoto_hook_widgets import _clacoto_hook_widgets_title_look
    _set(monkeypatch, {'clacoto/recipe_show': 'FIND'}, {'clacoto/recipe_show': 'green'})
    row = {'text': TWO_STEPS, 'off_text': ''}
    _clacoto_hook_widgets_title_look('clacoto/recipe_show', row)
    assert (row['title'], row['title_start'], row['title_colour']) == ('FIND', 'TOOL SEARCH', 'green')
    assert ORANGE not in row['text'] and row['text'].count('38;5;41mFIND') == 2
    assert 'TOOL SEARCH' + END not in row['text']
    bare = {'text': 'goal set', 'off_text': ''}
    _clacoto_hook_widgets_title_look('clacoto/recipe_show', bare)
    assert (bare['title'], bare['title_start'], bare['title_colour'], bare['text']) == ('', '', '', 'goal set')


def test_a_stop_block_shows_the_badge_in_force(monkeypatch):
    """A Stop block carries its message in `reason`: the badge changes there too, plain words never."""
    from clacoto.clacoto.clacoto_hook import _clacoto_hook_widget_rebadge
    _set(monkeypatch, {})
    drawn = f'{ORANGE}CARDS{END} \x1b[1m\x1b[38;5;16m\x1b[48;5;211m[STOPPED]{END} "two cards"'
    answer = {'decision': 'block', 'reason': drawn}
    _clacoto_hook_widget_rebadge('wait', {'badges': False}, 'Stop', answer)
    assert '[BLOCK]' in answer['reason'] and '[STOPPED]' not in answer['reason']
    plain = {'decision': 'block', 'reason': 'Run the check [once] and go on.'}
    _clacoto_hook_widget_rebadge('wait', {'badges': False}, 'Stop', plain)
    assert plain['reason'] == 'Run the check [once] and go on.'


def test_the_answer_to_a_typed_command_keeps_its_word(monkeypatch):
    """A hook blocks the prompt to answer a command of the person: a done command never reads as a block."""
    from clacoto.clacoto.clacoto_hook import _clacoto_hook_widget_rebadge
    _set(monkeypatch, {})
    drawn = f'{ORANGE}SESSION{END}  \x1b[0m\x1b[1m\x1b[38;5;16m\x1b[48;5;41m[NAMED]{END}  "My project"'
    answer = {'decision': 'block', 'reason': drawn}
    _clacoto_hook_widget_rebadge('name', {'badges': False}, 'UserPromptSubmit', answer)
    assert answer['reason'] == drawn


def test_every_hook_with_an_orange_name_can_be_renamed(monkeypatch):
    """On the real approved looks: the page gets the orange name, and the chosen one stands in its place."""
    from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_looks
    _set(monkeypatch, {})
    own = [row for row in clacoto_hook_widgets_looks() if row['package'] and ORANGE in row['text']]
    assert len({row['name'] for row in own}) >= 12
    for row in own:
        assert row['title_start'] and ORANGE + row['title_start'] + END in row['text'], row['name']
    _set(monkeypatch, {'clacoto/' + row['name']: 'CHOSEN' for row in own})
    for before, after in zip(own, [row for row in clacoto_hook_widgets_looks()
                                   if row['package'] and ORANGE in row['text']]):
        assert (after['title'], after['title_start']) == ('CHOSEN', before['title_start'])
        assert after['text'] == before['text'].replace(
            ORANGE + before['title_start'] + END, ORANGE + 'CHOSEN' + END), after['name']


def _set(monkeypatch, titles, colours=None):
    """Make the two name settings read as `titles` and `colours`, every other one as an empty dict."""
    values = {'hooks.titles': titles, 'hooks.title_colours': colours or {}}
    from clacoto_tools.config_ import config_setting
    monkeypatch.setattr(config_setting, 'config_setting_get',
                        lambda key, *a, **k: values.get(key, {}))
