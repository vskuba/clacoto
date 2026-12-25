"""JS/TS dependency facts through `code_tree`'s tree-sitter parse: import/export, re-export, require and dynamic-import edges.

Search: js ts dependency map through tree-sitter, javascript import export edges, typescript type-only import edges, require and dynamic import dependency edges, tsconfig paths baseUrl resolution
Documentation: code_deps

    python -m clacoto_tools.code_.deps.code_deps_js src                 # the text map
    python -m clacoto_tools.code_.deps.code_deps_js src --json          # the JSON map
    python -m clacoto_tools.code_.deps.code_deps_js src --runtime-only  # type-only edges excluded
    python -m clacoto_tools.code_.deps.code_deps_js src --boundary src.ui

The parse is `code_tree`'s own (`code_tree_parse`, tree-sitter through
`tree_sitter_language_pack`) — one grammar, no second JS parser. `.tsx` takes the pack's
`tsx` grammar (the `typescript` grammar does not read JSX); every other extension takes
`javascript` or `typescript`. The facts are the shape `code_deps_py_map` and `code_deps_php_map`
produce and `code_deps_map` renders:

    {'files': N, 'paths': [file], 'langs': ['javascript', 'typescript'],
     'modules': {'dotted.name': {'name', 'package', 'file'}},
     'edges': [{'from': module, 'to': module, 'kind': 'import'|'from'|'call', 'line': line,
                'type': True}],   # 'type' present only on a type-only edge
     'external': {'name': count}, 'errors': [{'file': file, 'error': text}]}

A module is a parsed `.js/.jsx/.mjs/.cjs/.ts/.tsx` file as a dotted name rooted at the
folder given (`code_deps_map_module_name`); `node_modules` is never walked and `.d.ts`
declaration files are not modules. The edges:

* **import** — an `import` statement: named, default, namespace and side-effect
  (`import './x'`), and the TS `import x = require('y')` form;
* **from** — a re-export (`export * from`, `export * as ns from`, `export {x} from`) and a
  `require('…')` call with a static string;
* **call** — a dynamic `import('…')` with a static string.

A type-only edge carries `'type': True`: `import type`, `export type … from`, and an
import/export clause whose every specifier is `type`-marked (`import { type X }`). A
clause that mixes a type specifier with a runtime one stays a runtime edge. The renderer's
`runtime_only` flag drops type edges from the whole picture, so a type edge never reads as
a runtime dependency in cycles or crossings.

A specifier resolves the way a bundler reads it: a relative path (`./`, `../`) against the
file's folder with extension and index probing (`.ts/.tsx/.js/.jsx/.mjs/.cjs`, `/index.*`,
and the TS `.js`→`.ts/.tsx` substitution); a bare name through `tsconfig.json`
`compilerOptions.paths` (longest prefix, `*` wildcard) then `baseUrl`, the config found at
the map root or the nearest parent and its `extends`/`references` followed; a leading `/`
against the map root. A bare package name that resolves to no parsed file is external —
counted, not walked. A file the grammar cannot parse lands in `errors` and the walk goes on.
"""
import argparse
import json
import re
import sys
from pathlib import Path

from clacoto_tools.file_.file_walk import file_walk, file_walk_defaults
from clacoto_tools.code_.deps.code_deps_map import code_deps_map_json, code_deps_map_text, code_deps_map_module_name
from clacoto_tools.code_.code_tree import code_tree_parse

# Extension → the pack grammar that reads it; `.tsx` needs `tsx` (the typescript grammar rejects JSX).
CODE_DEPS_JS_LANGS = {'.js': 'javascript', '.jsx': 'javascript', '.mjs': 'javascript', '.cjs': 'javascript',
                 '.ts': 'typescript', '.tsx': 'tsx'}
CODE_DEPS_JS_SUFFIXES = tuple(CODE_DEPS_JS_LANGS)
# Extension probing order for an extensionless specifier: TS first, then JS, then the ESM/CJS forms.
CODE_DEPS_JS_EXTS = ('.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs')
CODE_DEPS_JS_STRING_PARTS = ('string_fragment', 'escape_sequence')


