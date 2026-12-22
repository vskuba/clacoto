"""
Rewrite imports of chosen top-level packages to a prefix: the layer move codemod.

Search: rewrite imports to a package prefix, move packages under a namespace,
codemod import statements, patch target strings to the new module address.
Documentation: code_import

The layer's packages move from `tools/<topic>/<pkg>/` to `src/clacoto/<pkg>/`;
every consumer of the old short names (`from mysql_.mysql_ import …`) must start
saying `from clacoto_tools.mysql_.mysql_ import …`. This tool does that rewrite over a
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
What it cannot rewrite safely it reports instead of guessing: a name rebound at
module level, an f-string holding a dotted name, a dotted string with a non-name
tail (`'X.y:attr'`), a file that does not parse. Usages are judged by scope: a
function-local `state` variable next to `import state.state` keeps its own usages,
the module-level ones gain the prefix. Relative imports are left alone — they
already follow their package.

`--modules` is the module-address mode for packages a project owns TOO: only the
listed dotted modules (`jira_.jira_api,slack_.slack_`) gain the prefix, the
project's own modules in the same package (`jira_.jira_branches`) stay. It covers
`from jira_.jira_api import …`, `from jira_ import jira_api` (every imported name
a listed module), aliased `import jira_.jira_api as …` and dotted strings; a mixed
`from jira_ import jira_api, jira_branches` or a bare `import jira_.jira_api` is
reported for a human instead of guessed.

⚠ The rewrite is by source spans, not by `ast.unparse`: comments, formatting and
quote styles survive; only the named tokens change.
"""
import argparse
import ast
import re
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

from clacoto_tools.file_.file_walk import FILE_WALK_SKIP, file_walk

# A dotted module address in a string: name parts only, at least one dot.
CODE_IMPORT_PREFIX_DOTTED = re.compile(r'^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$')

# File extensions: a dotted string ending in one is a file name (`web_.jsonl`,
# `project_.py`), not a module address — the rewrite leaves it alone.
CODE_IMPORT_PREFIX_FILE_EXT = ('.py', '.jsonl', '.json', '.txt', '.md', '.html', '.tmpl', '.sh',
                               '.sql', '.log', '.pickle', '.toml', '.ini', '.yaml', '.yml',
                               '.csv', '.js', '.mjs', '.css', '.png', '.jpg', '.php', '.example')
# A string that starts like a module address but has a tail the rewrite cannot spell.
CODE_IMPORT_PREFIX_NEAR = re.compile(r'^([A-Za-z_]\w*)\.[\w.]+[^.\w]')


def code_import_prefix(roots, names, prefix='clacoto', strings=True, exclude=()) -> list:
    """The rewrite plan over a tree: one row per file that has work or a refusal.

    Search: plan of import rewrites over a tree, which files change under the new prefix, preview of the import prefix move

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

    ⚠ A name rebound at module level (assignment, `del`, `global`) is not rewritten
    at all in that file (the import statement included): the module-level usages
    cannot be told apart safely. Such files are reported, a human decides. A
    function-local shadow keeps its own usages; the rest are rewritten.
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

    Search: rewrite import prefixes in one file, new text and refusals per file, import move edits of a single file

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
    refused, usages = _name_scopes(tree, names)
    # a rebinding only matters for a name the file actually imports as a module
    imported = {alias.name.split('.')[0] for node in ast.walk(tree)
                if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module.split('.')[0] for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom) and node.module and not node.level}
    refused &= imported
    for name in sorted(refused):
        unrewritten.append(f'{path}:0 {name} is also rebound at module level — rewrite by hand')
    _import_edits(tree, source, names - refused, prefix, edits)
    _usage_edits(tree, source, usages, prefix, edits)
    if strings:
        _string_edits(tree, source, names, prefix, path, edits, unrewritten)
    text = _apply_edits(source, edits)
    if not edits and not unrewritten:
        return None
    return {'file': str(path), 'text': text, 'changes': len(edits),
            'unrewritten': unrewritten}


def code_import_prefix_format(rows) -> str:
    """The report in words: what changes where, and what was left for a human.

    Search: report of the import rewrite, what changes where and what stays for a human, render the rewrite plan
    """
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

    Search: package names from a directory, importable names of a source root, top level names to match in imports

    The codemod's `--names-dir src/clacoto` — the moved packages name themselves,
    no hand-kept list to age. Service names (`__pycache__`, dots) do not count.
    """
    base = Path(directory)
    names = {p.name for p in base.iterdir()
             if p.is_dir() and not p.name.startswith(('__', '.'))}
    names |= {p.stem for p in base.glob('*.py') if not p.name.startswith('__')}
    return names


