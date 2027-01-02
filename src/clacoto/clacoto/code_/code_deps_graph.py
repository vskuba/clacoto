"""
The graph half of `code_deps`: the walk, the reference shapes, the folded namespaces.

Search: namespace graph building, who references whom walk, module reference extraction,
fold a path to a namespace, edges of the package graph, fan-in fan-out per namespace,
import cycle groups, most depended-on package, cut candidates single-site, reverse
dependency query, production package graph without tests.
Documentation: code_deps

The facade `code_deps.py` keeps the CLI and the public entry points; this module holds
the machinery the graph itself is made of: the walk of the layout floors, the reference
shapes of one file (module-level and lazy imports, `importlib` names, dotted string
constants — the shapes `code_import` and `code_import_prefix` already own, not a second
parser), the folding of a path or a dotted address to a namespace, and the read-only
queries over a built graph: the fan-in/fan-out stats with the cycle groups, the cut
candidates, the `why` and `users` lists. The boundary rules stand in
`code_deps_layers.py`, the domain and floors companions beside them; all of them read
the graph built here.
"""
import ast
import warnings
from pathlib import Path

from clacoto_tools.file_.file_walk import FILE_WALK_SKIP, file_walk
from clacoto.project.project import project_is_layer_dir
from clacoto.code_.code_import_prefix import (CODE_IMPORT_PREFIX_DOTTED,
                                              CODE_IMPORT_PREFIX_FILE_EXT)

# What stands for the core: the nested namespace `clacoto.clacoto.*` by prefix, plus the
# core-in-place packages where they stand — `tool_`, `project`, `code_`, `deploy_`, `cct`,
# `commit_`, `claude_`, `hook_` — the floors that are core in place (scripts/claude_plugin
# does not move; `claude_hook` is the former address of `hook_.claude_hook`), and the self-documentation engine `docs_` (the
# About-page generator and the docs-blocks engine render the layer's own facts — core by
# nature, so their reads of core constants and discovery helpers are core reading core, not
# a tool reaching in).
# This is the one core list the nine rules state (`docs/guide/clacoto.md`, `docs/rule/ecosystem.md`);
# keep it in step with them. `commit_`/`claude_` are core per rule/ecosystem.md §1. The root
# `clacoto_tools.path` is the universal paths/roots bootstrap, not core: every universal tool may
# import it (universal → universal), and the core uses it too (core → universal, allowed).
CODE_DEPS_CORE = ('tool_', 'project', 'code_', 'deploy_', 'cct', 'commit_', 'claude_',
                  'claude_hook', 'claude_plugin', 'docs_', 'event_', 'pipeline_', 'widget_',
                  'settings_', 'check_', 'data_', 'hook_', 'precheck_', 'release_rule_',
                  'api_', 'job_', 'service_', 'token_', 'human_')

# The consumer project's adapter to the layer: the fixed-name package in
# `.clacoto/tools/` (env registry, services registry, the find wrapper). In a project
# root it stands on the CORE side of the boundary — the project's doorway into the
# layer, so it may read the core. Every other project package is a tool, and a
# reference into the adapter is a tool → core edge too (`db_` → `clacoto_` is a
# finding). Core-side only in a project: the layer has no `clacoto_` package.
CODE_DEPS_PROJECT_ADAPTER = 'clacoto_'

# Import kinds the graph counts; the name says where the reference lives.
CODE_DEPS_MODULE = 'module'      # `import x` / `from x import y` at module level
CODE_DEPS_LAZY = 'lazy'          # the same inside a function body
CODE_DEPS_STRING = 'string'      # importlib.import_module / __import__ argument
CODE_DEPS_CONST = 'const'        # a `'clacoto.x.y'` constant that is not an import

# Service branches of the walk; `scratchpad` is drafts, a layer submodule is judged in itself.
CODE_DEPS_SKIP = FILE_WALK_SKIP + ('scratchpad',)