def code_deps_js_map(paths) -> dict:
    """The dependency facts of a JS/TS folder or of a list of folders and files: modules, edges, externals.

    Search: parse js ts folder into dependency facts, javascript import and require edges between modules, typescript type-only edges and tsconfig resolution

    Args:
        paths: a folder, a file, or a list of them. A folder is walked for JS/TS files
            through the base `file_walk` (service branches and `node_modules` cut, `.d.ts`
            skipped); a file is taken as itself. Overlapping inputs are parsed once.

    Returns:
        dict: the fact shape of the module docstring — `files`, `paths`, `langs`,
        `modules`, `edges`, `external`, `errors`. Module names are dotted names rooted
        at each input's own root; edges carry the first line where the import, re-export,
        require or dynamic import stands, and `'type': True` on a type-only edge;
        `external` counts specifiers that resolved to no parsed module.
    """
    if isinstance(paths, (str, Path)):
        paths = [paths]

    scanned = {}
    for item in paths:
        path = Path(item)
        root = path if path.is_dir() else path.parent   # a file's modules are rooted at its folder
        for found in file_walk(path, suffixes=CODE_DEPS_JS_SUFFIXES, skip=file_walk_defaults().skip):
            if found.name.endswith('.d.ts'):
                continue                                # ambient declarations are not code modules
            scanned.setdefault(found, root)

    path_entries, base_dirs = [], []
    for root in sorted(set(scanned.values())):
        entries, bases = _code_deps_js_tsconfig(root)
        path_entries += entries
        base_dirs += bases

    modules, scans, errors, langs = {}, [], [], set()
    for path, root in sorted(scanned.items()):
        name = code_deps_map_module_name(root, path, modules)
        suffix = path.suffix.lower()
        try:
            tree, source = code_tree_parse(path, CODE_DEPS_JS_LANGS[suffix])
        except OSError as error:
            errors.append({'file': str(path), 'error': str(error).splitlines()[0] or 'cannot read'})
            continue
        if tree.root_node.has_error:
            bad = _code_deps_js_bad_node(tree.root_node)
            line = bad.start_point[0] + 1 if bad is not None else 1
            errors.append({'file': str(path), 'error': f'syntax error at line {line}'})
            continue
        walker = _CodeDepsJsWalker(source)
        walker.visit(tree.root_node)
        modules[name] = {'name': name.rsplit('.', 1)[-1], 'package': name.rsplit('.', 1)[0] if '.' in name else '',
                         'file': str(path)}
        scans.append({'module': name, 'path': path, 'root': root, 'walker': walker})
        langs.add('typescript' if suffix in ('.ts', '.tsx') else 'javascript')

    edges, external = _code_deps_js_edges(scans, file_index={scan['path'].resolve(): scan['module'] for scan in scans},
                                     path_entries=path_entries, base_dirs=base_dirs)
    return {'files': len(scanned), 'paths': [str(p) for p in sorted(scanned)], 'langs': sorted(langs),
            'modules': {name: modules[name] for name in sorted(modules)},
            'edges': edges, 'external': external, 'errors': sorted(errors, key=lambda e: e['file'])}


def _code_deps_js_bad_node(node):
    """The first ERROR or missing node of a tree — where the syntax broke; None when the tree is clean."""
    if node.type == 'ERROR' or node.is_missing:
        return node
    for child in node.children:
        found = _code_deps_js_bad_node(child)
        if found is not None:
            return found
    return None


