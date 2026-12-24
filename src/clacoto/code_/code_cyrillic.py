"""Cyrillic in code IDENTIFIERS: find them, without confusing them with comments and strings.

Search: cyrillic identifiers in code not comments, find cyrillic names safely, catch kosinuc lookalike names
Documentation: code_cyrillic

The rule is simple — names in Latin letters, Cyrillic only in comments and human
texts. Checking it with `grep` is impossible: in these projects comments and messages are
in Russian, and any search for `[а-яё]` drowns in them from the very first line.

Only parsing can tell a name from text: `ast` sees `Name` and `arg`, while the contents
of strings and comments are simply invisible to it. Hence this module.

## ⚠⚠ `col_offset` is in BYTES, not characters

The main trap, and it cost a spoiled pass over fourteen files. `ast` hands out
`col_offset` as an offset in **UTF-8**, where Cyrillic takes two bytes. On a line with a
Russian comment or a string literal the position shifts exactly by the number of such
characters to the left:

    имя = row['ключ']  # and the comment in Russian
          ^^^ col_offset here is bigger than the character index

Slice the bytes:

    raw = line.encode('utf-8')
    was = raw[col:col_end].decode('utf-8')

That is why the finding carries both `col` (bytes, like `ast`) and `col_char`
(characters, like a string slice) — so that a rename does not have to be reopened from
scratch.

## ⚠⚠ Before a rename — check for occupancy

A name that looks free may be taken in the same scope, and python says nothing about it
until execution. Caught live, twice:

* `лица` → `faces`, but `faces` was a parameter: it came out `const faces = faces`
  (that was in JS, but in python it will be quieter — the variable is simply overwritten);
* `ушло` → `sent`, but `sent` in the same function already held the round's result. The
  test compared a list with a number and failed on an assertion that worked before the fix.

Both times the edit looked mechanical and safe. Therefore `code_cyrillic_taken` lives here,
rather than left to attentiveness.

## What the module does NOT do

**It does not rename.** A human picks the name by meaning: one word in different places
means different things — `куда` can be a link address and a scroll offset at once. A
mechanical replacement would turn this into one word for both cases.

**It does not look into SQL inside strings.** `SELECT ... AS сутки` is code too, and it
needs fixing too, but for `ast` it is an ordinary string. Found separately, by eye or with
`grep 'AS [а-яё_]'`.

## What `--decls` adds

By default the module looks only at references (`ast.Name`) and parameters (`ast.arg`) —
these are names that can be fixed in place. Declarations stayed silent though:

    def перепиши(куда):          # the argument is found, the function name is not

gave a clean report on a Cyrillic function, and the same went for `class`, `import ... as`,
`global`/`nonlocal`, `except ... as`, and `case ... as`. Yet it is exactly the declaration
that reaches other files: renaming a reference while leaving the declaration means a
`NameError` for the neighbour.

`--decls` adds them to the report, marked by kind (`def`, `class`, `import`, `global`,
`except`, `match`). ⚠ On such nodes `col_offset` points at the keyword (`def`, `global`,
`except`), not at the name, so the name's position is searched in the line as a separate
word — otherwise the pointer shifts left by exactly the length of the word.
"""
import argparse
import ast
import re
import sys

from pathlib import Path

# What counts as a source.
CODE_CYRILLIC_GLOB = '*.py'

# Where we do not go: foreign, generated, and cache.
CODE_CYRILLIC_SKIP = ('__pycache__', '.git', '.venv', 'venv', 'node_modules',
                      'build', 'dist', 'migrations')

# The Cyrillic marker. ⚠ `ё` and `Ё` stand apart: they are not inside the `а-я` range.
CODE_CYRILLIC_RE = re.compile('[а-яёА-ЯЁ]')

# The kind of name whose `col_offset` points at the name itself; for the others — at the
# statement's keyword, and the name's position is searched separately.
CODE_CYRILLIC_OFFSET_KINDS = ('name', 'arg')

# How the declaration kind is labelled in the report.
CODE_CYRILLIC_KINDS = {'name': 'reference', 'arg': 'parameter', 'def': 'function',
                       'class': 'class', 'import': 'import',
                       'global': 'scope', 'except': 'exception',
                       'match': 'match'}


