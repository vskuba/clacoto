"""Tests of the plain draw: the same words as the terminal draw, without colours."""

from clacoto.widget_.widget import Bar, Gap, Title, Topic, Widget
from clacoto.widget_.widget_plain import widget_plain
from clacoto.widget_.widget_terminal import widget_terminal


def test_plain_draw_has_no_escape_sequences():
    """The plain draw carries no escape sequence, whatever the parts."""
    widget = Widget(state='found', parts=[
        Title(text='TOOL SEARCH', label='FOUND', tone='good'),
        Topic(text='find tools'),
        Bar(percent=92.0, name='web_shot', note='Take a shot.', tone='good'),
    ])
    assert '\x1b' not in widget_plain(widget)


def test_plain_draw_matches_the_terminal_draw_with_colours_off():
    """The plain draw is the terminal draw with colours off, word for word."""
    widget = Widget(state='found', parts=[
        Title(text='TOOL SEARCH', label='FOUND', tone='good'),
        Topic(text='find tools'),
        Bar(percent=92.0, name='web_shot', note='Take a shot.', tone='good'),
        Gap(),
        Bar(percent=None, name='old_data', note='Old row.', tone='good'),
    ])
    assert widget_plain(widget) == widget_terminal(widget, color=False)


def test_plain_draw_of_empty_widget_is_empty():
    """A widget without parts draws as an empty string in the plain draw too."""
    assert widget_plain(Widget(state='silent')) == ''