def _code_deps_js_tsconfig(root: Path) -> tuple:
    """The tsconfig path entries and baseUrl folders of the nearest config: (prefix, base, target) triples and base dirs.

    The nearest `tsconfig.json` at the root or a parent is loaded, its `extends` and
    `references` followed (a solution-style config points at the app config that holds the
    paths). Each config's `paths` become (prefix, base, target) triples — base is its
    `baseUrl` folder, or the config's own folder when paths stand without a baseUrl; each
    explicit `baseUrl` also joins the bare-name fallback folders.
    """
    start = next((folder / 'tsconfig.json' for folder in (root, *root.parents)
                  if (folder / 'tsconfig.json').is_file()), None)
    if start is None:
        return [], []

    configs, seen = [], set()

    def load(path):
        path = Path(path).resolve()
        if path in seen or not path.is_file():
            return
        seen.add(path)
        try:
            data = _code_deps_js_jsonc(path.read_text(encoding='utf-8', errors='replace'))
        except OSError:
            return
        if not isinstance(data, dict):
            return
        configs.append((data.get('compilerOptions') or {}, path.parent))
        extends = data.get('extends')
        for one in (extends if isinstance(extends, list) else [extends] if extends else []):
            if isinstance(one, str):
                ref = _code_deps_js_config_ref(path.parent, one)
                if ref is not None:
                    load(ref)
        for ref in data.get('references') or []:
            target = ref.get('path') if isinstance(ref, dict) else None
            if isinstance(target, str):
                resolved = _code_deps_js_config_ref(path.parent, target)
                if resolved is not None:
                    load(resolved)

    load(start)
    path_entries, base_dirs = [], []
    for options, folder in configs:
        base_url = options.get('baseUrl')
        base = (folder / base_url).resolve() if isinstance(base_url, str) and base_url else None
        if base is not None:
            base_dirs.append(base)
        paths = options.get('paths') or {}
        if isinstance(paths, dict):
            path_base = base if base is not None else folder.resolve()
            for prefix, targets in paths.items():
                for target in (targets if isinstance(targets, list) else [targets]):
                    if isinstance(target, str):
                        path_entries.append((prefix, path_base, target))
    return path_entries, base_dirs


def _code_deps_js_config_ref(folder: Path, ref: str):
    """A relative extends/reference path as a tsconfig file: itself, a `.json` tail, or a folder's tsconfig.json."""
    if not ref.startswith(('.', '/')):
        return None                                     # a package extends lives in node_modules — not walked
    path = Path(ref)
    if not path.is_absolute():
        path = folder / path
    candidates = [path]
    if path.suffix != '.json':
        candidates.append(Path(str(path) + '.json'))
    candidates.append(path / 'tsconfig.json')
    return next((candidate for candidate in candidates if candidate.is_file()), None)


def _code_deps_js_jsonc(text: str):
    """tsconfig JSON with comments and trailing commas: stripped, then parsed; None when it does not parse."""
    out, index, length, quote = [], 0, len(text), ''
    while index < length:
        char = text[index]
        if quote:
            out.append(char)
            if char == '\\' and index + 1 < length:
                out.append(text[index + 1])
                index += 2
                continue
            if char == quote:
                quote = ''
            index += 1
            continue
        if char in '"\'':
            quote = char
            out.append(char)
        elif char == '/' and text[index + 1:index + 2] == '/':
            while index < length and text[index] != '\n':
                index += 1
            continue
        elif char == '/' and text[index + 1:index + 2] == '*':
            index += 2
            while index + 1 < length and not (text[index] == '*' and text[index + 1] == '/'):
                index += 1
            index += 2
            continue
        else:
            out.append(char)
        index += 1
    cleaned = re.sub(r',(\s*[}\]])', r'\1', ''.join(out))
    try:
        return json.loads(cleaned)
    except ValueError:
        return None


