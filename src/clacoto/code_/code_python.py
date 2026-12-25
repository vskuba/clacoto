"""Code that loads on the oldest Python the repository promises.

Search: code loads on oldest promised python, annotation name error on python 3.10,
f-string nested quote before python 3.12, requires-python lint in the test run
Documentation: code_python

The tests run on the newest Python, but a repository promises an older one in
`requires-python`. Two Python changes make the gap silent:

* Before Python 3.14 an annotation is evaluated when the function is defined, so
  `def show(payload) -> Widget:` with `Widget` imported only inside the body dies
  with `NameError` at import on 3.10-3.13 and passes on 3.14, where annotations
  are lazy. A quoted annotation (`-> 'Widget'`) and `from __future__ import
  annotations` both defer the name, so neither is a finding.
* Before Python 3.12 an f-string expression cannot reuse the f-string's own
  quote, cannot contain a backslash, and a single-quoted f-string cannot span
  lines. PEP 701 removed all three limits, so on 3.12+ the same text is fine.

Both scans are static: `ast` for annotations, `tokenize` for f-strings. No
second interpreter is started, and every answer is exact — a name bound at
module level (or in the enclosing class or function) is bound, a name bound
only under `if TYPE_CHECKING:` is not.
"""
import argparse
import ast
import builtins
import io
import re
import subprocess
import sys
import tokenize

from pathlib import Path

# Names every module sees without an import.
_CODE_PYTHON_BUILTINS = frozenset(dir(builtins)) | {
    '__name__', '__package__', '__file__', '__cached__', '__doc__',
    '__loader__', '__spec__', '__builtins__', '__annotations__'}

# `requires-python` bounds that name a lower limit: `>=`, `>`, `==`, `~=`, `===`.
_CODE_PYTHON_LOWER = re.compile(r'(?:>=|>|==|~=|===)\s*(\d+)\.(\d+)')

# A file without an f-string prefix is not read token by token.
_CODE_PYTHON_FSTRING = re.compile(r"""\b(?:[fF][rR]?|[rR][fF])['"]""")


def code_python(root) -> list:
    """Findings for code that cannot load on the oldest promised Python.

    Search: check code loads on oldest python, annotation and f-string lint for requires-python,
    findings as path line what fix, static scan for python 3.10 and 3.12 limits

    Args:
        root: a repository root (or a single `.py` file).

    Returns:
        list: finding strings, one per line, as `path:line  what: how to fix`.
            An empty list means the code loads on the oldest promised Python.
    """
    where = Path(root)
    oldest, promised = _code_python_requires(where)
    if promised:
        return promised
    out = []
    for path in _code_python_files(where):
        try:
            rel = path.relative_to(where).as_posix()
        except ValueError:
            rel = path.name
        out.extend(_code_python_file(path, rel, oldest))
    return out


def code_python_main(argv=None) -> int:
    """CLI: `python -m clacoto.code_.code_python <root>`; exit code 1 — there are findings.

    Search: run the oldest-python lint from the command line, code_python cli, exit code flags findings
    """
    parser = argparse.ArgumentParser(
        description='Code that cannot load on the oldest Python in requires-python.')
    parser.add_argument('root', nargs='?', default='.', help='repository root or a .py file')
    args = parser.parse_args(argv)
    found = code_python(args.root)
    for one in found:
        print(one)
    print(f'oldest-python findings: {len(found)}')
    return 1 if found else 0


# ── Private ───────────────────────────────────────────────────────────────────


def _code_python_requires(where: Path) -> tuple:
    """The oldest promised Python and the findings when it cannot be read.

    Returns `(version, [])` with `version` a `(major, minor)` tuple, or
    `(None, [one finding])` when `pyproject.toml` or its `requires-python`
    is missing or has no lower bound — never a silent pass.
    """
    manifest = where / 'pyproject.toml' if where.is_dir() else where.parent / 'pyproject.toml'
    rel = 'pyproject.toml'
    if not manifest.is_file():
        return None, [f'{rel}:1  no requires-python: add requires-python to [project] '
                      'with the oldest Python the code must load on, for example ">=3.10"']
    try:
        text = manifest.read_text(encoding='utf-8')
    except OSError as err:
        return None, [f'{rel}:1  requires-python cannot be read: read the file and fix it: {err}']
    wanted = None
    try:
        import tomllib                       # noqa: PLC0415 — stdlib from 3.11
        wanted = tomllib.loads(text)['project'].get('requires-python')
    except Exception:                        # noqa: BLE001 — fall back to the line itself
        match = re.search(r"""requires-python\s*=\s*['"]([^'"]+)['"]""", text)
        wanted = match.group(1) if match else None
    if not isinstance(wanted, str) or not wanted.strip():
        return None, [f'{rel}:1  no requires-python: add requires-python to [project] '
                      'with the oldest Python the code must load on, for example ">=3.10"']
    bounds = [(int(major), int(minor)) for major, minor in _CODE_PYTHON_LOWER.findall(wanted)]
    if not bounds:
        return None, [f'{rel}:1  requires-python has no lower bound: '
                      f'add a lower bound such as ">=3.10" to {wanted!r}']
    return min(bounds), []


