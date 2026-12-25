"""PHP dependency facts through `code_tree`'s tree-sitter parse: use, require/include and class-reference edges.

Search: php dependency map through tree-sitter, php use statement edges, php require include dependency edges, php class references resolved by namespace psr-4
Documentation: code_deps

    python -m clacoto_tools.code_.deps.code_deps_php src             # the text map
    python -m clacoto_tools.code_.deps.code_deps_php src --json      # the JSON map
    python -m clacoto_tools.code_.deps.code_deps_php src --boundary src.Service

The parse is `code_tree`'s own (`code_tree_parse`, tree-sitter through
`tree_sitter_language_pack`) — one grammar, no second PHP parser. The facts are the shape
`code_deps_py_map` produces and `code_deps_map` renders unchanged:

    {'files': N, 'paths': [file], 'langs': ['php'],
     'modules': {'dotted.name': {'name', 'package', 'file'}},
     'edges': [{'from': module, 'to': module, 'kind': 'import'|'from'|'call', 'line': line}],
     'external': {'name': count}, 'errors': [{'file': file, 'error': text}]}

A module is a parsed `.php` file as a dotted name rooted at the folder given — the same
convention as the Python map (`code_deps_map_module_name`); `vendor` is never walked. The edges:

* **import** — a `use` statement, grouped (`use A\\{B, C};`) and `use function` / `use const`
  included, one edge per clause;
* **from** — a `require`/`include` (and the `_once` forms) with a static path: a plain
  string or `__DIR__ . '/…'`, resolved against the file's folder then the map root;
* **call** — a class reference: `new`, a static call or constant access (`Foo::bar()`,
  `Foo::K`), `extends`/`implements`, a trait `use`, and type hints (parameters, returns,
  properties, catch); a function call bound by `use function` counts too.

A reference resolves by namespace the way PHP reads it: a `use` alias first, then the
file's own namespace, an absolute `\\Name` alone. The fully qualified name finds its file
by the declared classes of the parsed set, then PSR-4 (`composer.json` `autoload.psr-4`
and `autoload-dev.psr-4`, at the root or the nearest parent), then the namespace-to-path
convention — the name as a path under the root, or the longest parsed path-name it ends
with. Targets outside the parsed set are counted in `external` (use names and require
paths); a file the grammar cannot parse lands in `errors` and the walk goes on.
"""
import argparse
import json
import sys
from pathlib import Path

from clacoto_tools.file_.file_walk import file_walk, file_walk_defaults
from clacoto_tools.code_.deps.code_deps_map import code_deps_map_json, code_deps_map_text, code_deps_map_module_name
from clacoto_tools.code_.code_tree import CODE_TREE_LANGS, code_tree_parse

CODE_DEPS_PHP_SUFFIXES = CODE_TREE_LANGS['php']['ext']
CODE_DEPS_PHP_SKIP = file_walk_defaults().skip + ('vendor',)
# Names that are the language's own, never a dependency: resolution keywords and scalar types.
CODE_DEPS_PHP_BUILTINS = frozenset(('self', 'static', 'parent', 'int', 'float', 'string', 'bool',
                               'array', 'iterable', 'object', 'mixed', 'void', 'null',
                               'false', 'true', 'callable', 'never'))
CODE_DEPS_PHP_CLASS_DECLS = ('class_declaration', 'interface_declaration', 'trait_declaration', 'enum_declaration')
CODE_DEPS_PHP_REQUIRE = ('require_expression', 'require_once_expression', 'include_expression', 'include_once_expression')
CODE_DEPS_PHP_REQUIRE_WORDS = ('require', 'require_once', 'include', 'include_once')
CODE_DEPS_PHP_NAMES = ('name', 'qualified_name')


