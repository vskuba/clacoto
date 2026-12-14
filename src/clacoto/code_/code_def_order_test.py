"""Checks for `code_def_order`: privates below publics, `__main__` last, and the safe fix."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from clacoto.code_.code_def_order import (CODE_DEF_ORDER_MAIN_LATE,
                                  CODE_DEF_ORDER_PUBLIC_LATE,
                                  code_def_order, code_def_order_fix,
                                  code_def_order_format)


def test_public_after_private_def_is_flagged(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            return 2
    ''')

    found = code_def_order(tmp_path)

    assert [(one['name'], one['kind'], one['after'], one['scope']) for one in found] == \
        [('public_one', CODE_DEF_ORDER_PUBLIC_LATE, '_helper', 'module')]
    assert found[0]['line'] == 5 and found[0]['after_line'] == 1


def test_header_constant_does_not_open_private_section(tmp_path):
    _file(tmp_path, 'mod.py', '''
        _LIMIT = 5


        def public_one():
            return _LIMIT
    ''')

    assert code_def_order(tmp_path) == []


def test_public_constant_after_private_def_is_flagged(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        PUBLIC = 2
    ''')

    found = code_def_order(tmp_path)

    assert [(one['name'], one['after']) for one in found] == [('PUBLIC', '_helper')]


def test_class_body_is_checked_own_scope(tmp_path):
    _file(tmp_path, 'mod.py', '''
        class Box:
            def __init__(self):
                return None


            def _priv(self):
                return 1


            def go(self):
                return 2
    ''')

    found = code_def_order(tmp_path)

    # a dunder does not open the section; one flag — the `go` method, scope `Box`.
    assert [(one['name'], one['after'], one['scope']) for one in found] == \
        [('go', '_priv', 'Box')]


def test_nested_functions_are_left_alone(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            def inner():
                return 1
            return inner
    ''')

    found = code_def_order(tmp_path)

    assert [one['name'] for one in found] == ['public_one']


def test_main_guard_must_be_last(tmp_path):
    _file(tmp_path, 'clean.py', '''
        def go():
            return 1


        if __name__ == '__main__':
            go()
    ''')
    _file(tmp_path, 'trailing.py', '''
        def go():
            return 1


        if __name__ == '__main__':
            go()


        def tail():
            return 2
    ''')

    assert code_def_order(tmp_path / 'clean.py') == []

    found = code_def_order(tmp_path / 'trailing.py')

    assert [(one['name'], one['kind'], one['after']) for one in found] == \
        [('__main__', CODE_DEF_ORDER_MAIN_LATE, 'tail')]


def test_broken_file_silent_missing_path_raises(tmp_path):
    (tmp_path / 'broken.py').write_text('def (:\n', encoding='utf-8')

    assert code_def_order(tmp_path) == []
    with pytest.raises(RuntimeError, match='no such path'):
        code_def_order(tmp_path / 'nope')


def test_format_shows_first_hit_then_every_one():
    found = [{'file': '/x/two.py', 'line': 5, 'name': 'PUBLIC', 'kind': CODE_DEF_ORDER_PUBLIC_LATE,
              'after': '_p', 'after_line': 1, 'scope': 'module'},
             {'file': '/x/two.py', 'line': 8, 'name': 'other', 'kind': CODE_DEF_ORDER_PUBLIC_LATE,
              'after': '_p', 'after_line': 1, 'scope': 'Box'}]

    assert code_def_order_format([]) == 'order is correct: privates below publics'

    short = code_def_order_format(found)
    assert 'PUBLIC (line 5) — public after private _p (line 1)' in short
    assert 'other (line 8)' not in short                 # first per file only
    assert 'files with violations: 1' in short

    full = code_def_order_format(found, full=True)
    assert 'other (line 8) in class Box' in full


def test_fix_moves_private_below_last_public(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def _other():
            return 2


        def public_one():
            return _helper() + _other()
    ''')

    report = code_def_order_fix(tmp_path / 'mod.py')

    assert report == [f"{tmp_path / 'mod.py'}: moved _helper, _other below public_one"]
    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    # the moved group keeps its relative order; calls from bodies stay safe
    assert text.index('def public_one') < text.index('def _helper') < text.index('def _other')
    assert code_def_order(tmp_path / 'mod.py') == []


def test_fix_keeps_decorators_and_leading_comments(tmp_path):
    _file(tmp_path, 'mod.py', '''
        import functools


        # a note about the helper
        @functools.lru_cache(maxsize=1)
        def _helper():
            return 1


        def public_one():
            return _helper()
    ''')

    report = code_def_order_fix(tmp_path / 'mod.py')

    assert report and ': manual:' not in report[0]
    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert '# a note about the helper\n@functools.lru_cache(maxsize=1)\ndef _helper():' in text
    assert text.index('def public_one') < text.index('# a note about the helper')
    assert code_def_order(tmp_path / 'mod.py') == []


def test_fix_section_headers_stay_with_what_they_introduce(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        # ── public API ──

        def public_one():
            return _helper()


        # ── implementation details ──

        def _tail():
            return 2
    ''')

    code_def_order_fix(tmp_path / 'mod.py')

    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert not text.startswith('\n')
    assert text.index('# ── public API ──') < text.index('def public_one')
    assert text.index('# ── implementation details ──') < text.index('def _tail')
    assert text.index('def public_one') < text.index('def _helper')
    assert code_def_order(tmp_path / 'mod.py') == []


def test_fix_main_guard_moves_to_the_very_end(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            return _helper()


        if __name__ == '__main__':
            print(public_one())


        def _tail():
            return 2
    ''')

    report = code_def_order_fix(tmp_path / 'mod.py')

    assert report == [f"{tmp_path / 'mod.py'}: moved _helper below public_one",
                      f"{tmp_path / 'mod.py'}: __main__ moved to the end"]
    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert text.rstrip().endswith('print(public_one())')
    assert text.index('def _tail') < text.index("if __name__ == '__main__':")
    assert code_def_order(tmp_path / 'mod.py') == []


def test_fix_main_guard_alone_moves(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def public_one():
            return 1


        if __name__ == '__main__':
            print(public_one())


        def _tail():
            return 2
    ''')

    report = code_def_order_fix(tmp_path / 'mod.py')

    assert report == [f"{tmp_path / 'mod.py'}: __main__ moved to the end"]
    assert code_def_order(tmp_path / 'mod.py') == []


def test_fix_refuses_decorator_dependency(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _wrap(func):
            return func


        @_wrap
        def public_one():
            return 1
    ''')

    _refused(tmp_path, '_wrap')


def test_fix_refuses_default_argument_dependency(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one(value=_helper()):
            return value
    ''')

    _refused(tmp_path, '_helper')


def test_fix_refuses_base_class_dependency(tmp_path):
    _file(tmp_path, 'mod.py', '''
        class _Base:
            pass


        class Public(_Base):
            pass
    ''')

    _refused(tmp_path, '_Base')


def test_fix_refuses_class_attribute_dependency(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        class Public:
            value = _helper()
    ''')

    _refused(tmp_path, '_helper')


def test_fix_refuses_module_level_statement_dependency(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        VALUE = _helper()


        def public_one():
            return VALUE
    ''')

    _refused(tmp_path, '_helper')


def test_fix_refuses_type_alias_dependency(tmp_path):
    _file(tmp_path, 'mod.py', '''
        class _Base:
            pass


        Alias = list[_Base]


        def public_one():
            return 1
    ''')

    _refused(tmp_path, '_Base')


def test_fix_refuses_annotation_without_future_import(tmp_path):
    _file(tmp_path, 'mod.py', '''
        class _Base:
            pass


        def public_one() -> _Base:
            return _Base()
    ''')

    _refused(tmp_path, '_Base')


def test_fix_allows_annotation_with_future_import(tmp_path):
    _file(tmp_path, 'mod.py', '''
        from __future__ import annotations


        class _Base:
            pass


        def public_one() -> _Base:
            return _Base()
    ''')

    report = code_def_order_fix(tmp_path / 'mod.py')

    assert report and ': manual:' not in report[0]
    assert code_def_order(tmp_path / 'mod.py') == []


def test_fix_allows_dependency_inside_the_moved_group(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _wrap(func):
            return func


        @_wrap
        def _helper():
            return 1


        def public_one():
            return _helper()
    ''')

    report = code_def_order_fix(tmp_path / 'mod.py')

    assert report == [f"{tmp_path / 'mod.py'}: moved _wrap, _helper below public_one"]
    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert text.index('def _wrap') < text.index('@_wrap') < text.index('def _helper')
    assert code_def_order(tmp_path / 'mod.py') == []


def test_fix_leaves_private_constants_in_the_header(tmp_path):
    _file(tmp_path, 'mod.py', '''
        _LIMIT = 5


        def _helper():
            return _LIMIT


        def public_one():
            return _helper()
    ''')

    code_def_order_fix(tmp_path / 'mod.py')

    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert text.index('_LIMIT = 5') < text.index('def public_one') < text.index('def _helper')
    assert code_def_order(tmp_path / 'mod.py') == []


def test_fix_moves_private_below_public_constant(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        PUBLIC = 2
    ''')

    report = code_def_order_fix(tmp_path / 'mod.py')

    assert report == [f"{tmp_path / 'mod.py'}: moved _helper below PUBLIC"]
    assert code_def_order(tmp_path / 'mod.py') == []


def test_fix_is_idempotent(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            return _helper()


        if __name__ == '__main__':
            print(public_one())
    ''')

    first = code_def_order_fix(tmp_path / 'mod.py')
    after_first = (tmp_path / 'mod.py').read_bytes()
    second = code_def_order_fix(tmp_path / 'mod.py')

    assert first and second == []
    assert (tmp_path / 'mod.py').read_bytes() == after_first


def test_fix_preserves_syntax_comments_and_blank_lines(tmp_path):
    _file(tmp_path, 'mod.py', '''
        """Module docstring."""
        import os


        def _helper():
            # inner comment stays
            return os.sep


        def public_one():
            return _helper()
    ''')

    code_def_order_fix(tmp_path / 'mod.py')

    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert text.startswith('"""Module docstring."""\nimport os\n')
    assert '# inner comment stays' in text
    assert '\n\n\ndef _helper():' in text          # two blank lines between top-level defs
    assert code_def_order(tmp_path / 'mod.py') == []


def test_fix_preserves_coding_cookie_and_final_newline(tmp_path):
    body = ('# -*- coding: latin-1 -*-\n'
            'def _helper():\n    return 1\n\n\n'
            'def public_one():\n    return _helper()\n')
    (tmp_path / 'mod.py').write_bytes(body.encode('latin-1'))

    report = code_def_order_fix(tmp_path / 'mod.py')

    assert report and ': manual:' not in report[0]
    raw = (tmp_path / 'mod.py').read_bytes()
    assert raw.startswith(b'# -*- coding: latin-1 -*-\n')
    assert raw.endswith(b'return 1\n') and not raw.endswith(b'\n\n')


def test_fix_preserves_missing_final_newline(tmp_path):
    (tmp_path / 'mod.py').write_text(
        'def public_one():\n    return 1\n\n\n'
        "if __name__ == '__main__':\n    public_one()\n\n\n"
        'def _tail():\n    return 2', encoding='utf-8')

    code_def_order_fix(tmp_path / 'mod.py')

    text = (tmp_path / 'mod.py').read_text(encoding='utf-8')
    assert not text.endswith('\n')
    assert text.endswith('public_one()')
    assert code_def_order(tmp_path / 'mod.py') == []


def test_fix_dry_shows_diff_and_writes_nothing(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            return _helper()
    ''')
    before = (tmp_path / 'mod.py').read_bytes()

    report = code_def_order_fix(tmp_path / 'mod.py', dry=True)

    assert (tmp_path / 'mod.py').read_bytes() == before
    assert f"{tmp_path / 'mod.py'}: moved _helper below public_one" in report
    diff = next(one for one in report if one.startswith('--- '))
    assert '+++ ' in diff and '@@' in diff
    assert 'def _helper():' in diff and 'def public_one():' in diff


def test_fix_class_scope_findings_are_manual(tmp_path):
    _file(tmp_path, 'mod.py', '''
        class Box:
            def _priv(self):
                return 1


            def go(self):
                return 2
    ''')

    _refused(tmp_path, 'class bodies')


def test_fix_broken_file_is_left_alone(tmp_path):
    (tmp_path / 'broken.py').write_text('def (:\n', encoding='utf-8')

    assert code_def_order_fix(tmp_path / 'broken.py') == []
    assert (tmp_path / 'broken.py').read_text(encoding='utf-8') == 'def (:\n'


def test_cli_check_default_fix_and_dry(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            return _helper()
    ''')
    target = str(tmp_path / 'mod.py')
    before = (tmp_path / 'mod.py').read_bytes()

    dry = _cli('--fix', '--dry', target)
    assert dry.returncode == 0 and '--- ' in dry.stdout
    assert (tmp_path / 'mod.py').read_bytes() == before

    check = _cli('--check', target)
    assert check.returncode == 1 and 'public_after_private' not in check.stdout
    assert (tmp_path / 'mod.py').read_bytes() == before

    plain = _cli(target)
    assert plain.returncode == 1 and plain.stdout == check.stdout

    fix = _cli('--fix', target)
    assert fix.returncode == 0 and 'moved _helper below public_one' in fix.stdout
    assert code_def_order(tmp_path / 'mod.py') == []

    again = _cli('--fix', target)
    assert again.returncode == 0 and 'nothing to move' in again.stdout


def test_cli_fix_refusal_exits_one(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _wrap(func):
            return func


        @_wrap
        def public_one():
            return 1
    ''')
    before = (tmp_path / 'mod.py').read_bytes()

    done = _cli('--fix', str(tmp_path / 'mod.py'))

    assert done.returncode == 1 and ': manual:' in done.stdout
    assert (tmp_path / 'mod.py').read_bytes() == before


# ── implementation details ──

def _file(root, name: str, code: str) -> None:
    (root / name).write_text(textwrap.dedent(code).lstrip(), encoding='utf-8')


def _refused(tmp_path, reason: str) -> None:
    """The file stays byte-identical and the report says `manual:` with the reason."""
    before = (tmp_path / 'mod.py').read_bytes()

    report = code_def_order_fix(tmp_path / 'mod.py')

    assert len(report) == 1 and ': manual:' in report[0] and reason in report[0]
    assert (tmp_path / 'mod.py').read_bytes() == before


def _cli(*args: str):
    """Run the module CLI over this checkout (the shared stand runs another copy)."""
    root = Path(__file__).resolve().parents[3]
    env = dict(os.environ, PYTHONPATH=f'{root / "src"}{os.pathsep}{root}')
    return subprocess.run([sys.executable, '-m', 'clacoto.code_.code_def_order', *args],
                          capture_output=True, text=True, env=env, timeout=60)