def code_import_prefix_modules(roots, modules, prefix='clacoto', strings=True, exclude=()) -> list:
    """The module-address rewrite over a tree: rows as in `code_import_prefix`.

    Search: rewrite only listed modules addresses, project own modules stay put, prefix just these dotted modules

    Args:
        roots: files or directories to walk (`.py` only in directories).
        modules: dotted module addresses to prefix (`jira_.jira_api`); the rest of
            each named package stays untouched — the mode for shared package names.
        prefix: the new first part of the module address (`clacoto`).
        strings: rewrite dotted string literals too (patch targets, import names).
        exclude: path globs to skip.
    """
    import fnmatch
    modules = set(modules)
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
            row = code_import_prefix_modules_file(path, modules, prefix, strings)
            if row is not None:
                rows.append(row)
    return rows


def code_import_prefix_modules_file(path, modules, prefix='clacoto', strings=True):
    """The module-address rewrite of one file; None — nothing to do.

    Search: module address rewrite of one file, dotted module prefixes in a single file, nothing to do returns none

    Only the listed dotted modules gain the prefix: `from jira_.jira_api import …`,
    `from jira_ import jira_api` (when every imported name is a listed module),
    aliased `import jira_.jira_api as …`, and dotted strings naming a listed module.
    A mixed from-import or a bare (non-aliased) import is reported, not rewritten:
    the bound root would need usage rewriting the package mode owns.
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
    modules = set(modules)
    edits = []
    unrewritten = []
    starts = _line_starts(source)
    lines = source.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level or not node.module:
                continue
            if node.module in modules:
                _modules_from_edit(source, lines, starts, node, prefix, edits)
                continue
            wanted = [a for a in node.names if f'{node.module}.{a.name}' in modules]
            if not wanted:
                continue
            if len(wanted) == len(node.names):
                _modules_from_edit(source, lines, starts, node, prefix, edits)
            else:
                unrewritten.append(f'{path}:{node.lineno} mixed import from {node.module}: '
                                   'layer and project modules in one statement — split by hand')
        elif isinstance(node, ast.Import):
            begin = _offset(starts, lines, node.lineno, node.col_offset)
            end = _offset(starts, lines, node.end_lineno, node.end_col_offset)
            segment = source[begin:end]
            taken = 0
            for alias in node.names:
                hit = (alias.name in modules
                       or any(alias.name.startswith(m + '.') for m in modules))
                if not hit:
                    continue
                if not alias.asname:
                    unrewritten.append(f'{path}:{node.lineno} bare import {alias.name} — '
                                       'usages need the prefix too, rewrite by hand')
                    continue
                found = re.search(r'(?<![\w.])' + re.escape(alias.name) + r'(?![\w.])',
                                  segment[taken:])
                if not found:
                    continue
                at = begin + taken + found.start()
                edits.append((at, at + len(alias.name), f'{prefix}.{alias.name}'))
                taken += found.end()
    if strings:
        _modules_string_edits(tree, source, modules, prefix, path, edits, unrewritten)
    text = _apply_edits(source, edits)
    if not edits and not unrewritten:
        return None
    return {'file': str(path), 'text': text, 'changes': len(edits),
            'unrewritten': unrewritten}


def main() -> int:
    """CLI: python3 -m code_.code_import_prefix ROOT… --names-dir src/clacoto [--apply].

    Search: import prefix rewrite from the command line, move import prefixes as cli with apply, dry run of the import move
    """
    ap = argparse.ArgumentParser(
        description='Rewrite imports of chosen top-level packages to a prefix '
                    '(dry-run by default; --apply writes).')
    ap.add_argument('roots', nargs='*', default=['.'], help='files or trees to rewrite')
    ap.add_argument('--prefix', default='clacoto', help='the new first name part')
    ap.add_argument('--names', default='', help='comma-separated top-level package names')
    ap.add_argument('--modules', default='',
                    help='comma-separated dotted module addresses (jira_.jira_api) — the '
                         'mode for packages the project owns too; only these modules move')
    ap.add_argument('--names-dir', default='',
                    help='a directory whose children name the packages (src/clacoto)')
    ap.add_argument('--no-strings', action='store_true',
                    help='leave dotted string literals alone')
    ap.add_argument('--exclude', action='append', default=[],
                    help='path glob to skip (repeatable)')
    ap.add_argument('--rename', default='',
                    help='component rename old=new,… inside clacoto.* names (project_=project)')
    ap.add_argument('--apply', action='store_true', help='write the files (default: dry-run)')
    ns = ap.parse_args()
    if ns.rename:
        rename = {}
        for pair in ns.rename.split(','):
            if not pair.strip():
                continue
            old, _, new = pair.partition('=')
            if not old.strip() or not new.strip():
                print(f'bad --rename pair: {pair!r} (want old=new)', file=sys.stderr)
                return 2
            rename[old.strip()] = new.strip()
        rows = code_import_rename(ns.roots or ['.'], rename,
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
    if ns.modules:
        modules = {one.strip() for one in ns.modules.split(',') if one.strip()}
        rows = code_import_prefix_modules(ns.roots or ['.'], modules, ns.prefix,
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


def code_import_rename(roots, rename, strings=True, exclude=()) -> list:
    """Rename dotted-name components inside `clacoto.*` addresses: the underscore-drop codemod.

    Search: rename package components, drop trailing underscore, codemod clacoto names.

    The layer drops a trailing underscore from a package (`project_` → `project`); every
    `clacoto.project…` address — import, usage, dotted string — must follow. Unlike the
    prefix move, the root `clacoto` stays: only the named components change, so an attribute
    chain `clacoto.project.project_tools` is rewritten component by component. A namesake
    module renames with its package (`clacoto.project.project` → `clacoto.project.project`);
    every other module name (`project_tools`) stays.

    Args:
        roots: files or directories to walk (`.py` only in directories).
        rename: `{old_component: new_component}` (`{'project_': 'project', …}`).
        strings: rewrite dotted string literals too.
        exclude: path globs to skip.

    Returns:
        list[dict]: rows `{'file', 'text', 'changes', 'unrewritten'}` as in the prefix move.
    """
    import fnmatch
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
            row = code_import_rename_file(path, rename, strings)
            if row is not None:
                rows.append(row)
    return rows


def code_import_rename_file(path, rename, strings=True):
    """The component rename of one file; None — nothing to do (shape as the prefix move).

    Search: rename an import component in one file, replace a package name inside imports, rename edits of a single file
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
    edits = []
    unrewritten = []
    refused, bound, clacoto_root = _rename_scopes(tree, rename)
    _rename_import_edits(tree, source, rename, refused, edits)
    _rename_bound_edits(tree, source, bound, rename, edits)
    if clacoto_root:
        _rename_attr_edits(tree, source, rename, edits, unrewritten, path)
    if strings:
        _rename_string_edits(tree, source, rename, path, edits, unrewritten)
    text = _apply_edits(source, edits)
    if not edits and not unrewritten:
        return None
    return {'file': str(path), 'text': text, 'changes': len(edits),
            'unrewritten': unrewritten}


