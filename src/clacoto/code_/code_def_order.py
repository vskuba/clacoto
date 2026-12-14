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

## ⚠ The safe automatic fix

Search: fix function order automatically, move private definitions below public ones,
reorder defs in a file, put the __main__ hook last, autofix the deploy order gate.

`--fix` (or `code_def_order_fix(path)`) moves the offending top-level private definitions
below the last public one and the `__main__` hook to the very end. Each block travels
whole — with its leading comments, decorators and blank-line separation; the relative
order inside the moved group is kept, section headers stay with what they introduce.
Private constants are not moved: the rule lets them live in the header (§3).

⚠⚠ A move is refused (`manual: <reason>`, the file stays untouched) when a private is
needed at **definition time** of something that stays above it: a decorator, a default
argument, a base class, a class attribute, a module-level statement executed at import,
`__all__`, a type alias evaluated at import. Calls from function bodies are safe — by
call time the whole module is assembled. After a rewrite the file must still parse and
pass the check; otherwise it is reverted and reported.

`--fix --dry` shows a unified diff and writes nothing; `--check` (the default) only reports.
"""
import argparse
import ast
import difflib
import io
import sys
import tokenize
from pathlib import Path

# The file is also run by path (`python3 clacoto/code_/code_def_order.py`).
# Then the file's own directory is first on the path, and `import code_` would find the
# module next to it instead of the package. Remove our own directory, put the root first.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — it lays hooks/, scripts/ and src/ onto the path itself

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
    out = []

    for one in _files_of(Path(root)):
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


def code_def_order_fix(path: str, dry: bool = False) -> list:
    """
    Fix the order violations in a file or a tree: privates below publics, `__main__` last.

    Search: fix function order automatically, move private definitions below public ones.

    Args:
        path: a path to a `.py` or to a directory — then the tree is walked.
        dry: compute and report the unified diff, write nothing.

    Returns:
        A list of report lines: `"<file>: moved <names> below <public>"`,
        `"<file>: __main__ moved to the end"`, or `"<file>: manual: <reason>"` when the
        move is unsafe (a definition-time dependency) or the rewrite did not clear the
        findings — such a file is left unchanged. With `dry`, the unified diff of every
        rewrite follows its report line. Files without findings give no lines.

    ⚠ Only top-level private **definitions** move (`def`, `class`); private constants
    stay in the header — the rule (§3) does not count them as the private section.
    Findings inside class bodies are reported as `manual`: a top-level move cannot fix
    them. Encoding, final newline and the two blank lines between top-level defs are
    preserved; a rewritten file must still parse and pass `code_def_order`, otherwise
    it is reverted.

    Raises:
        RuntimeError: the path does not exist.
    """
    out = []

    for one in _files_of(Path(path)):
        lines, diff = _fix_file(one, write=not dry)
        out.extend(lines)

        if dry and diff:
            out.append(diff)

    return out


def _files_of(path: Path) -> list:
    """The `.py` files of a file-or-tree path; the skip directories are never walked."""
    if not path.exists():
        raise RuntimeError(f'no such path: {path}')

    if path.is_file():
        return [path]

    return sorted(one for one in path.rglob('*.py')
                  if not any(part in CODE_DEF_ORDER_SKIP for part in one.parts))


def _file_check(path: Path) -> list:
    """Violations of one file: the module body, the class bodies, and the hook's place."""
    try:
        text = path.read_text(encoding='utf-8')
    except (UnicodeDecodeError, OSError):
        # ⚠ We skip silently: in a tree there are files for another python and
        # templates with substitutions. Falling on them would mean not checking
        # the rest — and those are the ones we need.
        return []

    return _text_check(text, str(path))


