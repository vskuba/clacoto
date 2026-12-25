"""`css_check` tests: the parse breakage is named in place, a whole file is untouched (offline, CSS in tmp_path).

We check parsing itself: one pass over strings, comments and braces. Files are
written only to `tmp_path`, no network/subprocesses; the CLI is run with `runpy`
over the same files. A separate block covers the pitfalls from
`docs/tool/css_check.md`: the order of powers (comment > string > braces) and the
deliberately forgiven unclosed string.
"""
import runpy
import sys

import pytest

from clacoto_tools.css_.css_check import CSS_CHECK_CHUNK, css_check, css_check_tree


def _css(tmp_path, name: str, text: str):
    """A `.css` in tmp_path; newlines written as-is (`newline=''` — otherwise CRLF dies)."""
    path = tmp_path / name
    path.write_text(text, encoding='utf-8', newline='')
    return path


# ————— whole file: the check must stay silent —————

def test_whole_file_is_intact_and_rules_counted(tmp_path):
    """Whole CSS: `intact`, empty `what`/`where`/`chunk`, rules counted."""
    path = _css(tmp_path, 'a.css', '.a { color: red; }\n\n.b { top: 0; }\n')

    assert css_check(path) == {'intact': True, 'what': '', 'where': '', 'chunk': '',
                               'rules': 2}


def test_path_accepts_str_as_well_as_path_object(tmp_path):
    """A string path and the same path as `Path` — the same answer (`Path` wrapper inside)."""
    path = _css(tmp_path, 'b.css', '.a { color: red; } }')

    assert css_check(str(path)) == css_check(path)
    assert css_check(str(path))['where'] == f'{path}:1'


def test_empty_file_is_intact_with_zero_rules(tmp_path):
    """An empty file is whole: emptiness is not a parse breakage, and there is no need to lie about it."""
    assert css_check(_css(tmp_path, 'e.css', ''))['intact'] is True
    assert css_check(_css(tmp_path, 'e.css', ''))['rules'] == 0


def test_braces_inside_comments_and_strings_do_not_spook(tmp_path):
    """A `}` in a comment and in a string — not braces: the file is whole, one rule."""
    text = '.a { /* closing } here */ content: "}"; color: red; }\n'

    answer = css_check(_css(tmp_path, 'ok.css', text))
    assert answer['intact'] is True and answer['rules'] == 1


# ————— comment —————

def test_unclosed_comment_is_named_with_line_and_chunk(tmp_path):
    """An unclosed `/*` eats the tail: the breakage, the line and the source line are named."""
    path = _css(tmp_path, 'c.css', '.a { color: red; }\n/* note\n.b { top: 0; }\n')

    answer = css_check(path)
    assert answer['intact'] is False
    assert answer['what'].startswith('unclosed comment')
    assert answer['where'] == f'{path}:2'
    assert answer['chunk'] == '/* note'


def test_multiline_and_empty_comments_are_valid(tmp_path):
    """A multiline comment and an empty `/**/` — fine; comment nesting is not imagined."""
    text = '/* a\n   b\n*/\n.a { /**/ color: red; }\n'

    assert css_check(_css(tmp_path, 'm.css', text))['intact'] is True


def test_comment_that_looks_nested_ends_at_first_close(tmp_path):
    """Comments are not nested: `/* /* */` is closed, what follows is code."""
    closed = css_check(_css(tmp_path, 'n1.css', '.a { /* /* */ color: red; }\n'))
    assert closed['intact'] is True and closed['rules'] == 1

    # and the same trick in the line below — an open comment: that is what gets found
    over = css_check(_css(tmp_path, 'n2.css', '.a { /* /*\n color: red; }\n'))
    assert over['what'].startswith('unclosed comment')


def test_stray_close_is_reported_and_located(tmp_path):
    """A stray `*/` — a comment tail reads as code; the place where it stands is found."""
    path = _css(tmp_path, 's.css', '.a { color: red; } /* note */ */\n')

    answer = css_check(path)
    assert answer['intact'] is False
    assert answer['what'].startswith('`*/` with no opening')
    assert answer['where'] == f'{path}:1'


def test_measured_case_comment_ran_over_its_line(tmp_path):
    """The case from `docs/tool/css_check.md`: a second `*/` inside comment text — there it is, on line 2."""
    path = _css(tmp_path, 'grid.css',
                '/* the edit in it changes every panel of the ecosystem. */\n'
                '   ⚠ No width ceiling: the city grid adds columns as it goes. */\n'
                '.data-page { width: 100%; padding: 24px 20px; }\n')

    answer = css_check(path)
    assert answer['intact'] is False and answer['what'].startswith('`*/` with no opening')
    assert answer['where'] == f'{path}:2'
    assert answer['chunk'].startswith('⚠')
    # ⚠ `rules` — a count of opening braces, not of what survived in the browser.
    assert answer['rules'] == 1


# ————— strings and comments in one pass (docs §4) —————