def _modules_from_edit(source, lines, starts, node, prefix, edits) -> None:
    """The span of the module part on a `from X…` line, prefixed."""
    col = _char_col(lines[node.lineno - 1], node.col_offset)
    found = re.match(r'from\s+([\w.]+)', lines[node.lineno - 1][col:])
    if not found:
        return
    begin = starts[node.lineno - 1] + col + found.start(1)
    edits.append((begin, begin + len(node.module), f'{prefix}.{node.module}'))


def _modules_string_edits(tree, source, modules, prefix, path, edits, unrewritten) -> None:
    """Dotted string literals naming a listed module: the same guards as the package mode."""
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
        hit = value in modules or any(value.startswith(m + '.') for m in modules)
        if not hit or '.' not in value:
            continue
        if value.endswith(CODE_IMPORT_PREFIX_FILE_EXT):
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


def _name_scopes(tree, names):
    """Scope-aware binding map: which names are refused, which usages are safe to prefix.

    A usage of `X` is prefixed only when its nearest binding is an `import X[.y]`
    root (no `as`): a function-local `state` variable next to a module-level
    `import state.state` leaves the function's usages alone and rewrites the rest.
    A name rebound at module level (assignment, `del`, `global`) is refused whole:
    the module-level usages cannot be told apart safely.

    Returns:
        (refused, usages): a set of names not to touch, and the `ast.Name` Load
        nodes whose token gains the prefix.
    """
    module = {'kind': 'module', 'bind': {}, 'parent': None}
    refused = set()
    loads = []

    def bind(scope, name, kind):
        if name not in names:
            return
        prev = scope['bind'].get(name)
        if prev is not None and prev != kind:
            kind = 'mixed'
        scope['bind'][name] = kind
        if scope is module and kind in ('local', 'mixed'):
            refused.add(name)

    def bind_args(scope, args):
        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
            if arg:
                bind(scope, arg.arg, 'local')
        for default in [*args.defaults, *(one for one in args.kw_defaults if one)]:
            visit(default, scope['parent'])
        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
            if arg and arg.annotation:
                visit(arg.annotation, scope['parent'])

    def visit(node, scope):
        if isinstance(node, ast.Name):
            if node.id in names:
                if isinstance(node.ctx, (ast.Store, ast.Del)):
                    bind(scope, node.id, 'local')
                elif isinstance(node.ctx, ast.Load):
                    loads.append((node, scope))
            return
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            refused.update(one for one in node.names if one in names)
            return
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    bind(scope, alias.asname, 'other')
                else:
                    bind(scope, alias.name.split('.')[0], 'root')
            return
        if isinstance(node, ast.ImportFrom):
            if not node.level:
                for alias in node.names:
                    bind(scope, alias.asname or alias.name, 'other')
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            bind(scope, node.name, 'local')
            inner = {'kind': 'function', 'bind': {}, 'parent': scope}
            bind_args(inner, node.args)
            for deco in node.decorator_list:
                visit(deco, scope)
            if node.returns:
                visit(node.returns, scope)
            for stmt in node.body:
                visit(stmt, inner)
            return
        if isinstance(node, ast.Lambda):
            inner = {'kind': 'function', 'bind': {}, 'parent': scope}
            bind_args(inner, node.args)
            visit(node.body, inner)
            return
        if isinstance(node, ast.ClassDef):
            bind(scope, node.name, 'local')
            inner = {'kind': 'class', 'bind': {}, 'parent': scope}
            for part in [*node.decorator_list, *node.bases,
                         *(kw.value for kw in node.keywords)]:
                visit(part, scope)
            for stmt in node.body:
                visit(stmt, inner)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            inner = {'kind': 'comp', 'bind': {}, 'parent': scope}
            for number, gen in enumerate(node.generators):
                visit(gen.iter, scope if number == 0 else inner)
                visit(gen.target, inner)
                for cond in gen.ifs:
                    visit(cond, inner)
            for part in ([node.key, node.value] if isinstance(node, ast.DictComp)
                         else [node.elt]):
                visit(part, inner)
            return
        if isinstance(node, ast.NamedExpr):
            # the walrus binds in the nearest function/module scope, not a comprehension's
            outer = scope
            while outer['kind'] == 'comp':
                outer = outer['parent']
            visit(node.target, outer)
            visit(node.value, scope)
            return
        if isinstance(node, ast.ExceptHandler):
            if node.name:
                bind(scope, node.name, 'local')
            for child in ast.iter_child_nodes(node):
                visit(child, scope)
            return
        if isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            bind(scope, node.name, 'local')
        if isinstance(node, ast.MatchMapping) and node.rest:
            bind(scope, node.rest, 'local')
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, module)

    def kind_of(scope, name):
        here, direct = scope, True
        while here is not None:
            # a class body's bindings are invisible to its methods — skip the class floor
            if name in here['bind'] and (here['kind'] != 'class' or direct):
                return here['bind'][name]
            direct = False
            here = here['parent']
        return None

    usages = [node for node, scope in loads if kind_of(scope, node.id) == 'root']
    return refused, usages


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