def code_deps_graph(root='.', hooks=True, keep=(), include_tests=True) -> dict:
    """The namespace graph of a tree: who references whom, with every site.

    Search: build dependency graph, namespace edges, references counting.

    Args:
        root: project root (its `src/clacoto/` or `.clacoto/tools/` is taken), a layer
            root, or the directory to walk itself.
        hooks: add the `hooks/` and `scripts/` floors of `root` to the walk.
        keep: subpackage paths of a declared domain (the `code_domain_keep()` form) to
            keep unfolded as their own namespace (`pkg.sub`) instead of folding into the
            parent (`pkg`). The domain rule
            passes `code_domain_keep()` so a base → domain-subpackage edge is visible;
            empty (the default) folds everything as before.
        include_tests: count test files (`code_deps_is_test`) as sources of edges. True
            (the default) is the full view the layer boundary uses — a test reaching into
            the core is still a boundary reference. False is the PRODUCTION package graph:
            a `*_test.py` reaching another package's constants is test coupling, not an
            architectural production dependency, so it must not hold a cycle together. The
            cycle/SCC verdict for the core floors is read on this production view; the full
            view stays available as the separate test-inclusive graph.

    Returns:
        dict: {'namespaces': sorted names, 'edges': [{'from', 'to', 'sites':
        [{'file', 'line', 'kind'}, …], 'names': [...]}]}. A reference that does not
        land in a namespace of the walked tree (stdlib, third-party, a module outside
        the root) is not an edge; self-references are not edges either.
    """
    spots = _walk_spots(root, hooks)
    files = [one for spot in spots
             for one in file_walk(spot, ('.py',), skip=CODE_DEPS_SKIP,
                                  prune=project_is_layer_dir)]

    namespaces = {_namespace_of(one, spots, keep) for one in files}
    edges = {}

    for path in files:
        if not include_tests and _is_test(path):
            continue                        # a test source is not a production dependency
        owner = _namespace_of(path, spots, keep)
        for ref in _file_refs(path):
            target = _namespace_of_ref(ref['module'], namespaces, keep)
            if not target or target == owner:
                continue
            edge = edges.setdefault((owner, target), {'sites': [], 'names': []})
            site = {'file': str(path), 'line': ref['line'], 'kind': ref['kind']}
            if site not in edge['sites']:
                edge['sites'].append(site)
            for name in ref['names']:
                if name not in edge['names']:
                    edge['names'].append(name)

    return {'namespaces': sorted(namespaces),
            'edges': [{'from': src, 'to': dst, **body}
                      for (src, dst), body in sorted(edges.items())]}


def _stats(graph) -> dict:
    per = {one: _zero_stat() for one in graph['namespaces']}

    for edge in graph['edges']:
        src, dst = edge['from'], edge['to']
        for ns in (src, dst):
            per.setdefault(ns, _zero_stat())
        per[src]['fan_out'] += 1
        per[dst]['fan_in'] += 1
        per[src]['sites_out'] += len(edge['sites'])
        per[dst]['sites_in'] += len(edge['sites'])

    heaviest = sorted(((ns, one['sites_in']) for ns, one in per.items()),
                      key=lambda pair: (-pair[1], pair[0]))
    return {'per': per, 'cycles': _cycles(per, graph['edges']),
            'heaviest': [(ns, hit) for ns, hit in heaviest if hit][:8]}


def _cut(graph) -> list:
    return [edge for edge in graph['edges']
            if len(edge['names']) == 1 and len(edge['sites']) == 1]


def _why(graph, src, dst) -> list:
    return [one for edge in graph['edges'] if edge['from'] == src and edge['to'] == dst
            for one in edge['sites']]


def _users(graph, name) -> list:
    return [{'from': edge['from'], 'names': edge['names'], 'sites': edge['sites']}
            for edge in graph['edges'] if edge['to'] == name]


def _is_test(path) -> bool:
    path = Path(path)
    if path.name == 'conftest.py':
        return True
    if path.stem.endswith('_test') or path.name.startswith('test_'):
        return True
    return any(part == 'tests' for part in path.parts)


def _walk_spots(root, hooks) -> list:
    """Where to walk: the layer's `src/clacoto`, the project's `.clacoto/tools`, or the root.

    The monorepo adds a second spot: the workspace member's package
    `clacoto-tools/clacoto_tools/` stands beside the core one, so the graph of the whole
    checkout carries the tools namespaces and the tools→core edges too.
    """
    base = Path(root)
    if base.is_file():
        return [base]

    for candidate in (base / 'src' / 'clacoto', base / '.clacoto' / 'tools'):
        if candidate.is_dir():
            spots = [candidate]
            break
    else:
        spots = [base]

    member = base / 'clacoto-tools' / 'clacoto_tools'
    if member.is_dir() and member not in spots:
        spots.append(member)

    if hooks:
        spots += [one for one in (base / 'hooks', base / 'scripts') if one.is_dir()]
    return spots