class _CodeDepsJsWalker:
    """Walk of one JS/TS tree: import statements, re-exports, require and dynamic-import calls."""

    def __init__(self, source: bytes):
        self.src = source
        self.records = []

    def visit(self, node):
        kind = node.type
        if kind == 'import_statement':
            self._import(node)
            return
        if kind == 'export_statement':
            if node.child_by_field_name('source') is not None:
                self._reexport(node)
                return
            # A local export (`export const f = …`) wraps declarations — walk into them.
        elif kind == 'call_expression':
            self._call(node)
        for child in node.children:
            self.visit(child)

    def _import(self, node):
        """An import statement: named/default/namespace/side-effect, or the TS import-equals form."""
        line = node.start_point[0] + 1
        type_kw = any(child.type == 'type' for child in node.children)
        require_clause = next((child for child in node.children if child.type == 'import_require_clause'), None)
        if require_clause is not None:
            string = next((child for child in require_clause.children if child.type == 'string'), None)
            spec = self._static_string(string)
            if spec is not None:
                self.records.append({'spec': spec, 'line': line, 'kind': 'import', 'type': type_kw})
            return
        spec = self._static_string(node.child_by_field_name('source'))
        if spec is None:
            return
        type_only = type_kw or self._all_type_specifiers(node, 'import_clause', 'import_specifier')
        self.records.append({'spec': spec, 'line': line, 'kind': 'import', 'type': type_only})

    def _reexport(self, node):
        """A re-export with a source: `export * from`, `export * as ns from`, `export {x} from`."""
        spec = self._static_string(node.child_by_field_name('source'))
        if spec is None:
            return
        type_kw = any(child.type == 'type' for child in node.children)
        type_only = type_kw or self._all_type_specifiers(node, 'export_clause', 'export_specifier')
        self.records.append({'spec': spec, 'line': node.start_point[0] + 1, 'kind': 'from', 'type': type_only})

    def _all_type_specifiers(self, node, clause_type: str, specifier_type: str) -> bool:
        """True when a named clause holds specifiers and every one is `type`-marked (`import { type X }`)."""
        if any(child.type == 'type' for child in node.children):
            return True                                 # the statement-level `type` keyword already decides
        clause = next((child for child in node.children if child.type == clause_type), None)
        if clause is None:
            return False
        specifiers = [child for child in clause.children if child.type == specifier_type]
        if not specifiers:
            # An import_clause wraps named_imports, which holds the specifiers one level down.
            for inner in clause.children:
                specifiers += [child for child in inner.children if child.type == specifier_type]
        return bool(specifiers) and all(any(part.type == 'type' for part in spec.children) for spec in specifiers)

    def _call(self, node):
        """A require('…') or dynamic import('…') call with a single static string argument."""
        function = node.child_by_field_name('function')
        if function is None:
            return
        if function.type == 'identifier' and self._text(function) == 'require':
            kind = 'from'
        elif function.type == 'import':
            kind = 'call'
        else:
            return
        arguments = node.child_by_field_name('arguments')
        named = arguments.named_children if arguments is not None else []
        if len(named) != 1:
            return
        spec = self._static_string(named[0])
        if spec is not None:
            self.records.append({'spec': spec, 'line': node.start_point[0] + 1, 'kind': kind, 'type': False})

    def _static_string(self, node):
        """The content of a static string or substitution-free template literal; None for a dynamic value."""
        if node is None:
            return None
        if node.type == 'string':
            return ''.join(self._raw(child) for child in node.named_children if child.type in CODE_DEPS_JS_STRING_PARTS)
        if node.type == 'template_string':
            if any(child.type == 'template_substitution' for child in node.children):
                return None
            return ''.join(self._raw(child) for child in node.named_children if child.type in CODE_DEPS_JS_STRING_PARTS)
        return None

    def _raw(self, node) -> str:
        return self.src[node.start_byte:node.end_byte].decode('utf-8', 'replace')

    def _text(self, node) -> str:
        return ' '.join(self._raw(node).split())


