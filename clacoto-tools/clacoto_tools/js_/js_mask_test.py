"""Tests of the JS-text dimmer: noise switched off, positions and newlines stayed put."""
import textwrap

from clacoto_tools.js_.js_mask import js_mask_text


def test_strings_and_comments_are_blanked_but_positions_survive():
    """A string and a comment are dimmed, the text length is the same, the rest reads as before."""
    text = textwrap.dedent('''
        const url = 'https://host/it.skip';   // it.skip('dead', noop);
        const keep = "another .skip( case";
    ''')
    masked, comments = js_mask_text(text)

    assert len(masked) == len(text)
    assert masked.count('\n') == text.count('\n')
    assert '.skip' not in masked and 'https' not in masked
    assert 'const url' in masked and 'const keep' in masked
    assert [one['text'] for one in comments] == ["it.skip('dead', noop);"]


def test_comment_marker_inside_a_string_is_not_a_comment():
    """A `//` inside a string does not start a comment: the string's tail stays code."""
    masked, comments = js_mask_text('const a = "https://x"; const b = 1; // tail\n')

    assert 'const b = 1' in masked
    assert [one['text'] for one in comments] == ['tail']


def test_regex_literal_is_blanked_and_division_is_not():
    """A slash after an operator is a regex literal, after a value it is division."""
    masked, _ = js_mask_text('const re = /it\\.skip/; const half = total / 2; // ok\n')

    assert 'it' not in masked.split(';')[0] and 'total / 2' in masked


def test_unterminated_quote_blanks_to_the_end_of_the_line():
    """A quote with no closing one swallows the whole rest of the line, last character included."""
    masked, _ = js_mask_text("const a = 'unterminated .skip x\nconst b = 1;")
    assert '.skip' not in masked
    assert 'unterminated' not in masked
    assert 'const b = 1' in masked
    masked, _ = js_mask_text("const a = 'ends-at-eof")
    assert masked == "const a = '" + ' ' * len('ends-at-eof')


def test_template_literal_and_block_comment():
    """A template string and a `/* */` block are dimmed whole, multiline-ness is kept."""
    text = 'const t = `a\nb .skip( x`;\n/* it.skip(y);\n   and here */\nconst z = 1;\n'
    masked, comments = js_mask_text(text)

    assert '.skip' not in masked and masked.count('\n') == text.count('\n')
    assert [one['text'] for one in comments] == ['it.skip(y);\n   and here']
