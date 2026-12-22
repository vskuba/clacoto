"""
Who reads this name: all usage places at once, not a grep over four layers.

Search: who reads this name everywhere, all usage sites of a symbol at once, impact analysis of a rename
Documentation: code_impact

Removing or renaming a module leaves lines in four places: python code, JS and page
templates, tests, docs. One grep over one layer catches two of four — that is how a
removed module survived its deletion on a line in a doc and a test that nobody grepped.
The tool searches the name across all layers at once and answers grouped by them: what
to edit in this same change.

It knows nothing about a concrete project: the name is any, the paths are passed by
whoever calls it.
"""
import argparse
import ast
import re
import os
import sys

from pathlib import Path

# The file is also run by path (`python3 clacoto/code_/code_impact.py`). Then the file's
# directory is first in the paths, and the neighbouring namespace (`file_`) is not found at all.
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

from clacoto_tools.file_.file_walk import file_walk

# The layer order = the editing order: code first, then markup, tests, docs.
CODE_IMPACT_ORDER = ('code', 'markup', 'tests', 'docs')
# The layers where the name lives as a string: python, frontend, database schema, docs, shell.
# Migrations and `.sql` are here not for completeness: a column name is edited by the same
# change as the code that reads it — and `grep` over `*.py` does not see it.
#
# ⚠⚠ `.sh` — for the same reason and found the same way: in the `deploy.sh` of these projects
# **python is embedded**, which imports names (`from src.worker… import
# chat_worker_flight_busy`). Without this extension the walk saw the caller not at all, and
# `code_dead` confidently called a working function dead.
CODE_IMPACT_SUFFIXES = ('.py', '.js', '.mjs', '.jsx', '.ts', '.tsx', '.vue',
                        '.html', '.htm', '.css', '.scss', '.md', '.sql', '.json', '.yml',
                        '.yaml', '.toml', '.sh')
# The frontend and style extensions are markup, not code: `.ts`/`.tsx`/`.jsx`/`.vue`
# are JS-family and page templates, `.css`/`.scss` style sheets, `.htm` the HTML twin.
CODE_IMPACT_MARKUP_SUFFIXES = ('.js', '.mjs', '.jsx', '.ts', '.tsx', '.vue',
                               '.html', '.htm', '.css', '.scss')


def code_impact(name: str, root='.') -> list[dict]:
    """All places where the name occurs: code, markup, tests, docs — grouped.

    Search: who reads this name; where the name is used; who calls this code.

    Searches a whole word (word boundaries): `photo_batch` will not fire inside something
    unrelated, and docs and tests are visible as separate layers — these are lines edited
    in the same change as the code.

    Args:
        name: the name of a module, function, or response key — a whole word.
        root: where to search from; walks `.py`, `.js`, `.html`, `.md`.

    Returns:
        [{'file', 'layer', 'line', 'text'}, ...], layer by layer: code → markup
        → tests → docs; within a layer — by files and lines.
    """
    word = re.compile(rf'(?<!\w){re.escape(name)}(?!\w)')
    base = Path(root)
    hits = []
    for path in file_walk(base, CODE_IMPACT_SUFFIXES):
        try:
            text = path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue
        where = path.relative_to(base).as_posix()
        for number, line in enumerate(text.splitlines(), 1):
            if word.search(line):
                hits.append({'file': where, 'layer': _layer(where),
                             'line': number, 'text': line.strip()[:160]})
    hits.sort(key=lambda h: (CODE_IMPACT_ORDER.index(h['layer']),
                             h['file'], h['line']))
    return hits


def code_impact_functions(name: str, root='.') -> list[dict]:
    """Which **functions** mention the name: `{file, func, line}`.

    Search: which functions mention this name, usage sites of a name by function, where is this symbol referenced

    The same question as `code_impact`, but finer: not "in which line", but "inside which
    function". Needed where the line by itself gives no answer — for example, to tell a
    live reader of a setting from a reader that is itself dead.

    Args:
        name: the name, key, or literal — a whole word.
        root: where to search from; looks only at `.py` — functions have a body only there.

    Returns:
        [{'file', 'func', 'line'}, ...] by files and lines. Empty — the name is not
        mentioned in any function (it may still stand at module level).

    ⚠⚠ Tree parsing, not string search: a line does not know whose body it is in.
    The price — only functions are visible; a mention at module level (in a constant, in
    a list) does not get here **on purpose**: it has no caller, and the question is asked
    exactly about callability.

    ⚠ Nested functions count too: their body belongs both to them and to the outer one.
    That is right — the outer one is called, and the mention lives inside.

    ⚠ A file with a syntax error is skipped silently: the tool is auxiliary and should not
    fall because of someone else's unfinished edit.
    """
    word = re.compile(rf'(?<!\w){re.escape(name)}(?!\w)')
    base = Path(root)
    out = []

    for path in file_walk(base, ('.py',)):
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except (SyntaxError, ValueError, UnicodeDecodeError, OSError):
            continue

        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            try:
                body = ast.unparse(node)
            except (AttributeError, ValueError):
                continue
            if word.search(body):
                out.append({'file': _short(base, path), 'func': node.name,
                            'line': node.lineno})

    return sorted(out, key=lambda one: (one['file'], one['line']))


# ── implementation details ──

def _short(base: Path, path) -> str:
    """The path from the walk root. ⚠ Will not break if the path lies outside the root."""
    try:
        return Path(path).relative_to(base).as_posix()
    except ValueError:
        return str(path)


def _layer(where: str) -> str:
    """The layer by path: code → markup → tests → docs — by order, not alphabetically."""
    if where.endswith(CODE_IMPACT_MARKUP_SUFFIXES):
        return 'markup'
    top = Path(where).parts[0] if Path(where).parts else ''
    if top in ('tests', 'test'):
        return 'tests'
    if where.endswith('.md') or top in ('docs', 'doc'):
        return 'docs'
    return 'code'


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Who reads this name across all layers at once: code, markup, '
                    'tests, docs.')
    ap.add_argument('name', help='name of a module, function, or key')
    ap.add_argument('--root', default='.', help='where to search from')
    ap.add_argument('--layer', default='', choices=('',) + CODE_IMPACT_ORDER,
                    help='only this layer')
    ns = ap.parse_args()
    found = [h for h in code_impact(ns.name, ns.root)
             if not ns.layer or h['layer'] == ns.layer]
    last = ''
    for h in found:
        if h['layer'] != last:
            print(f'\n— {h["layer"]}')
            last = h['layer']
        print(f'  {h["file"]}:{h["line"]}  {h["text"]}')
    print(f'\n{len(found)} places')
    raise SystemExit(0 if found else 1)
