"""
Rendering the schema model to Mermaid: three views of one model and an HTML page with findings.

| view | function | what is shown |
|-----|---------|-----------|
| data | `code_map_render_data` | who writes the key → key → who reads: data passing between scenarios |
| overview | `code_map_render_overview` | scenario → external systems, storage, queue; scenarios with findings are highlighted |
| scenario | `code_map_render_flow` | action ribbon of one entry: conditions as `opt` blocks, findings in red |

Mermaid is text; the browser renders it (artifact, `code_map_render_page` page) or
`web_shot`. Labels are cleaned of characters that break Mermaid parsing (`"`, `#`, `;`, `<>`).
"""
import html
import json
import re
from collections import Counter, OrderedDict
from pathlib import Path

from clacoto.code_.map.code_map_render_tree import (CODE_MAP_RENDER_TREE_CSS, CODE_MAP_RENDER_TREE_JS,
                                             CODE_MAP_RENDER_TREE_SHAPES,
                                             code_map_render_tree_html, code_map_render_tree_index,
                                             code_map_render_tree_icon, code_map_render_tree_legend)

# How many steps in one scenario ribbon: longer is unreadable, the tail is folded.
CODE_MAP_RENDER_STEPS = 40
# Length of the condition label in an `opt` block.
CODE_MAP_RENDER_COND = 60
# How many key names to show in one node of the file schema (the rest as "+N").
CODE_MAP_RENDER_KEYS = 6
# Slot for the view icon at the start of a block label (the page replaces "■" with an SVG icon).
CODE_MAP_RENDER_ICON_SLOT = '■■\u00a0\u00a0'
# How many steps in a function lane on the file schema.
CODE_MAP_RENDER_LANE = 18
# Steps in a function flowchart, methods in a class, file functions in the call graph.
CODE_MAP_RENDER_FLOW = 60
CODE_MAP_RENDER_MEMBERS = 14
# More classes — only linked ones on the diagram, the rest as a note.
CODE_MAP_RENDER_CLASSES = 8
# Condition length in a flowchart diamond: longer and the diamond inflates to half a page.
CODE_MAP_RENDER_DIAMOND = 120
CODE_MAP_RENDER_GRAPH = 30
CODE_MAP_RENDER_MERMAID ='https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/mermaid.min.js'
_CLASSES = ('  classDef crit fill:#fdecec,stroke:#c62828,color:#5c0f0f,stroke-width:2px\n'
            '  classDef warn fill:#fff4e0,stroke:#b26a00,color:#4a2c00,stroke-width:2px\n'
            '  classDef data fill:#e8f0fc,stroke:#1f5fbf,color:#0d2a55,stroke-width:1.5px\n'
            '  classDef ext fill:#eef7ee,stroke:#2e7d32,color:#123d14\n')
# File and folder schemas are more compact than the general ones: smaller font and padding, otherwise at natural
# size the `ApiManager.php` lane runs off the edge, and squeezed to the card it is unreadable.
_COMPACT = ('%%{init: {"themeVariables": {"fontSize": "13px"}, '
            '"flowchart": {"nodeSpacing": 18, "rankSpacing": 7, "padding": 6, "wrappingWidth": 320, '
            '"subGraphTitleMargin": {"top": 2, "bottom": 2}}}}%%')
# Function schema — with "yes/no" branches: blocks need vertical air (03.12 request).
_FLOW = _COMPACT.replace('"rankSpacing": 7', '"rankSpacing": 14')
_LOGIC_CLASSES = ('  classDef other fill:#f1f1f1,stroke:#9aa0a6,color:#333,stroke-dasharray:4 3\n'
                  '  classDef entry fill:#e8f0fc,stroke:#1f5fbf,color:#0d2a55,stroke-width:2px\n'
                  '  classDef fn fill:#f6f7f9,stroke:#5a6573,color:#17202b\n'
                  '  classDef cond fill:#fff8e1,stroke:#9a6700,color:#3d2a00\n'
                  '  classDef hotcrit fill:#fdecec,stroke:#c62828,stroke-width:3px\n'
                  '  classDef hotwarn fill:#fff4e0,stroke:#b26a00,stroke-width:3px\n'
                  '  classDef hotminor stroke:#6b6f00,stroke-width:2.5px\n')


def code_map_render_data(model: dict) -> str:
    """Data passing: writers → key → readers. Empty — scenarios pass nothing."""
    keys = model.get('keys') or {}
    if not keys:
        return ''
    labels = {scenario['id']: scenario['label'] for scenario in model['scenarios']}
    ids = _Ids()
    lines = ['flowchart LR']
    for key, refs in keys.items():
        node = ids.get('k', key)
        lines.append(f'  {node}{_code_map_render_shape(_clean(key), "read")}')
        for writer in OrderedDict.fromkeys(ref['scenario'] for ref in refs['write']):
            lines.append(f'  {ids.get("w", writer)}["▶\u00a0{_clean(labels.get(writer, writer))}"] --> {node}')
        for reader in OrderedDict.fromkeys(ref['scenario'] for ref in refs['read']):
            arrow = '-. "unvalidated" .->' if not all(r['safe'] for r in refs['read'] if r['scenario'] == reader) \
                else '-.->'
            lines.append(f'  {node} {arrow} {ids.get("r", reader)}["▶\u00a0{_clean(labels.get(reader, reader))}"]')
    return '\n'.join(lines) + '\n' + _CLASSES


def code_map_render_overview(model: dict, findings: list) -> str:
    """Scenarios and the external systems they talk to; the finding level is the scenario color."""
    worst = {}
    for item in findings:
        if item['scenario'] and item['level'] in ('crit', 'warn'):
            worst.setdefault(item['scenario'], item['level'])
    ids = _Ids()
    lines = ['flowchart LR']
    for scenario in model['scenarios']:
        node = ids.get('s', scenario['id'])
        level = worst.get(scenario['label'])
        lines.append(f'  {node}["▶\u00a0{_clean(scenario["label"])}"]' + (f':::{level}' if level else ''))
        targets = Counter()
        for step in scenario['steps']:
            if step['kind'] == 'external':
                targets[('x', step.get('url') or step['label'], step['label'])] += 1
            elif step['kind'] in ('db', 'queue'):
                targets[(step['kind'], step['kind'], 'storage' if step['kind'] == 'db' else 'queue')] += 1
        for (kind, key, label), count in targets.items():
            target = ids.get(kind, key)
            edge = f'-- "×{count}" -->' if count > 1 else '-->'
            lines.append(f'  {node} {edge} {target}{_code_map_render_shape(_clean(label), kind if kind != "x" else "ext")}')
    return '\n'.join(lines) + '\n' + _CLASSES