def _usage_edits(tree, source, usages, prefix, edits) -> None:
    """The safe usage tokens (from `_name_scopes`): each gains the prefix."""
    if not usages:
        return
    starts = _line_starts(source)
    lines = source.splitlines()
    for node in usages:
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
        if value.endswith(CODE_IMPORT_PREFIX_FILE_EXT):
            continue                    # a file name (`project_.py`, `web_.jsonl`), not a module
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


def _rename_dotted(name, rename) -> str:
    """A dotted address with its renamed components substituted (`clacoto.project` → `clacoto.project`)."""
    return '.'.join(rename.get(part, part) for part in name.split('.'))


def _rename_scopes(tree, rename):
    """Bindings the rename touches: refused names, bound-name usages, and the `clacoto` root.

    A renamed component bound by a non-aliased `from clacoto… import X_` (or `from clacoto
    import X_`) renames with its module, so its usages follow; an explicit `as` alias is the
    caller's own name and stays. `import clacoto.X_` binds the root `clacoto` — its attribute
    chains are rewritten separately. A name rebound at module level is refused whole.

    Returns:
        (refused, bound, clacoto_root): refused component names, the `ast.Name` Load nodes
        whose token renames, and whether `clacoto` stands as a module-import root.
    """
    module = {'kind': 'module', 'bind': {}, 'parent': None}
    refused = set()
    loads = []
    clacoto_root = False

    def bind(scope, name, kind):
        if name not in rename and name != 'clacoto':
            return
        prev = scope['bind'].get(name)
        if prev is not None and prev != kind:
            kind = 'mixed'
        scope['bind'][name] = kind
        if scope is module and kind in ('local', 'mixed'):
            refused.add(name)

    def bind_args(scope, args):
        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
            if arg:
                bind(scope, arg.arg, 'local')
        for default in [*args.defaults, *(one for one in args.kw_defaults if one)]:
            visit(default, scope['parent'])
        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
            if arg and arg.annotation:
                visit(arg.annotation, scope['parent'])

    def visit(node, scope):
        nonlocal clacoto_root
        if isinstance(node, ast.Name):
            if node.id in rename or node.id == 'clacoto':
                if isinstance(node.ctx, (ast.Store, ast.Del)):
                    bind(scope, node.id, 'local')
                elif isinstance(node.ctx, ast.Load):
                    loads.append((node, scope))
            return
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            refused.update(one for one in node.names if one in rename or one == 'clacoto')
            return
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split('.')[0] == 'clacoto' and not alias.asname:
                    clacoto_root = True
                if alias.asname:
                    bind(scope, alias.asname, 'other')
            return
        if isinstance(node, ast.ImportFrom):
            if not node.level:
                for alias in node.names:
                    if alias.asname:
                        bind(scope, alias.asname, 'other')
                    elif alias.name in rename:
                        bind(scope, alias.name, 'root')
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            bind(scope, node.name, 'local')
            inner = {'kind': 'function', 'bind': {}, 'parent': scope}
            bind_args(inner, node.args)
            for deco in node.decorator_list:
                visit(deco, scope)
            if node.returns:
                visit(node.returns, scope)
            for stmt in node.body:
                visit(stmt, inner)
            return
        if isinstance(node, ast.Lambda):
            inner = {'kind': 'function', 'bind': {}, 'parent': scope}
            bind_args(inner, node.args)
            visit(node.body, inner)
            return
        if isinstance(node, ast.ClassDef):
            bind(scope, node.name, 'local')
            inner = {'kind': 'class', 'bind': {}, 'parent': scope}
            for part in [*node.decorator_list, *node.bases,
                         *(kw.value for kw in node.keywords)]:
                visit(part, scope)
            for stmt in node.body:
                visit(stmt, inner)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            inner = {'kind': 'comp', 'bind': {}, 'parent': scope}
            for number, gen in enumerate(node.generators):
                visit(gen.iter, scope if number == 0 else inner)
                visit(gen.target, inner)
                for cond in gen.ifs:
                    visit(cond, inner)
            for part in ([node.key, node.value] if isinstance(node, ast.DictComp)
                         else [node.elt]):
                visit(part, inner)
            return
        if isinstance(node, ast.NamedExpr):
            outer = scope
            while outer['kind'] == 'comp':
                outer = outer['parent']
            visit(node.target, outer)
            visit(node.value, scope)
            return
        if isinstance(node, ast.ExceptHandler):
            if node.name:
                bind(scope, node.name, 'local')
            for child in ast.iter_child_nodes(node):
                visit(child, scope)
            return
        if isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            bind(scope, node.name, 'local')
        if isinstance(node, ast.MatchMapping) and node.rest:
            bind(scope, node.rest, 'local')
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, module)

    def kind_of(scope, name):
        here, direct = scope, True
        while here is not None:
            if name in here['bind'] and (here['kind'] != 'class' or direct):
                return here['bind'][name]
            direct = False
            here = here['parent']
        return None

    bound = [node for node, scope in loads
             if node.id in rename and kind_of(scope, node.id) == 'root']
    if 'clacoto' in refused:
        clacoto_root = False
    return refused, bound, clacoto_root


