"""
Rewrite imports of chosen top-level packages to a prefix: the layer move codemod.

Search: rewrite imports to a package prefix, move packages under a namespace,
codemod import statements, patch target strings to the new module address.

The layer's packages move from `tools/<topic>/<pkg>/` to `src/clacoto/<pkg>/`;
every consumer of the old short names (`from mysql_.mysql_ import …`) must start
saying `from clacoto.mysql_.mysql_ import …`. This tool does that rewrite over a
tree — the same codemod later runs over the projects:

    python3 -m code_.code_import_prefix src hooks scripts --names-dir src/clacoto
    python3 -m code_.code_import_prefix . --names mysql_,jira_ --prefix clacoto --apply

What it rewrites in every `.py` file:
* `from X.y import z` and `from X import y` — the module part gains the prefix;
* `import X.y`, `import X.y as q`, `import X` — the same; with no `as` the bound
  root name is `X`, so its usages (`X.y.f()`, bare `X`) gain the prefix too;
* dotted string literals `'X.y.f'` — patch targets, `import_module` names,
  `python -m` arguments written as strings. Docstrings are prose and stay.

Dry-run by default: the report says what would change; `--apply` writes the files.
What it cannot rewrite safely it reports instead of guessing: a name shadowed by a
local binding, an f-string holding a dotted name, a dotted string with a non-name
tail (`'X.y:attr'`), a file that does not parse. Relative imports are left alone —
they already follow their package.

⚠ The rewrite is by source spans, not by `ast.unparse`: comments, formatting and
quote styles survive; only the named tokens change.
"""
import argparse
import ast
import re
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays the layer floors on the path itself

from file_.file_walk import FILE_WALK_SKIP, file_walk

# A dotted module address in a string: name parts only, at least one dot.
CODE_IMPORT_PREFIX_DOTTED = re.compile(r'^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$')
# A string that starts like a module address but has a tail the rewrite cannot spell.
CODE_IMPORT_PREFIX_NEAR = re.compile(r'^([A-Za-z_]\w*)\.[\w.]+[^.\w]')


def code_import_prefix(roots, names, prefix='clacoto', strings=True, exclude=()) -> list:
    """The rewrite plan over a tree: one row per file that has work or a refusal.

    Args:
        roots: files or directories to walk (`.py` only in directories).
        names: the top-level package names to prefix (a set or any iterable).
        prefix: the new first part of the module address (`clacoto`).
        strings: rewrite dotted string literals too (patch targets, import names).
        exclude: path globs to skip (`fnmatch` over the path string, `*` crosses `/`).

    Returns:
        list[dict]: rows `{'file', 'text', 'changes', 'unrewritten'}` — the new full
        text (equal to the old when nothing changed), the number of rewritten spots,
        and `file:line reason` lines for what was left alone. Files with neither
        changes nor refusals are not in the list. Nothing is written here.

    ⚠ A name bound by a local assignment anywhere in the file is not rewritten at
    all (the import statement included): the usages may mean the local, and a half
    rewrite would break the file. Such files are reported, a human decides.
    """
    import fnmatch
    names = set(names)
    rows = []
    seen = set()
    for root in roots:
        for path in file_walk(root, ('.py',), skip=FILE_WALK_SKIP):
            text_path = str(path)
            if text_path in seen:
                continue
            seen.add(text_path)
            if any(fnmatch.fnmatch(text_path, glob) for glob in exclude):
                continue
            row = code_import_prefix_file(path, names, prefix, strings)
            if row is not None:
                rows.append(row)
    return rows


def code_import_prefix_file(path, names, prefix='clacoto', strings=True):
    """The rewrite of one file: the new text and the refusals; None — nothing to do.

    Args:
        path: the `.py` file.
        names: top-level package names to prefix.
        prefix: the new first part of the module address.
        strings: rewrite dotted string literals too.

    Returns:
        dict | None: `{'file', 'text', 'changes', 'unrewritten'}`; None when the
        file has no matching imports, strings or refusals. A file that does not
        parse gives a row with the old text and one refusal — silence would hide it.
    """
    path = Path(path)
    try:
        source = path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as exc:
        return {'file': str(path), 'text': '', 'changes': 0,
                'unrewritten': [f'{path}:0 unreadable: {exc}']}
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return {'file': str(path), 'text': source, 'changes': 0,
                'unrewritten': [f'{path}:{exc.lineno} syntax error, not rewritten']}
    names = set(names)
    edits = []          # (start_offset, end_offset, replacement)
    unrewritten = []
    shadowed = _shadowed_names(tree, names)
    for name in sorted(shadowed):
        unrewritten.append(f'{path}:0 {name} is also a local binding — rewrite by hand')
    _import_edits(tree, source, names - shadowed, prefix, edits)
    _usage_edits(tree, source, names - shadowed, prefix, edits)
    if strings:
        _string_edits(tree, source, names, prefix, path, edits, unrewritten)
    text = _apply_edits(source, edits)
    if not edits and not unrewritten:
        return None
    return {'file': str(path), 'text': text, 'changes': len(edits),
            'unrewritten': unrewritten}