def code_map_render_flow(scenario: dict, findings: list, shared: dict, root: str = '', meta: list = None) -> str:
    """Ribbon of one scenario: entry, data, external system; conditions as `opt`, findings in red.

    Args:
        meta: list where the explanation of each message is appended in ribbon order
            (the page attaches it to arrow labels: n-th label — n-th entry).
    """
    marked = {(item['file'], item['line']): item for item in findings}
    lines = ['sequenceDiagram', f'  participant S as ▶\u00a0{_clean(scenario["label"], 40)}',
             '  participant D as Data and storage', '  participant X as External system']
    opened, last, count = [], None, 0
    for step in scenario['steps']:
        row = _code_map_render_step(step, shared)
        if not row:
            continue
        conds = [_clean(cond, CODE_MAP_RENDER_COND) for cond in step['conds']]
        if (row, tuple(conds)) == last:
            continue
        last = (row, tuple(conds))
        common = 0
        while common < min(len(opened), len(conds)) and opened[common] == conds[common]:
            common += 1
        lines += ['  ' + '  ' * index + 'end' for index in reversed(range(common, len(opened)))]
        opened = opened[:common]
        for cond in conds[common:]:
            lines.append('  ' + '  ' * len(opened) + f'opt {cond}')
            opened.append(cond)
        pad = '  ' + '  ' * len(opened)
        if meta is not None:
            meta.append(_meta(step['label'], step['kind'] if step['kind'] != 'key' else step.get('op', 'read'),
                              _rel(step['file'], root), step['line'],
                              [f"in function {step['via'].split('::')[-1]}()"]
                              + [f'when: {_clean(cond, 120)}' for cond in step['conds']]))
        finding = marked.get((step['file'], step['line']))
        if finding and finding['level'] in ('crit', 'warn'):
            color = '198,40,40' if finding['level'] == 'crit' else '178,106,0'
            lines += [f'{pad}rect rgba({color},0.14)', f'{pad}  {row}',
                      f'{pad}  Note over S: {_clean(finding["text"], 70)}', f'{pad}end']
        else:
            lines.append(pad + row)
        count += 1
        if count >= CODE_MAP_RENDER_STEPS:
            lines.append(pad + 'Note over S,X: … further steps folded')
            break
    lines += ['  ' + '  ' * index + 'end' for index in reversed(range(len(opened)))]
    return '\n'.join(lines) + '\n'


def code_map_render_file(model: dict, path: str, root: str = '', meta: dict = None, only: str = '') -> str:
    """Logic of one file: each function is a lane of its steps in execution order.

    Lane: what it reads → whom it calls → where it goes → what it writes → what it throws. No crossing arrows
    between functions: a call to an own function is a "→ name()" step, not a line across the whole sheet
    (the 02.12 variant "functions as nodes, calls as arrows" gave a tangle on `ApiManager.php`).
    A step under a condition has a dashed frame; the entry (▶) comes first.

    Args:
        path: file relative to `root` (as in the tree).
        meta: dict where node explanations are put {node id: `_meta` entry}.
        only: function id — only its lane (logic of one function in the middle column of the block).

    Returns:
        Mermaid `flowchart TB`; empty — no functions in the file.
    """
    meta = {} if meta is None else meta
    funcs = [func for func in model.get('funcs') or [] if _rel(func['file'], root) == path
             and (not only or func['id'] == only)]
    if not funcs:
        return ''
    by_id = {func['id']: func for func in model.get('funcs') or []}
    busy = sorted((func for func in funcs if func['acts']), key=lambda func: (not func['entry'], func['line']))
    ids, lines, styles, previous = _Ids(), [_COMPACT, 'flowchart TB'], [], ''
    for func in busy:
        plain = (model.get('plain') or {}).get('funcs', {}).get(func['id'])
        steps = (_code_map_render_plain_steps(plain) if plain
                 else _code_map_render_steps(func, by_id, path, root))[:CODE_MAP_RENDER_LANE]
        # One function (middle column of the block, it is narrow) — steps top to bottom in a single column.
        # Function steps in a top-to-bottom column, functions one under another: the page scrolls only
        # vertically, the schema does not drift sideways (03.12 request).
        rows = [steps]
        for number, row in enumerate(rows):
            lane = ids.get('lane', f'{func["id"]}#{number}')
            title = f'function\u00a0{_clean(func["name"])}()' if not number else '…'
            meta[lane] = _code_map_render_func_meta(func, by_id, root, plain)
            lines += [f'  subgraph {lane}["{title}"]', '    direction TB']
            chain = []
            for step in row:
                node = ids.get('s', f'{func["id"]}#{number}#{len(chain)}')
                lines.append(f'    {node}{_code_map_render_shape(step["text"], step["kind"])}')
                meta[node] = _code_map_render_step_meta(step, func, path)
                styles += _code_map_render_mark(node, step, path, model.get('marks'), meta[node], row)
                if step['cond']:
                    styles.append(f'  style {node} stroke-dasharray:5 3')
                chain.append(node)
            if len(chain) > 1:
                lines.append('    ' + ' --> '.join(chain))
            lines.append('  end')
            # ⚠ Lanes are linked only invisibly and only as subgraphs: a node→node arrow across
            # a subgraph boundary cancels its `direction`.
            if previous:
                lines.append(f'  {previous} ~~~ {lane}')
            previous = lane
    # Functions without logic (constructors, empty getters) are not drawn: they take space, no meaning.
    return '\n'.join(lines + styles) + '\n' + _CLASSES + _LOGIC_CLASSES


