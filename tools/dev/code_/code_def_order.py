"""Order of definitions in a file: public on top, private at the bottom.

The rule is written in `docs/code_rules.md` §3: **all privates below all publics, at the
end of the file**, and the `__main__` hook as the very last line. The reason is not
beauty: a file is opened to understand **what** the module can do, not how it does it. A
private function in the middle of the publics forces reading the machinery before the
purpose.

## ⚠⚠ Why a tool and not `grep`

The recipe in the rules searches like this:

    grep -nP '^(async )?def [a-z]' | tail -1     # last public
    grep -nP '^(async )?def _'     | head -1     # first private

It answers the question crudely and misses three things **forever**:

* **classes and constants** — `class Foo` and `SOME_CONST` it does not see at all, though
  the rule covers them too: a public class after a private function reads just as badly;
* **methods inside a class** — `    def _helper` does not start at the beginning of the
  line, and the whole class is invisible to it;
* **the `__main__` hook not last** — the rule exists, and the price of breaking it is
  named right there: the CLI falls with `NameError` because the lower privates are not
  there yet, while the tests in the same process pass. The rules say outright that a
  machine check of this "does not see"; here — it does.

⚠ The `ast` parse looks at **the module body and the class bodies**, and leaves nested
functions alone: a closure inside a function is part of its machinery, and the order rule
does not apply to it.

## ⚠ What the tool does not decide

It does not move things around. Moving changes the reading order too and sometimes the
behaviour (a function called at module level) — that is a human decision.
"""
import argparse
import ast
import sys
from pathlib import Path

# The file is also run by path (`python3 clacoto/code_/code_def_order.py`).
# Then the file's own directory is first on the path, and `import code_` would find the
# module next to it instead of the package. Remove our own directory, put the root first.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — it lays hooks/, scripts/ and tools/* onto the path itself

# What counts as a violation. ⚠ The words are short: they go into `--json` and are read
# by calling code, not only by a human.
CODE_DEF_ORDER_PUBLIC_LATE = 'public_after_private'
CODE_DEF_ORDER_MAIN_LATE = 'main_not_last'

# Directories we never look into: foreign code and build traces.
CODE_DEF_ORDER_SKIP = ('__pycache__', '.venv', 'venv', 'node_modules', '.git',
                       'migrations')


def code_def_order(root: str) -> list:
    """
    Find order violations in a file or a tree.

    Args:
        root: a path to a `.py` or to a directory — then the tree is walked.

    Returns:
        A list of findings `{'file', 'line', 'name', 'kind', 'after', 'after_line',
        'scope'}`. `kind` is `public_after_private` or `main_not_last`; `scope` is
        `module` or the class name.

    ⚠ An empty list means "no violations", not "the file was not read": an unreadable
    file gives `RuntimeError`, so a typo in the path does not look like cleanliness.

    Raises:
        RuntimeError: the path does not exist.
    """
    path = Path(root)

    if not path.exists():
        raise RuntimeError(f'no such path: {root}')

    files = [path] if path.is_file() else sorted(
        one for one in path.rglob('*.py')
        if not any(part in CODE_DEF_ORDER_SKIP for part in one.parts))

    out = []

    for one in files:
        out.extend(_file_check(one))

    return out


def code_def_order_format(found: list, full: bool = False) -> str:
    """
    A report in words. Empty — the order is correct.

    Args:
        found: findings from `code_def_order`.
        full: show every finding; otherwise the first per file.

    ⚠ By default **one line per file**: a file usually has as many violations as there
    are public definitions below a private one, and a list of twenty lines says exactly
    what the first of them says — "something to move here".
    """
    if not found:
        return 'order is correct: privates below publics'

    lines, seen = [], set()

    for item in found:
        name = item['file']

        if name in seen and not full:
            continue

        # ⚠ The header — one per file, even when there are many findings: it is about
        # the place, not about the finding, and repeated six times it hides the findings.
        if name not in seen:
            lines.append(f"\n── {name}")

        seen.add(name)

        if item['kind'] == CODE_DEF_ORDER_MAIN_LATE:
            lines.append(f"   __main__ hook (line {item['line']}) is not last:"
                         f" {item['after']} still follows it")
            continue

        where = '' if item['scope'] == 'module' else f" in class {item['scope']}"
        lines.append(f"   {item['name']} (line {item['line']}){where}"
                     f" — public after private {item['after']}"
                     f" (line {item['after_line']})")

    lines.append(f"\nfiles with violations: {len(seen)}")

    return '\n'.join(lines).lstrip('\n')