def code_cyrillic(root, skip: tuple = CODE_CYRILLIC_SKIP,
                  decls: bool = False) -> list:
    """Cyrillic names in code; empty — there are none.

    Search: find cyrillic identifiers in code, cyrillic names in variables and functions, which identifiers are written in cyrillic

    Args:
        root: a file or a tree with sources.
        skip: directory names we do not go into.
        decls: count declarations too — `def`, `class`, `import ... as`,
            `global`/`nonlocal`, `except ... as`, `case ... as`. Without them
            the module sees only references and parameters, and a Cyrillic
            declaration passes clean (details — in the module docstring).

    Returns:
        list: `[{'file', 'func', 'name', 'line', 'col', 'col_char', 'end_char',
        'kind'}]`. `col` is bytes (as `ast` gives them), `col_char` and `end_char` are
        characters (as a string is sliced). Why there are two — in the module docstring.
        `kind` is what the name is: `name`, `arg`, `def`, `class`, `import`,
        `global`, `except`, `match`.

    ⚠ `func` is the **nearest** function, i.e. the scope of the name. One word in
    different functions means different things, and they must be renamed separately.
    """
    where = Path(root)
    files = ([where] if where.is_file()
             else [p for p in sorted(where.rglob(CODE_CYRILLIC_GLOB))
                   if not any(part in skip for part in p.relative_to(where).parts)])
    out = []
    for path in files:
        try:
            src = path.read_text(encoding='utf-8')
            tree = ast.parse(src, filename=str(path))
        except (SyntaxError, UnicodeDecodeError) as err:
            out.append({'file': str(path), 'func': '', 'name': '', 'kind': '',
                        'line': getattr(err, 'lineno', 0) or 0, 'col': 0,
                        'col_char': 0, 'end_char': 0,
                        'why': f'file does not parse: {err}'})
            continue

        lines = src.split('\n')
        for node, name, kind in _named(tree, decls=decls):
            if not CODE_CYRILLIC_RE.search(name):
                continue

            line = lines[node.lineno - 1] if node.lineno <= len(lines) else ''
            start = len(line.encode('utf-8')[:node.col_offset].decode(
                'utf-8', 'ignore'))
            if kind not in CODE_CYRILLIC_OFFSET_KINDS:
                # A declaration's `col_offset` points at the keyword, not at the name.
                start = _word_char(line, name, start)
            out.append({'file': str(path), 'func': _owner(tree, node),
                        'name': name, 'kind': kind, 'line': node.lineno,
                        'col': node.col_offset, 'col_char': start,
                        'end_char': start + len(name)})
    return out


def code_cyrillic_taken(path, func: str, want: str) -> bool:
    """Is the name `want` taken in the scope of the function `func`. `True` — do not rename.

    Search: is this name already taken in the function scope, name collision before a rename, can I use this name here

    Args:
        path: the file with the source.
        func: the name of the function where the rename is planned.
        want: the new name being proposed.

    ⚠⚠ **Asking is mandatory, not "by eye".** Python does not complain about an
    overwritten name: the variable simply receives someone else's value, and the error
    surfaces where nobody connects it to the rename. Both cases this was learned from —
    in the module docstring.

    ⚠ The enclosing scope is checked too: a closure sees the outer function's names, and
    overwriting them is just as easy.
    ⚠ Declarations count too: a `def` or `class` with such a name takes the scope
    exactly like a parameter — without this the name looked free.
    """
    tree = ast.parse(Path(path).read_text(encoding='utf-8'), filename=str(path))
    parents = _parents(tree)

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if node.name != func:
            continue

        if any(name == want for _kid, name, _kind in _scope_names(node, parents)):
            return True

        parent = parents.get(node)
        while parent is not None:
            if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if any(name == want
                       for _kid, name, _kind in _scope_names(parent, parents)):
                    return True
            parent = parents.get(parent)

    # The module's top level: a name from there is visible inside any function.
    return any(name == want for _kid, name, _kind in _named(tree, top_only=True,
                                                            decls=True, parents=parents))


