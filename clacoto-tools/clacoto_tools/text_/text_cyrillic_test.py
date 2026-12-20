"""Tests for `text_cyrillic`: a character is judged by the whole U+0400–U+04FF block, offline.

The module is a pure function over a string — no live systems; what gets
checked is exactly why the module exists: `[а-я]` misses `ё` and non-Russian
letters, the block does not.
"""
import re

from clacoto_tools.text_.text_cyrillic import TEXT_CYRILLIC_RE, text_cyrillic_has


def test_text_cyrillic_has_catches_yo_which_a_ya_range_misses():
    """`ё` moved to U+0451: the familiar `[а-яА-Я]` does not see it, the module does."""
    assert re.search('[а-яА-Я]', 'ё') is None          # that very wrong tell
    assert text_cyrillic_has('ещё') is True
    assert text_cyrillic_has('ЁЛКА') is True


def test_text_cyrillic_has_catches_non_russian_letters():
    """Ukrainian, Belarusian and Serbian letters — same block, same answer."""
    for letter in 'іїєґўљњћј':
        assert text_cyrillic_has(f'ok {letter} ok') is True, letter


def test_text_cyrillic_has_whole_block_but_not_the_supplement():
    """Block boundaries are inclusive; the Cyrillic Supplement (U+0500+) is deliberately out."""
    assert text_cyrillic_has(chr(0x0400)) is True
    assert text_cyrillic_has(chr(0x04FF)) is True
    assert text_cyrillic_has(chr(0x0500)) is False


def test_text_cyrillic_has_false_on_latin_punctuation_and_empty():
    """English, typography and emptiness — False: no foreign letters."""
    for text in ("I'm writing first because you liked me", '42!? — ok «» °', '', ' '):
        assert text_cyrillic_has(text) is False, text


def test_text_cyrillic_has_false_on_non_string():
    """Non-strings are not judged: neither `None`, nor bytes, nor numbers — False only."""
    for value in (None, b'\xd0\x9f\xd1\x80\xd0\xb8\xd0\xb2\xd0\xb5\xd1\x82', 42, ['hello']):
        assert text_cyrillic_has(value) is False, value


def test_text_cyrillic_has_marks_alphabet_not_language():
    """A Latin quote with a Cyrillic surname — Cyrillic is present, the call is the caller's."""
    assert text_cyrillic_has('Tolstoy wrote «Война и мир» in 1869') is True


def test_text_cyrillic_re_is_single_letter_class():
    """The regex itself is a single-character class: any match is one symbol long."""
    match = TEXT_CYRILLIC_RE.search('abc Ї def')
    assert match is not None and match.end() - match.start() == 1
