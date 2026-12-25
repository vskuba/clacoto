"""The dependency-map renderer: one picture of a folder's modules — text and JSON, with cycles, orphans and boundary crossings.

Search: dependency map renderer, import cycle report between modules, orphan module report, boundary crossing edges, dependency map text and json
Documentation: code_deps

The renderer sees the fact shape only — `code_deps_py_map`, `code_deps_php_map` and `code_deps_js_map`
produce the same keys — and never re-parses:

    {'files': N, 'paths': [file], 'langs': [...], 'modules': {name: {...}},
     'edges': [{'from': module, 'to': module, 'kind': ..., 'line': line, 'type': True}],
     'external': {name: count}, 'errors': [{'file': file, 'error': text}]}

An edge carries `'type': True` only when it is type-only (a JS/TS `import type` and the
like); every other edge omits the key. The `runtime_only` flag drops type edges from the
whole derived picture — counts, fan, cycles, orphans, crossings — so a type edge never
reads as a runtime dependency.

What the picture reports:

* **cycles** — groups of modules that import each other around (a strongly connected
  component of more than one module);
* **orphans** — parsed modules with no edge to any other parsed module (they import only
  the outside world, or nothing at all);
* **boundary crossings** — edges with exactly one end inside a boundary prefix: a
  configurable dotted prefix (`--boundary code_`, say) and the edges that step across it,
  the way "tools importing core" shows a layer line on a map.

Text and JSON answer the same question from the same facts: `code_deps_map_text` for a human,
`code_deps_map_json` for a machine; both take the boundary list and an optional label.

Two fact helpers keep the parsers from smearing: `code_deps_map_module_name` names a file as a
dotted module rooted at its folder (the same convention for every language), and
`code_deps_map_facts_merge` folds several languages' facts into one map — a mixed-language
folder is one picture, name clashes take a numeric tail and the edges follow the rename.
"""
import re
from pathlib import Path

CODE_DEPS_MAP_KINDS = ('import', 'from', 'call')
CODE_DEPS_MAP_MODULE_LIMIT = 30
CODE_DEPS_MAP_EXTERNAL_LIMIT = 8


def code_deps_map_module_name(root, path, taken: dict) -> str:
    """The dotted module name of a file rooted at `root`; a clash gets a numeric tail.

    Search: dotted module name from a file path, module naming convention rooted at a folder, module name clash suffix

    Every directory level is a package level; the extension drops, non-word characters
    become underscores, a leading digit is guarded. The convention of the map is the
    folder, not the language's import system — PHP and Python files name the same way.
    """
    parts = list(Path(path).relative_to(root).parts)
    parts[-1] = Path(parts[-1]).stem
    parts = [_code_deps_map_word(part) for part in parts]
    name, tail = '.'.join(parts), 2
    while name in taken:
        name = f'{".".join(parts)}_{tail}'
        tail += 1
    return name


def code_deps_map_facts_merge(facts_list: list) -> dict:
    """Several languages' facts into one map: modules, edges, externals and errors folded, clashes renamed.

    Search: merge dependency facts of several languages, mixed language folder dependency map, combine python and php facts

    Args:
        facts_list: fact dicts of the shape above, one per language (an empty walk —
            zero files and no errors — contributes nothing, not even its language marker).

    Returns:
        dict: the same fact shape — `files` summed, `paths` and `langs` united, modules
        deduped with a numeric tail (the edges of a renamed module follow the rename),
        edges deduped per (from, to, kind) at the smallest line, externals summed,
        errors sorted by file.
    """
    modules, edges, external, errors, paths, langs = {}, {}, {}, [], [], set()
    files = 0
    for facts in facts_list:
        if not facts.get('files') and not facts.get('errors'):
            continue
        renamed = {}
        for name, module in facts.get('modules', {}).items():
            final, tail = name, 2
            while final in modules:
                final = f'{name}_{tail}'
                tail += 1
            renamed[name] = final
            modules[final] = module
        for edge in facts.get('edges', []):
            source, target = renamed.get(edge['from'], edge['from']), renamed.get(edge['to'], edge['to'])
            is_type = bool(edge.get('type'))
            key = (source, target, edge['kind'], is_type)
            if key not in edges or edge['line'] < edges[key]['line']:
                record = {'from': source, 'to': target, 'kind': edge['kind'], 'line': edge['line']}
                if is_type:
                    record['type'] = True
                edges[key] = record
        for name, count in facts.get('external', {}).items():
            external[name] = external.get(name, 0) + count
        errors += facts.get('errors', [])
        paths += facts.get('paths', [])
        langs.update(facts.get('langs', []))
        files += facts.get('files', 0)
    for key in list(edges):
        if key[3] and (key[0], key[1], key[2], False) in edges:
            del edges[key]                              # a runtime edge supersedes its type-only twin
    return {'files': files, 'paths': sorted(set(paths)), 'langs': sorted(langs),
            'modules': {name: modules[name] for name in sorted(modules)},
            'edges': [edges[key] for key in sorted(edges)],
            'external': dict(sorted(external.items(), key=lambda item: (-item[1], item[0]))),
            'errors': sorted(errors, key=lambda e: e['file'])}