def code_map_render_dir_blocks(model: dict, prefix: str, root: str = '', meta: dict = None) -> str:
    """Folder as blocks of its parts: files and subfolders with a short summary, links as "calls" arrows.

    Not a retelling of file steps (visible on the files) but the folder composition: what lies in it, what
    each part does and how parts are linked. Unlinked parts form a three-column grid, not a single row.

    Returns:
        Mermaid `flowchart LR`; empty — no functions in the folder.
    """
    meta = {} if meta is None else meta
    plain = model.get('plain') or {}
    funcs = model.get('funcs') or []
    by_id = {func['id']: func for func in funcs}
    children = OrderedDict()
    for func in funcs:
        rel = _rel(func['file'], root)
        child = _code_map_render_child(rel, prefix)
        if child:
            children.setdefault(child, set()).add(rel)
    if not children:
        return ''
    ids, edges = _Ids(), Counter()
    for func in funcs:
        source = _code_map_render_child(_rel(func['file'], root), prefix)
        for act in func['acts']:
            target = by_id.get(act.get('target') or '') if act['kind'] == 'call' else None
            other = _code_map_render_child(_rel(target['file'], root), prefix) if target else ''
            if source and other and other != source:
                edges[(source, other)] += 1
    # Left to right: callers in a column on the left, callees to the right; this way six entries calling
    # one folder do not stretch into a row across the whole sheet (02.12: the Payco root shrank to unreadable).
    lines = [_COMPACT, 'flowchart LR']
    for child, files in children.items():
        node = ids.get('c', child)
        folder = child.endswith('/')
        path = f'{prefix}/{child}'.lstrip('/').rstrip('/')
        about = (plain.get('dirs') or {}).get(path) if folder else (plain.get('files') or {}).get(path)
        short = _code_map_render_short(about or '')
        label = f'{"▣" if folder else "▤"} {_clean(child, 50)}' + (f'<br/>{_clean(short, 1000)}' if short else '')
        lines.append(f'  {node}{"[[" if folder else "("}"{label}"{"]]" if folder else ")"}:::{"entry" if folder else "fn"}')
        rows = [about] if about else []
        if folder:
            rows.append(f'files inside: {len(files)}')
        meta[node] = _meta(child, 'dir' if folder else 'file', '' if folder else path, 0, rows,
                           file='' if folder else path)
        if folder:
            meta[node]['dir'] = path
        elif about:
            meta[node]['model'] = True
    for (source, target), count in edges.items():
        label = f'-- "calls ×{count}" -->' if count > 1 else '-- "calls" -->'
        lines.append(f'  {ids.get("c", source)} {label} {ids.get("c", target)}')
    linked = {name for pair in edges for name in pair}
    quiet = [ids.get('c', child) for child in children if child not in linked]
    # Unlinked parts in rows of three under each other: an invisible link puts row neighbours side by side.
    for start in range(0, len(quiet), 3):
        chunk = quiet[start:start + 3]
        if len(chunk) > 1:
            lines.append('  ' + ' ~~~ '.join(chunk))
    return '\n'.join(lines) + '\n' + _CLASSES + _LOGIC_CLASSES


def code_map_render_flowchart(func: dict, by_id: dict, root: str = '', meta: dict = None, plain: dict = None,
                              marks: dict = None) -> str:
    """Flowchart of one function: steps in order, conditions as diamonds with "yes" / "no" branches.

    Built from step conditions (`conds`): a condition appears — diamond and "yes" branch; it ends —
    the "no" branch from the diamond goes to the next step after the block. An exception cuts the branch.

    Returns:
        Mermaid `flowchart TB`; empty — the function has no steps.
    """
    meta = {} if meta is None else meta
    path = _rel(func['file'], root)
    # A plain-language summary exists — the flowchart is built from it: steps and conditions in words, no code names.
    steps = (_code_map_render_plain_steps(plain) if plain
             else _code_map_render_steps(func, by_id, path, root, helpers=True))[:CODE_MAP_RENDER_FLOW]
    # Function name as the frame title in the top-left corner (like lanes), not a "start" oval on top.
    ids, lines = _Ids(), [_FLOW, 'flowchart TB', f'  subgraph fn["function\u00a0{_clean(func["name"])}()"]', '    direction TB']
    meta['st'] = meta['fn'] = _code_map_render_func_meta(func, by_id, root, plain)
    stack, tails = [], []
    for index, step in enumerate(steps):
        # A check with a condition is one diamond ("identifier not found?"), not a diamond followed by another
        # diamond "checks presence…" (that is how it was drawn on 02.12).
        if step['kind'] == 'cond' and step['conds']:
            while stack:
                tails.append((stack.pop()[1], 'no'))
            decision = ids.get('d', f'{index}|check')
            lines.append(f'  {decision}{{{{"{CODE_MAP_RENDER_ICON_SLOT}{_clean(step["conds"][0], CODE_MAP_RENDER_DIAMOND)}?"}}}}:::cond')
            meta[decision] = _code_map_render_step_meta(step, func, path)
            lines += _code_map_render_mark(decision, step, path, marks, meta[decision], steps)
            lines += _code_map_render_edges(tails, decision)
            tails = [(decision, '')]
            continue
        conds = [_clean(cond, CODE_MAP_RENDER_DIAMOND) for cond in step['conds']]
        common = 0
        while common < min(len(stack), len(conds)) and stack[common][0] == conds[common]:
            common += 1
        while len(stack) > common:
            tails.append((stack.pop()[1], 'no'))
        for cond in conds[common:]:
            decision = ids.get('d', f'{index}|{cond}')
            lines.append(f'  {decision}{{{{"{CODE_MAP_RENDER_ICON_SLOT}{cond}?"}}}}:::cond')
            full = step['conds'][len(stack)] if len(stack) < len(step['conds']) else cond
            meta[decision] = _meta(_clean(full, 300), 'cond', path, step['line'], ['yes — follow the "yes" arrow', 'no — skip the branch'])
            lines += _code_map_render_edges(tails, decision)
            tails = [(decision, 'yes')]
            stack.append((cond, decision))
        node = ids.get('s', str(index))
        lines.append(f'  {node}{_code_map_render_shape(step["text"], step["kind"])}')
        meta[node] = _code_map_render_step_meta(step, func, path)
        lines += _code_map_render_mark(node, step, path, marks, meta[node], steps)
        lines += _code_map_render_edges(tails, node)
        tails = [] if step['kind'] == 'throw' else [(node, '')]
    while stack:
        tails.append((stack.pop()[1], 'no'))
    # "End" only as a merge point of branches that bypass the last step; a single arrow from the last
    # step (usually "returns …") — the function ends anyway, the block is redundant (03.12).
    if len(tails) > 1 or any(label for _, label in tails):
        lines.append('  en(["end"]):::fn')
        meta['en'] = _meta('end of function', 'fn', path, func['line'], ['returns to the caller'])
        lines += _code_map_render_edges(tails, 'en')
    lines.append('  end')
    return '\n'.join(lines) + '\n' + _CLASSES + _LOGIC_CLASSES