def code_import_prefix_format(rows) -> str:
    """The report in words: what changes where, and what was left for a human."""
    if not rows:
        return 'Nothing to rewrite.'
    changed = sum(1 for row in rows if row['changes'])
    spots = sum(row['changes'] for row in rows)
    out = [f'{changed} file(s), {spots} spot(s) to rewrite.']
    for row in rows:
        if row['changes']:
            out.append(f"  {row['file']}: {row['changes']}")
    refused = [line for row in rows for line in row['unrewritten']]
    if refused:
        out.append(f'\nNot rewritten ({len(refused)}):')
        out.extend(f'  {line}' for line in refused)
    return '\n'.join(out)


def code_import_prefix_names_dir(directory) -> set:
    """Top-level package names from a directory: its subdirectories and `.py` stems.

    The codemod's `--names-dir src/clacoto` — the moved packages name themselves,
    no hand-kept list to age. Service names (`__pycache__`, dots) do not count.
    """
    base = Path(directory)
    names = {p.name for p in base.iterdir()
             if p.is_dir() and not p.name.startswith(('__', '.'))}
    names |= {p.stem for p in base.glob('*.py') if not p.name.startswith('__')}
    return names


def main() -> int:
    """CLI: python3 -m code_.code_import_prefix ROOT… --names-dir src/clacoto [--apply]."""
    ap = argparse.ArgumentParser(
        description='Rewrite imports of chosen top-level packages to a prefix '
                    '(dry-run by default; --apply writes).')
    ap.add_argument('roots', nargs='*', default=['.'], help='files or trees to rewrite')
    ap.add_argument('--prefix', default='clacoto', help='the new first name part')
    ap.add_argument('--names', default='', help='comma-separated top-level package names')
    ap.add_argument('--names-dir', default='',
                    help='a directory whose children name the packages (src/clacoto)')
    ap.add_argument('--no-strings', action='store_true',
                    help='leave dotted string literals alone')
    ap.add_argument('--exclude', action='append', default=[],
                    help='path glob to skip (repeatable)')
    ap.add_argument('--apply', action='store_true', help='write the files (default: dry-run)')
    ns = ap.parse_args()
    names = {one.strip() for one in ns.names.split(',') if one.strip()}
    if ns.names_dir:
        names |= code_import_prefix_names_dir(ns.names_dir)
    if not names:
        print('no package names: give --names or --names-dir', file=sys.stderr)
        return 2
    rows = code_import_prefix(ns.roots or ['.'], names, ns.prefix,
                              strings=not ns.no_strings, exclude=ns.exclude)
    print(code_import_prefix_format(rows))
    if ns.apply:
        for row in rows:
            if row['changes']:
                Path(row['file']).write_text(row['text'], encoding='utf-8')
        print(f'\nwritten: {sum(1 for row in rows if row["changes"])} file(s)')
    elif any(row['changes'] for row in rows):
        print('\ndry-run: pass --apply to write')
    return 0