def _file_refs(path: Path) -> list:
    """Every module reference of one file: imports, `import_module` names, constants.

    The walk shape is the one `code_import._file_imports` uses for the imports and the
    one `code_import_prefix._string_edits` uses for the strings; docstrings are prose
    and f-strings cannot be read whole, both stay out here too. A broken file is
    skipped silently — the tool is auxiliary, as in `code_import`.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
    except (SyntaxError, ValueError, OSError, UnicodeDecodeError):
        return []

    out = []
    _collect(tree, CODE_DEPS_MODULE, out)
    prose = _prose_nodes(tree)
    used = {(one['line'], one['module']) for one in out}

    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        value = node.value
        if id(node) in prose or value.endswith(CODE_IMPORT_PREFIX_FILE_EXT):
            continue
        if not CODE_IMPORT_PREFIX_DOTTED.match(value):
            continue
        if (node.lineno, value) in used:
            continue
        out.append({'module': value, 'line': node.lineno, 'kind': CODE_DEPS_CONST,
                    'names': []})
    return out


def _collect(node, kind, out) -> None:
    """One walk level: imports of this kind; a function switches the kind to lazy."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.Import):
            out += [{'module': alias.name, 'line': child.lineno, 'kind': kind,
                     'names': [alias.name]} for alias in child.names]
        elif isinstance(child, ast.ImportFrom):
            if child.module and not child.level:
                out.append({'module': child.module, 'line': child.lineno, 'kind': kind,
                            'names': [alias.name for alias in child.names
                                      if alias.name != '*']})
        elif _module_name(child):
            out.append({'module': _module_name(child), 'line': child.lineno,
                        'kind': CODE_DEPS_STRING, 'names': []})

        _collect(child, CODE_DEPS_LAZY if isinstance(
            child, (ast.FunctionDef, ast.AsyncFunctionDef)) else kind, out)


def _module_name(node) -> str:
    """The constant first argument of an `import_module` / `__import__` call, if it is one."""
    if not isinstance(node, ast.Call):
        return ''
    func = node.func
    named = (func.id if isinstance(func, ast.Name) else
             func.attr if isinstance(func, ast.Attribute) else '')
    if named not in ('import_module', '__import__') or not node.args:
        return ''
    first = node.args[0]
    value = first.value if isinstance(first, ast.Constant) else None
    return value if isinstance(value, str) and CODE_IMPORT_PREFIX_DOTTED.match(value) else ''


def _prose_nodes(tree) -> set:
    """Docstring constants — the same set `code_import_prefix` keeps out of rewrites."""
    out = set()
    for node in ast.walk(tree):
        if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                              ast.AsyncFunctionDef))
                and node.body and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)):
            out.add(id(node.body[0].value))
    return out


def _namespace_of(path, spots, keep=()) -> str:
    """The namespace a file belongs to: the package under the layout floor.

    `src/clacoto/pkg/…` → `pkg`, the nested `src/clacoto/clacoto/pkg/…` →
    `clacoto.pkg`, a project's `.clacoto/tools/pkg/…` → `pkg`, the monorepo member
    `clacoto-tools/clacoto_tools/pkg/…` → `clacoto_tools.pkg`,
    `src/clacoto/hook_/claude_hook/…` → `claude_hook`, a walked directory → its first child part. The fold matches
    `tool_catalog_namespace`. The tools floor is read by place so a single project
    file (the edit hook's per-file call) names its package too, not an empty owner.
    A `keep` subpackage (`pkg/sub`) stays unfolded as `pkg.sub` instead of `pkg`.
    """
    parts = str(path).replace('\\', '/').split('/')

    for index in range(len(parts) - 1):
        if parts[index] == 'src' and parts[index + 1] == 'clacoto':
            rest = [_bare(one) for one in parts[index + 2:]]
            if rest and rest[0] == 'clacoto':
                if len(rest) > 1 and rest[1] != '__init__':
                    return f'clacoto.{rest[1]}'
                return 'clacoto'
            if len(rest) > 2 and rest[0] == 'hook_':
                rest = rest[1:]                    # the hooks beside their registration
            kept = _kept_namespace(rest, keep)
            return kept or (rest[0] if rest else 'clacoto')

    for index in range(len(parts) - 1):
        if parts[index] == '.clacoto' and parts[index + 1] == 'tools':
            rest = [_bare(one) for one in parts[index + 2:]]
            return _kept_namespace(rest, keep) or (rest[0] if rest else '')

    for index in range(len(parts) - 1):
        if parts[index] == 'clacoto-tools' and parts[index + 1] == 'clacoto_tools':
            rest = [_bare(one) for one in parts[index + 2:]]
            if len(rest) > 1 and rest[0] != '__init__':
                return f'clacoto_tools.{rest[0]}'
            return 'clacoto_tools'

    for spot in spots:
        try:
            rel = Path(path).resolve().relative_to(Path(spot).resolve())
        except (ValueError, OSError):
            continue
        if rel.parts:
            rest = [_bare(one) for one in rel.parts]
            return _kept_namespace(rest, keep) or rest[0]

    return ''