def test_comment_marker_inside_string_is_not_a_comment(tmp_path):
    """`content: "/*"` — a valid string: no comment opens, the file is whole."""
    answer = css_check(_css(tmp_path, 'q1.css', '.a { content: "/*"; color: red; }\n'))
    assert answer['intact'] is True and answer['rules'] == 1


def test_quote_inside_comment_is_not_a_string(tmp_path):
    """`/* "unclosed */` — a valid comment: a quote inside does not count as a string."""
    answer = css_check(_css(tmp_path, 'q2.css', '.a { /* "unclosed */ color: red; }\n'))
    assert answer['intact'] is True and answer['rules'] == 1


def test_brace_inside_string_does_not_open_or_close_a_block(tmp_path):
    """The string outranks braces: `content: "}"` does not close a block, `content: "{"` does not open one."""
    close = css_check(_css(tmp_path, 'q3.css', '.a { content: "}"; color: red; }\n'))
    assert close['intact'] is True and close['rules'] == 1

    opening = css_check(_css(tmp_path, 'q4.css', '.a { content: "{"; color: red; }\n'))
    assert opening['intact'] is True and opening['rules'] == 1


def test_escaped_quote_does_not_end_the_string(tmp_path):
    """An escaped quote does not close the string: `"}"` stays text inside the string."""
    answer = css_check(_css(tmp_path, 'q5.css', '.a { content: "\\"}"; color: red; }\n'))
    assert answer['intact'] is True and answer['rules'] == 1


def test_quoted_url_with_comment_marker_is_valid(tmp_path):
    """`url("http://x/*y")` — a string: a comment marker inside it is not a comment."""
    assert css_check(_css(tmp_path, 'q6.css',
                          '.a { background: url("http://x/*y"); color: red; }\n'))['intact'] is True


def test_unquoted_url_with_star_slash_is_still_valid(tmp_path):
    """`url(http://x/*y)` — a valid url-token; the check must not fall silent on it (see reason)."""
    assert css_check(_css(tmp_path, 'u.css',
                          '.a { background: url(http://x/*y); color: red; }\n'))['intact'] is True


# ————— deliberately forgiven: an unclosed string (docs §5) —————

def test_unclosed_string_is_not_a_file_breakage(tmp_path):
    """A forgotten quote costs one rule, not the whole tail: the file stays whole."""
    answer = css_check(_css(tmp_path, 'u1.css', '.a { content: "abc\n}\n.b { top: 0; }\n'))
    assert answer['intact'] is True and answer['rules'] == 2


def test_unclosed_string_does_not_swallow_next_line(tmp_path):
    """The string breaks at the newline: the next line parses as code — the stray `}` is visible."""
    answer = css_check(_css(tmp_path, 'u2.css', '.a { content: "abc\n}\n}\n'))
    assert answer['intact'] is False and answer['what'].startswith('stray `}`')


# ————— braces —————

def test_extra_closing_brace_is_located(tmp_path):
    """A stray `}` — the block closed twice; the line and the source line itself are named."""
    path = _css(tmp_path, 'x1.css', '.a { color: red; }\n\n.b { top: 0; }\n\n.x { y } }\n')

    answer = css_check(path)
    assert answer['intact'] is False and answer['what'].startswith('stray `}`')
    assert answer['where'] == f'{path}:5' and answer['chunk'] == '.x { y } }'


def test_unclosed_brace_points_at_the_still_open_one(tmp_path):
    """An unclosed `{`: the count is named and the place of the outermost open one, not the file end."""
    path = _css(tmp_path, 'x2.css', '.a {\n\n.b {\ncolor: red;\n')

    answer = css_check(path)
    assert answer['intact'] is False
    assert answer['what'].startswith('`{` unclosed (2 of them)')
    assert answer['where'] == f'{path}:1' and answer['chunk'] == '.a {'


def test_balanced_nested_at_rule_is_intact(tmp_path):
    """`@media` with a nested rule — a whole construct; two rules (counted by `{`)."""
    answer = css_check(_css(tmp_path, 'x3.css',
                            '@media (min-width: 700px) {\n  .a { color: red }\n}\n'))
    assert answer['intact'] is True and answer['rules'] == 2


def test_unclosed_brace_after_balanced_block_is_found(tmp_path):
    """Everything closed except the last brace: depth counts actual blocks."""
    answer = css_check(_css(tmp_path, 'x4.css', '.a { color: red; }\n.b { top: 0;\n'))
    assert answer['intact'] is False and answer['what'].startswith('`{` unclosed (1 of them)')


# ————— where/chunk: exactly how the place is named —————

def test_windows_line_endings_count_lines_right(tmp_path):
    """CRLF: newlines collapse when read, but the line number stays right."""
    path = tmp_path / 'crlf.css'
    path.write_bytes('.a { color: red; }\r\n\r\n.b { top: 0; }\r\n\r\n.x { y } }\r\n'.encode())

    answer = css_check(path)
    assert answer['where'] == f'{path}:5'
    assert answer['chunk'] == '.x { y } }'          # the \r at the line's tail was cut