def code_map_render_classes(funcs: list, by_id: dict, root: str = '', meta: dict = None) -> str:
    """Class diagram of the selection: classes with methods (+ public, − private) and who calls whom.

    Functions without a class (Python module, JS) — a pseudo-class named after the file with a "module" tag.

    Returns:
        Mermaid `classDiagram`; empty — no functions.
    """
    meta = {} if meta is None else meta
    if not funcs:
        return ''
    ids, groups = _Ids(), OrderedDict()
    for func in funcs:
        groups.setdefault((_rel(func['file'], root), func['cls']), []).append(func)
    # Many classes — only linked ones (someone calls them or they call someone): unlinked ones line up in one row
    # and drag the sheet sideways (02.12: 30 Payco classes — three visible, the rest off the edge). They go into a note.
    quiet = []
    if len(groups) > CODE_MAP_RENDER_CLASSES:
        linked = _code_map_render_linked(groups, by_id, root)
        quiet = [key for key in groups if key not in linked]
        groups = OrderedDict((key, members) for key, members in groups.items() if key in linked)
    lines = ['classDiagram']
    if quiet:
        names = ', '.join(cls or Path(rel).stem for rel, cls in quiet[:6]) + (f' +{len(quiet) - 6}' if len(quiet) > 6 else '')
        lines.append(f'  note "another {len(quiet)} unlinked: {_clean(names, 140)}"')
    calls = Counter()
    for (rel, cls), members in groups.items():
        node = ids.get('C', f'{rel}|{cls}')
        name = cls or Path(rel).stem
        lines.append(f'  class {node}["{_clean(name, 60)}"] {{')
        if not cls:
            lines.append('    <<module>>')
        elif members[0].get('kw', 'class') != 'class':
            lines.append(f'    <<{members[0]["kw"]}>>')         # trait and interface get their own word
        for func in members[:CODE_MAP_RENDER_MEMBERS]:
            mark = '+' if func['public'] else '-'
            lines.append(f'    {mark}{_code_map_render_member(func["name"])}()')
        if len(members) > CODE_MAP_RENDER_MEMBERS:
            lines.append(f'    +more_{len(members) - CODE_MAP_RENDER_MEMBERS}()')
        lines.append('  }')
        meta[node] = _meta(name, 'class', rel, members[0]['line'],
                           [f'methods: {len(members)}'] + [f'{"▶ " if func["entry"] else ""}{func["name"]}()'
                                                          for func in members[:12]], file=rel)
        for func in members:
            for act in func['acts']:
                target = by_id.get(act.get('target') or '')
                if act['kind'] == 'call' and target is not None:
                    key = (_rel(target['file'], root), target['cls'])
                    if key != (rel, cls):
                        calls[(node, key)] += 1
    for (source, key), count in calls.items():
        target = ids.get('C', f'{key[0]}|{key[1]}')
        if key not in groups:
            lines.append(f'  class {target}["{_clean(key[1] or Path(key[0]).stem, 60)}"]')
            meta[target] = _meta(key[1] or Path(key[0]).stem, 'class', key[0], 0, ['outside the selection'], file=key[0])
        lines.append(f'  {source} ..> {target} : calls{f" ×{count}" if count > 1 else ""}')
    return '\n'.join(lines) + '\n'


def code_map_render_calls(funcs: list, by_id: dict, root: str = '', meta: dict = None) -> str:
    """Call graph of the selection: functions grouped by file and who calls whom (×N).

    Functions without a single call within the selection are not drawn; a call outside is a grey dashed line.

    Returns:
        Mermaid `flowchart LR`; empty — no calls.
    """
    meta = {} if meta is None else meta
    mine = {func['id'] for func in funcs}
    edges = Counter()
    for func in funcs:
        for act in func['acts']:
            if act['kind'] == 'call' and act.get('target') in by_id and act['target'] != func['id']:
                edges[(func['id'], act['target'])] += 1
    if not edges:
        return ''
    linked = {source for source, _ in edges} | {target for _, target in edges}
    ids, files = _Ids(), OrderedDict()
    for func in funcs:
        if func['id'] in linked:
            files.setdefault(_rel(func['file'], root), []).append(func)
    lines = [_COMPACT, 'flowchart LR']
    for rel, members in files.items():
        group = ids.get('g', rel)
        lines += [f'  subgraph {group}["▤ {_clean(Path(rel).name)}"]', '    direction TB']
        meta[group] = _code_map_render_file_meta(rel, members)
        for func in members[:CODE_MAP_RENDER_GRAPH]:
            node = ids.get('f', func['id'])
            lines.append(f'    {node}("function {_clean(func["name"])}()")'
                         ':::fn')
            meta[node] = _code_map_render_func_meta(func, by_id, root)
        lines.append('  end')
    for (source, target), count in edges.items():
        if target not in mine:
            other = by_id[target]
            who = f'{other["cls"]}.{other["name"]}' if other['cls'] else other['name']
            lines.append(f'  {ids.get("o", target)}("↗ {_clean(who)}()"):::other')
            meta[ids.get('o', target)] = _code_map_render_func_meta(other, by_id, root)
        label = f'-- "×{count}" -->' if count > 1 else '-->'
        lines.append(f'  {ids.get("f", source)} {label} {ids.get("f" if target in mine else "o", target)}')
    return '\n'.join(lines) + '\n' + _CLASSES + _LOGIC_CLASSES


def code_map_render_page(model: dict, findings: list, title: str, root: str = '', fragment: bool = False,
                         facts: dict = None, *, extra: str = '', dirs: bool = True) -> str:
    """HTML page: file tree, findings, data, overview, scenario ribbons — Mermaid is drawn by the browser.

    Search: dark theme for mermaid schemas; subgraph background in dark theme;
    recolor schema subgraphs to the theme; draggable divider between schema
    columns.

    Args:
        fragment: without `<html>`/`<head>` and without its own Mermaid script — for a claude.ai artifact,
            which wraps the page itself and draws `<pre class="mermaid">` itself.
        facts: parse facts (`funcs`, `paths`) — for the file tree; without them there is no tree.
        extra: raw HTML at the very start of the main column, before the tabs — visible both in the default
            view and in the fragment; for reports whose data does not live in the tree (patterns).
            Empty — the page is unchanged.
        dirs: folder overview blocks in the main column; False — remove them (pattern reports:
            the tree on the left already shows the files, a folder overview adds nothing).
    """
    shared = model.get('keys') or {}
    # Overview and data passing do not go onto the page (removed by the 02.12 request: they duplicate the tabs);
    # they remain as files `overview.mmd` and `data.mmd`.
    tree, data = '', ''
    if facts:
        index = code_map_render_tree_index(model, findings, facts.get('funcs') or [], facts.get('paths') or [], root)
        _code_map_render_views(index, model, findings, root, dirs=dirs)
        tree = code_map_render_tree_html(index, Path(root).name if root else 'code') + code_map_render_tree_legend()
        data = ('<script type="application/json" id="code-map-data">'
                + json.dumps(index, ensure_ascii=False).replace('</', '<\\/') + '</script>')
    tabs = ''.join(f'<button type="button" role="tab" data-tab="{key}" '
                   f'aria-selected="{"true" if not number else "false"}">{html.escape(label)}</button>'
                   for number, (key, label) in enumerate(CODE_MAP_RENDER_TABS)) if len(CODE_MAP_RENDER_TABS) > 1 else ''
    body = _BODY.format(tabs=tabs, hidden='' if tabs else ' hidden',
                        tree=tree, data=data, extra=extra)
    style = '<style>' + _STYLE + CODE_MAP_RENDER_TREE_CSS + '</style>'
    script = f'<script>{CODE_MAP_RENDER_TREE_JS}</script>' if facts else ''
    if fragment:
        return f'<title>{html.escape(title)}</title>\n{style}\n{body}\n{script}\n'
    # Initialize only when Mermaid actually reached the page (the CDN tag might not have loaded:
    # without `if` there would be an Uncaught ReferenceError and the whole page would go dead). `startOnLoad:false` —
    # static schemas are drawn by one explicit `mermaid.run` in the tree JS (below, in `script`), not
    # by autostart on DOMContentLoaded: otherwise the same node would be processed twice.
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>'
            f'{style}</head><body>{body}<script src="{CODE_MAP_RENDER_MERMAID}"></script>'
            f"<script>if (window.mermaid) {{ mermaid.initialize({{startOnLoad:false, securityLevel:'strict'}}); }}"
            f"</script>{script}"
            f'</body></html>\n')