def code_deps_php_map(paths) -> dict:
    """The dependency facts of a PHP folder or of a list of folders and files: modules, edges, externals.

    Search: parse php folder into dependency facts, php use and require edges between modules, php class reference edges by namespace

    Args:
        paths: a folder, a file, or a list of them. A folder is walked for `.php` files
            through the base `file_walk` (service branches and `vendor` cut); a file is
            taken as itself. Overlapping inputs are parsed once.

    Returns:
        dict: the fact shape of the module docstring — `files`, `paths`, `langs`,
        `modules`, `edges`, `external`, `errors`. Module names are dotted names rooted
        at each input's own root; edges carry the first line where the use, the require
        or the reference stands; `external` counts use names and require paths that
        resolved to no parsed module.
    """
    if isinstance(paths, (str, Path)):
        paths = [paths]

    scanned, psr4 = {}, []
    for item in paths:
        path = Path(item)
        root = path if path.is_dir() else path.parent   # a file's modules are rooted at its folder
        for found in file_walk(path, suffixes=CODE_DEPS_PHP_SUFFIXES, skip=CODE_DEPS_PHP_SKIP):
            scanned.setdefault(found, root)
        psr4 += _code_deps_php_psr4(root)

    modules, scans, errors = {}, [], []
    for path, root in sorted(scanned.items()):
        name = code_deps_map_module_name(root, path, modules)
        try:
            tree, source = code_tree_parse(path, 'php')
        except OSError as error:
            errors.append({'file': str(path), 'error': str(error).splitlines()[0] or 'cannot read'})
            continue
        if tree.root_node.has_error:
            bad = _code_deps_php_bad_node(tree.root_node)
            line = bad.start_point[0] + 1 if bad is not None else 1
            errors.append({'file': str(path), 'error': f'syntax error at line {line}'})
            continue
        walker = _CodeDepsPhpWalker(name, source)
        walker.visit(tree.root_node)
        modules[name] = {'name': name.rsplit('.', 1)[-1], 'package': name.rsplit('.', 1)[0] if '.' in name else '',
                         'file': str(path)}
        scans.append({'module': name, 'path': path, 'root': root, 'walker': walker})

    edges, external = _code_deps_php_edges(scans, modules, psr4)
    return {'files': len(scanned), 'paths': [str(p) for p in sorted(scanned)], 'langs': ['php'],
            'modules': {name: modules[name] for name in sorted(modules)},
            'edges': edges, 'external': external, 'errors': sorted(errors, key=lambda e: e['file'])}


def _code_deps_php_psr4(root: Path) -> list:
    """The PSR-4 prefixes of the nearest composer.json (the root's own, else a parent's): (prefix, folder) pairs."""
    for folder in (root, *root.parents):
        composer = folder / 'composer.json'
        if not composer.is_file():
            continue
        try:
            data = json.loads(composer.read_text(encoding='utf-8', errors='replace'))
        except (OSError, ValueError):
            return []
        pairs = []
        for section in ('autoload', 'autoload-dev'):
            psr4 = (data.get(section) or {}).get('psr-4') or {}
            for prefix, dirs in psr4.items():
                for one in (dirs if isinstance(dirs, list) else [dirs]):
                    pairs.append((prefix, (folder / one).resolve()))
        return pairs
    return []


def _code_deps_php_bad_node(node):
    """The first ERROR or missing node of a tree — where the syntax broke; None when the tree is clean."""
    if node.type == 'ERROR' or node.is_missing:
        return node
    for child in node.children:
        found = _code_deps_php_bad_node(child)
        if found is not None:
            return found
    return None