def _rename_import_edits(tree, source, rename, refused, edits) -> None:
    """Spans of `clacoto.*` module parts and renamed imported names in import statements."""
    starts = _line_starts(source)
    lines = source.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level or not node.module or not node.module.startswith('clacoto.'):
                continue
            new_module = _rename_dotted(node.module, rename)
            if new_module != node.module:
                col = _char_col(lines[node.lineno - 1], node.col_offset)
                found = re.match(r'from\s+([\w.]+)', lines[node.lineno - 1][col:])
                if found:
                    begin = starts[node.lineno - 1] + col + found.start(1)
                    edits.append((begin, begin + len(node.module), new_module))
            # an imported namesake module renames with its package (`import project_` → `project`);
            # an explicit `as` alias keeps the bound name, but the imported module name still renames
            for alias in node.names:
                if alias.name in rename:
                    _rename_token(source, lines, starts, node, alias.name,
                                  rename[alias.name], edits)
        elif isinstance(node, ast.Import):
            begin = _offset(starts, lines, node.lineno, node.col_offset)
            end = _offset(starts, lines, node.end_lineno, node.end_col_offset)
            segment = source[begin:end]
            taken = 0
            for alias in node.names:
                if not alias.name.startswith('clacoto.'):
                    continue
                new_name = _rename_dotted(alias.name, rename)
                if new_name == alias.name:
                    continue
                found = re.search(r'(?<![\w.])' + re.escape(alias.name) + r'(?![\w.])',
                                  segment[taken:])
                if not found:
                    continue
                at = begin + taken + found.start()
                edits.append((at, at + len(alias.name), new_name))
                taken += found.end()


