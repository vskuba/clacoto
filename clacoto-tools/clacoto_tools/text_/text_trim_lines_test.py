"""Tests for `text_trim_lines`: the limit counts whole lines including newlines — offline.

The module's main promise is not to cut a line mid-word; what gets checked is
that newlines count against the quota, the edge cases, and that text inside
the limit comes back as is (with edges removed by `strip`).
"""
import pytest

from clacoto_tools.text_.text_trim_lines import text_trim_lines


def test_text_trim_lines_text_inside_limit_returned_stripped():
    """Everything fit — only `strip` on the edges, internal newlines intact."""
    assert text_trim_lines('  hello world  ', 100) == 'hello world'
    assert text_trim_lines('a\nb\n', 10) == 'a\nb'


def test_text_trim_lines_empty_and_none_are_legal_input():
    """`None` and empty are legal input: an empty string, not an exception."""
    assert text_trim_lines(None, 5) == ''
    assert text_trim_lines('', 5) == ''


def test_text_trim_lines_whole_lines_only_first_lines_kept():
    """The tail is dropped whole; whole lines from the start — up to the limit."""
    text = 'ab\ncd\nef'
    assert text_trim_lines(text, 8) == 'ab\ncd\nef'    # fits exactly (len == limit)
    assert text_trim_lines(text, 6) == 'ab\ncd'
    assert text_trim_lines(text, 3) == 'ab'


def test_text_trim_lines_newlines_counted_in_quota():
    """A newline costs characters: between kept lines it is counted (docstring)."""
    # 'abc' + '\n' + 'de' = 6 characters; limit 5 does not fit the second — only 'abc'.
    assert text_trim_lines('abc\nde', 5) == 'abc'
    assert text_trim_lines('abc\nde', 6) == 'abc\nde'


def test_text_trim_lines_first_line_longer_than_limit_gives_empty():
    """Wrapping the first line is not allowed — emptiness instead of half of it (module header)."""
    assert text_trim_lines('abcdef\ncd', 3) == ''
    assert text_trim_lines('abcd\nef', 2) == ''


def test_text_trim_lines_zero_limit_gives_empty():
    """Limit 0 — nothing fits, and that is neither a division nor a crash."""
    assert text_trim_lines('a\nb', 0) == ''


def test_text_trim_lines_number_becomes_its_text():
    """The module coerces non-strings with `str` — the number 42 is '42' (docstring on input)."""
    assert text_trim_lines(42, 5) == '42'


def test_text_trim_lines_first_line_exactly_limit_fits():
    """First line equals the limit — it fits whole, with no right-edge cutting."""
    assert text_trim_lines('abcd\nef', 4) == 'abcd'
