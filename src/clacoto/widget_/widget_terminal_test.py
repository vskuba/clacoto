"""Tests of the terminal draw: headers, fragment lines, bars, and the colour rule."""

import pytest

import clacoto.widget_.widget_terminal as widget_terminal_module
from clacoto.widget_.widget import Bar, Break, Command, Gap, Note, Span, Text, Title, Topic, Widget
from clacoto.widget_.widget_terminal import (
    _widget_terminal_cut,
    _widget_terminal_plain,
    widget_terminal,
    widget_terminal_rebadge,
)


def test_empty_widget_draws_nothing():
    """A widget without parts draws as an empty string, whatever its state."""
    assert widget_terminal(Widget(state='found'), color=True) == ''
    assert widget_terminal(Widget(state='silent'), color=False) == ''


def test_header_plain_draws_title_step_badge_and_topic():
    """The plain header keeps title, step marker, badge and quoted phrase in order."""
    widget = Widget(state='found', parts=[
        Title(text='TOOL SEARCH', step='step 1/3', label='FOUND', tone='good'),
        Topic(text='find tools'),
    ])
    assert widget_terminal(widget, color=False) == 'TOOL SEARCH  step 1/3  [FOUND]  "find tools"'


def test_header_colour_wraps_each_segment_in_a_reset():
    """The coloured header wraps title, badge and phrase in reset-first segments."""
    widget = Widget(state='found', parts=[
        Title(text='TOOL SEARCH', label='FOUND', tone='good'),
        Topic(text='find tools'),
    ])
    drawn = widget_terminal(widget, color=True)
    assert drawn.startswith('\x1b[0m\x1b[1m\x1b[38;5;208mTOOL SEARCH\x1b[0m')
    assert '\x1b[0m\x1b[1m\x1b[38;5;16m\x1b[48;5;41m[FOUND]\x1b[0m' in drawn
    assert '\x1b[0m\x1b[1m\x1b[38;5;231m"find tools"\x1b[0m' in drawn


def test_header_bad_badge_is_bold_black_on_211():
    """A bad badge is bold black on 211, the same tone the bad spans draw in."""
    widget = Widget(state='code', parts=[
        Title(text='SEARCH FIRST', label='STOPPED', tone='bad'),
        Topic(text='report_build.py'),
    ])
    drawn = widget_terminal(widget, color=True)
    assert '\x1b[0m\x1b[1m\x1b[38;5;16m\x1b[48;5;211m[STOPPED]\x1b[0m' in drawn
    assert '\x1b[38;5;196m' not in drawn and '\x1b[48;5;196m' not in drawn


def test_header_step_marker_stays_dim_beside_the_bold_name():
    """The step n/N marker stays dim while the NAME turns bold 208."""
    widget = Widget(state='found', parts=[
        Title(text='TOOL SEARCH', step='step 2/3', label='FOUND', tone='good'),
        Topic(text='find tools'),
    ])
    drawn = widget_terminal(widget, color=True)
    assert drawn.startswith('\x1b[0m\x1b[1m\x1b[38;5;208mTOOL SEARCH\x1b[0m')
    assert '  \x1b[0m\x1b[38;5;245mstep 2/3\x1b[0m' in drawn


def test_fragment_line_restores_base_after_coloured_fragment():
    """A fragment line emits the base colour once and restores it after colours."""
    widget = Widget(state='ask-create', parts=[
        Span(text='Tool loop: ', tone=''),
        Span(text='create', tone='good'),
        Span(text=' ', tone=''),
        Span(text='browser_shot', tone='good'),
        Span(text=' ', tone=''),
        Span(text='\u2190', tone='accent'),
        Span(text=' ', tone=''),
        Topic(text='capture a page'),
    ])
    drawn = widget_terminal(widget, color=True)
    assert drawn == (
        '\x1b[38;5;75mTool loop: '
        '\x1b[38;5;41mcreate\x1b[38;5;75m '
        '\x1b[38;5;41mbrowser_shot\x1b[38;5;75m '
        '\x1b[38;5;208m\u2190\x1b[38;5;75m '
        '"capture a page"\x1b[0m'
    )


def test_fragment_line_plain_concatenates_the_fragments():
    """A plain fragment line is the fragments joined, quotes included."""
    widget = Widget(state='ask-create', parts=[
        Span(text='Tool loop: ', tone=''),
        Span(text='create', tone='good'),
        Topic(text='capture a page'),
    ])
    assert widget_terminal(widget, color=False) == 'Tool loop: create"capture a page"'


