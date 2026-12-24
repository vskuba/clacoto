"""Identical bodies named in different words: candidates to become one pattern.

Search: identical bodies named differently, twin functions to merge into one pattern, code duplication by ast shape
Documentation: code_twin

The rule — `docs/rule/code_structure.md` §3: three places doing the same thing — it is not three
functions but one pattern with a point of difference. The threshold is a named number (the
rule of three) and does not depend on whether the author "feels it looks similar".

## Why a tool and not a heredoc from the rules

The auto-check in the rules compares `ast.dump` of bodies — and catches only a **literal**
copy: "bodies with replaced variable names — trees differ, and 'similar with two other
words' — the check will pass" — said there too, with irritation. Here bodies are
normalized: arguments and local names get slots by order of appearance, foreign names
(settings constants, keys) — too. After that seven wrappers of a circle, differing by
settings keys and a word in the log, match as a tree, and the rule of three becomes a call,
not a quote.

## ⚠ This is a hint, not a ban

Like the folder group check in code_folders.md §1: the output does not have to be empty, a deliberate duplicate lives on
if explained in the docstring. The tool shows **what** matched by tree — whether it is one
thing or two different (a false generalization costs more than a duplicate) is decided by
a human, as code_structure.md §3 commands.
"""
import argparse
import ast
import collections
import os
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

# Directories we never look at: someone else's code and build traces.
CODE_TWIN_SKIP = ('__pycache__', '.venv', 'venv', 'node_modules', '.git',
                      'migrations')
# Syntax-tree nodes in the body: 5 nodes was noise on this repository (590 groups);
# 60 nodes gives the same signal as the old 5-statement threshold (43 groups vs 44).
CODE_TWIN_MIN_NODES = 60


def code_twin(root: str, min_nodes: int = CODE_TWIN_MIN_NODES) -> list:
    """Matching bodies of definitions — groups of candidates for one pattern.

    Search: find twin definitions with equal bodies, duplicated functions of the same shape, groups of near identical code

    Args:
        root: a file or a `.py` tree.
        min_nodes: syntax-tree nodes in the body without the docstring, fewer — noise,
            not a copy (60 by default).

    Returns:
        A list of groups; a group — a list of `{'file', 'line', 'name'}`, definitions
        with a matching tree of the body after name normalization. Bodies are compared
        without docstrings: the docstring explains, but does not distinguish.

    Raises:
        RuntimeError: the path does not exist.
    """
    path = Path(root)

    if not path.exists():
        raise RuntimeError(f'no such path: {root}')

    files = [path] if path.is_file() else sorted(
        one for one in path.rglob('*.py')
        if not any(part in CODE_TWIN_SKIP for part in one.relative_to(path).parts))

    seen = collections.defaultdict(list)

    for one in files:
        try:
            tree = ast.parse(one.read_text(encoding='utf-8'))
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue

        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = node.body[1:] if ast.get_docstring(node) else list(node.body)
            if _body_nodes(body) < min_nodes:
                continue
            seen[_fingerprint(body)].append(
                {'file': str(one), 'line': node.lineno, 'name': node.name})

    return [sorted(group, key=lambda d: (d['file'], d['line']))
            for group in seen.values() if len(group) > 1]


def code_twin_format(groups: list) -> str:
    """A report in words: each group — one line per twin.

    Search: twin report one line per twin, render duplicate groups, where the twins live
    """
    if not groups:
        return 'no bodies matched by tree'

    lines = []
    for num, group in enumerate(groups, 1):
        lines.append(f'\n── candidate {num}: one deed in {len(group)} places')
        lines += [f"   {d['name']} (line {d['line']}) — {d['file']}" for d in group]

    lines.append(f'\ngroups: {len(groups)}')
    return '\n'.join(lines).lstrip('\n')


def _body_nodes(body: list) -> int:
    """Syntax-tree nodes in a body: every statement and all of its descendants."""
    return sum(1 for stmt in body for _ in ast.walk(stmt))


def _fingerprint(body: list) -> str:
    """The tree of the body after normalization: every name gets a slot by order.

    Arguments, locals, and foreign-to-the-body names (settings constants, keys) become
    `_0, _1…` by first appearance. After that two bodies that differed only by names give
    one tree — exactly what the textual recipe from the rules lacked: "bodies with replaced
    variable names — trees differ", and "similar with two other words" passed by.
    """
    tree = ast.Module(body=body, type_ignores=[])
    tree = _Norm().visit(tree)
    return ast.dump(ast.Module(body=tree.body, type_ignores=[]),
                    include_attributes=False)


class _Norm(ast.NodeTransformer):
    """Name → its position of first appearance. One appearance order — one tree."""

    def __init__(self):
        self.names, self.consts = {}, {}

    def visit_Name(self, node):
        node = self.generic_visit(node)
        node.id = self._slot(self.names, node.id)
        return node

    def visit_arg(self, node):
        node.arg = self._slot(self.names, node.arg)
        return node

    def visit_Constant(self, node):
        # a settings key and a word in the log — strings: in the twins of a circle the
        # difference lives exactly there, and it must not hide in the literal.
        node.value = self._slot(self.consts, repr(node.value))
        return node

    @staticmethod
    def _slot(seen: dict, key) -> str:
        """The name's slot in order of first appearance: `_0`, `_1`…

        ⚠ The method did not exist at all — the three `visit_*` above called it from the
        first version, and `code_twin` fell with `AttributeError` on any non-empty body.
        That is, the "matching bodies" check promised by the rules (code_structure.md §3, "Auto-check")
        did not work a single time since the moment it was written.

        ⚠⚠ A separate table for each kind of name (`names`, `consts`) — not a trifle:
        a shared one would fold a variable and a string literal into one slot, and two
        bodies differing **only** by a settings key would become twins.
        """
        if key not in seen:
            seen[key] = f'_{len(seen)}'

        return seen[key]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Bodies matched by tree: candidates to become one pattern (code_structure.md §3).')
    parser.add_argument('root', help='file or tree')
    parser.add_argument('--min', type=int, default=CODE_TWIN_MIN_NODES,
                        help='syntax-tree nodes in the body, fewer — noise')
    args = parser.parse_args()

    try:
        print(code_twin_format(code_twin(args.root, args.min)))
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')

    raise SystemExit(0)