def _shadowed_names(tree, names) -> set:
    """Which of the names are also bound locally: assignments, args, defs, del, imports-as.

    A shadowed name is not rewritten: `config = …` next to `import config.config`
    means some usages are the local, and the tool cannot tell which.
    """
    shadowed = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in names:
            if isinstance(node.ctx, (ast.Store, ast.Del)):
                shadowed.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name in names:
                shadowed.add(node.name)
            args = node.args if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else None
            if args:
                for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs,
                            args.vararg, args.kwarg]:
                    if arg and arg.arg in names:
                        shadowed.add(arg.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name in names:
            shadowed.add(node.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname in names:
                    shadowed.add(alias.asname)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                continue                    # relative: its binding follows its own package
            for alias in node.names:
                bound = alias.asname or alias.name
                if bound in names:
                    shadowed.add(bound)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            shadowed.update(one for one in node.names if one in names)
    return shadowed


def _import_edits(tree, source, names, prefix, edits) -> None:
    """Spans of the module parts in `from X…` / `import X…` statements."""
    starts = _line_starts(source)
    lines = source.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level or not node.module or node.module.split('.')[0] not in names:
                continue
            col = _char_col(lines[node.lineno - 1], node.col_offset)
            found = re.match(r'from\s+([\w.]+)', lines[node.lineno - 1][col:])
            if not found:
                continue
            begin = starts[node.lineno - 1] + col + found.start(1)
            edits.append((begin, begin + len(node.module), f'{prefix}.{node.module}'))
        elif isinstance(node, ast.Import):
            wanted = [alias for alias in node.names
                      if alias.name.split('.')[0] in names]
            if not wanted:
                continue
            begin = _offset(starts, lines, node.lineno, node.col_offset)
            end = _offset(starts, lines, node.end_lineno, node.end_col_offset)
            segment = source[begin:end]
            taken = 0
            for alias in wanted:
                found = re.search(r'(?<![\w.])' + re.escape(alias.name) + r'(?![\w.])',
                                  segment[taken:])
                if not found:
                    continue
                at = begin + taken + found.start()
                edits.append((at, at + len(alias.name), f'{prefix}.{alias.name}'))
                taken += found.end()


def _usage_edits(tree, source, names, prefix, edits) -> None:
    """Usages of a root bound by `import X[.y]` with no `as`: the name token gains the prefix."""
    bound = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split('.')[0]
                if root in names and not alias.asname:
                    bound.add(root)
    if not bound:
        return
    starts = _line_starts(source)
    lines = source.splitlines()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Name) and node.id in bound
                and isinstance(node.ctx, ast.Load)):
            begin = _offset(starts, lines, node.lineno, node.col_offset)
            end = _offset(starts, lines, node.end_lineno, node.end_col_offset)
            edits.append((begin, end, f'{prefix}.{node.id}'))


def _string_edits(tree, source, names, prefix, path, edits, unrewritten) -> None:
    """Dotted string literals that name a module: patch targets, import_module, -m names."""
    starts = _line_starts(source)
    lines = source.splitlines()
    docstrings = set()
    fstring_parts = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)):
                docstrings.add(id(node.body[0].value))
        if isinstance(node, ast.JoinedStr):
            for part in node.values:
                if isinstance(part, ast.Constant):
                    fstring_parts.add(id(part))
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        value = node.value
        root = value.split('.')[0]
        if root not in names or '.' not in value:
            continue
        if id(node) in docstrings:
            continue
        if id(node) in fstring_parts:
            unrewritten.append(f'{path}:{node.lineno} f-string literal {value!r} — rewrite by hand')
            continue
        if not CODE_IMPORT_PREFIX_DOTTED.match(value):
            if CODE_IMPORT_PREFIX_NEAR.match(value):
                unrewritten.append(f'{path}:{node.lineno} string {value!r} has a non-name tail')
            continue
        begin = _offset(starts, lines, node.lineno, node.col_offset)
        end = _offset(starts, lines, node.end_lineno, node.end_col_offset)
        literal = source[begin:end]
        replaced = literal.replace(value, f'{prefix}.{value}', 1)
        if replaced == literal:
            unrewritten.append(f'{path}:{node.lineno} string {value!r} — escaped spelling, by hand')
            continue
        edits.append((begin, end, replaced))


def _line_starts(source: str) -> list:
    """Offset of every line's first character: AST positions become source offsets."""
    starts = [0]
    for line in source.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    return starts


def _char_col(line: str, byte_col: int) -> int:
    """Character column from an AST byte column: `col_offset` counts UTF-8 bytes."""
    return len(line.encode('utf-8')[:byte_col].decode('utf-8', errors='ignore'))


def _offset(starts, lines, lineno, byte_col) -> int:
    """Source character offset of an AST position (line number, byte column)."""
    return starts[lineno - 1] + _char_col(lines[lineno - 1], byte_col)


def _apply_edits(source: str, edits) -> str:
    """Apply span edits back to front: earlier spans keep their offsets."""
    for begin, end, replacement in sorted(edits, key=lambda one: one[0], reverse=True):
        source = source[:begin] + replacement + source[end:]
    return source


if __name__ == '__main__':
    raise SystemExit(main())