def _code_deps_js_edges(scans: list, file_index: dict, path_entries: list, base_dirs: list) -> tuple:
    """The edges between parsed modules and the external counts; a runtime edge supersedes its type-only twin."""
    found, external = {}, {}

    def add(source, target, kind, line, is_type):
        key = (source, target, kind, is_type)
        if key not in found or line < found[key][3]:
            found[key] = (source, target, kind, line, is_type)

    for scan in scans:
        source = scan['module']
        for record in scan['walker'].records:
            spec = record['spec']
            if not spec:
                continue
            matched = _code_deps_js_resolve(spec, scan, file_index, path_entries, base_dirs)
            if matched and matched != source:
                add(source, matched, record['kind'], record['line'], record['type'])
            elif not matched:
                external[spec] = external.get(spec, 0) + 1

    for key in list(found):
        if key[3] and (key[0], key[1], key[2], False) in found:
            del found[key]                              # the pair is a runtime dependency — the type twin drops

    edges = []
    for source, target, kind, line, is_type in sorted(found.values(), key=lambda edge: (edge[0], edge[1], edge[2])):
        edge = {'from': source, 'to': target, 'kind': kind, 'line': line}
        if is_type:
            edge['type'] = True
        edges.append(edge)
    return edges, dict(sorted(external.items(), key=lambda item: (-item[1], item[0])))


def _code_deps_js_resolve(spec: str, scan: dict, file_index: dict, path_entries: list, base_dirs: list):
    """The parsed module a specifier stands for: relative/root probing, then tsconfig paths and baseUrl."""
    if spec.startswith(('./', '../')) or spec in ('.', '..'):
        return _code_deps_js_probe(scan['path'].parent / spec, file_index)
    if spec.startswith('/'):
        return _code_deps_js_probe(scan['root'] / spec.lstrip('/'), file_index)
    matches = []
    for prefix, base, target in path_entries:
        if prefix.endswith('*'):
            if spec.startswith(prefix[:-1]):
                matches.append((prefix, base, target, spec[len(prefix) - 1:]))
        elif spec == prefix:
            matches.append((prefix, base, target, ''))
    if matches:
        longest = max(len(match[0]) for match in matches)
        for prefix, base, target, rest in matches:
            if len(prefix) != longest:
                continue
            matched = _code_deps_js_probe(base / (target.replace('*', rest) if '*' in target else target), file_index)
            if matched:
                return matched
    for base in base_dirs:
        matched = _code_deps_js_probe(base / spec, file_index)
        if matched:
            return matched
    return None


def _code_deps_js_probe(base: Path, file_index: dict):
    """The parsed module a path stands for: the exact file, the TS .js→.ts/.tsx substitution, extension and index probing."""
    base = Path(base)
    candidates = [base]
    suffix = base.suffix
    if suffix in ('.js', '.jsx'):
        stem = base.with_suffix('')
        candidates += [stem.with_suffix('.ts'), stem.with_suffix('.tsx')] if suffix == '.js' else [stem.with_suffix('.tsx')]
    elif suffix == '':
        candidates += [Path(str(base) + ext) for ext in CODE_DEPS_JS_EXTS]
        candidates += [base / f'index{ext}' for ext in CODE_DEPS_JS_EXTS]
    for candidate in candidates:
        matched = file_index.get(candidate.resolve())
        if matched:
            return matched
    return None


def _main(argv) -> int:
    """The CLI: a folder (or folders) into the dependency map, text by default, `--json` for JSON."""
    parser = argparse.ArgumentParser(
        prog='code_deps_js',
        description='The dependency map of a JS/TS folder through the code map\'s tree-sitter parse: import/export, re-export, require and dynamic-import edges, type-only edges marked, cycles, orphans, boundary crossings.')
    parser.add_argument('paths', nargs='*', default=['.'], metavar='PATH', help='folders and files to map (default: .)')
    parser.add_argument('--json', action='store_true', help='the JSON map instead of the text one')
    parser.add_argument('--runtime-only', action='store_true', help='exclude type-only edges from the picture')
    parser.add_argument('--boundary', action='append', default=[], metavar='PREFIX',
                        help='a dotted prefix whose crossings are reported; repeatable')
    args = parser.parse_args(argv)

    facts = code_deps_js_map(args.paths)
    label = ', '.join(args.paths)
    if args.json:
        print(json.dumps(code_deps_map_json(facts, args.boundary, label, runtime_only=args.runtime_only),
                         indent=2, ensure_ascii=False))
    else:
        print(code_deps_map_text(facts, args.boundary, label, runtime_only=args.runtime_only))
    return 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv[1:]))
