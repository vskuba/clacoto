"""
Who reads whom: the dependency graph between namespaces and the layer boundary.

Search: dependency graph between namespaces, dependencies between namespaces, who
imports whom, reverse dependencies of a package, import cycles, fan-in fan-out,
layer boundary check, tool to core references, cut candidates, single-use edge,
media floors rule, rule 7 cycle guard.

    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps .          # graph + stats
    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps . --why tool_ code_
    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps . --users project
    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps . --layers
    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps . --domains
    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps . --json

The core/tools split asks a question no existing tool answers: which package reads
which, counting not only `import` lines but the lazy ones inside functions, the
`importlib.import_module('x.y')` names and the `'clacoto.x.y'` string constants —
everything that breaks when a package moves. The walk reuses the shapes the layer
already owns: the import extraction of `code_import._file_imports` and the string
literals of `code_import_prefix` (its dotted pattern, its docstring and f-string
rules); no second parser of module references lives here.

The second half is the boundary rule of the split: **a tool must not reach into the
core**. Core is `clacoto.clacoto.*` plus the core-in-place packages that still stand
outside it (`tool_`, `project`, `code_`, `deploy_`, `cct`, `commit_`, `claude_`), the
hooks/scripts floors, and the root registry/bootstrap `clacoto_path` — all core where
they stand (the one list `CODE_DEPS_CORE` shares with `docs/clacoto.md` /
`docs/ecosystem.md`). A reference from anywhere else into the core is a finding: `stop`
when its line is new or changed in the diff, `look` when it is existing debt — the same
split `code_lint` uses, and tests carry no exemption. The allowlist `code_deps_allow.txt`
covers only the extension seams that are allowed to reach in (the `usage_signals` contract).

The outward companion (`code_deps_domains`, `--domains`) guards the ecosystem rule
(`docs/ecosystem.md`): a base core or universal package must not reference a **domain**
package (`code_domain.CODE_DOMAINS`) — `stop` on a new/changed line, `look` on existing
debt; domain → base is fine, domain → another domain is `look`. `--domains` also prints the
graduation report (`code_graduation`): per domain, its modules, public functions, journal
runs, own skills/hooks and edges to the rest of the base, with a ready/not-ready verdict.

The floors rule (owner rule 7) guards the universal packages against each other: they
depend on each other only top-down — http_ (transport) < data_ (mask) < web_ (capture) <
image_ < pdf_ < browser < tiktok < media_ (composers) — so a reference upward is a cycle
in the making (`code_deps_floors`, `--floors`).

In a consumer project (`.clacoto/tools/`) the same rule holds, with one name on the
core side: the project's package `clacoto_` (`CODE_DEPS_PROJECT_ADAPTER`) is the
project's adapter to the layer — the env registry, the services registry, the find
wrapper — so it may read the core. Every other project package is a tool: its
reference into the core is a finding, and that includes a reference into the adapter
itself (`db_` → `clacoto_` is a tool → core edge, reported like any other). The
adapter is core-side only in a project; the layer has no `clacoto_` package and
nothing changes there.

⚠ F-strings holding a module path are not resolved — the same spot where
`code_import_prefix` refuses to rewrite them; such a reference stays invisible here
too. Docstrings are prose and stay out, as they do in the codemod.
"""
import argparse
import ast
import json
import re
import subprocess
import sys
import warnings
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
    import clacoto_path  # noqa: F401,E402  — it lays the layer floors on the path itself

from clacoto.file_.file_walk import FILE_WALK_SKIP, file_walk
from clacoto.project.project import project_is_layer_dir
from clacoto.code_.code_import_prefix import (CODE_IMPORT_PREFIX_DOTTED,
                                              CODE_IMPORT_PREFIX_FILE_EXT)
from clacoto.clacoto.code_.code_domain import code_domain_keep, code_domain_of_namespace