def _code_map_render_views(index: dict, model: dict, findings: list, root: str, dirs: bool = True) -> None:
    """Schemas of all views for the tree: per file and folder — content, classes, call graph; per function —
    flowchart; per scenario — sequence. Each is {'text', 'meta'} for clicking a node."""
    funcs = model.get('funcs') or []
    by_id = {func['id']: func for func in funcs}
    shared = model.get('keys') or {}
    plain = model.get('plain') or {}
    described = plain.get('funcs') or {}
    index['mermaid'] = CODE_MAP_RENDER_MERMAID
    # Block-view explanation for the tooltip above its icon — from the same table as the legend.
    index['kinds'] = {kind: row[3] for kind, row in CODE_MAP_RENDER_TREE_SHAPES.items()}
    # Findings onto schema steps: a finding line inside step lines — the step is highlighted, "⚠" in the explanation.
    marks = {}
    for item in findings:
        marks.setdefault(f'{_rel(item["file"], root)}:{item["line"]}', item)
    model['marks'] = marks
    index['flows'] = {}
    for func in funcs:
        if func['acts'] or func['entry']:
            meta = {}
            text = code_map_render_flowchart(func, by_id, root, meta, described.get(func['id']), marks)
            who = f'{func["cls"]}.{func["name"]}' if func['cls'] else func['name']
            index['flows'][func['id']] = {'text': text, 'meta': meta, 'label': f'{who}()', 'entry': func['entry'],
                                          'name': func['name'], 'cls': func['cls'], 'kw': func.get('kw') or 'class', 'file': _rel(func['file'], root),
                                          'line': func['line'],
                                          'worst': _code_map_render_worst(func, findings, root)}
    # Human scenario names — the essence of the entry in words where available (the method name only without it).
    index['scenarios'] = [(described.get(scenario['id']) or {}).get('summary') or scenario['label']
                          for scenario in model['scenarios']]
    index['seqs'] = []
    shown = {key for key, _ in CODE_MAP_RENDER_TABS}
    for scenario in model['scenarios'] if 'sequence' in shown else ():
        meta = []
        text = code_map_render_flow(scenario, findings, shared, root, meta)
        index['seqs'].append({'text': text, 'meta': meta,
                              'label': (described.get(scenario['id']) or {}).get('summary') or scenario['label'],
                              'file': _rel(scenario['file'], root), 'line': scenario['line']})

    def views(own, content):
        build = {'content': lambda meta: content(meta),
                 'classes': lambda meta: code_map_render_classes(own, by_id, root, meta),
                 'calls': lambda meta: code_map_render_calls(own, by_id, root, meta)}
        out = {}
        for key in shown & set(build):
            meta = {}
            out[key] = {'text': build[key](meta), 'meta': meta}
        return out

    for path, card in index['files'].items():
        own = [func for func in funcs if _rel(func['file'], root) == path]
        card['views'] = views(own, lambda meta, path=path: code_map_render_file(model, path, root, meta))
        card['fns'] = _code_map_render_fns(own, index['flows'])
        card['about'] = (plain.get('files') or {}).get(path, '')
    for prefix, card in index['dirs'].items():
        if not dirs:  # folder overviews are off: the folder card stays in the tree but without overview schemas
            card['views'] = {}
            card['fns'] = []
            card['about'] = ''
            continue
        own = [func for func in funcs if not prefix or _rel(func['file'], root).startswith(prefix + '/')]
        card['views'] = views(own, lambda meta, prefix=prefix: code_map_render_dir_blocks(model, prefix, root, meta))
        card['fns'] = _code_map_render_fns(own, index['flows'])
        card['about'] = (plain.get('dirs') or {}).get(prefix, '')


def _code_map_render_fns(own: list, flows: dict) -> list:
    """Functions for the flowchart switcher: entries first, then those with actions — in code order."""
    ranked = sorted((func for func in own if func['id'] in flows), key=lambda func: (not func['entry'], func['line']))
    return [func['id'] for func in ranked]


def _meta(title, kind, where='', line=0, details=None, fn='', file='') -> dict:
    """Node explanation for the page: title, kind, place in code, details, jumps.

    Args:
        where: file where the element lives (line `line` in it); `file` — the file to open by button;
            `fn` — the function whose flowchart to show by button.
    """
    item = {'t': str(title), 'k': kind, 'f': where, 'l': line, 'd': [str(row) for row in (details or [])]}
    if fn:
        item['fn'] = fn
    if file:
        item['file'] = file
    return item


