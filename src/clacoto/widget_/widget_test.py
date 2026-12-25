"""Tests of the widget parts: frozen dataclasses and the tone vocabulary."""

from dataclasses import FrozenInstanceError

import pytest

from clacoto.widget_.widget import Bar, Command, Gap, Note, Span, Text, Title, Topic, Widget


def test_widget_defaults_to_no_parts():
    """A widget made with only a state has no parts and prints nothing."""
    assert Widget(state='found').parts == ()


def test_parts_are_frozen():
    """A part cannot be changed after it is made, so a widget is a fact."""
    with pytest.raises(FrozenInstanceError):
        Title(text='TOOL SEARCH').text = 'OTHER'


def test_title_defaults_to_no_step_no_label():
    """A title without step or label draws neither a marker nor a badge."""
    title = Title(text='TOOL SEARCH')
    assert title.step == '' and title.label == '' and title.tone == ''


def test_unknown_tone_is_rejected():
    """A tone outside the five words of meaning is a typo, not a colour."""
    with pytest.raises(ValueError):
        Bar(percent=50.0, name='tool', tone='green')


def test_bar_defaults_to_no_percent():
    """A candidate without a weight has percent None and draws no bar."""
    assert Bar(name='tool').percent is None


def test_span_defaults_to_base_tone():
    """A fragment without a tone is plain base text, restored after it."""
    span = Span(text='the tool now')
    assert span.tone == '' and span.base_after is True


def test_gap_and_text_parts_carry_no_extra_fields():
    """Gap is only a blank line; Text is only the line as it stands."""
    assert Gap() is not None
    assert Text(text='line').text == 'line'


def test_note_and_command_and_topic_keep_their_text():
    """Note, Command and Topic are single-text parts with no other state."""
    assert Note(text='note').text == 'note'
    assert Command(text='cct find').text == 'cct find'
    assert Topic(text='find tools').text == 'find tools'