def _kept_namespace(rest: list, keep) -> str:
    """`pkg.sub` when `pkg/sub` is a kept subpackage path, else empty — the unfold rule."""
    if len(rest) > 1 and f'{rest[0]}/{rest[1]}' in keep:
        return f'{rest[0]}.{rest[1]}'
    return ''


def _bare(name: str) -> str:
    """A path part as a namespace name: a floor module `cct.py` counts as its `cct`."""
    return name[:-3] if name.endswith('.py') else name


def _namespace_of_ref(dotted: str, known, keep=()) -> str:
    """What namespace a dotted address names: the package part under `clacoto.`, folded.

    A `clacoto.x` address names a namespace only when `x` is a walked package or one of
    the core names of the transition — a namesake of nothing (`clacoto.unknown`) is not
    a reference. A nested address always names the core. A kept subpackage address
    (`clacoto.pkg.sub.…`) names `pkg.sub` when that namespace was walked. In the
    monorepo a `clacoto_tools.pkg.…` address names the walked `clacoto_tools.pkg`; a
    standalone tools tree folds bare names, so there the same address names the bare
    `pkg`. A bare address
    names a walked package or a core name likewise: the root `clacoto_tools.path` is the universal
    bootstrap and not a walked package, so `import clacoto_tools.path` is a universal → universal
    reference that names no namespace of its own.
    """
    parts = dotted.split('.')
    if parts[0] == 'clacoto_tools':
        if len(parts) > 1:
            # The monorepo walks the member under its dotted name, a standalone tools
            # tree under the bare one; whichever of the two was walked owns the address.
            if f'clacoto_tools.{parts[1]}' in known:
                return f'clacoto_tools.{parts[1]}'
            if parts[1] in known:
                return parts[1]
        return ''
    if parts[0] == 'clacoto':
        if len(parts) > 2 and parts[1] == 'clacoto':
            return f'clacoto.{parts[2]}'
        kept = _kept_ref(parts[1:], keep, known)
        if kept:
            return kept
        if len(parts) > 1 and (parts[1] in known or parts[1] in CODE_DEPS_CORE):
            return parts[1]
        return ''
    return _kept_ref(parts, keep, known) or (
        parts[0] if (parts[0] in known or parts[0] in CODE_DEPS_CORE) else '')


def _kept_ref(parts: list, keep, known) -> str:
    """`pkg.sub` for a kept subpackage address whose namespace was walked, else empty."""
    if len(parts) > 1 and f'{parts[0]}/{parts[1]}' in keep and f'{parts[0]}.{parts[1]}' in known:
        return f'{parts[0]}.{parts[1]}'
    return ''


def _cycles(per, edges) -> list:
    """Strongly connected groups of two namespaces and more: Tarjan, iterative."""
    graph = {}
    for edge in edges:
        graph.setdefault(edge['from'], []).append(edge['to'])

    index, low, stack, on_stack, out = {}, {}, [], set(), []

    for start in sorted(per):
        if start in index:
            continue
        work = [(start, iter(graph.get(start, ())))]
        while work:
            node, children = work[-1]
            if node not in index:
                index[node] = low[node] = len(index)
                stack.append(node)
                on_stack.add(node)

            pushed = False
            for child in children:
                if child not in index:
                    work.append((child, iter(graph.get(child, ()))))
                    pushed = True
                    break
                if child in on_stack:
                    low[node] = min(low[node], index[child])
            if pushed:
                continue

            if low[node] == index[node]:
                group = []
                while True:
                    one = stack.pop()
                    on_stack.discard(one)
                    group.append(one)
                    if one == node:
                        break
                if len(group) > 1:
                    out.append(sorted(group))
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])

    return sorted(out)


def _shown(file) -> str:
    """A path for the report: relative to the current directory when it fits."""
    try:
        return str(Path(file).resolve().relative_to(Path.cwd()))
    except ValueError:
        return str(file)


def _zero_stat() -> dict:
    return {'fan_in': 0, 'fan_out': 0, 'sites_in': 0, 'sites_out': 0}