def _code_map_render_func_meta(func, by_id, root, plain: dict = None) -> dict:
    """Function explanation: plain-language essence (input, output, steps) or, without it, parse actions."""
    where = _rel(func['file'], root)
    if plain:
        item = _meta(plain['summary'], 'function', where, func['line'],
                     [step['do'] + (f' — if {_code_map_render_if(step["if"])}' if step['if'] else '') for step in plain['steps']],
                     fn=func['id'], file=where)
        item.update({'in': plain['input'], 'out': plain['output'], 'model': True})
        return item
    rows = ['entry: called by the framework (controller, queue, CLI)'] if func['entry'] else []
    for act in func['acts'][:12]:
        kind = act['kind']
        if kind == 'call' and act.get('target') in by_id:
            target = by_id[act['target']]
            rows.append(f'calls {target["cls"] + "." if target["cls"] else ""}{target["name"]}()')
        elif kind == 'key':
            rows.append(f'{"writes" if act["op"] == "write" else "reads"} {act["family"]}.{act["label"]}')
        elif kind in _KIND_WORDS:
            rows.append(f'{_KIND_WORDS[kind]}: {act["label"]}')
    if len(func['acts']) > 12:
        rows.append(f'… more actions: {len(func["acts"]) - 12}')
    who = f'{func["cls"]}.{func["name"]}' if func['cls'] else func['name']
    return _meta(f'{who}()', 'function', where, func['line'],
                 rows or ['no actions'], fn=func['id'], file=where)


def _code_map_render_step_meta(step, func, path) -> dict:
    """Step explanation: what it does and under which condition — in words; place in code — only as a link."""
    rows = [f'if {_code_map_render_if(_clean(cond, 160))}' for cond in step['conds']]
    item = _meta(step['text'], step['kind'], path, step['line'], rows, fn=step.get('target') or '')
    if step.get('plain'):
        item['model'] = True
    return item


def _code_map_render_file_meta(rel, members) -> dict:
    entries = [func['name'] + '()' for func in members if func['entry']]
    acts = sum(len(func['acts']) for func in members)
    rows = [f'functions: {len(members)}, actions: {acts}'] + [f'entry: {name}' for name in entries]
    return _meta(Path(rel).name, 'file', rel, 0, rows, file=rel)



def _code_map_render_linked(groups, by_id, root) -> set:
    """Classes (file, class) that have a call to another class or from another class."""
    linked = set()
    for key, members in groups.items():
        for func in members:
            for act in func['acts']:
                target = by_id.get(act.get('target') or '')
                if act['kind'] == 'call' and target is not None:
                    other = (_rel(target['file'], root), target['cls'])
                    if other != key:
                        linked.update({key, other})
    return linked


def _code_map_render_mark(node, step, path, marks, item, siblings=None) -> list:
    """Parse finding on a schema step: the finding line among the step lines — level highlight and "⚠" in
    the explanation. This way the defect is visible on the picture itself ("checks signature" — but the result is dropped)."""
    if not marks:
        return []
    found = [marks[key] for line in (step.get('lines') or [step['line']]) for key in [f'{path}:{line}'] if key in marks]
    # Several steps on one line (single-line function) — the finding lands on the step of its kind:
    # "reads without validation" on the read, "check result dropped" on the check, "goes out" on the exception.
    def fits(finding):
        want = _MARK_KINDS.get(finding['kind'])
        if not want or step['kind'] in want:
            return True
        return not any(other is not step and other['kind'] in want and finding['line'] in (other.get('lines') or [other['line']])
                       for other in siblings or [])
    found = [finding for finding in found if fits(finding)]
    worst = next((level for level in ('crit', 'warn', 'minor') if any(f['level'] == level for f in found)), '')
    if not worst:
        return []
    item['d'] = [f'⚠ {_LEVEL[f["level"]]}: {f["text"]}' for f in found] + item['d']
    item['lvl'] = worst
    # A class, not `style`: the page recolors blocks to the theme, and the finding highlight must
    # survive the recoloring (the `hot*` class outranks the step kind).
    return [f'  class {node} hot{worst}']


def _code_map_render_worst(func: dict, findings: list, root: str) -> str:
    """Worst finding inside the function (by its body lines): '' / 'minor' / 'warn' / 'crit'."""
    path = _rel(func['file'], root)
    levels = {item['level'] for item in findings
              if _rel(item['file'], root) == path and func['line'] <= item['line'] <= func.get('end', func['line'])}
    return next((level for level in ('crit', 'warn', 'minor') if level in levels), '')


def _code_map_render_if(text: str) -> str:
    """Condition without its own "if": the model writes "if the option exists", the label adds "if" itself."""
    return re.sub(r'^(если|if)\s+', '', text, flags=re.I)


def _code_map_render_child(rel: str, prefix: str) -> str:
    """Immediate part of folder `prefix` that contains the file: `ApiManager.php` or `Request/`."""
    if prefix and not rel.startswith(prefix + '/'):
        return ''
    inner = rel[len(prefix) + 1:] if prefix else rel
    return inner.split('/')[0] + '/' if '/' in inner else inner


def _code_map_render_short(text: str) -> str:
    """Short summary for a block: the first sentence of the description."""
    first = re.split(r'(?<=[.!?])\s', text.strip(), maxsplit=1)[0]
    return first.rstrip('.')


def _code_map_render_edges(tails, target) -> list:
    return [f'  {source} -->|{label}| {target}' if label else f'  {source} --> {target}' for source, label in tails]


def _code_map_render_member(name: str) -> str:
    """Method name for `classDiagram`: only letters, digits and `_` (otherwise parsing breaks)."""
    return re.sub(r'\W', '_', name) or '_'


def _code_map_render_plain_steps(plain: dict) -> list:
    """Plain-language function steps (`code_map_describe`) in the same form as parse steps."""
    steps = []
    for step in plain.get('steps') or []:
        kind = _PLAIN_KINDS.get(step['kind'], 'fn')
        text = _clean(step['do'], 70)                  # the icon shows the kind, not a badge in the text
        steps.append({'text': text, 'kind': kind, 'cond': bool(step['if']), 'conds': [step['if']] if step['if'] else [],
                      'line': step['lines'][0], 'lines': step['lines'], 'target': '', 'plain': True})
    return steps


