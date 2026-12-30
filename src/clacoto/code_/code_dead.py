"""
Names that are defined but nobody reads them: dead code as a list.

Search: names defined but never read, dead code as a list, find unused functions and classes
Documentation: code_dead

    PYTHONPATH=.clacoto/core python -m code_.code_dead src
    PYTHONPATH=.clacoto/core python -m code_.code_dead . --private   # private only
    PYTHONPATH=.clacoto/core python -m code_.code_dead src --keys    # dict keys

Dead code does not hinder running — it hinders reading. A function with a docstring
promising "one spelling of a name in three places" looks like a part of the device,
and the next reader builds a reasoning on it; yet there is not a single caller, and
the promise has long stopped being kept. Twice in one session it was so: `_history_text`
was left from a removed history mechanism, `mail_agent_name` promised a unified agent
name that `_agent_id` nearby assembled itself.

You cannot find this by eye — a project has hundreds of names. A `grep` per one name
answers, but you have to ask it about each one.

## ⚠⚠ Usage is searched by text, not by a call graph

A call graph would be more precise and would turn out wrong: in a live project there
are 476 references through `getattr`/`setattr`, and tests even swap private names by
string — `monkeypatch.setattr(answer, '_agent_ask', _ask)`. The graph would call such
a name dead, while it is exactly the place where the name must match.

So the question is put differently: **does the name occur anywhere besides its own
definition**. The answer covers all layers — code, markup, tests, docs — as in
`code_impact`.

## ⚠⚠ Comments and docstrings are struck out

Otherwise dead hides behind a mention of itself: `_number_check` in the same file had
a comment "solved by the server (`_number_check`)" — that single mention would have
called the name alive. Striking out is the job of ready-made `tests_guard_code`
(python, by parsing) and `tests_guard_text` (the rest, by striking out).

## ⚠⚠ What the framework calls itself is not dead

A `@router.get` handler, a fixture, a test, `main`, `__init__` are called **not by
name**: they are taken by FastAPI, pytest, the shell. In a live project there are 176
such handlers — exclude them, and the report becomes useless from the first line
(`CODE_DEAD_ALIVE`).

## ⚠⚠ In a shared layer public names cannot be judged

`clacoto` is connected as a submodule in several projects, and its functions are
called **from there**. "Not a single call here" means nothing for a public name of a
layer — it only means it is not called inside the layer itself.

Hence two modes: in a project everything is judged, in a library only the private ones
(`--private`). The mode is chosen by a word, not guessed: you cannot guess it, and a
guessing mistake means offering to delete someone else's working entry point.

## ⚠⚠ A definition can also be a placement (`--keys`)

A dict key and a named argument have no `def` — every placement becomes their place of
definition: `'companion_id': None,` in a dozen files, an argument of a call. The same
question is judged the same way: the name did not occur **anywhere besides the
placements** — so there is no reader: no column, no model field, no branch. Such a key
survived its own field and stayed silent until the revision.

In the keys mode the shared layer is **not** struck out of the search: a key is placed
in the project, but often read in the shared framework; striking out `clacoto` would
make a live one look dead.

## Three verdicts, and only the first is about deletion

| Verdict | What it means |
|---------|------------|
| `dead` | occurs nowhere else |
| `tests only` | the code lives for its own test |
| `docs only` | mentioned in docs, not called by code — the docs or the code diverge |

⚠ And these are **candidates**: the name may come from a database, from a neighbour's
workflow, or from a template that is not in the tree. A human decides.
"""
import ast
import re
import os
import sys

from pathlib import Path

# The file is launched by path too. Then the first in the paths is the file's own
# directory, and the neighbouring namespace (`file_`, `tests_`, `code_`) is invisible:
# we insert the repository root and pull in `clacoto_tools.path`.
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

from clacoto_tools.config_.config_root import config_root_project
from clacoto_tools.file_.file_walk import file_walk
from clacoto_tools.tests_.tests_guard import tests_guard_code, tests_guard_text
from clacoto.code_.code_impact import CODE_IMPACT_SUFFIXES

# The answer layers — the same as `code_impact` has: reports of two tools about one and
# the same name must read alike.
CODE_DEAD_TESTS = 'tests'
CODE_DEAD_DOC = 'docs'