def main() -> int:
    """CLI: `python -m code_.code_cyrillic <path> [--decls]`; 1 — there are findings.

    Search: cyrillic identifier check from the command line, run the cyrillic scan as cli, find cyrillic names from the shell
    """
    parser = argparse.ArgumentParser(
        description='Cyrillic in code names (comments and strings do not count).')
    parser.add_argument('root', nargs='?', default='.', help='file or tree')
    parser.add_argument('--decls', action='store_true',
                        help='count declarations too (def, class, import, global, '
                             'except as, case as)')
    args = parser.parse_args()

    found = code_cyrillic(args.root, decls=args.decls)
    seen = set()
    for row in found:
        if row.get('why'):
            print(f"  ⚠ {row['file']}:{row['line']} — {row['why']}", file=sys.stderr)
            continue

        key = (row['file'], row['func'], row['name'])
        if key in seen:
            continue
        seen.add(key)
        kind = ('' if row['kind'] in ('name', 'arg', '')
                else f" — {CODE_CYRILLIC_KINDS.get(row['kind'], row['kind'])}")
        print(f"  ⚠ {row['file']}:{row['line']} [{row['func']}] \"{row['name']}\"{kind}")

    print(f'cyrillic names: {len(seen)} (places: {len(found)})'
          + ('' if args.decls else '; with --decls declarations are visible too'))
    return 1 if found else 0


# ── Private ───────────────────────────────────────────────────────────────────


def _named(tree, top_only: bool = False, decls: bool = False, skip_self=None,
           parents=None):
    """Nodes that carry a name: references, parameters, and with `decls` — declarations too.

    ⚠ Without `decls` this is `ast.Name` and `ast.arg`, not everything: function and
    class names are left alone — renaming a declaration drags all callers along, and that
    is a different job that cannot be done together. That is why declarations outside the
    check are a question of a separate run with `--decls`, not an accident.

    `skip_self` is the node whose own name should not count: so `def` does not make the
    function's own name taken when asking about its scope.
    """
    if parents is None:
        parents = _parents(tree)
    nodes = (tree.body if top_only else ast.walk(tree))
    for node in nodes:
        if node is skip_self:
            continue
        if isinstance(node, ast.Name):
            yield node, node.id, 'name'
        elif isinstance(node, ast.arg):
            yield node, node.arg, 'arg'
        elif top_only and isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    yield target, target.id, 'name'
        elif decls:
            yield from _decl(node, parents.get(node))


def _parents(tree):
    """Each node's parent in the tree."""
    return {child: parent for parent in ast.walk(tree)
            for child in ast.iter_child_nodes(parent)}


def _nearest_function(parents, node):
    """The nearest enclosing function of `node`, or None at module level."""
    parent = parents.get(node)
    while parent is not None:
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return parent
        parent = parents.get(parent)
    return None


def _scope_names(node, parents):
    """Names in the local scope of the function `node`, not in nested function bodies."""
    for kid, name, kind in _named(node, decls=True, skip_self=node, parents=parents):
        if _nearest_function(parents, kid) is node:
            yield kid, name, kind


def _decl(node, parent=None):
    """Declarations binding a name in this file: the kind and the node's own name."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        yield node, node.name, 'def'
    elif isinstance(node, ast.ClassDef):
        yield node, node.name, 'class'
    elif isinstance(node, ast.alias):
        if node.asname:
            yield node, node.asname, 'import'
        elif isinstance(parent, ast.ImportFrom):
            # `from pkg import name` binds `name` here; `import pkg.name` names another file.
            yield node, node.name, 'import'
    elif isinstance(node, (ast.Global, ast.Nonlocal)):
        for name in node.names:
            yield node, name, 'global'
    elif isinstance(node, ast.ExceptHandler) and node.name:
        yield node, node.name, 'except'
    elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
        yield node, node.name, 'match'
    elif isinstance(node, ast.MatchMapping) and node.rest:
        yield node, node.rest, 'match'


def _word_char(line: str, name: str, after: int) -> int:
    """Where in the line the word `name` stands (after `after`); not found — `after`.

    Needed because a declaration's `col_offset` points at the keyword, and the name
    follows to the right. Search as a whole word: `err` inside `ValueError` does not count.
    """
    for match in re.finditer(r'\b' + re.escape(name) + r'\b', line[after:]):
        return after + match.start()
    return after


def _owner(tree, want) -> str:
    """The nearest function whose body holds the node. Outside functions — `<module>`."""
    best = ''
    best_line = -1

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        end = getattr(node, 'end_lineno', node.lineno)
        if node.lineno <= want.lineno <= end and node.lineno > best_line:
            best, best_line = node.name, node.lineno

    return best or '<module>'


if __name__ == '__main__':
    raise SystemExit(main())