class _CodeDepsPhpWalker:
    """Walk of one PHP tree: use clauses, static requires, class references and the declared class-likes."""

    def __init__(self, module: str, source: bytes):
        self.module, self.src = module, source
        self.ns = ''
        self.uses, self.requires, self.refs, self.calls, self.classes = [], [], [], [], []

    def visit(self, node):
        kind = node.type
        if kind == 'namespace_definition':
            outer, self.ns = self.ns, self._text(node.child_by_field_name('name'))
            for child in node.children:
                self.visit(child)
            # The `namespace X { … }` form applies within its braces; the `namespace X;` form — to the end
            # of the file (the code map's own rule, kept the same).
            if any(child.type == 'declaration_list' for child in node.children):
                self.ns = outer
            return
        if kind == 'namespace_use_declaration':
            self._use(node)
            return
        if kind in CODE_DEPS_PHP_CLASS_DECLS:
            name = node.child_by_field_name('name')
            if name is not None:
                self.classes.append({'name': self._text(name), 'ns': self.ns})
        elif kind in CODE_DEPS_PHP_REQUIRE:
            self._require(node)
            return
        elif kind in ('object_creation_expression', 'scoped_call_expression', 'class_constant_access_expression'):
            self._ref(self._head_name(node))
        elif kind == 'named_type':
            self._ref(self._head_name(node))
        elif kind in ('base_clause', 'class_interface_clause', 'use_declaration'):
            for child in node.named_children:
                if child.type in CODE_DEPS_PHP_NAMES:
                    self._ref(child)
        elif kind == 'function_call_expression':
            target = node.child_by_field_name('function')
            if target is not None and target.type in CODE_DEPS_PHP_NAMES:
                self.calls.append({'text': self._text(target), 'ns': self.ns, 'line': target.start_point[0] + 1})
        for child in node.children:
            self.visit(child)

    def _head_name(self, node):
        """The leading name of a `new` / static / type node: the class it stands for, None for a variable."""
        scope = node.child_by_field_name('scope')
        if scope is not None:
            return scope if scope.type in CODE_DEPS_PHP_NAMES else None
        return next((child for child in node.named_children if child.type in CODE_DEPS_PHP_NAMES), None)

    def _ref(self, node):
        if node is not None:
            self.refs.append({'text': self._text(node), 'ns': self.ns, 'line': node.start_point[0] + 1})

    def _use(self, node):
        """One use declaration as clauses: a grouped prefix spreads over its group, function/const marked."""
        kind, prefix, group = 'class', '', None
        for child in node.children:
            if child.type in ('function', 'const'):
                kind = child.type
            elif child.type == 'namespace_name':
                prefix = self._text(child)
            elif child.type == 'namespace_use_group':
                group = child
        clauses = group.children if group is not None else node.children
        for clause in clauses:
            if clause.type != 'namespace_use_clause':
                continue
            target, alias, clause_kind, after_as = '', '', kind, False
            for part in clause.children:
                if part.type in ('function', 'const'):
                    clause_kind = part.type
                elif part.type == 'as':
                    after_as = True
                elif part.type in CODE_DEPS_PHP_NAMES:
                    if after_as:
                        alias = self._text(part)
                    elif not target:
                        target = self._text(part)
                elif part.type == 'namespace_aliasing_clause':
                    alias = self._text(part.child_by_field_name('alias') or part.named_children[-1])
            if not target:
                continue
            if prefix:
                target = f'{prefix}\\{target}'
            target = target.lstrip('\\')
            self.uses.append({'target': target, 'alias': alias or target.rsplit('\\', 1)[-1],
                              'kind': clause_kind, 'ns': self.ns, 'line': clause.start_point[0] + 1})

    def _require(self, node):
        """A require/include with a static path: a plain string or `__DIR__ . '/…'`; a dynamic path is skipped."""
        argument = next((child for child in node.named_children if child.type not in CODE_DEPS_PHP_REQUIRE_WORDS), None)
        if argument is None:
            return
        path, from_dir = None, False
        if self._is_static_string(argument):
            path = self._string(argument)
        elif argument.type == 'binary_expression':
            left, right = argument.child_by_field_name('left'), argument.child_by_field_name('right')
            if (left is not None and self._text(left) == '__DIR__'
                    and right is not None and self._is_static_string(right)
                    and self._text(argument.child_by_field_name('operator')) == '.'):
                path, from_dir = self._string(right), True
        if path:
            self.requires.append({'path': path, 'dir': from_dir, 'line': node.start_point[0] + 1})

    def _is_static_string(self, node) -> bool:
        """A string literal with no interpolation: single-quoted, or double-quoted without a variable inside."""
        if node.type == 'string':
            return True
        return (node.type == 'encapsed_string'
                and all(child.type in ('string_content', 'escape_sequence') for child in node.named_children))

    def _string(self, node) -> str:
        """The content of a static string literal — the concatenation of its content parts."""
        return ''.join(self._text(child) for child in node.named_children
                       if child.type in ('string_content', 'escape_sequence'))

    def _text(self, node) -> str:
        if node is None:
            return ''
        return ' '.join(self.src[node.start_byte:node.end_byte].decode('utf-8', 'replace').split())