def test_quiet_fragment_uses_dim_over_base():
    """A quiet fragment is dim over the base colour, then the base is restored."""
    widget = Widget(state='auto-create', parts=[
        Span(text='\u21b3 auto: ', tone='quiet'),
        Span(text='create', tone='good'),
        Span(text=' the tool now', tone=''),
    ])
    drawn = widget_terminal(widget, color=True)
    assert drawn.startswith('\x1b[2m\x1b[38;5;75m\u21b3 auto: \x1b[0m\x1b[38;5;75m')
    assert drawn.endswith(' the tool now\x1b[0m')


def test_bar_block_aligns_percent_and_name():
    """A block of bars right-justifies percents and pads names to the longest."""
    widget = Widget(state='found', parts=[
        Bar(percent=92.0, name='web_shot', note='Take a shot.', tone='good'),
        Bar(percent=8.0, name='longer_name_here', note='Other.', tone='warn'),
    ])
    drawn = widget_terminal(widget, color=False).splitlines()
    assert drawn[0].startswith('  ' + '\u25fc' * 9)
    assert '  92%' in drawn[0] and '  8%' in drawn[1]
    assert drawn[0].index('Take a shot.') == drawn[1].index('Other.')


def test_bar_without_percent_keeps_blank_slots():
    """A row without a percent keeps blank bar and percent slots of its block."""
    widget = Widget(state='found', parts=[
        Bar(percent=80.0, name='web_shot', note='Take a shot.', tone='good'),
        Bar(percent=None, name='old_data', note='Old row.', tone='good'),
    ])
    drawn = widget_terminal(widget, color=False).splitlines()
    assert drawn[1].startswith('  ' + ' ' * 10 + '  ' + ' ' * 3 + '  ')
    assert 'old_data' in drawn[1] and 'Old row.' in drawn[1]


def test_bar_only_without_percent_draws_no_bar():
    """A block with no percents at all draws names and notes, no bar or percent."""
    widget = Widget(state='found', parts=[
        Bar(percent=None, name='web_shot', note='Take a shot.', tone='good'),
    ])
    assert widget_terminal(widget, color=False) == '  web_shot  Take a shot.'


def test_bar_percent_zero_and_hundred_fill_the_bar_as_they_stand():
    """0% draws an empty bar and 100% a full one, with no clamping to one or nine."""
    assert '\u25fc\u25fc\u25fc\u25fc\u25fc\u25fc\u25fc\u25fc\u25fc\u25fc' in widget_terminal(
        Widget(state='found', parts=[Bar(percent=100.0, name='t', tone='good')]), color=False)
    assert '\u25fc' not in widget_terminal(
        Widget(state='found', parts=[Bar(percent=0.0, name='t', tone='good')]), color=False)


def test_note_command_text_and_gap_lines():
    """Note draws quiet, Command indented, Text as-is, Gap as a blank line."""
    widget = Widget(state='code', parts=[
        Text(text='Ask what you do.'),
        Gap(),
        Command(text='cct find "edit"'),
        Note(text='saved recipe found: x'),
    ])
    drawn = widget_terminal(widget, color=False)
    assert drawn == 'Ask what you do.\n\n    cct find "edit"\nsaved recipe found: x'


def test_break_ends_a_fragment_line_without_a_blank_line():
    """A Break ends the open fragment line; the next fragments start a new line."""
    widget = Widget(state='ask-create', parts=[
        Span(text='Tool loop: ', tone=''),
        Break(),
        Span(text='↳ auto: ', tone='quiet'),
    ])
    drawn = widget_terminal(widget, color=False).splitlines()
    assert drawn == ['Tool loop: ', '↳ auto: ']


def test_leading_gap_draws_a_leading_newline():
    """A leading Gap is the leading newline the search-hint message starts with."""
    widget = Widget(state='found', parts=[Gap(), Text(text='TOOL SEARCH')])
    assert widget_terminal(widget, color=False).startswith('\nTOOL SEARCH')


@pytest.mark.parametrize('tone', ['', 'good', 'warn', 'bad', 'quiet', 'accent'])
@pytest.mark.parametrize('color', [True, False])
def test_every_tone_part_draws_without_a_crash(tone, color):
    """No part with any allowed tone, the empty one included, may crash either draw."""
    widget = Widget(state='found', parts=[
        Title(text='TOOL SEARCH', step='step 1/3', label='FOUND', tone=tone),
        Topic(text='find tools'),
        Span(text='Tool loop: ', tone=tone),
        Bar(percent=50.0, name='web_shot', note='Take a shot.', tone=tone),
        Note(text='saved recipe found: x'),
        Command(text='cct find "edit"'),
        Text(text='plain line'),
    ])
    drawn = widget_terminal(widget, color=color)
    assert isinstance(drawn, str)
    if not color:
        assert '\x1b' not in drawn


