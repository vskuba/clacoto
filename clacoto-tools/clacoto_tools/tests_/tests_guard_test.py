"""Tests for tests_guard: the guard sees code but not explanations — without network.

Here it is all AST and regexes, no live repository files are read: samples are either
functions of this file (inspect works on them) or files in tmp_path.
"""
import pytest

import clacoto_tools.tests_.tests_guard as guard


# ————— code without explanations —————


def test_code_keeps_literals_and_drops_docstring_and_comments():
    """Code and string letters stay; what is written about the code disappears."""
    out = guard.tests_guard_code(_sample_worker)

    assert 'explained' not in out          # docstring
    assert 'subscribed' not in out            # comment
    assert 'helper()' in out                # a string literal is part of the code
    assert '_called_for_real' in out        # the body is in place


def test_code_strips_docstrings_at_every_level(tmp_path):
    """Module, class, method: an empty documented body is cleaned at any depth."""
    path = tmp_path / 'sample.py'
    path.write_text(
        '"""Explanation of purpose at module level."""\n'
        '\n'
        '\n'
        'class C:\n'
        '    """Explanation of the class structure."""\n'
        '\n'
        '    def m(self):\n'
        '        """Explanation of the method contract."""\n'
        '        return MARKER_VALUE\n',
        encoding='utf-8',
    )

    out = guard.tests_guard_code(path)

    assert 'Explanation' not in out
    assert 'MARKER_VALUE' in out


def test_code_target_can_be_whole_module():
    """A whole module is also a target: the module docstring removed, code in place."""
    out = guard.tests_guard_code(guard)

    assert 'Acceptance guard' not in out
    assert 'def tests_guard_text' in out


def test_code_raises_when_path_missing(tmp_path):
    with pytest.raises(ValueError, match='no such file'):
        guard.tests_guard_code(tmp_path / 'nope' / 'gone.py')


def test_code_raises_when_source_unreadable():
    """A built-in function has no source — an honest ValueError, not an inspect traceback."""
    with pytest.raises(ValueError, match='cannot be read'):
        guard.tests_guard_code(len)


# ————— calls —————


def test_calls_sees_only_real_calls():
    """Mentioned in a comment, string or docstring — not a call; only the AST walk counts."""
    assert guard.tests_guard_calls(_sample_worker) == {'_called_for_real'}


def test_calls_includes_attribute_paths(tmp_path):
    """Dotted chains — a separate call name: obj.bar is obj.bar, not bar."""
    path = tmp_path / 'calls.py'
    path.write_text(
        'import os\n'
        '\n'
        'foo()\n'
        'obj.bar()\n'
        'os.path.join("a", "b")\n'
        'mention_without_call\n',
        encoding='utf-8',
    )

    assert guard.tests_guard_calls(path) == {'foo', 'obj.bar', 'os.path.join'}


def test_declared_but_not_called_is_invisible_to_calls(tmp_path):
    """The test case from the docstring: the name is declared nearby and present in text, but absent from calls."""
    path = tmp_path / 'subscribe.py'
    path.write_text(
        'def _telegram_notify_login():\n'
        '    return None\n'
        '\n'
        '\n'
        'def subscribe():\n'
        '    # subscription to _telegram_notify_login removed, explanation here\n'
        '    return None\n',
        encoding='utf-8',
    )

    code = guard.tests_guard_code(path)
    calls = guard.tests_guard_calls(path)

    assert '_telegram_notify_login' in code      # honest: the declaration nearby exists
    assert '_telegram_notify_login' not in calls  # correct: it is absent from calls


# ————— call arguments —————


def test_kwargs_captures_call_style_across_two_calls(tmp_path):
    """mail=True and initiative=build(...) from different calls of one name — one answer."""
    path = tmp_path / 'notify.py'
    path.write_text(
        'send(1, 2)          # positional arguments are not call arguments\n'
        'send(mail=True)\n'
        'send(initiative=build("x"))\n'
        'send(**splat)       # kw.arg=None — not a named argument\n',
        encoding='utf-8',
    )

    # value text — via ast.unparse, it normalizes literal quotes
    assert guard.tests_guard_kwargs(path) == {'send': {'mail': 'True', 'initiative': "build('x')"}}


def test_kwargs_narrows_by_call_name(tmp_path):
    """call='send' — only send; no name — empty answer, not an error."""
    path = tmp_path / 'notify2.py'
    path.write_text('send(mail=True)\nother(flag=False)\n', encoding='utf-8')

    assert guard.tests_guard_kwargs(path, 'send') == {'send': {'mail': 'True'}}
    assert guard.tests_guard_kwargs(path, 'absent') == {}


# ————— non-python text —————


def test_text_drops_sql_and_shell_comments():
    """`--` and `#` at line start — SQL and shell comments; they are absent from the guard."""
    out = guard.tests_guard_text('SELECT id\n-- explanation\n# hash comment\nFROM t\n')

    assert 'explanation' not in out
    assert 'hash comment' not in out
    assert 'SELECT id' in out and 'FROM t' in out


def test_text_drops_block_and_html_comments():
    """/* */ from CSS and <!-- --> from markup folded to a space, the code around intact."""
    out = guard.tests_guard_text('a /* why */ b <!-- hidden --> c')

    assert 'why' not in out and 'hidden' not in out
    assert 'a' in out and 'b' in out and 'c' in out


def test_text_keeps_hash_inside_line():
    """# mid-line — a css color or markup anchor, not a comment: it stays."""
    out = guard.tests_guard_text('color: #fff;\nurl = "page#anchor"\n')

    assert '#fff' in out and '#anchor' in out


def test_text_double_slash_respects_protocol_and_division():
    """`//` is a comment, but not https:// and not a//b: the guard looks at what stands before the slashes."""
    out = guard.tests_guard_text('url = "https://example.com"\nx = b // comment\ny = a//b\n')

    assert 'comment' not in out
    assert 'https://example.com' in out
    assert 'a//b' in out


# ————— found divergences —————


def test_code_raises_value_error_on_unparsable_source(tmp_path):
    path = tmp_path / 'broken.py'
    path.write_text('def (:\n', encoding='utf-8')

    with pytest.raises(ValueError):
        guard.tests_guard_code(path)


def test_text_drops_sql_comment_inside_line():
    out = guard.tests_guard_text('SELECT id FROM t -- query explanation')

    assert 'explanation' not in out


# ————— target samples —————


def _called_for_real():
    return None


def _sample_worker():
    """Here it is explained that _declared_but_dead is no longer called."""
    # _declared_but_dead is not subscribed — see history
    'dereferencing "helper()" is just a string'
    return _called_for_real()