def _code_deps_php_edges(scans: list, modules: dict, psr4: list) -> tuple:
    """The edges between parsed modules and the external counts: use → import, require → from, reference → call."""
    class_index, file_index = {}, {}
    for scan in scans:
        file_index[scan['path'].resolve()] = scan['module']
        for cls in scan['walker'].classes:
            fqcn = f'{cls["ns"]}\\{cls["name"]}' if cls['ns'] else cls['name']
            class_index.setdefault(fqcn.lower(), scan['module'])   # PHP class names are case-insensitive

    def resolve(fqcn: str, scan: dict):
        """The parsed module a fully qualified name stands for: declared class, PSR-4, then the path convention."""
        matched = class_index.get(fqcn.lower())
        if matched:
            return matched
        best = None
        for prefix, folder in psr4:
            if fqcn.startswith(prefix) and (best is None or len(prefix) > len(best[0])):
                best = (prefix, folder)
        if best is not None:
            rest = fqcn[len(best[0]):].replace('\\', '/')
            candidate = (best[1] / f'{rest}.php').resolve()
            return file_index.get(candidate)          # a PSR-4 match is decisive: unparsed file — external
        parts = fqcn.split('\\')
        candidate = scan['root'].joinpath(*parts[:-1], f'{parts[-1]}.php').resolve()
        matched = file_index.get(candidate)
        if matched:
            return matched
        dotted, best_name = fqcn.replace('\\', '.'), ''
        for name in modules:
            if dotted.endswith('.' + name) and len(name) > len(best_name):
                best_name = name
        return best_name or None

    found, external = {}, {}

    def add(source: str, target: str, kind: str, line: int):
        key = (source, target, kind)
        if key not in found or line < found[key][3]:
            found[key] = (source, target, kind, line)

    def count(name: str):
        external[name] = external.get(name, 0) + 1

    for scan in scans:
        source, walker = scan['module'], scan['walker']
        aliases = {use['alias'].lower(): use['target'] for use in walker.uses if use['kind'] == 'class'}
        functions = {use['alias'].lower(): use['target'] for use in walker.uses if use['kind'] == 'function'}
        for use in walker.uses:
            matched = resolve(use['target'], scan)
            if matched and matched != source:
                add(source, matched, 'import', use['line'])
            else:
                count(use['target'])
        for require in walker.requires:
            matched = _code_deps_php_require_target(require, scan, file_index)
            if matched and matched != source:
                add(source, matched, 'from', require['line'])
            else:
                count(require['path'])
        for ref in walker.refs:
            fqcn = _code_deps_php_fqcn(ref['text'], ref['ns'], aliases)
            if not fqcn:
                continue
            matched = resolve(fqcn, scan)
            if matched and matched != source:
                add(source, matched, 'call', ref['line'])
        for call in walker.calls:
            fqcn = _code_deps_php_call_fqcn(call['text'], call['ns'], aliases, functions)
            if not fqcn:
                continue
            matched = resolve(fqcn, scan)
            if matched and matched != source:
                add(source, matched, 'call', call['line'])

    edges = [{'from': source, 'to': target, 'kind': kind, 'line': line}
             for source, target, kind, line in sorted(found.values(), key=lambda edge: (edge[0], edge[1], edge[2]))]
    return edges, dict(sorted(external.items(), key=lambda item: (-item[1], item[0])))


def _code_deps_php_require_target(require: dict, scan: dict, file_index: dict):
    """The parsed module a static require path stands for: the file's folder first, the map root second."""
    raw = require['path']
    if require['dir']:
        # `__DIR__ . '/…'` — the leading slash is the concatenation's, not an absolute path's.
        candidates = [scan['path'].parent / raw.lstrip('/')]
    elif raw.startswith('/'):
        candidates = [Path(raw)]
    else:
        candidates = [scan['path'].parent / raw, scan['root'] / raw]
    for candidate in candidates:
        matched = file_index.get(candidate.resolve())
        if matched:
            return matched
    return None


def _code_deps_php_fqcn(text: str, ns: str, aliases: dict) -> str:
    """A class reference as PHP reads it: a use alias first, then the own namespace, an absolute name alone."""
    text = text.strip()
    if not text or text.lower() in CODE_DEPS_PHP_BUILTINS:
        return ''
    absolute = text.startswith('\\')
    text = text.lstrip('\\')
    head, sep, rest = text.partition('\\')
    alias = aliases.get(head.lower())
    if alias:
        return f'{alias}\\{rest}' if sep else alias
    if absolute:
        return text
    return f'{ns}\\{text}' if ns else text


def _code_deps_php_call_fqcn(text: str, ns: str, aliases: dict, functions: dict) -> str:
    """A function call's target: a use-function binding, a qualified name through an alias; a bare global name is not a dependency."""
    text = text.strip()
    absolute = text.startswith('\\')
    text = text.lstrip('\\')
    head, sep, rest = text.partition('\\')
    if not sep and not absolute:
        return functions.get(head.lower(), '')
    alias = functions.get(head.lower()) or aliases.get(head.lower())
    if alias:
        return f'{alias}\\{rest}'
    if absolute:
        return text
    return f'{ns}\\{text}' if ns else text


def _main(argv) -> int:
    """The CLI: a folder (or folders) into the dependency map, text by default, `--json` for JSON."""
    parser = argparse.ArgumentParser(
        prog='code_deps_php',
        description='The dependency map of a PHP folder through the code map\'s tree-sitter parse: use, require/include and class-reference edges, cycles, orphans, boundary crossings.')
    parser.add_argument('paths', nargs='*', default=['.'], metavar='PATH', help='folders and files to map (default: .)')
    parser.add_argument('--json', action='store_true', help='the JSON map instead of the text one')
    parser.add_argument('--boundary', action='append', default=[], metavar='PREFIX',
                        help='a dotted prefix whose crossings are reported; repeatable')
    args = parser.parse_args(argv)

    facts = code_deps_php_map(args.paths)
    label = ', '.join(args.paths)
    if args.json:
        print(json.dumps(code_deps_map_json(facts, args.boundary, label), indent=2, ensure_ascii=False))
    else:
        print(code_deps_map_text(facts, args.boundary, label))
    return 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv[1:]))