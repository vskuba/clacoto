#!/usr/bin/env python3
"""Checks for the deprecated `code_def_order` alias: old names, old behaviour.

Search: alias keeps working, code_def_order deprecation, old import still checks order.

The point of the alias is that nobody breaks while call sites move to `code_lint`, so
these tests pin the old surface: the order findings only, the old report lines, the
`--fix` engine, and the deprecation notice that greets whoever imports the module.
"""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

from clacoto.code_.code_def_order import (CODE_DEF_ORDER_MAIN_LATE,
                                          CODE_DEF_ORDER_PUBLIC_LATE,
                                          code_def_order, code_def_order_fix,
                                          code_def_order_format)
from clacoto.code_.code_lint import CODE_LINT_ORDER_KINDS, code_lint, code_lint_fix


def test_alias_reports_order_findings_only(tmp_path):
    """A file filthy by every pattern rule still yields just the order findings here.

    The old callers filter nothing — the pattern kinds would leak into their reports.
    """
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            return 2


        def __main__():
            return 3
    ''')

    found = code_def_order(tmp_path)

    assert [one['kind'] for one in found] == [CODE_DEF_ORDER_PUBLIC_LATE]
    assert found[0]['name'] == 'public_one' and found[0]['after'] == '_helper'
    assert all(one['kind'] in CODE_LINT_ORDER_KINDS for one in found)


def test_alias_main_late_constant_is_the_same_word():
    """The renamed constant carries the same kind word — old comparisons keep matching."""
    from clacoto.code_.code_lint import CODE_LINT_MAIN_LATE

    assert CODE_DEF_ORDER_MAIN_LATE == CODE_LINT_MAIN_LATE


def test_alias_fix_and_format_delegate(tmp_path):
    """The fixer and the formatter are the moved originals, not a paraphrase."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            return 2
    ''')
    spot = str(tmp_path / 'mod.py')

    assert code_def_order_fix(spot, dry=True) == code_lint_fix(spot, dry=True)
    assert code_def_order_fix(spot, dry=True) and code_def_order_fix(spot)
    assert code_def_order_format([]) == 'pattern is correct'


def test_import_prints_the_deprecation_notice_once():
    """Whoever imports the old module sees one honest line on stderr — code stays silent,
    and the toolchain hears it: `-W always` shows the DeprecationWarning too."""
    root = _root()

    got = subprocess.run(
        [sys.executable, '-W', 'always', '-c', 'import clacoto.code_.code_def_order'],
        capture_output=True, text=True, check=False,
        env=dict(os.environ, PYTHONPATH=f'{root / "src"}{os.pathsep}{root}'))

    assert got.returncode == 0
    assert 'deprecated' in got.stderr and 'code_lint' in got.stderr
    assert 'DeprecationWarning' in got.stderr


def test_cli_under_the_old_name_reports_like_code_lint(tmp_path):
    """`python -m clacoto.code_.code_def_order dir` — old command, same verdict, exit 1."""
    _file(tmp_path, 'mod.py', '''
        def _helper():
            return 1


        def public_one():
            return 2
    ''')
    root = _root()

    got = subprocess.run(
        [sys.executable, '-m', 'clacoto.code_.code_def_order', str(tmp_path / 'mod.py')],
        capture_output=True, text=True, check=False,
        env=dict(os.environ, PYTHONPATH=f'{root / "src"}{os.pathsep}{root}'))

    assert got.returncode == 1
    assert 'public after private' in got.stdout
    assert 'deprecated' in got.stderr


def _root() -> Path:
    """Repository root: two floors up from this file, for the subprocess PYTHONPATH."""
    return Path(__file__).resolve().parents[3]


def _file(root: Path, name: str, code: str) -> None:
    """A module written out of dedented text — fixtures are readable, not glued."""
    (root / name).write_text(textwrap.dedent(code).lstrip('\n'), encoding='utf-8')
