"""
The graduation report: is a domain ready to leave the base for an extension plugin.

Search: domain graduation report, ready to extract extension, domain modules functions runs.
Documentation: code_domain

A domain incubates inside the base and graduates once it has enough tools (`docs/rule/ecosystem.md`).
This report measures each declared domain (`code_domain.CODE_DOMAINS`) against the
graduation thresholds: its modules and public functions (the inventory), its live runs in
the usage journal (`cct usage` data), the skills and hooks that travel with it, and its
edges to the rest of the base. The decisive edge is **base → domain**: it must reach zero
before the domain can move, because the base must not depend on an extension. Domain → base
edges are fine (an extension may read the base); cross-domain edges are debt to cut or
co-locate. The verdict names no extension plugin — the base names no extension.

    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_graduation .
    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_deps . --domains   # report + boundary
"""
import json
import sys
from collections import Counter
from pathlib import Path

from clacoto_tools.file_.file_walk import FILE_WALK_SKIP, file_walk
# The report reads the graph modules directly, not through the `code_deps` facade: the facade
# delegates `--domains` back here, and a report that also imported the facade would join it
# in one strongly connected group (`code_deps_domains` takes the same seam — same stance).
from clacoto.clacoto.code_.code_deps_domains import code_deps_domains, code_deps_domains_format
from clacoto.clacoto.code_.code_deps_graph import code_deps_graph, _is_test
from clacoto.clacoto.code_.code_deps_layers import CODE_DEPS_STOP
from clacoto.clacoto.code_.code_domain import (CODE_DOMAINS,
                                                CODE_DOMAIN_GRADUATION_MIN_FUNCTIONS,
                                                CODE_DOMAIN_GRADUATION_MIN_RUNS,
                                                code_domain_keep, code_domain_of_namespace,
                                                code_domain_of_where)


