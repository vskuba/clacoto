"""Tests of the three-line hook message: the look, the colours, the cuts."""
from clacoto.widget_.widget_message import WIDGET_MESSAGE_WIDTH, widget_message
from clacoto.widget_.widget_plain import widget_plain
from clacoto.widget_.widget_terminal import widget_terminal


def test_message_plain_draw_is_the_three_lines():
    """Plain: NAME [BADGE] "subject", the why, the command with its arrow."""
    widget = widget_message('SEARCH FIRST', 'STOPPED', 'bad', 'report_build.py',
                            'no tool search in the last hour', 'cct find "…"',
                            state='code')
    assert widget.state == 'code'
    assert widget_plain(widget) == (
        'SEARCH FIRST  [STOPPED]  "report_build.py"\n'
        'no tool search in the last hour\n'
        '→ cct find "…"')


def test_message_without_command_is_two_lines():
    """No command: the third line is left out, not drawn empty."""
    widget = widget_message('HOOK', 'BROKEN', 'warn', 'deploy',
                            'the check was skipped: RuntimeError')
    assert widget_plain(widget) == (
        'HOOK  [BROKEN]  "deploy"\n'
        'the check was skipped: RuntimeError')


def test_message_colours_name_why_and_command():
    """Coloured: NAME bold 208, why dim gray, command line base blue."""
    widget = widget_message('SEARCH FIRST', 'STOPPED', 'bad', 'report_build.py',
                            'no tool search in the last hour', 'cct find "…"')
    drawn = _drawn(widget, color=True)
    lines = drawn.split('\n')
    assert lines[0].startswith('\x1b[0m\x1b[1m\x1b[38;5;208mSEARCH FIRST\x1b[0m')
    assert '\x1b[0m\x1b[1m\x1b[38;5;231m"report_build.py"\x1b[0m' in lines[0]
    assert lines[1] == '\x1b[0m\x1b[2m\x1b[38;5;245mno tool search in the last hour\x1b[0m'
    assert lines[2] == '\x1b[38;5;75m→ cct find "…"\x1b[0m'


def test_message_no_colour_env_draws_the_badge_as_plain_text(monkeypatch):
    """Under NO_COLOR the draw has no escape at all, and the badge is [BADGE]."""
    monkeypatch.setenv('NO_COLOR', '1')
    widget = widget_message('SEARCH FIRST', 'STOPPED', 'bad', 'report_build.py',
                            'no tool search in the last hour', 'cct find "…"')
    drawn = _drawn(widget)
    assert '\x1b' not in drawn
    assert drawn.splitlines()[0] == 'SEARCH FIRST  [STOPPED]  "report_build.py"'

    monkeypatch.delenv('NO_COLOR')
    monkeypatch.setenv('CLAUDE_RECIPE_SHOW_COLOR', '0')
    assert '\x1b' not in _drawn(widget)


def test_message_subject_never_carries_a_break_or_an_escape():
    """A line break and escape sequences in user data become spaces."""
    widget = widget_message('STRAY FILE', 'STOPPED ONCE', 'bad',
                            'shot\n\x1b[31m.png', 'a temporary file lands in the project',
                            '/tmp/acme-scratch/shot.png')
    drawn = widget_plain(widget)
    assert drawn.splitlines()[0] == 'STRAY FILE  [STOPPED ONCE]  "shot [31m.png"'
    assert '\x1b' not in drawn and '\n' not in drawn.splitlines()[0]


def test_message_long_subject_is_cut_to_one_line_with_an_ellipsis():
    """A subject that would wrap the header is cut, with an ellipsis at the end."""
    long_subject = 'x' * 200
    widget = widget_message('SEARCH FIRST', 'STOPPED', 'bad', long_subject,
                            'no tool search in the last hour', 'cct find "…"')
    drawn = widget_plain(widget)
    head = drawn.splitlines()[0]
    assert len(head) <= WIDGET_MESSAGE_WIDTH
    assert head.endswith('…"')
    assert head.startswith('SEARCH FIRST  [STOPPED]  "xxx')


def test_message_empty_subject_falls_back_to_a_question_mark():
    """No subject at all: a `?` keeps the header honest instead of quoting nothing."""
    widget = widget_message('HOOK', 'BROKEN', 'warn', '  ', 'the check was skipped: RuntimeError')
    assert widget_plain(widget).splitlines()[0] == 'HOOK  [BROKEN]  "?"'


def test_message_why_and_command_are_cut_to_one_line():
    """A why or command with a line break in it stays on its own line."""
    widget = widget_message('TESTS', 'STOPPED', 'bad', 'pytest',
                            'the run is outside\nthe sandbox',
                            'python -m clacoto_tools.tests_.tests_sandbox -- pytest\n…')
    drawn = widget_plain(widget)
    assert len(drawn.splitlines()) == 3
    assert drawn.splitlines()[1] == 'the run is outside the sandbox'
    assert drawn.splitlines()[2] == '→ python -m clacoto_tools.tests_.tests_sandbox -- pytest …'


def _drawn(widget, **kwargs):
    return widget_terminal(widget, **kwargs)