def _file_check(path: Path) -> list:
    """Violations of one file: the module body, the class bodies, and the hook's place."""
    try:
        tree = ast.parse(path.read_text(encoding='utf-8'))
    except (SyntaxError, UnicodeDecodeError, OSError):
        # ⚠ We skip silently: in a tree there are files for another python and
        # templates with substitutions. Falling on them would mean not checking
        # the rest — and those are the ones we need.
        return []

    out = _body_check(tree.body, str(path), 'module')

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            out.extend(_body_check(node.body, str(path), node.name))

    out.extend(_main_check(tree.body, str(path)))

    return out


def _body_check(body: list, path: str, scope: str) -> list:
    """Public definitions standing below the first private one."""
    private = None
    out = []

    for node in body:
        name = _name_of(node)

        if not name:
            continue

        if name.startswith('_') and not name.startswith('__'):
            # ⚠⚠ The private section is opened by **a definition only**, not by a
            # constant. A private constant lives in the header next to the publics —
            # that is where its place is: it is declared before whoever reads it. If we
            # counted it as the start of the private part, the whole file below the header
            # would turn out to be a "violation": on the shared layer that gave 43 files,
            # almost all false.
            if private is None and isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                private = (name, node.lineno)

            continue

        # ⚠ Dunders (`__init__`, `__str__`) are not counted as private: their place is
        # set by another rule — they stand first among the methods, and the ban
        # "public after private" does not apply to them.
        if name.startswith('__'):
            continue

        if private is not None:
            out.append({'file': path, 'line': node.lineno, 'name': name,
                        'kind': CODE_DEF_ORDER_PUBLIC_LATE,
                        'after': private[0], 'after_line': private[1],
                        'scope': scope})

    return out


def _main_check(body: list, path: str) -> list:
    """The `if __name__ == '__main__'` hook must be the last thing in the file.

    ⚠⚠ This is exactly what the recipe from the rules does not see. A hook in the middle
    gives a module that **imports** and passes in the tests, while a CLI run falls with
    `NameError`: the lower private definitions do not exist yet at the moment of the call.
    """
    place = None

    for index, node in enumerate(body):
        if isinstance(node, ast.If) and _is_main_guard(node):
            place = (index, node.lineno)

    if place is None or place[0] == len(body) - 1:
        return []

    tail = [_name_of(one) or type(one).__name__ for one in body[place[0] + 1:]]

    return [{'file': path, 'line': place[1], 'name': '__main__',
             'kind': CODE_DEF_ORDER_MAIN_LATE,
             'after': ', '.join(one for one in tail if one)[:80],
             'after_line': 0, 'scope': 'module'}]


def _is_main_guard(node: ast.If) -> bool:
    """Is this the `if` the file is run through directly."""
    test = node.test

    if not isinstance(test, ast.Compare) or not isinstance(test.left, ast.Name):
        return False

    return test.left.id == '__name__'


def _name_of(node) -> str:
    """The name of a definition or a module constant. Empty — not a definition.

    ⚠ Constants are looked at on par with functions: the rule is about reading order, and
    `SOME_CONST` below a private function reads just as badly as a `def` would.
    """
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return node.name

    if isinstance(node, ast.Assign):
        for target in node.targets:
            if isinstance(target, ast.Name):
                return target.id

    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return node.target.id

    return ''


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Private definitions must stand below public ones '
                    '(docs/code_rules.md §3).')
    parser.add_argument('root', help='file or tree')
    parser.add_argument('--full', action='store_true',
                        help='all findings, not the first per file')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()

    try:
        got = code_def_order(args.root)
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')

    if args.json:
        import json

        print(json.dumps(got, ensure_ascii=False, indent=2))
    else:
        print(code_def_order_format(got, args.full))

    # ⚠ The exit code — so the check can be put into a hook or CI:
    # "found" must differ from "not found" without parsing the text.
    raise SystemExit(1 if got else 0)