def code_graduation_report(root='.', events=None, inventory=None) -> list:
    """One measured row per declared domain, with a ready/not-ready verdict.

    Search: graduation readiness per domain, domain extraction candidate report.

    Args:
        root: the layer root (its `src/clacoto/` is walked); a project root works too.
        events: journal events (`tool_usage_load`); empty — loaded from the machine journal.
            Synthetic records are dropped (`tool_usage_event_live`): a probe is not usage.
        inventory: the catalog records (`tool_catalog`); empty — built from `root`.

    Returns:
        list[dict]: sorted by domain, each `{domain, packages, modules, functions, runs,
        skills, hooks, base_edges, cross_edges, out_edges, base_sites, ready, blockers}`.
        `base_edges`/`cross_edges`/`out_edges` are graph edges (`{from, to, sites, names}`);
        `ready` is True only with zero base → domain sites and both thresholds met.
    """
    from clacoto.tool_.tool_catalog import tool_catalog, tool_catalog_module_name
    # The journal readers come from the `tool_usage_journal` leaf (load + key normalizers + live
    # filter), not the `tool_usage` hub: the hub's decisions report reads this module's candidates,
    # and a report that read the hub back would close the ring (the leaf stands on the core
    # journal alone, so both directions stay one-way).
    from clacoto.tool_.tool_usage_journal import (
        tool_usage_journal_event_live as tool_usage_event_live,
        tool_usage_journal_load as tool_usage_load,
        tool_usage_journal_name_key as tool_usage_name_key,
        tool_usage_journal_short_map as tool_usage_short_map)

    root = Path(root)
    keep = code_domain_keep()
    graph = code_deps_graph(root, keep=keep)
    if inventory is None:
        inventory = tool_catalog(root)
    if events is None:
        events = tool_usage_load()
    events = [one for one in events if tool_usage_event_live(one)]

    short_map = tool_usage_short_map(
        [{'module': tool_catalog_module_name(one['where'])}
         for one in inventory if one.get('kind') == 'func'])
    runs = Counter()
    for event in events:
        if event.get('kind') != 'run':
            continue
        key = tool_usage_name_key(event.get('name', ''), short_map)
        domain = code_domain_of_namespace(_key_namespace(key, keep))
        if domain:
            runs[domain] += 1

    edges = _prod_edges(graph['edges'])
    out = []
    for domain, decl in sorted(CODE_DOMAINS.items()):
        base_edges = [edge for edge in edges
                      if code_domain_of_namespace(edge['to']) == domain
                      and not code_domain_of_namespace(edge['from'])]
        cross_edges = [edge for edge in edges
                       if code_domain_of_namespace(edge['to']) == domain
                       and code_domain_of_namespace(edge['from']) not in ('', domain)]
        out_edges = [edge for edge in edges
                     if code_domain_of_namespace(edge['from']) == domain
                     and not code_domain_of_namespace(edge['to'])]
        base_sites = sum(len(edge['sites']) for edge in base_edges)
        functions = sum(1 for one in inventory
                        if one.get('kind') == 'func'
                        and code_domain_of_where(one['where']) == domain
                        and not str(one['where']).endswith('_test.py')
                        and not str(one.get('name', '')).startswith(('_', 'test_')))
        modules = _domain_modules(root, decl['packages'])
        skills = [name for name in decl['skills'] if (root / 'skills' / name).is_dir()]
        hooks = _domain_hooks(root, decl['hooks'])
        blockers = []
        if base_sites:
            blockers.append(f'{base_sites} base -> domain site(s) must reach 0')
        if functions < CODE_DOMAIN_GRADUATION_MIN_FUNCTIONS:
            blockers.append(f'{functions}/{CODE_DOMAIN_GRADUATION_MIN_FUNCTIONS} public functions')
        if runs[domain] < CODE_DOMAIN_GRADUATION_MIN_RUNS:
            blockers.append(f'{runs[domain]}/{CODE_DOMAIN_GRADUATION_MIN_RUNS} live runs')
        out.append({'domain': domain, 'packages': list(decl['packages']),
                    'modules': modules, 'functions': functions, 'runs': runs[domain],
                    'skills': skills, 'hooks': hooks,
                    'base_edges': base_edges, 'cross_edges': cross_edges,
                    'out_edges': out_edges, 'base_sites': base_sites,
                    'ready': not blockers, 'blockers': blockers})
    return out


def code_graduation_format(report) -> str:
    """The graduation report in words: a block per domain, the verdict on the first line.

    Search: graduation report text, domain ready not ready.
    """
    out = [f'Graduation report (thresholds: >= {CODE_DOMAIN_GRADUATION_MIN_FUNCTIONS} public '
           f'functions, >= {CODE_DOMAIN_GRADUATION_MIN_RUNS} live runs, 0 base -> domain edges)', '']
    for row in report:
        verdict = 'READY — graduation candidate' if row['ready'] else 'NOT READY'
        out.append(f"{row['domain']}: {verdict}")
        out.append(f"  packages: {', '.join(row['packages'])}")
        out.append(f"  modules: {row['modules']}; public functions: {row['functions']}; "
                   f"live runs: {row['runs']}")
        out.append(f"  skills: {', '.join(row['skills']) or '—'}; "
                   f"hooks: {', '.join(row['hooks']) or '—'}")
        out.append(f"  base -> domain: {row['base_sites']} site(s)"
                   + (f' [{_edges_brief(row["base_edges"])}]' if row['base_edges'] else ''))
        out.append(f"  domain -> base: {sum(len(e['sites']) for e in row['out_edges'])} site(s); "
                   f"cross-domain: {sum(len(e['sites']) for e in row['cross_edges'])} site(s)")
        if row['blockers']:
            out.append(f"  blockers: {'; '.join(row['blockers'])}")
        out.append('')
    return '\n'.join(out).rstrip()