# What stands for the core: the nested namespace `clacoto.clacoto.*` by prefix, plus the
# core-in-place packages where they stand — `tool_`, `project`, `code_`, `deploy_`, `cct`,
# `commit_`, `claude_` — the floors that are core in place (hooks/claude_hook and
# scripts/claude_plugin do not move), the root registry/bootstrap `clacoto_path`, and the
# self-documentation engine `docs_` (the About-page generator and the docs-blocks engine
# render the layer's own facts — core by nature, so their reads of core constants and
# discovery helpers are core reading core, not a tool reaching in).
# This is the one core list the nine rules state (`docs/clacoto.md`, `docs/ecosystem.md`);
# keep it in step with them. `commit_`/`claude_` are core per ecosystem.md §1;
# `clacoto_path` is the core path/registry plumbing a universal tool reaches only through
# its CLI bootstrap — all must be seen here, not folded into the universal side.
CODE_DEPS_CORE = ('tool_', 'project', 'code_', 'deploy_', 'cct', 'commit_', 'claude_',
                  'claude_hook', 'claude_plugin', 'clacoto_path', 'docs_')

# The universal media floors and their order (owner rule 7: the universal tools depend on
# each other only top-down — no cycles). Bottom → top: http_ (transport), data_ (mask),
# web_ (capture), image_, pdf_, browser, tiktok, media_ (the composers on top). An edge
# from a floor into a floor ABOVE it is a cycle in the making — `code_deps_floors` judges it.
CODE_DEPS_MEDIA_FLOORS = ('http_', 'data_', 'web_', 'image_', 'pdf_', 'browser', 'tiktok',
                          'media_')

# The consumer project's adapter to the layer: the fixed-name package in
# `.clacoto/tools/` (env registry, services registry, the find wrapper). In a project
# root it stands on the CORE side of the boundary — the project's doorway into the
# layer, so it may read the core. Every other project package is a tool, and a
# reference into the adapter is a tool → core edge too (`db_` → `clacoto_` is a
# finding). Core-side only in a project: the layer has no `clacoto_` package.
CODE_DEPS_PROJECT_ADAPTER = 'clacoto_'

# A reference into the core is a finding; the allowlist is only for the designed
# extension seams — `path:line: reason`, the `code_private_allow.txt` form.
CODE_DEPS_ALLOW_DEFAULT = 'code_deps_allow.txt'

# Import kinds the graph counts; the name says where the reference lives.
CODE_DEPS_MODULE = 'module'      # `import x` / `from x import y` at module level
CODE_DEPS_LAZY = 'lazy'          # the same inside a function body
CODE_DEPS_STRING = 'string'      # importlib.import_module / __import__ argument
CODE_DEPS_CONST = 'const'        # a `'clacoto.x.y'` constant that is not an import

CODE_DEPS_STOP = 'stop'
CODE_DEPS_LOOK = 'look'

# The diff that decides stop/look — the same hunk shape `code_lint` parses.
CODE_DEPS_DIFF_ADDED = re.compile(r'@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@')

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
        if not include_tests and code_deps_is_test(path):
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


def code_deps_stats(graph) -> dict:
    """Per-namespace fan-in/fan-out, the cycles, and the heaviest bases.

    Search: fan-in fan-out per namespace, import cycles SCC, most depended-on package.

    Returns:
        dict: {'per': {ns: {'fan_in', 'fan_out', 'sites_in', 'sites_out'}},
        'cycles': [[ns, …], …] — strongly connected groups bigger than one,
        'heaviest': [(ns, sites_in), …] — the bases everything else stands on.
    }
    """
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


def code_deps_cut(graph) -> list:
    """Cut candidates: edges whose single imported name sits at a single site.

    Search: edge to cut, single-use dependency, one import one line.

    Such an edge is one line of work to sever — pass the value in, move the small
    thing out. String and const edges carry no names and are never candidates:
    cutting a string is a contract change, not a line.
    """
    return [edge for edge in graph['edges']
            if len(edge['names']) == 1 and len(edge['sites']) == 1]


def code_deps_why(graph, src, dst) -> list:
    """All sites where `src` references `dst` — the answer to "why does it import it".

    Search: sites of one dependency edge, why does package import package.
    """
    return [one for edge in graph['edges'] if edge['from'] == src and edge['to'] == dst
            for one in edge['sites']]