def _rename_token(source, lines, starts, node, old, new, edits) -> None:
    """One imported-name token on an ImportFrom line (`from … import project_`)."""
    col = _char_col(lines[node.lineno - 1], node.col_offset)
    tail = lines[node.lineno - 1][col:]
    found = re.search(r'(?<![\w.])' + re.escape(old) + r'(?![\w.])', tail)
    if found:
        begin = starts[node.lineno - 1] + col + found.start()
        edits.append((begin, begin + len(old), new))


def _rename_bound_edits(tree, source, bound, rename, edits) -> None:
    """Usages of a bound renamed component (`from clacoto.project import project_` → `project`)."""
    if not bound:
        return
    starts = _line_starts(source)
    lines = source.splitlines()
    for node in bound:
        begin = _offset(starts, lines, node.lineno, node.col_offset)
        end = _offset(starts, lines, node.end_lineno, node.end_col_offset)
        edits.append((begin, end, rename[node.id]))


def _rename_attr_edits(tree, source, rename, edits, unrewritten, path) -> None:
    """Attribute chains rooted at the module-import `clacoto`: rename the named components."""
    starts = _line_starts(source)
    lines = source.splitlines()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute) or node.attr not in rename:
            continue
        root = node
        while isinstance(root, ast.Attribute):
            root = root.value
        if not (isinstance(root, ast.Name) and root.id == 'clacoto'):
            continue
        end = _offset(starts, lines, node.end_lineno, node.end_col_offset)
        begin = end - len(node.attr)
        if source[begin:end] != node.attr:
            unrewritten.append(f'{path}:{node.lineno} attribute {node.attr!r} — unusual span, by hand')
            continue
        edits.append((begin, end, rename[node.attr]))


def _rename_string_edits(tree, source, rename, path, edits, unrewritten) -> None:
    """Dotted string literals naming a `clacoto.*` module: rename their components."""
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
        if not value.startswith('clacoto.') or '.' not in value:
            continue
        new_value = _rename_dotted(value, rename)
        if new_value == value:
            continue
        if value.endswith(CODE_IMPORT_PREFIX_FILE_EXT):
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
        replaced = literal.replace(value, new_value, 1)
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