def _code_map_render_steps(func, by_id, path, root, helpers: bool = False) -> list:
    """Function steps: {'text', 'kind', 'cond', 'conds', 'line', 'target'}; adjacent keys of one op merge into one.

    Kind (`kind`) is a `CODE_MAP_RENDER_TREE_SHAPES` key: it sets the node shape and the legend row.
    `helpers` — whether to keep calls to own functions without actions (needed in the flowchart, noise in the lane).
    """
    steps = []
    for act in func['acts']:
        kind = act['kind']
        conds = act.get('conds') or ([act['cond']] if act.get('cond') else [])
        step = {'cond': bool(conds), 'conds': conds, 'line': act['line'], 'target': ''}
        if kind == 'call':
            target = by_id.get(act['target'])
            if target is None:
                continue
            step['target'] = target['id']
            if _rel(target['file'], root) == path:
                if not target['acts'] and not helpers:
                    continue                           # own helper without actions is lane noise
                steps.append(dict(step, text=f'→ {_clean(target["name"])}()', kind='fn'))
            else:
                who = f'{target["cls"]}.{target["name"]}' if target['cls'] else target['name']
                steps.append(dict(step, text=f'↗ {_clean(who)}()', kind='other'))
        elif kind == 'external':
            steps.append(dict(step, text=_clean(act['label']), kind='ext'))
        elif kind in ('db', 'queue'):
            steps.append(dict(step, text='write to storage' if kind == 'db' else 'to the queue', kind=kind))
        elif kind == 'throw':
            steps.append(dict(step, text=_clean(act['label']), kind='throw'))
        elif kind == 'drop':
            steps.append(dict(step, text=f'result of {_clean(act["label"])}() dropped', kind='drop'))
        elif kind == 'table':
            steps.append(dict(step, text=f'table: {act["label"]} records', kind='table'))
        elif kind == 'key':
            op = 'write' if act['op'] == 'write' else 'read'
            head = f'{"writes" if op == "write" else "reads"} {act["family"] or "data"}'
            last = steps[-1] if steps else None
            if last and last['kind'] == op and last['text'].startswith(head + ':') and last['conds'] == conds:
                names = last['text'][len(head) + 2:]
                if act['label'] not in names.split(', '):
                    last['text'] = f'{head}: {names}, {_clean(act["label"])}'
                continue
            steps.append(dict(step, text=f'{head}: {_clean(act["label"])}', kind=op))
    for step in steps:
        step['text'] = _code_map_render_keys(step['text'])
    return steps


def _code_map_render_shape(text: str, kind: str) -> str:
    """Mermaid node in the shape of its kind: `{{"…"}}`, `[("…")]`, `[/"…"/]` … plus the color class."""
    opener, closer, css = CODE_MAP_RENDER_TREE_SHAPES[kind][:3]
    # "■" is the slot for the view icon: Mermaid measures the label together with it, the page replaces it with an SVG icon
    # with a tooltip (block kind and its explanation) — this way the icon is not clipped.
    return f'{opener}"{CODE_MAP_RENDER_ICON_SLOT}{text}"{closer}' + (f':::{css}' if css else '')


def _code_map_render_keys(text: str) -> str:
    """Long key list in a step — the first `CODE_MAP_RENDER_KEYS` and "+N"."""
    head, _, names = text.partition(': ')
    parts = names.split(', ') if names else []
    if len(parts) <= CODE_MAP_RENDER_KEYS:
        return text
    return f'{head}: {", ".join(parts[:CODE_MAP_RENDER_KEYS])} +{len(parts) - CODE_MAP_RENDER_KEYS}'



def _code_map_render_step(step: dict, shared: dict) -> str:
    kind, label = step['kind'], _clean(step['label'], 60)
    if kind == 'external':
        return f'S->>X: {label}'
    if kind == 'db':
        return f'S->>D: {label} — write'
    if kind == 'queue':
        return f'S->>X: to the queue — {label}'
    if kind == 'throw':
        return f'S--xS: {label}'
    if kind == 'drop':
        return f'S->>S: {label}() — result unused'
    if kind == 'key' and step['label'] in shared:
        return f'S->>D: writes {label}' if step['op'] == 'write' else f'D-->>S: reads {label}'
    return ''


class _Ids:
    """Short Mermaid node ids: one entity — one id within a view."""

    def __init__(self):
        self.ids = {}

    def get(self, prefix: str, key: str) -> str:
        return self.ids.setdefault((prefix, key), f'{prefix}{len(self.ids)}')


def _clean(text: str, limit: int = 80) -> str:
    text = re.sub(r'[\"#;<>{}|`]', "'", str(text)).replace('->', '→').replace('=>', '⇒')
    text = ' '.join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + '…'


def _rel(path: str, root: str) -> str:
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve())) if root else path
    except ValueError:
        return path


_LEVEL = {'crit': 'defect', 'warn': 'risk', 'minor': 'minor'}
# Finding kind → step kinds it lands on when several steps share its line.
_MARK_KINDS = {'unsafe': {'read'}, 'drop': {'cond', 'drop'}, 'escape': {'throw'}}
# Plain-language step kind (`code_map_describe`) → node kind (`CODE_MAP_RENDER_TREE_SHAPES`).
_PLAIN_KINDS = {'call': 'fn', 'send': 'ext', 'save': 'db', 'read': 'read', 'write': 'write', 'check': 'cond',
                'error': 'throw', 'return': 'ret'}
_KIND_WORDS = {'external': 'external system', 'db': 'storage write', 'queue': 'queue', 'throw': 'exception',
               'drop': 'check result dropped', 'table': 'table, records'}