def test_a_group_stands_after_the_name_in_its_own_colour():
    """`name [group]`: the notes stay in one column, and the group keeps its colour."""
    widget = Widget(state='found', parts=(Bar(name='ab', note='one', group='project', group_colour='blue'),
                                          Bar(name='abc', note='two')))
    assert widget_terminal(widget, color=False).split('\n') == ['  ab [project]  one', '  abc           two']
    drawn = widget_terminal(widget, color=True)
    assert '\x1b[38;5;75m[project]' in drawn
    again = widget_terminal_module.widget_terminal_regroup(drawn, {'project': 'pink'})
    assert again == drawn.replace('\x1b[38;5;75m[project]', '\x1b[38;5;211m[project]')
    assert widget_terminal_module.widget_terminal_regroup(drawn, {'plugin': 'pink'}) == drawn
    with pytest.raises(ValueError):
        Bar(group='project', group_colour='red')


def test_bar_without_a_tone_draws_in_the_good_colour():
    """A Bar with a percent and the default empty tone draws a good, green bar."""
    drawn = widget_terminal(
        Widget(state='found', parts=[Bar(percent=50.0, name='web_shot', note='Take a shot.')]),
        color=True)
    assert '\x1b[38;5;41m' in drawn


def test_color_none_follows_the_no_color_rule(monkeypatch):
    """color=None follows NO_COLOR and CLAUDE_RECIPE_SHOW_COLOR=0 like the painters."""
    widget = Widget(state='found', parts=[Text(text='x')])
    monkeypatch.setenv('NO_COLOR', '1')
    assert widget_terminal(widget) == 'x'
    monkeypatch.delenv('NO_COLOR')
    monkeypatch.setenv('CLAUDE_RECIPE_SHOW_COLOR', '0')
    assert widget_terminal(widget) == 'x'


def test_color_none_draws_colours_without_the_env(monkeypatch):
    """color=None draws colours when neither env switch is set."""
    widget = Widget(state='found', parts=[Note(text='saved recipe found: x')])
    monkeypatch.delenv('NO_COLOR', raising=False)
    monkeypatch.delenv('CLAUDE_RECIPE_SHOW_COLOR', raising=False)
    assert '\x1b[' in widget_terminal(widget)


def test_plain_removes_every_escape_sequence():
    """The plain text of a drawn line keeps the words and drops the colour codes."""
    assert _widget_terminal_plain('\x1b[1mHELLO\x1b[0m \x1b[38;5;75mWORLD\x1b[0m') == 'HELLO WORLD'


def test_cut_counts_visible_characters_and_keeps_colours():
    """A cut keeps the colour codes and ends with a reset; a short line is byte for byte."""
    drawn = '\x1b[1mHELLO\x1b[0m WORLD AND MORE'
    assert _widget_terminal_cut('short') == 'short'
    cut = _widget_terminal_cut(drawn, width=5)
    assert cut == '\x1b[1mHELLO\x1b[0m\x1b[0m'
    assert _widget_terminal_plain(cut) == 'HELLO'


def test_rebadge_colour_replaces_word_and_colour_only():
    """A coloured badge segment takes the new word on the new colour; the rest stays."""
    widget = Widget(state='code', parts=[
        Title(text='SEARCH FIRST', label='STOPPED', tone='bad'),
        Topic(text='report_build.py'),
    ])
    drawn = widget_terminal(widget, color=True)
    new = widget_terminal_rebadge(drawn, 'HELD', 'orange')
    assert new != drawn
    assert '\x1b[0m\x1b[1m\x1b[38;5;16m\x1b[48;5;208m[HELD]\x1b[0m' in new
    assert '[STOPPED]' not in new
    assert 'report_build.py' in new
    assert widget_terminal_rebadge(drawn, 'HELD', 'chartreuse') == drawn


def test_rebadge_plain_stays_plain():
    """Plain text keeps its shape: only the bracketed word changes."""
    widget = Widget(state='code', parts=[
        Title(text='SEARCH FIRST', label='STOPPED', tone='bad'),
        Topic(text='report_build.py'),
    ])
    plain = widget_terminal(widget, color=False)
    assert widget_terminal_rebadge(plain, 'HELD', 'orange') == (
        'SEARCH FIRST  [HELD]  "report_build.py"')


def test_rebadge_without_one_badge_comes_back_byte_for_byte():
    """No badge, or more than one, or a badge only on a later line: unchanged."""
    no_badge = 'DEPLOY  "x"\nnext line'
    assert widget_terminal_rebadge(no_badge, 'HELD', 'orange') == no_badge
    two = 'DEPLOY  [ONE]  [TWO]'
    assert widget_terminal_rebadge(two, 'HELD', 'orange') == two
    later = 'DEPLOY  "x"\nbody  [STOPPED]'
    assert widget_terminal_rebadge(later, 'HELD', 'orange') == later