def code_graduation_domains(root='.', as_json: bool = False) -> int:
    """The graduation report plus the base → domain boundary — the `code_deps --domains` answer.

    Search: graduation report plus boundary, domains view assembly, report with the base -> domain gate.

    The assembly stands on the graduation side: the report is this module's, the boundary rows
    are taken from `code_deps_domains` (the module, not the facade), so the `code_deps --domains`
    branch can delegate here while this module never imports the facade back — the seam that
    once tied `code_deps` and `code_graduation` into one strongly connected group.

    Args:
        root: the layer root for both halves.
        as_json: True — one machine-readable `{'domains': …, 'boundary': …}` line instead.

    Returns:
        int: how many boundary rows are stops (`CODE_DEPS_STOP`) — the CLI's exit code, unchanged.
    """
    report = code_graduation_report(root)
    found = code_deps_domains(root)
    if as_json:
        print(json.dumps({'domains': report, 'boundary': found}, ensure_ascii=False))
    else:
        print(code_graduation_format(report))
        print()
        print(code_deps_domains_format(found))
    return sum(1 for one in found if one['level'] == CODE_DEPS_STOP)


def code_graduation_candidates(root='.') -> list:
    """One line per READY domain — the cheap candidate note for the tool-decisions report.

    Search: ready domain candidates, graduation one-liners for usage decisions.

    Returns:
        list[str]: a line per ready domain (empty when none is ready); names the domain,
        never an extension plugin. Failure-soft: any error yields an empty list.
    """
    try:
        return [f"graduation candidate: domain '{row['domain']}' is ready to leave the base "
                f"({row['functions']} public functions, {row['runs']} live runs, "
                f"0 base -> domain edges) — see `cct code_deps --domains`"
                for row in code_graduation_report(root) if row['ready']]
    except Exception:  # noqa: BLE001 — the candidate note must never knock the report down
        return []


def _prod_edges(edges) -> list:
    """Graph edges with only production sites — test-file sites dropped, empty edges removed.

    The graduation debt is production architecture: a test naming a domain to exercise the
    classifier or the guard is not a base → domain dependency (same stance as `code_deps_domains`).
    """
    out = []
    for edge in edges:
        sites = [site for site in edge['sites'] if not _is_test(site['file'])]
        if sites:
            out.append({**edge, 'sites': sites})
    return out


def _key_namespace(key: str, keep) -> str:
    """A journal module key folded to its namespace, keeping a domain subpackage unfolded."""
    parts = str(key).split('.')
    if len(parts) > 1 and f'{parts[0]}/{parts[1]}' in keep:
        return f'{parts[0]}.{parts[1]}'
    return parts[0] if parts else ''


def _domain_modules(root: Path, packages) -> int:
    """Non-test module files under the domain's package directories, counted once each."""
    seen = set()
    for pkg in packages:
        for candidate in (root / 'src' / 'clacoto' / pkg,
                          root / '.clacoto' / 'tools' / pkg, root / pkg):
            if candidate.is_dir():
                for path in file_walk(candidate, ('.py',), skip=FILE_WALK_SKIP):
                    name = path.name
                    if name == '__init__.py' or name.endswith('_test.py') or name.startswith('test_'):
                        continue
                    seen.add(str(path.resolve()))
                break
    return len(seen)


def _domain_hooks(root: Path, hooks) -> list:
    """Declared hook names that exist as a module somewhere in the root's `hooks/` and `hook_/`."""
    if not hooks:
        return []
    present = {path.stem for floor in (root / 'hooks', *root.glob('src/*/hook_')) if floor.is_dir()
               for path in file_walk(floor, ('.py',), skip=FILE_WALK_SKIP)}
    return [name for name in hooks if name in present]


def _edges_brief(edges) -> str:
    """`from -> to (n)` for a few edges — the base → domain debt in one line."""
    return '; '.join(f"{edge['from']} -> {edge['to']} ({len(edge['sites'])})"
                     for edge in edges[:6])


def _main(argv) -> int:
    """CLI: the graduation report; the code is zero (a report, not a check)."""
    import argparse
    ap = argparse.ArgumentParser(description='The domain graduation report.')
    ap.add_argument('root', nargs='?', default='.', help='layer root to walk')
    ns = ap.parse_args(argv)
    print(code_graduation_format(code_graduation_report(ns.root)))
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