def code_deps_users(graph, name) -> list:
    """Reverse dependencies: namespaces that reference `name`, with their sites.

    Search: who uses this package, reverse dependency list.
    """
    return [{'from': edge['from'], 'names': edge['names'], 'sites': edge['sites']}
            for edge in graph['edges'] if edge['to'] == name]


def code_deps_layers(root='.', base='') -> list:
    """The boundary rule in force: every reference from outside the core into the core.

    Search: layer boundary check, tool imports core, core split findings.

    Args:
        root: anything `code_deps_graph` walks — a root or a single `.py` file (the
            edit gate calls it per file of the batch).
        base: git ref to compare against for the stop/look split; empty — the working
            tree against HEAD only.

    A finding is `{'file', 'line', 'level', 'kind', 'from', 'to', 'what'}`: `stop` on
    a line that is new or changed in the diff, `look` on existing debt — the
    `code_lint` model, no exemption for tests. Covered by `code_deps_allow.txt`
    does not become a finding.

    In a consumer project the adapter `clacoto_` stands on the core side
    (`CODE_DEPS_PROJECT_ADAPTER`): it may read the core, and a tool reading it is a
    finding like any tool → core edge. In the layer the adapter name carries no
    privilege — there is no such package there.
    """
    allow = code_deps_allow()
    diffs = {}
    out = []
    adapter = _project_adapter_core(root)

    for edge in code_deps_graph(root)['edges']:
        if not _is_core(edge['to'], adapter) or _is_core(edge['from'], adapter):
            continue
        for site in edge['sites']:
            if _allowed(site['file'], site['line'], allow):
                continue
            out.append({'file': site['file'], 'line': site['line'],
                        'level': _level_of(diffs, base, site['file'], site['line']),
                        'kind': site['kind'], 'from': edge['from'], 'to': edge['to'],
                        'what': f'{site["kind"]} reference into core `{edge["to"]}`'
                                + (f' ({", ".join(edge["names"])})' if edge['names'] else '')})
    return sorted(out, key=lambda one: (str(one['file']), one['line']))


def code_deps_allow(path=None) -> list:
    """The seam allowlist: [(path glob, line glob, reason)]; a missing file is empty.

    Search: which core-boundary references are allowed seams.

    Args:
        path: explicit file; empty — `code_deps_allow.txt` next to this module.

    Lines are `path:line: reason`, `#` starts a comment — the
    `code_private_allow.txt` convention. Only extension seams belong here (the
    `usage_signals` contract); accumulated debt belongs in the report, not the file.
    """
    spot = Path(path) if path else Path(__file__).with_name(CODE_DEPS_ALLOW_DEFAULT)
    out = []
    if not spot.is_file():
        return out
    for raw in spot.read_text(encoding='utf-8', errors='replace').splitlines():
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        parts = line.split(':', 2)
        if len(parts) >= 2:
            out.append((parts[0], parts[1], parts[2].strip() if len(parts) > 2 else ''))
    return out


def code_deps_format(graph, stats=None) -> str:
    """The report in words: counts, the per-namespace table, cycles, cuts.

    Search: dependency graph report text.
    """
    stats = stats or code_deps_stats(graph)
    cuts = code_deps_cut(graph)
    out = [f"Namespaces: {len(graph['namespaces'])}. Edges: {len(graph['edges'])}. "
           f"Cycles: {len(stats['cycles'])}. Cut candidates: {len(cuts)}.", '']
    out.append(f"{'namespace':24} {'fan_in':>6} {'fan_out':>7} {'in':>4} {'out':>4}")

    for name in sorted(stats['per'], key=lambda one: (-stats['per'][one]['sites_in'], one)):
        one = stats['per'][name]
        out.append(f"{name:24} {one['fan_in']:>6} {one['fan_out']:>7} "
                   f"{one['sites_in']:>4} {one['sites_out']:>4}")

    if stats['cycles']:
        out.append('')
        out.append('Cycles: ' + '; '.join(' <-> '.join(one) for one in stats['cycles']))

    if cuts:
        out.append('')
        out.append(f'Cut candidates ({len(cuts)}), one name at one site:')
        for edge in cuts[:12]:
            site = edge['sites'][0]
            out.append(f"  {edge['from']} -> {edge['to']}: "
                       f"{', '.join(edge['names'])} at {_shown(site['file'])}:{site['line']}")
    return '\n'.join(out)