# Verdicts. ⚠ Only the first one speaks about deletion; the rest are about divergence.
CODE_DEAD_GONE = 'dead'
CODE_DEAD_TESTS_ONLY = 'tests only'
CODE_DEAD_DOC_ONLY = 'docs only'

# Names the framework calls itself. ⚠⚠ Without this list the report starts with 176
# FastAPI handlers — see ⚠⚠ in the module docstring.
CODE_DEAD_ALIVE = ('main', 'lifespan')

# Entry-point marks in decorators: route, fixture, property, adapter.
#
# ⚠⚠ Matched against `ast.unparse`, i.e. against the **original shape** of the decorator,
# not against `ast.dump`. In the dump `@router.get('/x')` looks like `Attribute(value=Name(id=
# 'router'…), attr='get'…)` — the substring `router.` is simply absent there, and the first
# version filtered out no handler at all, although the list of marks was right.
CODE_DEAD_ALIVE_MARKS = ('router.', 'app.', 'fixture', 'property', 'setter',
                         'staticmethod', 'classmethod', 'overload', 'hookimpl',
                         'celery', 'task', 'cron', 'listener', 'command')

# Name beginnings the framework calls itself.
CODE_DEAD_ALIVE_STARTS = ('test_', '__')

# Branches the walk does not take: other people's code and drafts.
#
# ⚠⚠ The path is matched **from the walk root**, not absolute. With an absolute one the tool
# filtered out the whole tree at once, as soon as the project sat under a directory with such
# a name — and did it silently, answering "no dead names found".
CODE_DEAD_SKIP = ('clacoto/', 'scratchpad/', 'node_modules/')

# A whole word: `photo` must not fire inside `photo_batch`.
CODE_DEAD_WORD = re.compile(r'\w+')


def code_dead(root='.', private_only=False, search=None, keys=False) -> list[dict]:
    """Defined names (or dict keys) that nobody reads.

    Args:
        root: where to **judge** — a file or a subdirectory.
        private_only: judge only private names (`_name`). Needed for a shared
            layer: its public functions are called from other repositories.
        search: where to **search** for usage; empty — the whole checkout of `root`.
        keys: judge dict keys and named arguments instead of `def`;
            the shared layer is then not struck out of the search — its readers are there.

    Returns:
        list[dict]: entries `{name, kind, file, line, verdict, seen}` — the name, what it
        is (`func`, `class`, `const`, `key`), where it is defined, the verdict from three
        (`CODE_DEAD_GONE` and two "only…"), and the layers where the name did occur.
        Empty — there is no dead.

    ⚠⚠ The two rounds are different, and this is the heart of the device: we judge a
    subdirectory but search over the **whole repository**. The price is measured: with
    the search inside `src`, 48 of 206 findings turned out false — the callers lay in
    `tests/`, in `main_uvicorn.py`, and in the docs, i.e. exactly where the walk did not
    go. Merge the two rounds into one — and the tool will start confidently offering to
    delete working code.

    ⚠⚠ **Module-level** names are judged: class methods do not come here. A method
    implementing a protocol is called through the base — by name it cannot be found, and
    the report would be all false findings.

    ⚠ The order is by file and line: the report is read with the file open nearby.
    """
    base = Path(root).resolve()
    whole = Path(search).resolve() if search else _repo_of(base)
    # Keys are placed in the project but read — in the shared layer: in keys mode it is judged.
    keep = ('clacoto/',) if keys else ()

    judged = [one for one in file_walk(base, ('.py',))
              if not _skipped(one, base, keep)]
    files = [one for one in file_walk(whole, CODE_IMPACT_SUFFIXES)
             if not _skipped(one, whole, keep)]

    defined = {}
    for one in judged:
        for got in (_key_defs(one) if keys else _defs(one)):
            if private_only and not got['name'].startswith('_'):
                continue
            defined.setdefault(got['name'], []).append(got)

    seen = _seen(files, set(defined))
    out = []

    for name, places in defined.items():
        # ⚠ A name defined twice (an override, a `try/except ImportError` branch) is not
        # judged: which of the definitions is dead — a question not for a counter. Keys,
        # however, are judged across several placements: a row is subtracted in each layer.
        if not keys and len(places) != 1:
            continue

        own = {}
        for place in places:
            layer = _layer(place['file'])
            own[layer] = own.get(layer, 0) + 1
        where = {layer for layer, count in seen.get(name, {}).items()
                 if count > own.get(layer, 0)}

        verdict = _verdict(where)
        if verdict:
            out.append({**places[0], 'verdict': verdict, 'seen': sorted(where)})

    return sorted(out, key=lambda one: (one['file'], one['line']))


