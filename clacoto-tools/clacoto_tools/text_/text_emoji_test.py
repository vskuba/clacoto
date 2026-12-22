"""Tests for `text_emoji`: repairing mis-parsed pairs (`ὠ9` → 😉) — offline, pure string.

What gets checked is the arithmetic of rebuilding the code point, the boundaries
of the head range, and the promise not to touch text with nothing to fix (same
object).
"""
from clacoto_tools.text_.text_emoji import text_emoji_fix, text_emoji_same


def test_text_emoji_fix_restores_winking_face():
    """`U+1F60` + '9' — the very pair from the module header: back to U+1F609."""
    assert text_emoji_fix('talking? ' + chr(0x1F60) + '9') == 'talking? \U0001F609'


def test_text_emoji_fix_uppercase_and_lowercase_tail():
    """The code point's fifth digit in either case: both `ὄD` and lowercase."""
    assert text_emoji_fix(chr(0x1F44) + 'D') == '\U0001F44D'          # 👍
    assert text_emoji_fix(chr(0x1F04) + 'd') == chr(0x1F04D)          # the same arithmetic in lowercase


def test_text_emoji_fix_boundaries_of_head_range():
    """Heads 0x1F00 and 0x1FAF are inclusive: code points U+1F000 and U+1FAFF."""
    assert text_emoji_fix(chr(0x1F00) + '0') == chr(0x1F000)
    assert text_emoji_fix(chr(0x1FAF) + 'F') == chr(0x1FAFF)


def test_text_emoji_fix_head_above_range_untouched():
    """The Greek tail (0x1FB0+) is not an emoji code point, must not unescape."""
    mangled = chr(0x1FB0) + 'F'
    assert text_emoji_fix(mangled) == mangled


def test_text_emoji_fix_head_without_hex_tail_untouched():
    """A head without a tail (or with a non-digit) is a real character, not a pair."""
    for tail in ('', '!', 'g', ' ', '-'):
        assert text_emoji_fix(chr(0x1F60) + tail) == chr(0x1F60) + tail, tail


def test_text_emoji_fix_head_without_tail_returns_same_object():
    """A head with no valid hex tail has nothing to fix and keeps the original object."""
    text = chr(0x1F60) + '!'
    assert text_emoji_fix(text) is text


def test_text_emoji_fix_several_pairs_in_one_line():
    """Several pairs in one line — each rebuilt in its place, order intact."""
    line = chr(0x1F60) + '9' + ' ok ' + chr(0x1F44) + 'D' + '!'
    assert text_emoji_fix(line) == '\U0001F609 ok \U0001F44D!'


def test_text_emoji_fix_returns_same_object_when_clean():
    """Nothing to fix — the same object, no rebuild: calling it is cheap."""
    for clean in ('ok', 'no emoji here — just text «»', ''):
        assert text_emoji_fix(clean) is clean


def test_text_emoji_fix_non_string_returned_as_is():
    """Non-strings are untouched entirely: `None` and a number pass through."""
    for value in (None, 42):
        assert text_emoji_fix(value) is value


def test_text_emoji_fix_is_idempotent():
    """Fixed text is already clean: a second pass changes nothing and does not rebuild."""
    fixed = text_emoji_fix(chr(0x1F60) + '9' + chr(0x1F44) + 'D')
    assert fixed == '\U0001F609\U0001F44D'
    assert text_emoji_fix(fixed) is fixed


def test_text_emoji_same_is_the_one_door():
    """`text_emoji_same` today is `text_emoji_fix` with no surprises."""
    assert text_emoji_same('hi ' + chr(0x1F60) + '9') == 'hi \U0001F609'
    assert text_emoji_same('plain') == 'plain'