def code_deps_layers_format(found) -> str:
    """The boundary report in words; no findings — the boundary is clean.

    Search: layer boundary report text.
    """
    if not found:
        return 'No references into the core from outside it.'

    stop = sum(1 for one in found if one['level'] == CODE_DEPS_STOP)
    out = [f'{len(found)} reference(s) into the core from outside it, '
           f'of them stop {stop}.']
    for one in found[:40]:
        out.append(f"  {one['level']:5} {_shown(one['file'])}:{one['line']} "
                   f"{one['from']} -> {one['to']}: {one['what']}")
    if len(found) > 40:
        out.append(f'  … and {len(found) - 40} more')
    return '\n'.join(out)


def code_deps_domains(root='.', base='') -> list:
    """The outward boundary: a base package must not reference a domain package.

    Search: domain boundary check, base imports domain package, graduation edge debt.

    The companion of `code_deps_layers` turned outward (`docs/ecosystem.md`): the base
    (core + universal) never reads a domain package, because a domain graduates into an
    extension and the base must not depend on an extension. A reference **into** a domain
    package (`code_domain.CODE_DOMAINS`) from a base namespace is a finding — `stop` when
    its line is new or changed in the diff, `look` on existing debt. A reference from one
    domain into **another** domain is `look` (cross-domain debt, never blocks). Domain →
    base and within one domain are fine and produce nothing.

    The graph keeps the domain subpackages unfolded (`code_domain_keep()`) so an edge into
    one is seen instead of folded into the parent namespace. The seam allowlist applies as
    it does for the core boundary. Test files are excluded as sources (`code_deps_is_test`):
    the boundary measures production references, and a test naming a domain to exercise the
    classifier or the guard is not architectural debt. A finding is
    `{file, line, level, kind, from, to, what}`.
    """
    allow = code_deps_allow()
    diffs = {}
    out = []
    for edge in code_deps_graph(root, keep=code_domain_keep())['edges']:
        dst = code_domain_of_namespace(edge['to'])
        if not dst:
            continue                        # only edges into a domain package are judged
        src = code_domain_of_namespace(edge['from'])
        if src == dst:
            continue                        # within one domain — fine
        for site in edge['sites']:
            if code_deps_is_test(site['file']):
                continue                    # a test exercising the domain machinery is not debt
            if _allowed(site['file'], site['line'], allow):
                continue
            level = (CODE_DEPS_LOOK if src else
                     _level_of(diffs, base, site['file'], site['line']))
            what = (f'{site["kind"]} reference into domain `{dst}` package `{edge["to"]}`'
                    + (f' ({", ".join(edge["names"])})' if edge['names'] else ''))
            if src:
                what += f' [cross-domain from `{src}`]'
            out.append({'file': site['file'], 'line': site['line'], 'level': level,
                        'kind': site['kind'], 'from': edge['from'], 'to': edge['to'],
                        'what': what})
    return sorted(out, key=lambda one: (str(one['file']), one['line']))


def code_deps_domains_format(found) -> str:
    """The domain boundary report in words; no findings — the outward boundary is clean.

    Search: domain boundary report text, base to domain references.
    """
    if not found:
        return 'No base references into a domain package.'
    stop = sum(1 for one in found if one['level'] == CODE_DEPS_STOP)
    out = [f'{len(found)} base -> domain reference(s), of them stop {stop}.']
    for one in found[:40]:
        out.append(f"  {one['level']:5} {_shown(one['file'])}:{one['line']} "
                   f"{one['from']} -> {one['to']}: {one['what']}")
    if len(found) > 40:
        out.append(f'  … and {len(found) - 40} more')
    return '\n'.join(out)