def _code_python_files(where: Path) -> list:
    """The tracked `*.py` files of the repository, in a stable order.

    `git ls-files` decides, so no folder is skipped silently and nested
    worktrees (untracked by the outer repository) are not counted twice. A
    tree that is not a git repository — a test's `tmp_path` — falls back to
    every `*.py` under it; a single file is scanned as itself.
    """
    if where.is_file():
        return [where]
    try:
        done = subprocess.run(['git', '-C', str(where), 'ls-files', '-z', '--', '*.py'],
                              capture_output=True, text=True, timeout=30, check=False)
        if done.returncode == 0 and done.stdout.strip():
            return sorted(where / name for name in done.stdout.split('\0')
                          if name and name.endswith('.py'))
    except (OSError, subprocess.TimeoutExpired):
        pass
    return sorted(where.rglob('*.py'))


def _code_python_file(path: Path, rel: str, oldest: tuple) -> list:
    """Every finding of one file for the oldest promised Python."""
    try:
        source = path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as err:
        return [f'{rel}:1  file cannot be read: read it as utf-8 and fix it: {err}']
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as err:
        line = getattr(err, 'lineno', 1) or 1
        return [f'{rel}:{line}  syntax error on this Python: {err.msg}: '
                'check the syntax for the oldest promised Python']
    out = []
    if oldest < (3, 14) and not _code_python_future_annotations(tree):
        out.extend(_code_python_annotations(tree, rel))
    if oldest < (3, 12):
        out.extend(_code_python_fstrings(source, rel))
    return out


def _code_python_future_annotations(tree) -> bool:
    """Whether the module defers every annotation with `from __future__ import annotations`."""
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == '__future__':
            if any(alias.name == 'annotations' for alias in node.names):
                return True
    return False


def _code_python_annotations(tree, rel: str) -> list:
    """Unquoted annotation names not bound where the annotation is evaluated.

    Only statements are visited: a function or a class never hides inside an expression. An
    annotation sees the module, the enclosing functions and the class it stands in directly.
    """
    module_bound = _CODE_PYTHON_BUILTINS | _code_python_collect(tree.body)
    found = []
    stack = [(tree.body, (), None, True)]        # body, enclosing functions, the class, variables are evaluated
    while stack:
        body, functions, owner, evaluated = stack.pop()
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                annotations = _code_python_function_annotations(node)
                stack.append((node.body, (*functions, node), None, False))
            elif isinstance(node, ast.ClassDef):
                annotations = []
                stack.append((node.body, functions, node, True))
            else:
                annotations = [node.annotation] if evaluated and isinstance(node, ast.AnnAssign) else []
                for field in ('body', 'orelse', 'finalbody'):
                    if getattr(node, field, None):
                        stack.append((getattr(node, field), functions, owner, evaluated))
                for part in (*getattr(node, 'handlers', ()), *getattr(node, 'cases', ())):
                    stack.append((part.body, functions, owner, evaluated))
            for annotation in annotations:
                found += _code_python_annotation_names(annotation, module_bound, functions, owner)
    fix = 'quote the annotation or bind the name at module level'
    return [f'{rel}:{line}  unbound annotation name {name!r}: {fix}' for line, _column, name in sorted(set(found))]


def _code_python_function_annotations(fn) -> list:
    """Every annotation of a function: arguments, `*args`, `**kwargs` and the return."""
    args = fn.args
    found = [arg.annotation for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs)
             if arg.annotation is not None]
    for arg in (args.vararg, args.kwarg):
        if arg is not None and arg.annotation is not None:
            found.append(arg.annotation)
    if fn.returns is not None:
        found.append(fn.returns)
    return found


def _code_python_annotation_names(annotation, module_bound: set, functions: tuple, owner) -> set:
    """`(line, column, name)` of the names nothing binds; outer scopes are read only for a name the module lacks."""
    missing = {(node.lineno, node.col_offset, node.id) for node in ast.walk(annotation)
               if isinstance(node, ast.Name) and node.id not in module_bound}
    if not missing:
        return missing
    bound = _code_python_collect(owner.body) if owner else set()
    for function in functions:
        bound |= _code_python_collect(function.body) | _code_python_params(function)
    return {one for one in missing if one[2] not in bound}