def code_dead_format(found, root='.') -> str:
    """The report in words. Empty — no dead names were found.

    Search: dead names report in words, no dead names found message, render dead code findings
    """
    if not found:
        return 'No dead names were found.'

    base = Path(root).resolve()
    out = [f'Candidates: {len(found)}.']
    file_now = ''

    for one in found:
        short = _short(base, one['file'])
        if short != file_now:
            file_now = short
            out.append(f'\n── {short}')

        tail = f" (seen: {', '.join(one['seen'])})" if one['seen'] else ''
        out.append(f"   {one['line']:>5}  {one['verdict']:13} "
                   f"{one['kind']:5} {one['name']}{tail}")

    out.append('\n⚠ These are candidates: the name may come from a database, from a neighbour\'s '
               'workflow, or from a template outside the tree. A human decides.')

    return '\n'.join(out)


def main() -> int:
    """CLI: the exit code is the number of names with the `dead` verdict.

    Search: dead names scan from the command line, run the dead code check as cli, exit code counts dead names
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='Names that are defined but nobody reads them.')
    ap.add_argument('root', nargs='?', default='.', help='the root of the tree')
    ap.add_argument('--private', action='store_true',
                    help='private names only — the shared-layer mode')
    ap.add_argument('--keys', action='store_true',
                    help='judge dict keys and named arguments')
    ap.add_argument('--only', default='',
                    help=f'one verdict: {CODE_DEAD_GONE}, {CODE_DEAD_TESTS_ONLY}, '
                         f'{CODE_DEAD_DOC_ONLY}')
    ns = ap.parse_args()

    found = code_dead(ns.root, private_only=ns.private, keys=ns.keys)
    if ns.only:
        found = [one for one in found if one['verdict'] == ns.only]

    print(code_dead_format(found, ns.root))

    return sum(1 for one in found if one['verdict'] == CODE_DEAD_GONE)


def _defs(path: Path) -> list[dict]:
    """Module-level names defined in the file: functions, classes, constants.

    ⚠ A file with a syntax error is skipped silently: the tool is auxiliary and should
    not crash over someone else's unfinished change.
    """
    try:
        tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
    except (SyntaxError, ValueError):
        return []

    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if _alive(node):
                continue
            kind = 'class' if isinstance(node, ast.ClassDef) else 'func'
            out.append({'name': node.name, 'kind': kind,
                        'file': str(path), 'line': node.lineno})
            continue

        # Constants: only module-level `UPPER_CASE` ones. ⚠ Other assignments are not
        # taken — module state (`pool`, `logger`) is read not by name.
        for name in _assigned(node):
            if name.isupper():
                out.append({'name': name, 'kind': 'const',
                            'file': str(path), 'line': node.lineno})

    return out


def _key_defs(path: Path) -> list[dict]:
    """Places where names are placed: dict keys and named call arguments.

    Unlike `_defs`, here the whole tree is judged, not just the top layer: keys and
    arguments are placed inside functions, and the question is not "where is it defined"
    but "where is it read". The signature of a caller is an occurrence of the name too,
    and because of it the count in the layer outweighs the number of placements: the
    name is alive.
    """
    try:
        tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
    except (SyntaxError, ValueError, UnicodeDecodeError):
        return []

    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for one in node.keys:
                if isinstance(one, ast.Constant) and isinstance(one.value, str):
                    out.append({'name': one.value, 'kind': 'key',
                                'file': str(path), 'line': one.lineno})
        elif isinstance(node, ast.Call):
            for one in node.keywords:
                if one.arg:
                    out.append({'name': one.arg, 'kind': 'key',
                                'file': str(path), 'line': node.lineno})

    return out


def _alive(node) -> bool:
    """Does the framework, not the code, call this name: a route, a test, a fixture, `main`."""
    if node.name in CODE_DEAD_ALIVE:
        return True
    if node.name.startswith(CODE_DEAD_ALIVE_STARTS):
        return True

    for one in getattr(node, 'decorator_list', ()):
        try:
            text = ast.unparse(one)
        except (AttributeError, ValueError):      # ⚠ just in case: see ⚠⚠ above
            text = ast.dump(one)

        if any(mark in text for mark in CODE_DEAD_ALIVE_MARKS):
            return True

    return False


def _assigned(node) -> list[str]:
    """Names assigned at module level."""
    if isinstance(node, ast.AnnAssign):
        return [node.target.id] if isinstance(node.target, ast.Name) else []

    if not isinstance(node, ast.Assign):
        return []

    return [one.id for one in node.targets if isinstance(one, ast.Name)]


def _seen(files, names) -> dict:
    """How many times each name occurs, by layer.

    ⚠⚠ One pass over the files, not a search per name: names are hundreds and files are
    hundreds, and a search per pair would be a hundred times dearer than the parse. The
    file's words are taken as a set; then it is an intersection with the sought ones.
    """
    out = {}

    for one in files:
        text = _stripped(one)
        if not text:
            continue

        layer = _layer(str(one))
        for word in CODE_DEAD_WORD.findall(text):
            if word in names:
                out.setdefault(word, {})
                out[word][layer] = out[word].get(layer, 0) + 1

    return out


def _stripped(path: Path) -> str:
    """The file text without comments and docstrings — see ⚠⚠ in the module docstring.

    ⚠⚠ Prose (`.md`, `.txt`) is not struck out at all, and this is no indulgence. In
    markdown `#` is a **heading**, i.e. content; the strikeler takes it for a comment and
    knocks the line out whole. A name standing in a topic heading disappeared from sight,
    and the "docs only" verdict could not happen in principle.

    ⚠ A mention in prose does not count as usage anyway — that is what the separate
    verdict is for. There is nothing to strike out here.
    """
    try:
        if path.suffix == '.py':
            return tests_guard_code(str(path))

        text = path.read_text(encoding='utf-8', errors='replace')
        if path.suffix in ('.md', '.txt'):
            return text

        return tests_guard_text(text)
    except (OSError, ValueError, SyntaxError):
        return ''


def _layer(where: str) -> str:
    """The file's layer: tests, docs, or code. ⚠ The same layers as `code_impact`."""
    said = _slash(where)

    if '/tests/' in said or said.split('/')[-1].startswith('test_'):
        return CODE_DEAD_TESTS
    if said.endswith(('.md', '.txt')):
        return CODE_DEAD_DOC

    return 'code'