def code_deps_floors(root='.', base='') -> list:
    """The media floors rule: a universal package must not reference one ABOVE it.

    Search: media floors rule, upward edge between universal packages, rule 7 cycle guard.

    Owner rule 7: the universal tools depend on each other only top-down (floors), no
    cycles. The order bottom → top is `CODE_DEPS_MEDIA_FLOORS`: http_ (transport) < data_
    (mask) < web_ (capture) < image_ < pdf_ < browser < tiktok < media_ (composers). An
    edge from a floor into a floor above it is a finding — `stop` when its line is new or
    changed in the diff, `look` on existing debt. Edges into or out of a package that is
    not a floor are not judged (the rule is between the universal packages only), and the
    composers in media_ read every floor downward. Test files are excluded as sources, as
    in the other boundary checks. A finding is `{file, line, level, kind, from, to, what}`.
    """
    floors = {name: order for order, name in enumerate(CODE_DEPS_MEDIA_FLOORS)}
    allow = code_deps_allow()
    diffs = {}
    out = []
    for edge in code_deps_graph(root)['edges']:
        src, dst = floors.get(edge['from']), floors.get(edge['to'])
        if src is None or dst is None or src >= dst:
            continue                        # only a floor -> a floor above it is judged
        for site in edge['sites']:
            if code_deps_is_test(site['file']):
                continue                    # a test exercising the floors is not debt
            if _allowed(site['file'], site['line'], allow):
                continue
            level = _level_of(diffs, base, site['file'], site['line'])
            what = (f'{site["kind"]} reference upward from floor `{edge["from"]}` '
                    f'to floor `{edge["to"]}`'
                    + (f' ({", ".join(edge["names"])})' if edge['names'] else ''))
            out.append({'file': site['file'], 'line': site['line'], 'level': level,
                        'kind': site['kind'], 'from': edge['from'], 'to': edge['to'],
                        'what': what})
    return sorted(out, key=lambda one: (str(one['file']), one['line']))


def code_deps_floors_format(found) -> str:
    """The floors report in words; no findings — the floors hold no upward edges.

    Search: media floors report text, upward edges between universal packages.
    """
    if not found:
        return 'No upward edges between the universal media floors.'
    stop = sum(1 for one in found if one['level'] == CODE_DEPS_STOP)
    out = [f'{len(found)} floor -> floor upward reference(s), of them stop {stop}.']
    for one in found[:40]:
        out.append(f"  {one['level']:5} {_shown(one['file'])}:{one['line']} "
                   f"{one['from']} -> {one['to']}: {one['what']}")
    if len(found) > 40:
        out.append(f'  … and {len(found) - 40} more')
    return '\n'.join(out)


def code_deps_is_test(path) -> bool:
    """Is this file a test — `*_test.py` / `test_*.py`, `conftest.py`, or under a `tests/` dir.

    Search: is this file a test, test module predicate, exclude test sources.

    The domain boundary (`code_deps_domains`) measures **production** references: a test
    that names a domain package to exercise the classifier or the guard is not the base
    depending on an extension, so its sites are not findings. This matches the graduation
    report, which already counts only non-test modules and functions. `tests_/` (harness
    code) is not a suite dir — its part is `tests_`, not `tests`.
    """
    path = Path(path)
    if path.name == 'conftest.py':
        return True
    if path.stem.endswith('_test') or path.name.startswith('test_'):
        return True
    return any(part == 'tests' for part in path.parts)


