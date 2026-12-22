"""
Imports that nobody in the file reads: dead wires as a list.

Search: imports nobody reads in the file, dead import wires, unused imports as a list
Documentation: code_import

    PYTHONPATH=.clacoto/core python -m code_.code_import src
    PYTHONPATH=.clacoto/core python -m code_.code_import . ; echo $?   # the watchman

A dead import is not just garbage: it promises a dependency the file does not have. The
reader (and the next agent) judges by the first line what the module lives on — and an
`import random` in a file where the fractions went to lottery lied until exactly this
report. Linters are absent in the working images and not planned, and a manual AST sheet
is not written per case — hence the module.

`code_dead` judges **name-definitions** across the whole repository: an import has another
nature — it is not a definition but a promise, and it is checked **inside its own file**:
is the name read at least once. The two roads do not merge: the verdicts have different
grounds and different prices of a false trigger.

What counts as read:
* an `ast.Name` read — `json.dumps` read `json`, but `json = None` did not;
* a name in `__all__` — a re-export is deliberate;
* `try: import x / except ImportError: x = None` is judged by the name as a whole:
  the name is read — both branches live, not read — both are dead, as it is.

What the module deliberately does not know: names assembled by a string (`getattr`,
`importlib.import_module`), and framework magic. For such places — the standard mark
`# noqa` on the import line: the tool respects it.
"""
import argparse
import ast
import os
import sys
import warnings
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

from clacoto_tools.file_.file_walk import FILE_WALK_SKIP, file_walk
from clacoto.project.project import project_is_layer_dir

# Branches in the walk: besides the standard service ones — drafts and someone else's submodule of a
# common layer (it is judged in itself, not from every project).
# ⚠ Branch names, not paths: `file_walk` cuts by the directory name at any
# level; the passed `skip` replaces the silent default list.
# The `.clacoto/core/` layout is not cut by name (`core` is too ordinary) — for
# it `prune=project_is_layer_dir`.
CODE_IMPORT_SKIP = FILE_WALK_SKIP + ('scratchpad', 'clacoto')

# `__init__.py` is not judged at all: its import by idiom is a re-export,
# it will be read by another file of the package.
CODE_IMPORT_PACKAGE_FILE = '__init__.py'


def code_import(root='.') -> list:
    """Imports whose name is not read in the same file.

    Search: find unused imports in the tree, imports whose name is never read, dead imports across files

    Args:
        root: a file or a tree root.

    Returns:
        list[dict]: entries `{file, line, name, source}` — where the import lies,
        which name it promises and where the name comes from. The order — by file and
        line. Empty — there are no dead imports.

    ⚠ **The whole file** is judged: a name in a string or in `getattr(mod, 'x')` is not
    visible. That is why a finding is a candidate: the removal is decided by a human (or
    the suite's watchman), not by this list.
    """
    found = []
    for path in file_walk(root, ('.py',), skip=CODE_IMPORT_SKIP, prune=project_is_layer_dir):
        if path.name == CODE_IMPORT_PACKAGE_FILE:
            continue
        found += _file_imports(path)
    return sorted(found, key=lambda one: (str(one['file']), one['line']))


def code_import_format(found: list) -> str:
    """A report in words. Empty — no dead imports were found.

    Search: dead imports report in words, no dead imports found message, render unused import findings
    """
    if not found:
        return 'No dead imports were found.'

    out = [f'Candidates: {len(found)}.']
    file_now = ''
    for one in found:
        if str(one['file']) != file_now:
            file_now = str(one['file'])
            out.append(f'\n── {file_now}')
        out.append(f"   {one['line']:>5}  {one['name']:24} from {one['source']}")
    out.append('\n⚠ The name might be read by a string (`getattr`, registry, import by '
               'name) — for such places a `# noqa` mark on the import line.')
    return '\n'.join(out)


def main() -> int:
    """CLI: the exit code — the number of candidates.

    Search: unused imports check from the command line, run dead import scan as cli, exit code counts unused imports
    """
    ap = argparse.ArgumentParser(
        description='Imports that nobody in the file reads.')
    ap.add_argument('root', nargs='?', default='.', help='file or root')
    ns = ap.parse_args()
    found = code_import(ns.root)
    print(code_import_format(found))
    return len(found)


def _file_imports(path: Path) -> list:
    """The file's imports without those whose name is read in the same file.

    ⚠ A file with a syntax error is skipped silently — the same order of things
    as `code_dead`: the tool is auxiliary and should not fall because of someone else's
    unfinished edit.
    """
    try:
        text = path.read_text(encoding='utf-8', errors='replace')
        # ⚠ Broken ones stay silent: parsing others' files with outdated escape-
        # sequences would otherwise shower the whole report with warnings.
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    lines = text.splitlines()

    # ⚠ Read = exactly Load: an assignment (`json = None` in the except branch) is not
    # a read, otherwise the pair `try: import x / except: x = None` would count as alive
    # forever and a dead import would never be reported.
    used = {node.id for node in ast.walk(tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)}
    used |= _dunder_all(tree)

    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.asname or alias.name.split('.')[0]
                out.append((name, node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.module == '__future__':
                continue
            origin = '.' * node.level + (node.module or '') or '.'
            for alias in node.names:
                if alias.name == '*':
                    continue
                join = '.' if node.module else ''
                out.append((alias.asname or alias.name, node.lineno,
                            f'{origin}{join}{alias.name}'))

    keep = []
    for name, line, source in out:
        if name in used:
            continue
        if line - 1 < len(lines) and 'noqa' in lines[line - 1]:
            continue
        keep.append({'file': str(path), 'line': line, 'name': name,
                     'source': source})
    return keep


def _dunder_all(tree) -> set:
    """Names from `__all__` — a re-export counts as a read."""
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == '__all__'
                   for t in node.targets):
            continue
        if isinstance(node.value, (ast.List, ast.Tuple, ast.Set)):
            out |= {one.value for one in node.value.elts
                    if isinstance(one, ast.Constant)
                    and isinstance(one.value, str)}
    return out


if __name__ == '__main__':
    raise SystemExit(main())