_STYLE = '''
:root { --bg:#f6f7f9; --panel:#fff; --fg:#17202b; --muted:#5a6573; --line:#dde2e8; --accent:#1f5fbf; --lane:#f1f4f8;
  --n-entry:#e8f0fc; --n-fn:#f6f7f9; --n-other:#f1f1f1; --n-ext:#eef7ee; --n-data:#e8f0fc; --n-warn:#fff4e0;
  --n-crit:#fdecec; --n-cond:#fff8e1; --n-minor:#f6f6dc;
  --node-ico:#d9730d; --node-ico-frame:#3a3f47; --node-ico-bg:#fff7ef; --hl-file:#0184bc; --hl-dir:#986801; --hl-class:#c18401; --hl-fn:#4078f2; --hl-entry:#50a14f; --hl-kw:#a626a4; --hl-punct:#383a42;
  --hover:#eef2f7; --sel:#dce7f8; --crit:#c62828; --crit-bg:#fdecec; --warn:#b26a00; --warn-bg:#fff4e0;
  --minor:#6b6f00; --minor-bg:#f6f6dc; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --bg:#11161d; --panel:#18202a; --lane:#1f2833; --n-entry:#1d2f4d; --n-fn:#252e3a; --n-other:#262b31; --n-ext:#1b3324; --n-data:#1b2c47; --n-warn:#3d2c10; --n-crit:#45201f; --n-cond:#3a3013; --n-minor:#2e2e14; --node-ico:#ff9a3c; --node-ico-frame:#0b0e12; --node-ico-bg:#151a21; --hl-file:#56b6c2; --hl-dir:#d19a66; --hl-class:#e5c07b; --hl-fn:#61afef; --hl-entry:#98c379; --hl-kw:#c678dd; --hl-punct:#abb2bf;
  --fg:#e4e9ef; --muted:#9aa6b4; --line:#2a3441; --accent:#6ea4f5; --hover:#212b37; --sel:#1d3352;
  --crit:#ff7b72; --crit-bg:#3a1d1d; --warn:#f0b75a; --warn-bg:#3a2a12; --minor:#d4d47a; --minor-bg:#2c2c16;
  color-scheme: dark; } }
:root[data-theme="dark"] { --bg:#11161d; --panel:#18202a; --lane:#1f2833; --n-entry:#1d2f4d; --n-fn:#252e3a; --n-other:#262b31; --n-ext:#1b3324; --n-data:#1b2c47; --n-warn:#3d2c10; --n-crit:#45201f; --n-cond:#3a3013; --n-minor:#2e2e14; --node-ico:#ff9a3c; --node-ico-frame:#0b0e12; --node-ico-bg:#151a21; --hl-file:#56b6c2; --hl-dir:#d19a66; --hl-class:#e5c07b; --hl-fn:#61afef; --hl-entry:#98c379; --hl-kw:#c678dd; --hl-punct:#abb2bf; --fg:#e4e9ef; --muted:#9aa6b4; --line:#2a3441;
  --accent:#6ea4f5; --hover:#212b37; --sel:#1d3352; --crit:#ff7b72; --crit-bg:#3a1d1d; --warn:#f0b75a;
  --warn-bg:#3a2a12; --minor:#d4d47a; --minor-bg:#2c2c16; color-scheme: dark; }
body { background:var(--bg); color:var(--fg); font:15px/1.5 system-ui, sans-serif; margin:0;
  padding-block:24px; padding-left:max(16px, env(safe-area-inset-left, 0px));
  padding-right:max(16px, env(safe-area-inset-right, 0px)); }
main { display:grid; gap:20px; min-width:0; }
h1 { margin:0; font-size:26px; } h2 { margin:0; font-size:19px; }
.sub { margin:4px 0 0; color:var(--muted); }
section { background:var(--panel); border:1px solid var(--line); border-radius:8px; padding:18px; min-width:0;
  transition:opacity .2s; scroll-margin-top:12px; }
.dia { overflow-x:auto; margin-top:12px; } .dia pre { margin:0; min-width:600px; background:transparent; }
table { border-collapse:collapse; width:100%; font-size:14px; }
td, th { text-align:left; padding:8px; border-bottom:1px solid var(--line); vertical-align:top; }
.mono { font-family:ui-monospace, monospace; font-size:12.5px; }
.pill { font:600 12px/1 ui-monospace, monospace; padding:4px 7px; border-radius:4px; }
.pill.crit { background:var(--crit-bg); color:var(--crit); } .pill.warn { background:var(--warn-bg); color:var(--warn); }
.pill.minor { background:var(--minor-bg); color:var(--minor); }
td .ico, .sub .ico { margin-right:5px; vertical-align:-3px; }
.with-ico { display:inline-flex; align-items:flex-start; gap:5px; }
.with-ico > .ico { margin:2px 0 0; flex:none; } .with-ico > span { overflow-wrap:anywhere; }
@media (prefers-reduced-motion: reduce) { section { transition:none; } }
.tab-panel { display:grid; gap:20px; min-width:0; }
.tabs { display:flex; gap:4px; border-bottom:1px solid var(--line); overflow-x:auto; }
.tabs [role=tab] { all:unset; cursor:pointer; padding:9px 16px; font-weight:600; font-size:14px; color:var(--muted);
  border-bottom:2px solid transparent; margin-bottom:-1px; white-space:nowrap; }
.tabs [role=tab]:hover { color:var(--fg); }
.tabs [role=tab]:focus-visible { outline:2px solid var(--accent); outline-offset:-2px; }
.tabs [role=tab][aria-selected=true] { color:var(--fg); border-bottom-color:var(--accent); }
.patterns { display:grid; gap:10px; }
.pattern { display:grid; gap:8px; }
.pattern-head { display:flex; flex-wrap:wrap; gap:8px; align-items:baseline; }
.pattern-name { font-weight:700; font-size:16px; } .pattern-en, .pattern-ru { color:var(--muted); font-size:13px; }
.pattern-repo { color:var(--fg); font-size:15px; font-weight:600; margin:0 0 10px; word-break:break-all; }
.pattern-project { font-size:18px; color:#2f6db3; }
@media (prefers-color-scheme: dark) { .pattern-project { color:#7aa7d7; } }
.pattern-repo-ico { vertical-align:-2px; margin-right:4px; }
.pattern-branch { color:#c0662a; }
@media (prefers-color-scheme: dark) { .pattern-branch { color:#e0955c; } }
.pattern-cat, .pattern-conf { font:600 12px/1 ui-monospace, monospace; padding:4px 7px; border-radius:4px;
  background:var(--lane); color:var(--muted); border:1px solid var(--line); }
.pattern-conf.high { background:var(--n-ext); border-color:var(--hl-entry); color:var(--hl-entry); }
.pattern-conf.medium { background:var(--warn-bg); border-color:var(--warn); color:var(--warn); }
.pattern-info { cursor:help; color:var(--muted); font-size:14px; margin-left:2px; }
.pattern-card { background:var(--lane); border:1px solid var(--line); border-radius:8px; padding:10px 14px;
  display:grid; gap:6px; }
.pattern-top { display:flex; flex-wrap:wrap; gap:8px; align-items:baseline; }
.pattern-cls { display:flex; flex-wrap:wrap; gap:5px; }
.pattern-chip { font-family:ui-monospace, monospace; font-size:12.5px; padding:2px 8px; border-radius:10px;
  background:var(--panel); border:1px solid var(--line); }
.pattern-ev { margin:0; padding-left:18px; color:var(--muted); font-size:13.5px; }
.pattern-ev li { margin:2px 0; }
'''
_BODY = '''<div class="layout">{tree}<div class="mv-split" role="separator" aria-orientation="vertical" title="drag to resize"></div><main>
{extra}<nav class="tabs" role="tablist" aria-label="Schema views"{hidden}>{tabs}</nav>
<section id="main-view" class="main-view" role="tabpanel"></section>
</main></div>{data}'''
# Tabs — schema views for the main block: (id, label). The view schema is built by `_code_map_render_views`.
CODE_MAP_RENDER_VIEWS = (('content', 'What it does'), ('sequence', 'Sequence'),
                         ('classes', 'Classes'), ('calls', 'Call graph'))
# Shown tabs. "What it does" is enough for a human (03.12): the rest are for the developer, their
# schemas are not even built while the view is absent here. One tab — no tab strip on the page.
CODE_MAP_RENDER_TABS = CODE_MAP_RENDER_VIEWS[:1]

