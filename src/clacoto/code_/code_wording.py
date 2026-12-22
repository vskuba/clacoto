"""
Where the change is still told in the old words: comments, docstrings, docs.

Search: change still told in old words, comments and docs naming the renamed thing, stale wording after a rename
Documentation: code_impact

`code_impact` walks **by name**: who calls `send_every`, what will stay dead on a rename.
But trouble also comes with a live name: the key is not renamed, but **the meaning moved**
— it was "a shared lock for three pools", it became "each pool has its own term". Names
are intact, callers are intact, and the prose is old everywhere: a line in the doc about a
"shared norm" survives the edit for a month, and the next reader draws a conclusion from
it, not from the code.

The tool answers the second question — **who writes about it**: all places where the name
meets in prose (comment, docstring, `.md`), with the very line. Parsing "whether it is old
already" is a human's job: hence a **look** by nature, a list of places, not a verdict.

Names are taken from the leaving diff (snake_case tokens of changed lines — settings keys
and columns are written exactly so) or named directly.
"""
import argparse
import ast
import re
import subprocess
from pathlib import Path

# Names we look for in prose: snake_case tokens of changed lines — settings keys,
# columns, function names. Shorter than five letters there is no subject.
_SNAKE = re.compile(r'\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b')

# What we never walk into: someone else's code and tree junk.
_SKIP = ('/.venv/', '/.git/', '/__pycache__/', '/node_modules/',
         '/.git_worktree/')


def code_wording(names=(), root='.', base='origin/master') -> list[dict]:
    """Where these names are described in words — in comments, docstrings, documents.

    Search: where are these names described in words, stale comments and docstrings about renamed code, docs that still say the old name

    Args:
        names: names; empty — taken from the leaving diff (`base..HEAD` + tree).
        root: project root.
        base: diff base for collecting names.

    Returns:
        [{'name', 'kind', 'where', 'text'}, ...] — `kind`: 'comment', 'docstring', 'doc';
        `where` — file:line; `text` — the prose line.

    ⚠ Silent here about callers: who **calls** the name is `code_impact`'s job; this module
    answers only for where the name is **described** in words.
    """
    base_root = Path(root).resolve()
    wanted = set(names) or code_wording_changed(base_root, base)
    if not wanted:
        return []

    out = []
    for path in _files(base_root):
        spans = _python_prose(path) if path.suffix == '.py' else None
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue

        for num, line in enumerate(lines, 1):
            prose, kind = _prose(line, spans, num)
            if not prose:
                continue
            out += [{'name': one, 'kind': kind,
                     'where': f'{_short(base_root, path)}:{num}',
                     'text': line.strip()[:140]}
                    for one in wanted if one in prose]
    return out


def code_wording_changed(root='.', base='origin/master') -> set:
    """Names from the leaving diff: snake_case tokens of changed lines.

    Search: names from the leaving diff, snake case tokens of changed lines, which names did the diff touch

    ⚠ The **context** around the hunk is looked at too (`-U3`): prose scares not only the
    new line, but also what the edit touched nearby.
    """
    out = set()
    for args in (['diff', '-U3', f'{base}...HEAD'], ['diff', '-U3', 'HEAD'],
                 ['diff', '-U3', '--cached']):
        got = subprocess.run(['git', '-C', str(root), *args], capture_output=True,
                             text=True, check=False)
        if got.returncode != 0:
            continue
        for line in got.stdout.split('\n'):
            if line.startswith(('+++', '---', '@@')):
                continue
            if line[:1] in ('+', '-', ' '):
                out |= set(_SNAKE.findall(line[1:]))
    return {one for one in out if len(one) >= 5}


def _files(base: Path):
    """All .py and .md of the tree, except foreign places."""
    for ext in ('.py', '.md'):
        for path in base.rglob(f'*{ext}'):
            if not any(one in str(path) for one in _SKIP):
                yield path


def _python_prose(path: Path) -> dict:
    """Line numbers that are prose of a python file: {line: 'docstring'}.

    All the rest of the prose is a comment: a line with `#`. Parsing via `ast`: a string
    inside a docstring stops being a string only because the analyzer parsed it — by eye
    it is not distinguishable.
    """
    spans = {}
    try:
        tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
    except (SyntaxError, OSError):
        return spans

    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
            continue
        body = getattr(node, 'body', ())
        if body and ast.get_docstring(node, clean=False) \
                and isinstance(body[0], ast.Expr):
            for num in range(body[0].lineno, body[0].end_lineno + 1):
                spans[num] = 'docstring'
    return spans


def _prose(line: str, spans, num: int) -> tuple:
    """Whether this line is prose and which kind: ('', '') for code.

    ⚠ A code line does not count: `send_every = ...` lower in the file is code, it is
    `code_impact`'s walk. Only what is written about the name passes here.
    """
    if spans is None:
        return line, 'doc'                  # .md: everything in the file is prose
    if num in spans:
        return line, 'docstring'
    if '#' in line:
        return line.split('#', 1)[1], 'comment'
    return '', ''


def _short(base: Path, path) -> str:
    try:
        return str(Path(path).resolve().relative_to(base))
    except ValueError:
        return str(path)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Where the names of the change are still told in the old words.')
    ap.add_argument('names', nargs='*', help='names; empty — from the leaving diff')
    ap.add_argument('--root', default='.', help='project root')
    ap.add_argument('--base', default='origin/master', help='diff base')
    args = ap.parse_args()

    found = code_wording(tuple(args.names), args.root, args.base)
    by = {}
    for one in found:
        by.setdefault(one['name'], []).append(one)
    for name, rows in sorted(by.items()):
        print(f'● {name} — prose rows: {len(rows)}')
        for one in rows[:8]:
            print(f"    {one['where']} [{one['kind']}] {one['text'][:100]}")
        if len(rows) > 8:
            print(f'    … and {len(rows) - 8} more')
    print(f'names touched: {len(by)}, prose lines: {len(found)}')