def code_deps_map_text(facts: dict, boundary=(), label: str = '', runtime_only: bool = False) -> str:
    """The folder's dependency map as text: counts, modules by fan-out, cycles, orphans, crossings, externals.

    Search: dependency map as readable text, module fan out table with cycles and orphans, boundary crossings in a text report

    Args:
        facts: the fact shape of `code_deps_py_map` (or any parser producing the same keys).
        boundary: dotted prefixes to report crossings for; empty — no crossings section.
        label: what the map is of, shown in the first line (the folder path, usually).
        runtime_only: drop type-only edges from the whole picture (the runtime dependency view).

    Returns:
        str: the map, one section after another, lines sorted for a stable diff.
    """
    summary = code_deps_map_summary(facts, boundary, runtime_only)
    view = _code_deps_map_runtime_view(facts, runtime_only)
    kinds = ' · '.join(f'{kind} {count}' for kind, count in summary['kinds'].items() if count)
    type_count = summary['type_edges']
    if runtime_only and type_count:
        tail = f' (runtime only, {type_count} type-only excluded)'
    elif type_count:
        tail = f' ({type_count} type-only)'
    else:
        tail = ''
    lines = [f'Dependency map{f" — {label}" if label else ""}: '
             f'{summary["files"]} files, {summary["modules"]} modules, {summary["edges"]} edges{tail}']
    if kinds:
        lines.append(f'  {kinds}')

    lines.append('')
    lines.append(f'Modules by fan-out (top {CODE_DEPS_MAP_MODULE_LIMIT}):')
    for name in _code_deps_map_fan_order(view):
        lines.append(f'  {name:<50} out {summary["fan_out"][name]:<3} in {summary["fan_in"][name]}')
    if summary['modules'] > CODE_DEPS_MAP_MODULE_LIMIT:
        lines.append(f'  … {summary["modules"] - CODE_DEPS_MAP_MODULE_LIMIT} more')

    lines += _code_deps_map_cycles_section(summary['cycles'])
    lines += _code_deps_map_orphans_section(summary['orphans'])
    lines += _code_deps_map_crossings_section(summary['crossings'])

    if summary['external']:
        top = ', '.join(f'{name} x{count}' for name, count in list(summary['external'].items())[:CODE_DEPS_MAP_EXTERNAL_LIMIT])
        lines += ['', f'External (top {CODE_DEPS_MAP_EXTERNAL_LIMIT}): {top}']
    if summary['errors']:
        lines += ['', f'Errors ({len(summary["errors"])}):']
        lines += [f'  {error["file"]}: {error["error"]}' for error in summary['errors']]
    return '\n'.join(lines)


def code_deps_map_json(facts: dict, boundary=(), label: str = '', runtime_only: bool = False) -> dict:
    """The folder's dependency map as a JSON-ready dict: the facts plus the derived summary.

    Search: dependency map as JSON, module edges cycles orphans crossings in one dict, machine readable dependency picture

    Args:
        facts: the fact shape of `code_deps_py_map` (or any parser producing the same keys).
        boundary: dotted prefixes to report crossings for; empty — no crossings.
        label: what the map is of, carried as `label`.
        runtime_only: drop type-only edges from the picture and from the returned `edges`.

    Returns:
        dict: `json.dumps`-able — `label`, `summary` (counts, kinds, cycles, orphans,
        crossings), plus the original `modules`, `edges`, `external` and `errors`.
    """
    summary = code_deps_map_summary(facts, boundary, runtime_only)
    return {'label': label, 'summary': summary,
            'modules': facts.get('modules', {}), 'edges': _code_deps_map_runtime_view(facts, runtime_only).get('edges', []),
            'external': facts.get('external', {}), 'errors': facts.get('errors', [])}


def code_deps_map_summary(facts: dict, boundary=(), runtime_only: bool = False) -> dict:
    """The derived picture of the facts: counts, fan in/out, cycles, orphans, crossings — the source of both renderers.

    Search: dependency map summary counts, module fan in and fan out, what a dependency map reports

    Args:
        facts: the shared fact shape.
        boundary: dotted prefixes to report crossings for.
        runtime_only: derive the picture from the runtime edges only, type-only edges dropped.
    """
    view = _code_deps_map_runtime_view(facts, runtime_only)
    edges = view.get('edges', [])
    kinds = {kind: sum(1 for edge in edges if edge['kind'] == kind) for kind in CODE_DEPS_MAP_KINDS}
    cycles = code_deps_map_cycles(view)
    orphans = code_deps_map_orphans(view)
    crossings = code_deps_map_crossings(view, boundary)
    fan_in, fan_out = _code_deps_map_fan(view)
    return {'files': facts.get('files', len(facts.get('paths', []))),
            'modules': len(facts.get('modules', {})), 'edges': len(edges), 'kinds': kinds,
            'type_edges': sum(1 for edge in facts.get('edges', []) if edge.get('type')),
            'fan_in': fan_in, 'fan_out': fan_out,
            'cycles': cycles, 'orphans': orphans, 'crossings': crossings,
            'external': facts.get('external', {}), 'errors': facts.get('errors', [])}


