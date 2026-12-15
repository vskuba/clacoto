#!/usr/bin/env python3
"""⚠ DeprecationWarning: use `code_.code_lint` — the order rules moved there whole.

Search: check function order, code_def_order old name, deprecated def order check.

The moved rules — findings, report lines, the `--fix` engine — are byte-for-byte the
ones this module had, so a call site written against the old name keeps working until
it is rewritten. The names here are thin: `code_lint` filtered to the order kinds, the
same formatter, the same fixer. New code must import `code_lint` — `docs/tool_pattern.md`.

Run: python -m clacoto.code_.code_def_order <file|dir> [--json] [--full] [--fix]
"""
import sys
import warnings
from pathlib import Path

if __package__ in (None, ''):
    sys.path[:0] = [str(p) for p in Path(__file__).resolve().parents[3:0:-1]]
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

from clacoto.code_.code_lint import (  # noqa: E402
    CODE_LINT_MAIN_LATE as CODE_DEF_ORDER_MAIN_LATE,
    CODE_LINT_ORDER_KINDS,
    CODE_LINT_PUBLIC_LATE as CODE_DEF_ORDER_PUBLIC_LATE,
    CODE_LINT_STOP as CODE_DEF_ORDER_STOP,
    code_lint, code_lint_fix, code_lint_format,
)

warnings.warn('code_def_order is deprecated, use code_lint (docs/tool_pattern.md)',
              DeprecationWarning, stacklevel=2)
print('code_def_order is deprecated, use code_lint — see docs/tool_pattern.md',
      file=sys.stderr)


def code_def_order(root='.') -> list[dict]:
    """Deprecated alias of `code_lint`, the order findings only — the old scope.

    Search: check definition order in a file, old code_def_order call.
    """
    return [one for one in code_lint(root) if one['kind'] in CODE_LINT_ORDER_KINDS]


def code_def_order_format(found: list, full: bool = False) -> str:
    """Deprecated alias of `code_lint_format` — the same lines, the same order.

    Search: render order findings, old code_def_order_format call.
    """
    return code_lint_format(found, full)


def code_def_order_fix(path: str, dry: bool = False) -> list[str]:
    """Deprecated alias of `code_lint_fix` — the same reorder, the same refusals.

    Search: reorder a file, old code_def_order_fix call.
    """
    return code_lint_fix(path, dry)


if __name__ == '__main__':
    from clacoto.code_.code_lint import _main

    raise SystemExit(_main(sys.argv[1:]))