def _main(argv) -> int:
    """CLI: the graph, a query, or the boundary check; the code — the blocking count."""
    ap = argparse.ArgumentParser(
        description='The dependency graph between namespaces and the layer boundary.')
    ap.add_argument('root', nargs='?', default='.', help='root to walk')
    ap.add_argument('--why', nargs=2, metavar=('A', 'B'),
                    help='all sites where namespace A references namespace B')
    ap.add_argument('--users', metavar='X', help='who references namespace X')
    ap.add_argument('--layers', action='store_true',
                    help='the boundary: references from outside the core into it')
    ap.add_argument('--domains', action='store_true',
                    help='the graduation report per domain plus the base -> domain boundary')
    ap.add_argument('--floors', action='store_true',
                    help='the media floors rule: no upward edges between universal packages')
    ap.add_argument('--json', action='store_true', help='machine-readable output')
    ap.add_argument('--no-hooks', action='store_true', help='skip the hooks/scripts floors')
    ap.add_argument('--prod', action='store_true',
                    help='the production package graph: test files are not sources of edges '
                         '(the cycle/SCC verdict for the core floors); default keeps them')
    ns = ap.parse_args(argv)

    if ns.layers:
        found = code_deps_layers(ns.root)
        print(code_deps_layers_format(found))
        return sum(1 for one in found if one['level'] == CODE_DEPS_STOP)

    if ns.domains:
        from clacoto.clacoto.code_.code_graduation import (code_graduation_report,
                                                           code_graduation_format)
        report = code_graduation_report(ns.root)
        found = code_deps_domains(ns.root)
        if ns.json:
            print(json.dumps({'domains': report, 'boundary': found}, ensure_ascii=False))
        else:
            print(code_graduation_format(report))
            print()
            print(code_deps_domains_format(found))
        return sum(1 for one in found if one['level'] == CODE_DEPS_STOP)

    if ns.floors:
        found = code_deps_floors(ns.root)
        print(code_deps_floors_format(found))
        return sum(1 for one in found if one['level'] == CODE_DEPS_STOP)

    graph = code_deps_graph(ns.root, hooks=not ns.no_hooks, include_tests=not ns.prod)

    if ns.why:
        sites = code_deps_why(graph, *ns.why)
        if ns.json:
            print(json.dumps(sites, ensure_ascii=False))
        else:
            print(f'{len(sites)} site(s) of {ns.why[0]} -> {ns.why[1]}:')
            for site in sorted(sites, key=lambda one: (str(one['file']), one['line'])):
                print(f"  {site['kind']:7} {_shown(site['file'])}:{site['line']}")
        return 0

    if ns.users:
        users = code_deps_users(graph, ns.users)
        if ns.json:
            print(json.dumps(users, ensure_ascii=False))
        else:
            print(f'{len(users)} namespace(s) reference {ns.users}:')
            for one in users:
                names = f" ({', '.join(one['names'][:6])})" if one['names'] else ''
                print(f"  {one['from']:24} {len(one['sites'])} site(s){names}")
        return 0

    if ns.json:
        print(json.dumps({'graph': graph, 'stats': code_deps_stats(graph)},
                         ensure_ascii=False))
        return 0

    print(code_deps_format(graph))
    return 0


