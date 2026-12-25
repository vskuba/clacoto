"""Python dependency facts through the stdlib `ast`: imports, from-imports and call edges between the modules of a folder.

Search: python dependency map from the stdlib ast, python module imports graph, python call edges between modules, python dependency facts without third party
Documentation: code_deps

    python -m clacoto_tools.code_.deps.code_deps_py src/clacoto_tools      # the text map
    python -m clacoto_tools.code_.deps.code_deps_py src --json                # the JSON map
    python -m clacoto_tools.code_.deps.code_deps_py src --boundary clacoto_tools.code_

The parse is exact for the static part and carries no third-party dependency — the stdlib
`ast` only. The facts the renderer (`code_deps_map`) and the PHP parser (`code_deps_php`) share:

    {'files': N, 'paths': [file], 'langs': ['python'],
     'modules': {'dotted.name': {'name', 'package', 'file'}},
     'edges': [{'from': module, 'to': module, 'kind': 'import'|'from'|'call', 'line': line}],
     'external': {'dotted.name': count}, 'errors': [{'file': file, 'error': text}]}

A module is a parsed file as a dotted name rooted at the folder given: `a/b.py` under the
folder is `a.b`, a directory level is a package level even without `__init__.py` — the map
is about the folder, not about the interpreter's import system. An edge joins two parsed
modules: `import` for `import a.b`, `from` for `from a import b` — a relative from-import
resolved against the module's own package — and `call` for a call of a name bound from
another parsed module (`from .b import thing` plus `thing()` is a call edge a → b). Names
that stay outside the parsed set (stdlib, third-party, a package not in the folder) are
counted in `external`, not drawn as edges. A file that does not parse lands in `errors`
and the walk goes on.
"""
import argparse
import ast
import json
import sys
from pathlib import Path

from clacoto_tools.code_.code_dotted import code_dotted_name
from clacoto_tools.file_.file_walk import file_walk
from clacoto_tools.code_.deps.code_deps_map import code_deps_map_json, code_deps_map_text, code_deps_map_module_name

CODE_DEPS_PY_SUFFIX = '.py'


def code_deps_py_map(paths) -> dict:
    """The dependency facts of a folder or of a list of folders and files: modules, edges, externals.

    Search: parse python folder into dependency facts, dotted module names from a folder tree, import and call edges between python modules

    Args:
        paths: a folder, a file, or a list of them. A folder is walked for `.py` files
            through the base `file_walk` (service branches cut); a file is taken as itself.
            Overlapping inputs are parsed once.

    Returns:
        dict: the fact shape of the module docstring — `files`, `paths`, `langs`,
        `modules`, `edges`, `external`, `errors`. Module names are dotted names rooted
        at each input's own root; edges carry the first line where the import or the
        call stands; `external` counts import targets that resolved to no parsed module.
    """
    if isinstance(paths, (str, Path)):
        paths = [paths]

    scanned = {}
    for item in paths:
        path = Path(item)
        root = path if path.is_dir() else path.parent   # a file's modules are rooted at its folder
        for found in file_walk(path, suffixes=(CODE_DEPS_PY_SUFFIX,)):
            scanned.setdefault(found, root)

    modules, scans, errors = {}, [], []
    for path, root in sorted(scanned.items()):
        name = code_deps_map_module_name(root, path, modules)
        try:
            tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
        except (SyntaxError, UnicodeDecodeError, ValueError) as error:
            errors.append({'file': str(path), 'error': str(error).splitlines()[0] if str(error) else 'does not parse'})
            continue
        modules[name] = {'name': name.rsplit('.', 1)[-1], 'package': name.rsplit('.', 1)[0] if '.' in name else '',
                         'file': str(path)}
        scans.append(_code_deps_py_scan(name, tree))

    edges = _code_deps_py_edges(scans, modules)
    external = _code_deps_py_external(scans, modules)

    return {'files': len(scanned), 'paths': [str(p) for p in sorted(scanned)], 'langs': ['python'],
            'modules': {name: modules[name] for name in sorted(modules)},
            'edges': edges, 'external': external, 'errors': sorted(errors, key=lambda e: e['file'])}


