"""Tests for Meet caption merging — offline, no browser."""
from clacoto_tools.browser.browser_meet import browser_meet_format, browser_meet_merge


def test_growing_phrase_replaces_and_does_not_duplicate():
    t = []
    browser_meet_merge(t, [['Anna', 'Hi there, let us']])
    browser_meet_merge(t, [['Anna', 'Hi there, let us start the meeting']])
    assert t == [['Anna', 'Hi there, let us start the meeting']]


def test_another_speaker_is_appended():
    t = []
    browser_meet_merge(t, [['Anna', 'Hello']])
    browser_meet_merge(t, [['Anna', 'Hello'], ['Ivan', 'Good day']])
    assert t == [['Anna', 'Hello'], ['Ivan', 'Good day']]


def test_the_same_snapshot_unchanged_is_empty():
    t = []
    browser_meet_merge(t, [['Anna', 'Hello everyone']])
    assert browser_meet_merge(t, [['Anna', 'Hello everyone']]) == []


def test_an_end_edit_of_the_phrase_does_not_duplicate():
    t = []
    browser_meet_merge(t, [['Anna', 'We need to review the contract terms today']])
    browser_meet_merge(t, [['Anna', 'We need to review the contract terms today, okay?']])
    assert len(t) == 1 and t[0][1].endswith('okay?')


def test_empty_text_is_skipped():
    t = []
    assert browser_meet_merge(t, [['Anna', '  ']]) == [] and t == []


def test_format_name_colon_text():
    assert browser_meet_format([['Anna', 'Hello'], ['', 'echo']]) == 'Anna: Hello\n?: echo\n'
