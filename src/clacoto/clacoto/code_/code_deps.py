"""
Who reads whom: the dependency graph between namespaces and the layer boundary.

Search: dependency graph between namespaces, dependencies between namespaces, who
imports whom, reverse dependencies of a package, import cycles, fan-in fan-out,
layer boundary check, tool to core references, cut candidates, single-use edge,
media floors rule, rule 7 cycle guard, dependencies between packages, import graph statistics,
import cycle between packages check, core import cycle floors.
Documentation: code_deps

    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps .          # graph + stats
    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps . --why tool_ code_
    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps . --users project
    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps . --layers
    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps . --domains
    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps . --floors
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
outside it (`tool_`, `project`, `code_`, `deploy_`, `cct`, `commit_`, `claude_`) and the
hooks/scripts floors. The root registry/bootstrap `clacoto_tools.path` is the universal
paths/roots bootstrap, not core: every universal tool may import it, and the core uses it
too (the one list `CODE_DEPS_CORE` shares with `docs/guide/clacoto.md` /
`docs/rule/ecosystem.md`). A reference from anywhere else into the core is a finding: `stop`
when its line is new or changed in the diff, `look` on existing debt — the same
split `code_lint` uses, and tests carry no exemption. The allowlist `code_deps_allow.txt`
covers only the extension seams that are allowed to reach in (the `usage_signals` contract).

The outward companion (`code_deps_domains`, `--domains`) guards the ecosystem rule
(`docs/rule/ecosystem.md`): a base core or universal package must not reference a **domain**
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

The module is a facade: every public name and the CLI stand here, the machinery is
split by responsibility into the sibling modules — `code_deps_graph.py` (the walk, the
reference shapes, the namespace fold, the graph queries), `code_deps_layers.py` (the
inward boundary and the stop/look diff), `code_deps_domains.py` and `code_deps_floors.py`
(the outward companions). Read this file for the contract, the sibling for the how.
"""
import argparse
import json
import os
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[4])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto.clacoto.code_.code_deps_graph import (CODE_DEPS_CONST, CODE_DEPS_CORE,
                                                  CODE_DEPS_LAZY, CODE_DEPS_MODULE,
                                                  CODE_DEPS_PROJECT_ADAPTER, CODE_DEPS_SKIP,
                                                  CODE_DEPS_STRING, _cut, _is_test, _stats,
                                                  _users, _why, _file_refs, _prose_nodes,
                                                  _shown, _walk_spots, code_deps_graph)
from clacoto.clacoto.code_.code_deps_layers import (CODE_DEPS_ALLOW_DEFAULT, CODE_DEPS_DIFF_ADDED,
                                                   CODE_DEPS_LOOK, CODE_DEPS_STOP, _allow_entry,
                                                   _allow_list, _diff_lines, _level_of,
                                                   code_deps_layers, code_deps_layers_format)
from clacoto.clacoto.code_.code_deps_domains import (code_deps_domains,
                                                    code_deps_domains_format)
from clacoto.clacoto.code_.code_deps_floors import (CODE_DEPS_MEDIA_FLOORS, code_deps_floors,
                                                    code_deps_floors_format)


def code_deps_stats(graph) -> dict:
    """Per-namespace fan-in/fan-out, the cycles, and the heaviest bases.

    Search: fan-in fan-out per namespace, import cycles SCC, most depended-on package, dependencies between packages, import graph statistics, import cycle between packages check.

    Returns:
        dict: {'per': {ns: {'fan_in', 'fan_out', 'sites_in', 'sites_out'}},
        'cycles': [[ns, …], …] — strongly connected groups bigger than one,
        'heaviest': [(ns, sites_in), …] — the bases everything else stands on.
    }
    """
    return _stats(graph)


def code_deps_cut(graph) -> list:
    """Cut candidates: edges whose single imported name sits at a single site.

    Search: edge to cut, single-use dependency, one import one line.

    Such an edge is one line of work to sever — pass the value in, move the small
    thing out. String and const edges carry no names and are never candidates:
    cutting a string is a contract change, not a line.
    """
    return _cut(graph)


def code_deps_why(graph, src, dst) -> list:
    """All sites where `src` references `dst` — the answer to "why does it import it".

    Search: sites of one dependency edge, why does package import package.
    """
    return _why(graph, src, dst)


def code_deps_users(graph, name) -> list:
    """Reverse dependencies: namespaces that reference `name`, with their sites.

    Search: who uses this package, reverse dependency list.
    """
    return _users(graph, name)


def code_deps_allow(path=None) -> list:
    """The seam allowlist: [(path glob, line glob, reason)]; a missing file is empty.

    Search: which core-boundary references are allowed seams.

    Args:
        path: explicit file; empty — `code_deps_allow.txt` next to this module.

    Lines are `path:line: reason`, `#` starts a comment — the
    `code_private_allow.txt` convention. Only extension seams belong here (the
    `usage_signals` contract); accumulated debt belongs in the report, not the file.
    """
    return _allow_list(path)


def code_deps_is_test(path) -> bool:
    """Is this file a test — `*_test.py` / `test_*.py`, `conftest.py`, or under a `tests/` dir.

    Search: is this file a test, test module predicate, exclude test sources.

    The domain boundary (`code_deps_domains`) measures **production** references: a test
    that names a domain package to exercise the classifier or the guard is not the base
    depending on an extension, so its sites are not findings. This matches the graduation
    report, which already counts only non-test modules and functions. `tests_/` (harness
    code) is not a suite dir — its part is `tests_`, not `tests`.
    """
    return _is_test(path)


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
        # The graduation report is assembled on the `code_graduation` side (the report's owner);
        # the facade delegates so `code_graduation` never imports the facade back — the seam that
        # once tied them into one strongly connected group.
        from clacoto.clacoto.code_.code_graduation import code_graduation_domains
        return code_graduation_domains(ns.root, as_json=ns.json)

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


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
