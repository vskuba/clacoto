"""Checks for `text_short`: one line, within the limit, the tail an ellipsis — offline.

The module's promise is the fold-then-cut order and the bound itself: the answer
never grows past the limit, a text that fits comes back whole, and the marks —
the default `'…'` or a passed one — cost room out of the limit, not on top of it.
"""
from clacoto_tools.text_.text_short import text_short


def test_text_short_folds_whitespace_and_keeps_short_text_whole():
    """A fitting text comes back on one line: runs of space fold, edges disappear."""
    assert text_short('  hello   world  ', 100) == 'hello world'
    assert text_short('a\nb\tc', 100) == 'a b c'


def test_text_short_cuts_the_tail_into_an_ellipsis_within_the_limit():
    """Too long — the kept part plus the mark never pass the limit itself."""
    got = text_short('abcdefghij', 5)
    assert got == 'abcd…'
    assert len(got) <= 5


def test_text_short_folds_before_it_cuts():
    """The fold runs first: the limit measures the one line the text becomes."""
    # 'a b' is three characters — it fits although the source has twelve.
    assert text_short('a\nb\n', 3) == 'a b'


def test_text_short_strips_the_space_before_the_mark():
    """A word boundary inside the kept room: no space strands the mark off the tail."""
    assert text_short('abc d efgh', 5) == 'abc…'


def test_text_short_text_of_exactly_the_limit_is_not_cut():
    """`len == limit` fits: the ellipsis appears only when something is actually lost."""
    assert text_short('abcd', 4) == 'abcd'
    assert text_short('abcde', 4) == 'abc…'


def test_text_short_none_and_numbers_are_legal_input():
    """`None` is empty text, a number is its `str` — never a crash."""
    assert text_short(None, 5) == ''
    assert text_short(42, 5) == '42'


def test_text_short_a_limit_without_room_gives_empty():
    """A limit of 0 or less keeps no character — emptiness, not a negative slice."""
    assert text_short('abcdef', 0) == ''
    assert text_short('abcdef', -3) == ''


def test_text_short_a_longer_mark_costs_room_out_of_the_limit():
    """The passed mark counts inside the limit: fewer kept characters, same bound."""
    assert text_short('abcdefgh', 5, ellipsis='...') == 'ab...'
    assert text_short('ab', 5, ellipsis='...') == 'ab'          # fits — no mark
    assert len(text_short('abcdefgh', 3, ellipsis='...')) == 3  # room 0 — the mark trims


def test_text_short_a_string_limit_is_read_as_a_number():
    """A limit arriving from a config string works like the integer it names."""
    assert text_short('abcdef', '4') == 'abc…'