def _code_deps_py_scan(name: str, tree) -> dict:
    """One parsed tree as raw records: imports, calls and the name bindings a call resolves through."""
    imports, calls, bindings = [], [], {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append({'kind': 'import', 'target': alias.name, 'line': node.lineno})
                # A plain `import a.b` binds the root `a`; `import a.b as ab` binds the whole `a.b`.
                root = alias.asname or alias.name.split('.')[0]
                bindings[root] = (alias.name if alias.asname else alias.name.split('.')[0], None)
        elif isinstance(node, ast.ImportFrom):
            base = _code_deps_py_base(name, node.level, node.module)
            imports.append({'kind': 'from', 'base': base, 'names': [alias.name for alias in node.names],
                            'line': node.lineno})
            for alias in node.names:
                bindings[alias.asname or alias.name] = (base, alias.name)
        elif isinstance(node, ast.Call):
            chain = code_dotted_name(node.func)
            if chain:
                calls.append({'root': chain.split('.')[0], 'chain': chain, 'line': node.lineno})
    return {'module': name, 'imports': imports, 'calls': calls, 'bindings': bindings}


def _code_deps_py_base(name: str, level: int, module) -> str:
    """The package a from-import stands in: an absolute import is its own module; a relative one steps `level` up."""
    if not level:
        return module or ''                      # `from a.b import c` — absolute, the module stands alone
    parts = name.rsplit('.', 1)[0].split('.') if '.' in name else []
    drop = level - 1
    if drop:
        parts = parts[:len(parts) - drop] if len(parts) > drop else []
    base = '.'.join(parts)
    if module:
        base = f'{base}.{module}' if base else module
    return base


def _code_deps_py_edges(scans: list, modules: dict) -> list:
    """The edges between parsed modules: one per matched import target or call target, first line kept."""
    found = {}
    for scan in scans:
        source = scan['module']
        for record in scan['imports']:
            for target in _code_deps_py_import_targets(record):
                matched = _code_deps_py_match(target, modules)
                if matched and matched != source:
                    _code_deps_py_add(found, source, matched, record['kind'], record['line'])
                    break                      # the most specific parsed target stands for the import
        for call in scan['calls']:
            binding = scan['bindings'].get(call['root'])
            if not binding:
                continue
            for target in _code_deps_py_call_targets(binding, call['chain']):
                matched = _code_deps_py_match(target, modules)
                if matched and matched != source:
                    _code_deps_py_add(found, source, matched, 'call', call['line'])
                    break                      # the most specific parsed target stands for the call
    return [{'from': source, 'to': target, 'kind': kind, 'line': line}
            for source, target, kind, line in sorted(found.values(),
                                                     key=lambda edge: (edge[0], edge[1], edge[2]))]


def _code_deps_py_add(found: dict, source: str, target: str, kind: str, line: int) -> None:
    """One edge in the collection, the smallest line kept for a repeated pair."""
    key = (source, target, kind)
    if key not in found or line < found[key][3]:
        found[key] = (source, target, kind, line)


def _code_deps_py_import_targets(record: dict) -> list:
    """The module names an import record can stand for, the most specific first."""
    if record['kind'] == 'import':
        return [record['target']]
    base, names = record['base'], record['names']
    targets = [f'{base}.{name}' if base else name for name in names]
    return targets + ([base] if base else [])


def _code_deps_py_call_targets(binding: tuple, chain: str) -> list:
    """The module names a call chain can stand for through its binding, the most specific first."""
    base, name = binding
    root, _, rest = chain.partition('.')
    if name:
        # A from-import binding: the name itself (`pkg.x`) first, the package as a fallback.
        return ([f'{base}.{name}'] if base else [name]) + ([base] if base else [])
    if rest:
        # A plain-import binding: the chain's dotted prefixes, longest first, the base last.
        parts = rest.split('.')
        candidates = ['{}.{}'.format(base, '.'.join(parts[:index + 1])) for index in range(len(parts))]
        return candidates + [base]
    return [base]


def _code_deps_py_match(target: str, modules: dict) -> str:
    """The parsed module a target stands for: the target itself, or the longest parsed name it ends with.

    A folder map is a subtree of a wider package: an absolute import `from pkg.sub.mod import name`
    links to `mod` when the map is rooted at `sub` — the target ends with the parsed name.
    """
    if target in modules:
        return target
    best = ''
    for name in modules:
        if target.endswith('.' + name) and len(name) > len(best):
            best = name
    return best


def _code_deps_py_external(scans: list, modules: dict) -> dict:
    """The import targets that resolved to no parsed module, counted by name."""
    counts = {}
    for scan in scans:
        for record in scan['imports']:
            targets = _code_deps_py_import_targets(record)
            matched = [_code_deps_py_match(target, modules) for target in targets]
            if not any(name and name != scan['module'] for name in matched):
                name = record['target'] if record['kind'] == 'import' else (record['base'] or record['names'][0])
                if name:
                    counts[name] = counts.get(name, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def _main(argv) -> int:
    """The CLI: a folder (or folders) into the dependency map, text by default, `--json` for JSON."""
    parser = argparse.ArgumentParser(
        prog='code_deps_py',
        description='The dependency map of a Python folder through the stdlib ast: modules, import/from/call edges, cycles, orphans, boundary crossings.')
    parser.add_argument('paths', nargs='*', default=['.'], metavar='PATH', help='folders and files to map (default: .)')
    parser.add_argument('--json', action='store_true', help='the JSON map instead of the text one')
    parser.add_argument('--boundary', action='append', default=[], metavar='PREFIX',
                        help='a dotted prefix whose crossings are reported; repeatable')
    args = parser.parse_args(argv)

    facts = code_deps_py_map(args.paths)
    label = ', '.join(args.paths)
    if args.json:
        print(json.dumps(code_deps_map_json(facts, args.boundary, label), indent=2, ensure_ascii=False))
    else:
        print(code_deps_map_text(facts, args.boundary, label))
    return 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv[1:]))