def code_deps_map_cycles(facts: dict) -> list:
    """The modules that import each other around: every group of more than one module on one cycle path.

    Search: import cycles in a dependency map, modules that depend on each other, circular python imports
    """
    graph = {}
    for edge in facts.get('edges', []):
        graph.setdefault(edge['from'], set()).add(edge['to'])
        graph.setdefault(edge['to'], set())

    index, low, stack, onstack = {}, {}, [], set()
    cycles, counter = [], [0]
    for root in sorted(graph):
        if root in index:
            continue
        work = [(root, iter(sorted(graph[root])))]
        index[root] = low[root] = counter[0]
        counter[0] += 1
        stack.append(root)
        onstack.add(root)
        while work:
            node, children = work[-1]
            pushed = False
            for child in children:
                if child not in index:
                    index[child] = low[child] = counter[0]
                    counter[0] += 1
                    stack.append(child)
                    onstack.add(child)
                    work.append((child, iter(sorted(graph[child]))))
                    pushed = True
                    break
                if child in onstack:
                    low[node] = min(low[node], index[child])
            if pushed:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                component = []
                while True:
                    member = stack.pop()
                    onstack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                if len(component) > 1 or node in graph.get(node, set()):
                    cycles.append(sorted(component))
    return sorted(cycles)


def code_deps_map_orphans(facts: dict) -> list:
    """The parsed modules with no edge to any other parsed module — importers only of the outside world.

    Search: orphan modules in a dependency map, unused python modules, modules with no imports between them
    """
    linked = {module for edge in facts.get('edges', []) for module in (edge['from'], edge['to'])}
    return sorted(name for name in facts.get('modules', {}) if name not in linked)


def code_deps_map_crossings(facts: dict, boundary=()) -> list:
    """The edges that step across a boundary prefix: exactly one end inside, the other outside.

    Search: boundary crossings in a dependency map, layer boundary imports, edges crossing a package line
    """
    out = []
    for prefix in boundary:
        edges = [edge for edge in facts.get('edges', [])
                 if _code_deps_map_inside(edge['from'], prefix) != _code_deps_map_inside(edge['to'], prefix)]
        out.append({'boundary': prefix, 'edges': edges})
    return out


def _code_deps_map_runtime_view(facts: dict, runtime_only: bool) -> dict:
    """The facts as the picture reads them: with `runtime_only`, the type-only edges dropped."""
    if not runtime_only:
        return facts
    return {**facts, 'edges': [edge for edge in facts.get('edges', []) if not edge.get('type')]}


def _code_deps_map_inside(name: str, prefix: str) -> bool:
    """A module stands inside a boundary prefix when it is the prefix or lives under it."""
    return name == prefix or name.startswith(prefix + '.')


def _code_deps_map_fan(facts: dict) -> tuple:
    """Fan in and fan out per module, zero for a module with no edges."""
    fan_in = {name: 0 for name in facts.get('modules', {})}
    fan_out = {name: 0 for name in facts.get('modules', {})}
    for edge in facts.get('edges', []):
        fan_out[edge['from']] = fan_out.get(edge['from'], 0) + 1
        fan_in[edge['to']] = fan_in.get(edge['to'], 0) + 1
    return fan_in, fan_out


def _code_deps_map_fan_order(facts: dict) -> list:
    """Module names by fan out down, then fan in, then name — the order of the text table."""
    fan_in, fan_out = _code_deps_map_fan(facts)
    return sorted(facts.get('modules', {}), key=lambda name: (-fan_out.get(name, 0), -fan_in.get(name, 0), name))


def _code_deps_map_cycles_section(cycles: list) -> list:
    """The cycles section: one line per group, the modules of the cycle in sorted order."""
    if not cycles:
        return ['', 'Cycles: none']
    lines = ['', f'Cycles ({len(cycles)}):']
    lines += [f'  {", ".join(cycle)}' for cycle in cycles]
    return lines


def _code_deps_map_orphans_section(orphans: list) -> list:
    """The orphans section: one line per orphan module."""
    if not orphans:
        return ['', 'Orphans: none']
    lines = ['', f'Orphans ({len(orphans)}):']
    lines += [f'  {name}' for name in orphans]
    return lines


def _code_deps_map_crossings_section(crossings: list) -> list:
    """The crossings section: one block per boundary prefix, one line per crossing edge."""
    if not crossings:
        return []
    lines = ['']
    for crossing in crossings:
        lines.append(f'Boundary "{crossing["boundary"]}" — {len(crossing["edges"])} crossings:')
        lines += [f'  {edge["from"]} -> {edge["to"]}  ({edge["kind"]})' for edge in crossing['edges']]
    return lines


def _code_deps_map_word(part: str) -> str:
    """A path part as a valid identifier word: non-word characters to underscores, a leading digit guarded."""
    word = re.sub(r'\W', '_', part)
    return f'_{word}' if word[:1].isdigit() else (word or '_')