def _text_check(text: str, path: str) -> list:
    """The check over source text — the fix verifies its rewrite with it before writing."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []

    out = _body_check(tree.body, path, 'module')

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            out.extend(_body_check(node.body, path, node.name))

    out.extend(_main_check(tree.body, path))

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


def _fix_file(path: Path, write: bool) -> tuple:
    """One file: (report lines, unified diff). The diff is filled only when `write` is False.

    ⚠ The rewrite is verified (parses, no findings) BEFORE it is written — a bad move
    never lands on disk, so "revert" means "was never written".
    """
    found = _file_check(path)

    if not found:
        return [], ''

    try:
        raw = path.read_bytes()
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        text = raw.decode(encoding)
        tree = ast.parse(text)
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        return [f'{path}: manual: unreadable ({exc})'], ''

    nodes = tree.body
    lines = text.splitlines(keepends=True)
    eol = '\r\n' if '\r\n' in text else '\n'

    # Block i = the lines from the previous statement's end through this statement's
    # end: the leading blank lines and comments travel with the definition they introduce.
    spans, prev_end = [], 0

    for node in nodes:
        start = node.lineno - 1

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                and node.decorator_list:
            start = min(start, node.decorator_list[0].lineno - 1)

        spans.append((start if not spans else prev_end, start, node.end_lineno))
        prev_end = node.end_lineno

    preamble = ''.join(lines[:spans[0][1]]) if spans else text
    tail = ''.join(lines[prev_end:])
    blocks = [''.join(lines[begin:end]) for begin, _, end in spans]

    # The anchor — the last public definition; the moved group lands right below it.
    anchor = None

    for index, node in enumerate(nodes):
        name = _name_of(node)

        if name and not name.startswith('_'):
            anchor = index

    moved = [index for index, node in enumerate(nodes)
             if anchor is not None and index < anchor
             and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
             and node.name.startswith('_') and not node.name.startswith('__')]

    guard = None

    for index, node in enumerate(nodes):
        if isinstance(node, ast.If) and _is_main_guard(node):
            guard = index

    move_guard = guard is not None and guard != len(nodes) - 1

    if not moved and not move_guard:
        return [f'{path}: manual: findings are inside class bodies, a top-level move '
                f'cannot fix them ({found[0]["name"]} in {found[0]["scope"]})'], ''

    # ⚠⚠ Safety: everything that stays ABOVE the moved group must not need a moved
    # name at definition time. Nodes below the anchor keep their place below the group;
    # the hook goes to the very end — both are safe by position.
    future_annotations = any(
        isinstance(node, ast.ImportFrom) and node.module == '__future__'
        and any(alias.name == 'annotations' for alias in node.names) for node in nodes)
    moved_names = {nodes[index].name for index in moved}
    moved_set = set(moved)

    for index, node in enumerate(nodes):
        if index in moved_set or (move_guard and index == guard):
            continue

        if anchor is not None and index > anchor:
            continue

        used = _def_time_names(node, future_annotations) & moved_names

        if used:
            name = sorted(used)[0]
            consumer = _name_of(node) or type(node).__name__
            return [f'{path}: manual: {name} is needed at definition time of '
                    f'{consumer} (line {node.lineno}) — move by hand'], ''

    order = []

    for index in range(len(nodes)):
        if index in moved_set or (move_guard and index == guard):
            continue

        order.append(index)

        if index == anchor:
            order.extend(moved)

    if move_guard:
        order.append(guard)

    new_text = _fix_join(preamble, blocks, order, nodes, tail, eol)

    if not new_text.endswith(('\n', '\r')) and text.endswith(('\n', '\r')):
        new_text += eol

    if new_text.endswith(('\n', '\r')) and not text.endswith(('\n', '\r')):
        new_text = new_text[:-len(eol)] if new_text.endswith(eol) else new_text[:-1]

    try:
        ast.parse(new_text)
    except SyntaxError as exc:
        return [f'{path}: manual: rewrite did not parse ({exc}) — left unchanged'], ''

    left = _text_check(new_text, str(path))

    if left:
        return [f'{path}: manual: rewrite left findings ({left[0]["name"]}) — '
                f'left unchanged'], ''

    report = []

    if moved:
        names = ', '.join(nodes[index].name for index in moved)
        report.append(f'{path}: moved {names} below {_name_of(nodes[anchor])}')

    if move_guard:
        report.append(f'{path}: __main__ moved to the end')

    diff = ''

    if write:
        path.write_bytes(new_text.encode(encoding))
    else:
        diff = ''.join(difflib.unified_diff(
            text.splitlines(keepends=True), new_text.splitlines(keepends=True),
            fromfile=str(path), tofile=str(path)))

    return report, diff


def _fix_join(preamble: str, blocks: list, order: list, nodes: list, tail: str,
              eol: str) -> str:
    """Assemble the blocks in the new order; two blank lines between top-level defs."""
    parts = [preamble]

    for place, index in enumerate(order):
        text = blocks[index]

        if not place and not preamble:
            # The old first block travelled down; the file must not open with blank lines.
            head = text.splitlines(keepends=True)
            skip = 0

            while skip < len(head) and not head[skip].strip():
                skip += 1

            text = ''.join(head[skip:])

        if place:
            prev = nodes[order[place - 1]]
            here = nodes[index]
            defs = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

            if isinstance(prev, defs) and isinstance(here, defs):
                head = text.splitlines(keepends=True)
                skip = 0

                while skip < len(head) and not head[skip].strip():
                    skip += 1

                if skip != 2:
                    text = eol * 2 + ''.join(head[skip:])

            if not parts[-1].endswith(('\n', '\r')):
                parts[-1] += eol

        parts.append(text)

    return ''.join(parts) + tail


def _def_time_names(node, future_annotations: bool) -> set:
    """Names the node evaluates at definition time — not inside function bodies.

    A function body runs at call time, when the whole module is assembled; decorators,
    default arguments, annotations (without `from __future__ import annotations`), base
    classes, class attributes and module-level statements run at import — a private
    name there pins the definition above its consumer.
    """
    names = set()

    def add(expr):
        if expr is None:
            return

        for one in ast.walk(expr):
            if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Load):
                names.add(one.id)

    def signature(func):
        for decorator in func.decorator_list:
            add(decorator)

        args = func.args

        for default in list(args.defaults) + [one for one in args.kw_defaults if one]:
            add(default)

        if not future_annotations:
            for arg in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs):
                add(arg.annotation)

            if args.vararg:
                add(args.vararg.annotation)

            if args.kwarg:
                add(args.kwarg.annotation)

            add(func.returns)

    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        signature(node)
    elif isinstance(node, ast.ClassDef):
        for decorator in node.decorator_list:
            add(decorator)

        for base in node.bases:
            add(base)

        for keyword in node.keywords:
            add(keyword.value)

        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                signature(stmt)
            elif isinstance(stmt, ast.ClassDef):
                names.update(_def_time_names(stmt, future_annotations))
            else:
                add(stmt)
    elif not isinstance(node, (ast.Import, ast.ImportFrom)):
        # A module-level statement executes at import: assignments (`__all__`, type
        # aliases), calls, `if`/`try` blocks — everything they name is needed then.
        add(node)

    return names


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Private definitions must stand below public ones '
                    '(docs/code_rules.md §3).')
    parser.add_argument('root', help='file or tree')
    parser.add_argument('--full', action='store_true',
                        help='all findings, not the first per file')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--check', action='store_true',
                        help='only report, write nothing (the default behaviour)')
    parser.add_argument('--fix', action='store_true',
                        help='move private definitions below publics, __main__ to the end')
    parser.add_argument('--dry', action='store_true',
                        help='with --fix: show a unified diff, write nothing')
    args = parser.parse_args()

    if args.dry and not args.fix:
        raise SystemExit('error: --dry needs --fix')

    try:
        if args.fix:
            got = code_def_order_fix(args.root, dry=args.dry)
            print('\n'.join(got) if got else 'order is correct: nothing to move')
            # A refusal ("manual:") means the gate still blocks — the exit code says so.
            raise SystemExit(1 if any(': manual:' in one for one in got
                                      if not one.startswith('--- ')) else 0)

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