def test_chunk_of_minified_file_is_cut_to_limit(tmp_path):
    """A minified file: the whole wall lies on one line — its start is taken into the output."""
    line = '.a{' + 'b:c;' * 200 + '} }'
    answer = css_check(_css(tmp_path, 'min.css', line))

    assert answer['intact'] is False
    assert answer['chunk'] == line[:CSS_CHECK_CHUNK]
    assert len(answer['chunk']) == CSS_CHECK_CHUNK


def test_undecodable_bytes_do_not_break_the_check(tmp_path):
    """Non-UTF-8 bytes are read with replacement: the check answers as usual, without crashing."""
    path = tmp_path / 'bin.css'
    path.write_bytes(b'.a { color: red; } \xff\xfe\n')

    answer = css_check(path)
    assert answer['intact'] is True and answer['rules'] == 1


# ————— tree walk —————

def test_tree_reports_only_broken_files(tmp_path):
    """From a tree only the broken ones return; whole files do not enter the answer at all."""
    good = _css(tmp_path, 'good.css', '.a { color: red; }\n')
    bad = _css(tmp_path, 'bad.css', '.a { color: red; } }\n')

    answers = css_check_tree(tmp_path)

    assert [one['where'] for one in answers] == [f'{bad}:1']
    assert all(not one['intact'] for one in answers)
    assert css_check(good)['intact'] is True


def test_tree_recurses_and_returns_sorted_order(tmp_path):
    """Nested directories are walked, the answer order — the path order (deterministic)."""
    (tmp_path / 'deep' / 'nested').mkdir(parents=True)
    _css(tmp_path / 'deep' / 'nested', 'z.css', '/* unclosed\n')
    _css(tmp_path, 'a.css', '.a { color: red; } */\n')

    answers = css_check_tree(tmp_path)

    assert [one['what'].split(' — ')[0] for one in answers] == \
        ['`*/` with no opening', 'unclosed comment']
    assert [one['where'].split(':')[-1] for one in answers] == ['1', '1']


def test_tree_pattern_narrows_what_is_checked(tmp_path):
    """`pattern` narrows the walk: foreign statics do not get into the answer, one's own do."""
    _css(tmp_path, 'app.css', '.a { color: red; }\n')
    (tmp_path / 'vendor').mkdir()
    _css(tmp_path / 'vendor', 'lib.less', '.v { top: 0; } }\n')

    assert css_check_tree(tmp_path) == []                       # *.css — all whole
    assert len(css_check_tree(tmp_path, pattern='*.less')) == 1


def test_tree_of_whole_tree_is_empty(tmp_path):
    """A tree of whole files — an empty list: "all clean" must be distinguishable from an error."""
    _css(tmp_path, 'one.css', '.a { color: red; }\n')
    (tmp_path / 'sub').mkdir()
    _css(tmp_path / 'sub', 'two.css', '@media print { .b { top: 0 } }\n')

    assert css_check_tree(tmp_path) == []


# ————— CLI: python -m css_.css_check —————

def _cli(monkeypatch, capsys, argv):
    """Running the module as the project's wrapper: fresh with `run_name='__main__'`, own arguments."""
    sys.modules.pop('clacoto_tools.css_.css_check', None)
    monkeypatch.setattr(sys, 'argv', ['css_check', *argv])
    runpy.run_module('clacoto_tools.css_.css_check', run_name='__main__')
    return capsys.readouterr().out


def test_cli_whole_file_names_rule_count(monkeypatch, capsys, tmp_path):
    """A whole file: "intact" and the rule count — by it they judge whether the builder burned it."""
    out = _cli(monkeypatch, capsys, [str(_css(tmp_path, 'a.css', '.a { color: red; }\n.b { top: 0; }\n'))])

    assert 'intact' in out and 'rules: 2' in out


def test_cli_broken_file_prints_place_and_line(monkeypatch, capsys, tmp_path):
    """A broken file: the output shows the path with the line, the breakage's name, and the line itself."""
    path = _css(tmp_path, 'b.css', '.a { color: red; }\n\n.x { y } }\n')

    out = _cli(monkeypatch, capsys, [str(path)])

    assert f'✗ {path}:3' in out and 'stray `}`' in out and '.x { y } }' in out


def test_cli_directory_sums_up_broken_files(monkeypatch, capsys, tmp_path):
    """A directory: the broken files are listed and their number named — the pipeline stands on it."""
    _css(tmp_path, 'ok.css', '.a { color: red; }\n')
    path = _css(tmp_path, 'no.css', '/* unclosed\n')

    out = _cli(monkeypatch, capsys, [str(tmp_path)])

    assert f'✗ {path}:1' in out and 'broken files: 1' in out


def test_cli_directory_all_whole_says_so(monkeypatch, capsys, tmp_path):
    """No breakage in the tree — an explicit "all CSS intact", not silence with zero lines."""
    _css(tmp_path, 'ok.css', '.a { color: red; }\n')

    assert 'all CSS intact' in _cli(monkeypatch, capsys, [str(tmp_path)])