def _verdict(where) -> str:
    """The verdict by the layers where the name occurred. Empty — the name is alive."""
    if not where:
        return CODE_DEAD_GONE
    if where == {CODE_DEAD_TESTS}:
        return CODE_DEAD_TESTS_ONLY
    if where == {CODE_DEAD_DOC}:
        return CODE_DEAD_DOC_ONLY

    return ''


def _skipped(path, base: Path, keep: tuple = ()) -> bool:
    """Does the file lie in a branch we do not take. ⚠ The path is from the walk root.
    `keep` — branches not skipped in this mode (in keys mode — the shared layer)."""
    said = _slash(_short(base, path))

    return any(bad.strip('/') in said.split('/')
               for bad in CODE_DEAD_SKIP if bad not in keep)


def _repo_of(path: Path) -> Path:
    """The project root holding the path, within its git repository.

    The shared `config_root_project` resolver finds the nearest `.clacoto/` or plugin
    manifest marker (a plugin package in a multi-plugin repository stays its own search
    scope), falling back to the repository root for an ordinary project. A
    `pyproject.toml` alone never makes a project.

    ⚠ The git walk still keeps submodules apart: a submodule's `.git` is a file, and
    going above it would judge the library together with the parent project.

    ⚠ Not found — the path itself stays: the tool must work outside a repository too.
    """
    place = config_root_project(path)
    root = place['project_root']
    return Path(root if root is not None else path).resolve()


def _slash(where) -> str:
    """A path with forward slashes — so path comparison does not depend on the system."""
    return str(where).replace('\\', '/')


def _short(base: Path, path) -> str:
    """The path from the walk root: absolute ones only get in the way in a report."""
    try:
        return str(Path(path).resolve().relative_to(base))
    except ValueError:
        return str(path)


if __name__ == '__main__':
    sys.exit(main())