def _walk_spots(root, hooks) -> list:
    """Where to walk: the layer's `src/clacoto`, the project's `.clacoto/tools`, or the root."""
    base = Path(root)
    if base.is_file():
        return [base]

    for candidate in (base / 'src' / 'clacoto', base / '.clacoto' / 'tools'):
        if candidate.is_dir():
            spots = [candidate]
            break
    else:
        spots = [base]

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
    `clacoto.pkg`, a project's `.clacoto/tools/pkg/…` → `pkg`, `hooks/claude_hook/…`
    → `claude_hook`, a walked directory → its first child part. The fold matches
    `tool_catalog_namespace`. The tools floor is read by place so a single project
    file (the edit gate's per-file call) names its package too, not an empty owner.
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
            kept = _kept_namespace(rest, keep)
            return kept or (rest[0] if rest else 'clacoto')

    for index in range(len(parts) - 1):
        if parts[index] == '.clacoto' and parts[index + 1] == 'tools':
            rest = [_bare(one) for one in parts[index + 2:]]
            return _kept_namespace(rest, keep) or (rest[0] if rest else '')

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
    (`clacoto.pkg.sub.…`) names `pkg.sub` when that namespace was walked. A bare address
    names a walked package or a core name likewise: the root `clacoto_path` is core but
    is not a walked package, so `import clacoto_path` (the universal tools' CLI bootstrap)
    must still resolve to the core, not vanish.
    """
    parts = dotted.split('.')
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


def _project_adapter_core(root) -> bool:
    """Whether the walked tree is a consumer project, where the adapter stands in the core.

    The layer is `src/clacoto/`; a consumer project's own code is `.clacoto/tools/`
    (the same floors `_walk_spots` takes). A single file is judged by its path. Only
    in a project does `clacoto_` — the project's adapter to the layer — stand on the
    core side; the layer has no such package and keeps the rule unchanged.
    """
    base = Path(root)
    if base.is_file():
        parts = str(base).replace('\\', '/').split('/')
        return any(parts[i] == '.clacoto' and parts[i + 1] == 'tools'
                   for i in range(len(parts) - 1))
    if (base / 'src' / 'clacoto').is_dir():
        return False
    return (base / '.clacoto' / 'tools').is_dir()


def _is_core(ns: str, adapter: bool = False) -> bool:
    """Core by the split rule: the nested namespace, the old core names, the floors.

    `adapter` — the walked tree is a consumer project, so the project's adapter
    `clacoto_` stands on the core side too (`CODE_DEPS_PROJECT_ADAPTER`).
    """
    return (ns == 'clacoto' or ns.startswith('clacoto.') or ns in CODE_DEPS_CORE
            or (adapter and ns == CODE_DEPS_PROJECT_ADAPTER))


def _allow_entry(file, line, allow):
    """The allowlist entry covering `path:line` (`*` covers a whole file), or None."""
    import fnmatch
    text = str(file).replace('\\', '/')
    for entry in allow:
        if fnmatch.fnmatch(text, entry[0]) and fnmatch.fnmatch(str(line), entry[1]):
            return entry
    return None


def _allowed(file, line, allow) -> bool:
    """Whether `path:line` stands in the seam allowlist (`*` covers a whole file)."""
    return _allow_entry(file, line, allow) is not None


def _level_of(diffs, base, file, line) -> str:
    """`stop` on a line new or changed in the diff, `look` on existing debt.

    The diff of each repository touched is taken once and cached in `diffs`; outside
    a repository there is no history to compare — everything counts as fresh.
    """
    spot = str(Path(file).parent)
    if f'top:{spot}' not in diffs:
        try:
            got = subprocess.run(['git', '-C', spot, 'rev-parse', '--show-toplevel'],
                                 capture_output=True, text=True, check=True)
            diffs[f'top:{spot}'] = got.stdout.strip()
        except (subprocess.CalledProcessError, OSError):
            diffs[f'top:{spot}'] = ''
        if diffs[f'top:{spot}'] and diffs[f'top:{spot}'] not in diffs:
            diffs[diffs[f'top:{spot}']] = _diff_lines(base, Path(diffs[f'top:{spot}']))

    top = diffs[f'top:{spot}']
    if not top:
        return CODE_DEPS_STOP                       # no history to compare — all fresh

    info = diffs[top].get(str(Path(file).resolve()))
    if info is None:
        return CODE_DEPS_LOOK
    if info['new']:
        return CODE_DEPS_STOP
    return CODE_DEPS_STOP if any(one[0] <= line <= one[1] for one in info['ranges']) \
        else CODE_DEPS_LOOK


def _diff_lines(base: str, top: Path) -> dict:
    """Added line ranges per file against HEAD (and `base`) — the `code_lint` trio."""
    out = {}
    calls = [['diff', '-U0', 'HEAD'], ['diff', '-U0', '--cached']]
    if base:
        calls.insert(0, ['diff', '-U0', f'{base}...HEAD'])

    for args in calls:
        run = subprocess.run(['git', '-C', str(top), *args],
                             capture_output=True, text=True, check=False)
        if run.returncode == 0:
            _parse_diff(run.stdout, top, out)

    run = subprocess.run(['git', '-C', str(top), 'ls-files', '--others',
                          '--exclude-standard'],
                         capture_output=True, text=True, check=False)
    if run.returncode == 0:
        for one in run.stdout.splitlines():
            if one.strip():
                out[str((top / one).resolve())] = {'new': True, 'ranges': []}
    return out


def _parse_diff(text: str, top: Path, out: dict) -> None:
    """The `+`-side ranges of a `-U0` diff, folded per file."""
    current = None
    for line in text.splitlines():
        if line.startswith('+++ b/'):
            current = str((top / line[6:]).resolve())
            out.setdefault(current, {'new': False, 'ranges': []})
        elif line.startswith('--- /dev/null'):
            if current is not None:
                out[current] = {'new': True, 'ranges': []}
        elif line.startswith('+++ ') or line.startswith('diff --git '):
            current = None
        elif line.startswith('@@') and current is not None:
            got = CODE_DEPS_DIFF_ADDED.match(line)
            if got:
                start = int(got[1])
                count = int(got[2] or 1)
                if count:
                    out[current]['ranges'].append((start, start + count - 1))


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


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