def _code_python_params(fn) -> set:
    """The parameter names of a function: bound by entering it, before its lines."""
    args = fn.args
    names = {arg.arg for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
    for arg in (args.vararg, args.kwarg):
        if arg is not None:
            names.add(arg.arg)
    return names


def _code_python_collect(body) -> set:
    """Names bound by statements, without descending into nested scopes.

    A nested function or class binds only its name here; a lambda binds
    nothing outside itself. Bindings under `if TYPE_CHECKING:` do not count —
    the branch never runs at import. Every other nesting (a `try`, an `if`,
    a `for`, a `with`) binds, because a conditional import still binds when
    it runs, and the scan must stay exact without knowing the data.
    """
    bound = set()
    stack = list(body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
            continue
        if isinstance(node, ast.Lambda):
            continue
        if isinstance(node, ast.If) and _code_python_type_checking(node.test):
            stack.extend(node.orelse)
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name != '*':
                    bound.add(alias.asname or alias.name.split('.')[0])
            continue
        if isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            bound.add(node.id)
        stack.extend(ast.iter_child_nodes(node))
    return bound


def _code_python_type_checking(test) -> bool:
    """Whether a test is `TYPE_CHECKING`, bare or through `typing.TYPE_CHECKING`."""
    return (isinstance(test, ast.Name) and test.id == 'TYPE_CHECKING') \
        or (isinstance(test, ast.Attribute) and test.attr == 'TYPE_CHECKING')


def _code_python_fstrings(source: str, rel: str) -> list:
    """F-strings using a pre-3.12 limit: own quote, backslash or line break inside `{}`.

    On a Python with `tokenize.FSTRING_START` (3.12+) the expression parts
    are read token by token, so a nested string with the other quote is not
    mistaken for the outer quote and a backslash in the literal part does not
    count. On an older running Python the file would not have parsed at all,
    and the parse error already reported it.
    """
    if not hasattr(tokenize, 'FSTRING_START') or not _CODE_PYTHON_FSTRING.search(source):
        return []
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return []
    out = []
    frames = []
    for tok in tokens:
        if tok.type == tokenize.FSTRING_START:
            quote, triple = _code_python_quote(tok.string)
            if frames and frames[-1]['brace'] > 0 and not frames[-1]['done']:
                parent = frames[-1]
                if _code_python_quote(tok.string)[0] == parent['quote']:
                    _code_python_fstring_report(out, parent, rel,
                                                "reuses its own quote inside {}",
                                                'use the other quote inside {}')
            frames.append({'quote': quote, 'triple': triple, 'line': tok.start[0],
                           'brace': 0, 'done': False})
            continue
        if not frames:
            continue
        frame = frames[-1]
        if tok.type == tokenize.FSTRING_END:
            frames.pop()
            continue
        if tok.type == tokenize.FSTRING_MIDDLE:
            if not frame['triple'] and '\n' in tok.string:
                _code_python_fstring_report(out, frame, rel,
                                            'a line break in a single-quoted f-string',
                                            'keep the f-string on one line or use triple quotes')
            continue
        if tok.type == tokenize.OP and tok.string in ('{', '}'):
            if tok.string == '{':
                frame['brace'] += 1
            elif frame['brace'] > 0:
                frame['brace'] -= 1
        if frame['brace'] > 0 and not frame['done']:
            _code_python_fstring_expression(frame, tok, out, rel)
    return out


def _code_python_fstring_expression(frame: dict, tok, out: list, rel: str) -> None:
    """Check one token inside an f-string expression part against the frame's limits."""
    if tok.type == tokenize.NL:
        if not frame['triple']:
            _code_python_fstring_report(out, frame, rel,
                                        'a line break inside {} of a single-quoted f-string',
                                        'keep the f-string on one line or use triple quotes')
        return
    if tok.type == tokenize.STRING:
        quote, triple = _code_python_quote(tok.string)
        if quote == frame['quote'] and triple == frame['triple']:
            _code_python_fstring_report(out, frame, rel,
                                        "reuses its own quote inside {}",
                                        'use the other quote inside {}')
        elif '\\' in tok.string:
            _code_python_fstring_report(out, frame, rel,
                                        'a backslash inside {}',
                                        'move the nested string out of the f-string')
        return
    if '\\' in tok.string:
        _code_python_fstring_report(out, frame, rel,
                                    'a backslash inside {}',
                                    'move the nested string out of the f-string')
    elif not frame['triple'] and frame['quote'] in tok.string:
        _code_python_fstring_report(out, frame, rel,
                                    "reuses its own quote inside {}",
                                    'use the other quote inside {}')


def _code_python_fstring_report(out: list, frame: dict, rel: str, what: str, fix: str) -> None:
    """One finding per f-string: the first limit it breaks is enough to fix it."""
    if not frame['done']:
        frame['done'] = True
        out.append(f"{rel}:{frame['line']}  f-string {what}: {fix}")


def _code_python_quote(text: str) -> tuple:
    """The quote of a string or f-string token: `(quote, is_triple)`.

    The prefix (`f`, `rb`, ...) is ignored: the quote is the trailing part of
    an `FSTRING_START` token and the leading part of a `STRING` token, so the
    quote characters are searched at both ends.
    """
    stripped = text.lstrip('rRbBfFuU')
    for quote in ("'''", '"""'):
        if stripped.startswith(quote) or stripped.endswith(quote):
            return quote, True
    for quote in ("'", '"'):
        if stripped.startswith(quote) or stripped.endswith(quote):
            return quote, False
    return '', False


if __name__ == '__main__':
    raise SystemExit(code_python_main())
