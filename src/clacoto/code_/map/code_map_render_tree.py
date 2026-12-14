"""
File tree of the schema — where the code lives and what each file does; clickable.

On the left of the page — a tree of parsed files (folders collapse). A file shows the number of its
actions and a colored dot of the worst finding; files without actions are grey: there is code there, but it
does not touch the world. Clicking a file opens a card: functions, actions with lines, findings, scenarios
it passes through; scenarios with this file are highlighted, the rest are dimmed.
A line is an "open in IDE" link: the built-in JetBrains server (`localhost:63342/api/file`)
opens the file at the line if the IDE is running.

Card data travels into the page as JSON (`code_map_render_tree_index`), the tree markup
is built by `code_map_render_tree_html`, the behavior — `CODE_MAP_RENDER_TREE_JS`.
"""
import html
from pathlib import Path

CODE_MAP_RENDER_TREE_IDE = 'http://localhost:63342/api/file'
# Actions the file card shows (keys — only those passed between scenarios).
CODE_MAP_RENDER_TREE_KINDS = ('external', 'db', 'queue', 'throw', 'drop', 'key')
_LEVEL_ORDER = ('crit', 'warn', 'minor')
# Step kind on the schema: (opening, closing of the Mermaid shape, color class, legend row). One table
# for schemas and legend — the legend shape cannot diverge from the shape in the picture.
# ⚠ No emoji badges: on a machine without a color emoji font (our case, 02.12) they are squares —
# shape and color encode the kind, badges are only ▶ → ↗ ✖ ⚠ from regular fonts.
CODE_MAP_RENDER_TREE_SHAPES = {
    'entry': ('(', ')', 'entry', '▶ entry — called by the framework (controller, queue, CLI)'),
    'fn': ('(', ')', 'fn', '→ own function of this file'),
    'other': ('(', ')', 'other', '↗ function of another file'),
    'ext': ('{{', '}}', 'ext', 'external system — API address'),
    'db': ('[(', ')]', 'ext', 'storage — DB write'),
    'queue': ('([', '])', 'ext', 'message queue'),
    'read': ('[/', '/]', 'data', 'reads data (keys)'),
    'write': ('[\\', '\\]', 'data', 'writes data (keys)'),
    'throw': ('>', ']', 'warn', '✖ exception'),
    'drop': ('[', ']', 'crit', '⚠ check result dropped'),
    'table': ('[[', ']]', 'data', 'table literal (dict, mapping)'),
    # A check is an elongated hexagon, not a diamond: a diamond grows from text in all directions, this one —
    # only in width (03.12 request: a long condition must not inflate the block in height).
    'cond': ('{{', '}}', 'cond', 'check or condition'),
    'ret': ('(', ')', 'fn', '↩ returns result'),
}
# Tree and card icons — inline SVG (color is `currentColor`, the theme applies itself).
_SVG = '<svg class="ico ico-{name}" viewBox="0 0 16 16" aria-hidden="true">{body}</svg>'
CODE_MAP_RENDER_TREE_ICONS = {
    'folder': '<path d="M1.5 3.5h4l1.5 1.5h7.5v8h-13z" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    'folder-open': '<path d="M1.5 3.5h4l1.5 1.5h6v2" fill="none" stroke="currentColor" stroke-width="1.3"/>'
                   '<path d="M1.5 13l2-6h11l-2 6z" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    'file': '<path d="M3.5 1.5h6l3 3v10h-9z M9.5 1.5v3h3" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    'class': '<rect x="1.5" y="1.5" width="13" height="13" rx="3" fill="none" stroke="currentColor" stroke-width="1.3"/>'
             '<path d="M10.5 5.5a3 3 0 1 0 0 5" fill="none" stroke="currentColor" stroke-width="1.5"/>',
    'function': '<rect x="1.5" y="1.5" width="13" height="13" rx="7" fill="none" stroke="currentColor" stroke-width="1.3"/>'
                '<path d="M9.5 4.5c-2 0-2 1-2.3 3.5S6.5 11.5 5 11.5M5.5 7.5h4" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    'entry': '<rect x="1.5" y="1.5" width="13" height="13" rx="7" fill="none" stroke="currentColor" stroke-width="1.3"/>'
             '<path d="M6.5 5l4.5 3-4.5 3z" fill="currentColor"/>',
    'external': '<path d="M5 2.5h6l3.5 5.5-3.5 5.5H5L1.5 8z" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    'db': '<ellipse cx="8" cy="3.8" rx="5.5" ry="2" fill="none" stroke="currentColor" stroke-width="1.3"/>'
          '<path d="M2.5 3.8v8.4c0 2.6 11 2.6 11 0V3.8" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    'queue': '<rect x="1.5" y="3.5" width="13" height="9" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.3"/>'
             '<path d="M1.8 4l6.2 5 6.2-5" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    'read': '<path d="M4 3h10.5l-2.5 10H1.5z" fill="none" stroke="currentColor" stroke-width="1.3"/>'
            '<path d="M5 8h5" stroke="currentColor" stroke-width="1.3"/>',
    'write': '<path d="M1.5 3H12l2.5 10H4z" fill="none" stroke="currentColor" stroke-width="1.3"/>'
             '<path d="M6 8h5" stroke="currentColor" stroke-width="1.3"/>',
    'throw': '<circle cx="8" cy="8" r="6.3" fill="none" stroke="currentColor" stroke-width="1.3"/>'
             '<path d="M5.5 5.5l5 5m0-5-5 5" stroke="currentColor" stroke-width="1.5"/>',
    'drop': '<path d="M8 1.8l6.5 12H1.5z" fill="none" stroke="currentColor" stroke-width="1.3"/>'
            '<path d="M8 6v3.6M8 11.3v.9" stroke="currentColor" stroke-width="1.5"/>',
    'table': '<rect x="1.5" y="2.5" width="13" height="11" fill="none" stroke="currentColor" stroke-width="1.3"/>'
             '<path d="M1.5 6h13M1.5 9.5h13M6 2.5v11" stroke="currentColor" stroke-width="1.1"/>',
    'key': '<circle cx="5" cy="8" r="3" fill="none" stroke="currentColor" stroke-width="1.3"/>'
           '<path d="M8 8h6.5M12 8v2.5M14 8v2" stroke="currentColor" stroke-width="1.3"/>',
    'input': '<path d="M1.5 8h8m-3-3 3 3-3 3" fill="none" stroke="currentColor" stroke-width="1.4"/>'
             '<path d="M10.5 2.5h4v11h-4" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    'output': '<path d="M6.5 8h8m-3-3 3 3-3 3" fill="none" stroke="currentColor" stroke-width="1.4"/>'
              '<path d="M5.5 2.5h-4v11h4" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    'cond': '<path d="M8 1.5l6.5 6.5L8 14.5 1.5 8z" fill="none" stroke="currentColor" stroke-width="1.3"/>'
            '<path d="M6.6 6.3a1.5 1.5 0 1 1 1.9 1.4c-.4.2-.5.5-.5.9M8 10.6v.6" fill="none" stroke="currentColor" stroke-width="1.2"/>',
    'idea': '<path d="M8 1.8a4.2 4.2 0 0 0-2.4 7.6V11h4.8V9.4A4.2 4.2 0 0 0 8 1.8z" fill="none" stroke="currentColor" stroke-width="1.3"/>'
            '<path d="M6 13h4M6.5 14.6h3" stroke="currentColor" stroke-width="1.3"/>',
}


def code_map_render_tree_index(model: dict, findings: list, funcs: list, files: list, root: str) -> dict:
    """
    File cards: {'root', 'ide', 'files': {path: {'funcs', 'steps', 'findings', 'scenarios', 'worst'}}}.

    Args:
        funcs: functions from the facts (`code_map_parse`) — declaration name and line.
        files: all parsed files — including those without actions.
        root: common root; card paths are relative to it.
    """
    shared = model.get('keys') or {}
    entries = {scenario['id'] for scenario in model['scenarios']}
    cards = {_rel(path, root): {'funcs': [], 'steps': [], 'findings': [], 'scenarios': [], 'worst': ''}
             for path in files}
    # Functions without logic (constructors, empty getters) — neither in the tree nor in lists: space without meaning.
    busy = {func['id'] for func in model.get('funcs') or [] if func['acts']} | entries
    for func in funcs:
        card = cards.setdefault(_rel(func['file'], root), _blank())
        if func['id'] not in busy:
            continue
        card['funcs'].append({'name': func['name'], 'cls': func['cls'], 'kw': func.get('kw') or 'class', 'line': func['line'],
                              'entry': func['id'] in entries})
    for index, scenario in enumerate(model['scenarios']):
        seen = set()
        for step in scenario['steps']:
            if step['kind'] not in CODE_MAP_RENDER_TREE_KINDS or (step['kind'] == 'key' and step['label'] not in shared):
                continue
            card = cards.setdefault(_rel(step['file'], root), _blank())
            if index not in card['scenarios']:
                card['scenarios'].append(index)
            mark = (step['line'], step['kind'], step['label'], step.get('op') or '')
            if mark in seen or any((row['line'], row['kind'], row['label'], row['op']) == mark for row in card['steps']):
                continue
            seen.add(mark)
            card['steps'].append({'line': step['line'], 'kind': step['kind'], 'label': step['label'],
                                  'op': step.get('op', ''), 'via': step['via'].split('::')[-1]})
    for item in findings:
        card = cards.setdefault(_rel(item['file'], root), _blank())
        card['findings'].append({'level': item['level'], 'text': item['text'], 'line': item['line']})
        if not card['worst'] or _LEVEL_ORDER.index(item['level']) < _LEVEL_ORDER.index(card['worst']):
            card['worst'] = item['level']
    for card in cards.values():
        card['steps'].sort(key=lambda row: row['line'])
        card['funcs'].sort(key=lambda row: row['line'])
    return {'root': str(Path(root).resolve()) if root else '', 'ide': CODE_MAP_RENDER_TREE_IDE,
            'icons': {name: code_map_render_tree_icon(name) for name in CODE_MAP_RENDER_TREE_ICONS},
            'scenarios': [scenario['label'] for scenario in model['scenarios']], 'files': cards,
            'dirs': _code_map_render_tree_dirs(cards)}


def _code_map_render_tree_dirs(cards: dict) -> dict:
    """Folder cards: files under the folder, their findings and scenarios — sum of the file cards."""
    dirs = {}
    for path, card in cards.items():
        parts = Path(path).parts[:-1]
        for depth in range(len(parts) + 1):
            prefix = '/'.join(parts[:depth])
            item = dirs.setdefault(prefix, {'files': [], 'findings': [], 'scenarios': [], 'worst': ''})
            item['files'].append({'path': path, 'acts': len(card['steps']), 'worst': card['worst']})
            item['findings'] += [dict(found, file=path) for found in card['findings']]
            item['scenarios'] += [index for index in card['scenarios'] if index not in item['scenarios']]
            if card['worst'] and (not item['worst']
                                  or _LEVEL_ORDER.index(card['worst']) < _LEVEL_ORDER.index(item['worst'])):
                item['worst'] = card['worst']
    return dirs


def code_map_render_tree_html(index: dict, name: str) -> str:
    """Tree markup: nested `<ul>`, folders are toggle buttons, files are card buttons."""
    tree = {}
    for path in sorted(index['files']):
        node = tree
        for part in Path(path).parts[:-1]:
            node = node.setdefault(part + '/', {})
        node[Path(path).name] = path
    return (f'<aside class="tree" aria-label="Files"><button type="button" class="node tree-root" data-dir-path="">'
            f'{_icon("folder-open")}<span class="name">{html.escape(name)}/</span></button>'
            f'{_code_map_render_tree_ul(tree, index["files"], "")}</aside>')


def code_map_render_tree_icon(name: str) -> str:
    """SVG icon by name (`folder`, `file`, `class`, `function`, `entry`, `external`, `db` …)."""
    return _SVG.format(name=name, body=CODE_MAP_RENDER_TREE_ICONS[name])


def code_map_render_tree_legend() -> str:
    """Legend: a button at the right edge and a slide-out panel — tree icons, schema shapes, findings."""
    tree_rows = [('folder', 'folder — click the name: folder logic, ▾ — collapse'),
                 ('file', 'file — click: file logic, ▾ — its classes and functions'),
                 ('class', 'class'), ('function', 'function')]
    shapes = ''.join(f'<li><svg class="shape" viewBox="0 0 44 22" aria-hidden="true">{_LEGEND_SHAPES[kind]}</svg>'
                     f'<span>{html.escape(row[3])}</span></li>' for kind, row in CODE_MAP_RENDER_TREE_SHAPES.items())
    icons = ''.join(f'<li>{_icon(name)}<span>{html.escape(text)}</span></li>' for name, text in tree_rows)
    return ('<button type="button" class="legend-tab" aria-controls="legend" aria-expanded="false">Legend</button>'
            '<aside id="legend" class="legend" aria-label="Legend" hidden>'
            '<button type="button" class="close legend-close">close</button><h2>Legend</h2>'
            f'<h3>Tree</h3><ul>{icons}</ul>'
            f'<h3>Schemas: shape = step kind</h3><ul>{shapes}'
            '<li><svg class="shape" viewBox="0 0 44 22" aria-hidden="true"><rect x="3" y="4" width="38" height="14" rx="3"'
            ' fill="none" stroke="currentColor" stroke-dasharray="4 3"/></svg><span>dashed — the step runs conditionally</span></li>'
            '<li><svg class="shape" viewBox="0 0 44 22" aria-hidden="true"><path d="M3 11h34m-5-4 5 4-5 4" fill="none"'
            ' stroke="currentColor" stroke-dasharray="3 3"/></svg><span>dashed arrow — data is read</span></li>'
            '<li><span class="glyph">function</span><span>function (frame label on the file schema)</span></li>'
            '<li><span class="glyph">▤</span><span>file (on the folder schema)</span></li></ul>'
            '<h3>Findings</h3><ul><li><span class="dot crit"></span><span>defect</span></li>'
            '<li><span class="dot warn"></span><span>risk</span></li><li><span class="dot minor"></span><span>minor</span></li>'
            '<li><span class="acts">14</span><span>file action count</span></li></ul></aside>')


def _code_map_render_tree_ul(node: dict, cards: dict, prefix: str) -> str:
    items = []
    dirs = sorted((key, value) for key, value in node.items() if isinstance(value, dict))
    leaves = sorted((key, value) for key, value in node.items() if not isinstance(value, dict))
    for key, child in dirs:
        path = (prefix + '/' if prefix else '') + key.rstrip('/')
        items.append(f'<li class="dir"><button type="button" class="node" data-dir-path="{html.escape(path)}" '
                     f'title="{html.escape(path)}/"><span class="twisty" data-toggle aria-label="collapse">▾</span>'
                     f'{_icon("folder")}{_icon("folder-open")}<span class="name">{html.escape(key)}</span></button>'
                     f'{_code_map_render_tree_ul(child, cards, path)}</li>')
    for key, path in leaves:
        card = cards[path]
        acts = len(card['steps'])
        dot = f'<span class="dot {card["worst"]}"></span>' if card['worst'] else ''
        # The number by a file is how many functions with logic it has: one measure for all files (before — scenario
        # steps through the file, and the number stood only on files on their path — confusing, 03.12).
        count = len(card['funcs'])
        badge = f'<span class="acts" title="functions: {count}">{count}</span>' if count else ''
        quiet = '' if acts or card['findings'] else ' quiet'
        inner = _code_map_render_tree_members(card['funcs'], path)
        twisty = '<span class="twisty" data-toggle aria-label="expand">▸</span>' if inner else '<span class="twisty"></span>'
        # An empty file (not a single function with logic) — grey and not clickable: nothing to show.
        if not card['funcs']:
            items.append(f'<li class="leaf"><span class="node file empty" title="{html.escape(path)} — no logic">'
                         f'{twisty}{_icon("file")}<span class="name">{html.escape(key)}</span></span></li>')
            continue
        items.append(f'<li class="leaf closed"><button type="button" class="node file{quiet}" data-file="{html.escape(path)}" '
                     f'title="{html.escape(path)}">{twisty}{_icon("file")}<span class="name">{html.escape(key)}</span>'
                     f'{badge}{dot}</button>{inner}</li>')
    return '<ul>' + ''.join(items) + '</ul>'


def _code_map_render_tree_members(funcs: list, path: str) -> str:
    """Classes and functions of the file — a nested list under the file (collapsed until the file is expanded)."""
    if not funcs:
        return ''
    groups = {}
    words = {}
    for func in funcs:
        groups.setdefault(func['cls'], []).append(func)
        words[func['cls']] = func.get('kw') or 'class'
    rows = []
    for cls, members in groups.items():
        leaves = ''.join(
            f'<li><button type="button" class="node member" data-file="{html.escape(path)}" data-line="{func["line"]}">'
            f'{_icon("function")}<span class="name">{html.escape(func["name"])}()</span>'
            f'</button></li>' for func in members)
        if cls:
            rows.append(f'<li><span class="node cls">{_icon("class")}<span class="kw">{words[cls]}</span><span class="name">{html.escape(cls)}</span></span>'
                        f'<ul>{leaves}</ul></li>')
        else:
            rows.append(leaves)
    return '<ul class="members">' + ''.join(rows) + '</ul>'


def _icon(name: str) -> str:
    return code_map_render_tree_icon(name)


# Mermaid shape thumbnails for the legend (44×22): the same shapes as `CODE_MAP_RENDER_TREE_SHAPES`.
_LEGEND_SHAPES = {
    'entry': '<rect x="3" y="4" width="38" height="14" rx="3" class="s-entry"/>',
    'fn': '<rect x="3" y="4" width="38" height="14" rx="3" class="s-fn"/>',
    'other': '<rect x="3" y="4" width="38" height="14" rx="3" class="s-other"/>',
    'ext': '<path d="M9 4h26l6 7-6 7H9l-6-7z" class="s-ext"/>',
    'db': '<path d="M8 6v10c0 2 28 2 28 0V6c0-2-28-2-28 0c0 2 28 2 28 0" class="s-ext"/>',
    'queue': '<rect x="3" y="4" width="38" height="14" rx="7" class="s-ext"/>',
    'read': '<path d="M9 4h32l-6 14H3z" class="s-data"/>',
    'write': '<path d="M3 4h32l6 14H9z" class="s-data"/>',
    'throw': '<path d="M3 4h38v14H3l6-7z" class="s-warn"/>',
    'drop': '<rect x="3" y="4" width="38" height="14" class="s-crit"/>',
    'table': '<rect x="3" y="4" width="38" height="14" class="s-data"/><path d="M7 4v14M37 4v14" class="s-data"/>',
    'cond': '<path d="M8 4h28l6 7-6 7H8l-6-7z" class="s-cond"/>',
    'ret': '<rect x="3" y="4" width="38" height="14" rx="3" class="s-fn"/>',
}


def _blank() -> dict:
    return {'funcs': [], 'steps': [], 'findings': [], 'scenarios': [], 'worst': ''}


def _rel(path: str, root: str) -> str:
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve())) if root else path
    except ValueError:
        return path


CODE_MAP_RENDER_TREE_CSS = '''
.tabs[hidden] { display:none !important; }
.layout { display:grid; grid-template-columns:var(--tree-w, 300px) 8px minmax(0, 1fr); gap:20px; column-gap:6px; width:100%;
  align-items:start; }
.tree { position:sticky; top:12px; max-height:calc(100vh - 24px); overflow:auto; background:var(--panel);
  border:1px solid var(--line); border-radius:8px; padding:12px 8px; font:13px/1.45 ui-monospace, monospace; }
.tree ul { list-style:none; margin:0; padding-left:14px; border-left:1px solid var(--line); }
.tree > ul { border-left:0; padding-left:6px; }
.tree li.closed > ul { display:none; }
.tree .node { all:unset; box-sizing:border-box; cursor:pointer; display:flex; align-items:center; gap:6px;
  padding:2px 6px; border-radius:4px; width:100%; min-width:0; }
.tree .name { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.tree .node:hover, .tree .node:focus-visible { background:var(--hover); outline:none; }
.tree .node.sel { background:var(--sel); }
.tree .twisty { color:var(--muted); width:12px; flex:none; text-align:center; }
.tree .twisty:hover { color:var(--fg); }
.tree-root { font-weight:600; }
.logic { overflow-x:hidden; margin-top:12px; padding:8px; border:1px solid var(--line); border-radius:6px; }
.logic svg { display:block; margin:0 auto; }

.tree .quiet { color:var(--muted); }
.tree .empty, .tree .empty .name, .tree .empty .ico { color:var(--muted) !important; opacity:.55; cursor:default; }
.tree .empty:hover { background:none; }
.tree .file .name { color:var(--hl-file); } .tree .dir > .node .name, .tree-root .name { color:var(--hl-dir); }
.tree .cls .name { color:var(--hl-class); } .tree .member .name { color:var(--hl-fn); }
.tree .member:has(.ico-entry) .name { color:var(--hl-entry); } .tree .quiet .name { opacity:.75; }
.hl { font-weight:inherit; }   /* bold is wider than Mermaid measured — the label was clipped */ .hl-file { color:var(--hl-file) !important; } .hl-dir { color:var(--hl-dir) !important; }
.hl-fn { color:var(--hl-fn) !important; } .hl-entry { color:var(--hl-entry) !important; } .hl-class { color:var(--hl-class) !important; }
.hl-kw { color:var(--hl-kw) !important; } .hl-punct { color:var(--hl-punct) !important; }
.mv-left .pick span { color:var(--hl-fn); } .mv-left .pick:has(.ico-entry) span { color:var(--hl-entry); }
.mv-left .grp span { color:var(--hl-class); }
.kw, .mv-left .grp span.kw { color:var(--hl-kw); margin-right:-2px; }
#main-view h2 { color:var(--hl-file); } #main-view h2:has(.ico-folder-open) { color:var(--hl-dir); }
.acts { margin-left:auto; font-size:11px; color:var(--muted); }
.dot { width:8px; height:8px; border-radius:50%; flex:none; }
.dot.inline { display:none; }
.dot.crit { background:var(--crit); } .dot.warn { background:var(--warn); } .dot.minor { background:var(--minor); }
#main-view { border-color:var(--accent); min-height:240px; }
#main-view h2, #explain h2 { font-size:17px; } #main-view h2 { font-family:ui-monospace, monospace; word-break:break-all; }
#main-view .logic:empty { display:none; }
.mv-grid { display:grid; grid-template-columns:minmax(180px, 260px) minmax(0, 1fr) minmax(240px, 360px); gap:14px;
  margin-top:12px; align-items:stretch; }
.mv-left, .mv-right { border:1px solid var(--line); border-radius:6px; padding:10px; min-width:0; }
.mv-left { align-self:stretch; overflow:auto; } .mv-right { align-self:stretch; overflow:auto; }
.mv-left ul, .mv-right ul { list-style:none; margin:0; padding:0; display:grid; gap:2px; }
.mv-right ul { margin:6px 0 10px; gap:4px; } .mv-right li { overflow-wrap:anywhere; font-size:13px; }
.mv-left h3, .mv-right h3 { margin:0 0 6px; font-size:12px; text-transform:uppercase; letter-spacing:.05em; color:var(--muted); }
.mv-right h3 + .ex-head { margin-top:2px; }
.pick { all:unset; box-sizing:border-box; cursor:pointer; display:flex; align-items:flex-start; gap:6px; width:100%;
  padding:4px 6px; border-radius:4px; font-size:13px; overflow-wrap:anywhere; }
.pick:hover, .pick:focus-visible { background:var(--hover); outline:none; } .pick.on { background:var(--sel); }
.pick.in { padding-left:20px; } .pick .dot { margin:5px 0 0 auto; flex:none; } .pick small { color:var(--muted); }
.pick .ico { margin-top:2px; } .mv-left .grp { display:flex; gap:6px; align-items:center; padding:6px 6px 2px; font-weight:600; font-size:13px; }
.mv-grid.no-left { grid-template-columns:minmax(0, 1fr) minmax(220px, 300px); }
.mv-grid.no-right { grid-template-columns:var(--left-w, 260px) 8px minmax(0, 1fr); column-gap:6px; }
.mv-split { cursor:col-resize; align-self:stretch; border-radius:4px; position:relative; touch-action:none; }
.mv-split::after { content:''; position:absolute; left:3px; top:0; bottom:0; width:2px; background:var(--line); border-radius:2px; }
.mv-split:hover::after, .mv-split.drag::after { background:var(--accent); }
.mv-grid.no-left.no-right { grid-template-columns:minmax(0, 1fr); }
.mv-mid { min-width:0; } .mv-mid .logic { margin-top:0; }
@media (max-width: 1100px) { .mv-grid, .mv-grid.no-right { grid-template-columns:1fr; } .mv-right { position:static; } .mv-split { display:none; } }
.clickable { cursor:pointer; }
.node-ico { display:inline-block; box-sizing:border-box; width:1.35em; height:1.35em; padding:2px; margin-right:2px;
  vertical-align:-0.3em; cursor:help; border:1px solid var(--node-ico-frame); border-radius:4px; background:var(--node-ico-bg); }
.node-ico svg { width:100%; height:100%; } g.clickable:hover > rect, g.clickable:hover > polygon, g.clickable:hover > path { filter:brightness(.94); }
.picked { filter:drop-shadow(0 0 3px var(--accent)) drop-shadow(0 0 1px var(--accent)); }
text.clickable:hover { text-decoration:underline; }
#explain .ex-head { display:flex; align-items:center; gap:8px; margin-top:8px; font-size:15px; }
#explain .ex-head .ico { width:18px; height:18px; } #explain .where { margin:6px 0; }
.io { display:flex; gap:6px; align-items:flex-start; margin:6px 0; font-size:13px; } .io .ico { margin-top:2px; flex:none; }
.model { display:flex; gap:6px; align-items:center; font-size:11.5px; color:var(--muted); margin-top:10px; }
.fn-about { border:1px solid var(--line); border-radius:6px; padding:10px 12px; margin-bottom:10px; background:var(--lane); }
.fn-sum { display:flex; gap:8px; align-items:flex-start; margin:0 0 6px; font-size:15px; }
.fn-sum .ico { width:17px; height:17px; margin-top:2px; flex:none; } .fn-about .io { margin:3px 0; font-size:14px; }
.about { display:flex; gap:8px; align-items:flex-start; margin:8px 0 0; font-size:17px; line-height:1.5; max-width:95ch; }
.about .ico { width:18px; height:18px; margin-top:2px; flex:none; }
#explain ul { margin:8px 0 0; padding-left:18px; } #explain .grid ul { padding-left:0; list-style:none; }
#explain .grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(240px, 1fr)); gap:14px; margin-top:10px; }
#explain .grid > div { min-width:0; } #explain li { margin:3px 0; overflow-wrap:anywhere; }
#explain h3 { margin:0 0 6px; font-size:13px; text-transform:uppercase; letter-spacing:.05em; color:var(--muted); }
#explain .ico, #main-view h2 .ico { margin-right:5px; vertical-align:-3px; }
.acts-row { display:flex; flex-wrap:wrap; gap:8px; margin-top:12px; }
.act { all:unset; cursor:pointer; display:inline-flex; align-items:center; gap:6px; padding:6px 12px; border-radius:6px;
  border:1px solid var(--accent); color:var(--accent); font-size:13px; font-weight:600; }
.act:hover, .act:focus-visible { background:var(--sel); outline:none; }
#explain .ln { word-break:break-all; }
.ln { font-family:ui-monospace, monospace; font-size:12px; color:var(--accent); text-decoration:none; }
.ln:hover { text-decoration:underline; }
.kind { font:600 11px ui-monospace, monospace; color:var(--muted); }
.close { float:right; cursor:pointer; background:none; border:1px solid var(--line); color:var(--fg);
  border-radius:4px; padding:2px 8px; }

.ico { width:15px; height:15px; flex:none; color:var(--muted); }
/* Icons are the same color as the name highlighting (one `--hl-*` palette). */
.ico-folder, .ico-folder-open { color:var(--hl-dir); } .ico-class { color:var(--hl-class); }
.ico-function { color:var(--hl-fn); } .ico-entry { color:var(--hl-entry); } .ico-file { color:var(--hl-file); }
.tree li.dir > .node .ico-folder-open, .tree-root .ico-folder { display:none; }
.tree li.dir.closed > .node .ico-folder-open { display:none; } .tree li.dir.closed > .node .ico-folder { display:inline; }
.tree li.dir:not(.closed) > .node .ico-folder { display:none; } .tree li.dir:not(.closed) > .node .ico-folder-open { display:inline; }
.tree li.leaf.closed > ul.members { display:none; }
.tree .members { border-left:1px dashed var(--line); }
.tree .cls { cursor:default; color:var(--fg); }
.tree .member { font-size:12px; }
.legend-tab { position:fixed; right:0; top:40%; z-index:20; writing-mode:vertical-rl; transform:rotate(180deg);
  padding:12px 6px; border:1px solid var(--line); border-right:0; border-radius:0 6px 6px 0; background:var(--panel);
  color:var(--fg); font:600 13px system-ui, sans-serif; cursor:pointer;
  margin-right:env(safe-area-inset-right, 0px); }
.legend-tab:hover, .legend-tab:focus-visible { background:var(--hover); outline:none; }
.legend { position:fixed; top:0; right:0; bottom:0; z-index:30; width:min(360px, 100vw); overflow:auto;
  background:var(--panel); border-left:1px solid var(--line); box-shadow:-8px 0 24px rgba(0,0,0,.18);
  padding:18px; padding-right:max(18px, env(safe-area-inset-right, 0px)); transform:translateX(100%);
  transition:transform .22s ease; }
.legend.open { transform:none; }
.legend h2 { margin:0 0 4px; font-size:18px; } .legend h3 { margin:16px 0 6px; font-size:12px;
  text-transform:uppercase; letter-spacing:.05em; color:var(--muted); }
.legend ul { list-style:none; margin:0; padding:0; display:grid; gap:7px; }
.legend li { display:flex; align-items:center; gap:10px; font-size:13px; }
.legend .shape { width:44px; height:22px; flex:none; }
.legend .glyph { width:44px; text-align:center; flex:none; font-size:15px; }
.legend li .glyph { font-size:11px; color:var(--hl-kw); }
.ico-external, .ico-db, .ico-queue { color:#2e7d32; } .ico-read, .ico-write, .ico-table, .ico-key { color:var(--accent); }
.ico-throw { color:var(--warn); } .ico-drop { color:var(--crit); }
.ico-input { color:#1a7f37; } .ico-cond { color:#b26a00; } .ico-output { color:#8250df; } .ico-idea { color:#b26a00; }
.with-ico { display:inline-flex; align-items:center; gap:6px; vertical-align:middle; }
.legend .acts, .legend .dot { margin-left:0; } .legend .acts { width:44px; text-align:center; flex:none; }
.legend .dot { margin:0 18px; }
.s-entry { fill:#e8f0fc; stroke:#1f5fbf; stroke-width:2; } .s-fn { fill:#f6f7f9; stroke:#5a6573; }
.s-other { fill:#f1f1f1; stroke:#9aa0a6; stroke-dasharray:4 3; } .s-ext { fill:#eef7ee; stroke:#2e7d32; }
.s-data { fill:#e8f0fc; stroke:#1f5fbf; } .s-warn { fill:#fff4e0; stroke:#b26a00; stroke-width:1.6; }
.s-crit { fill:#fdecec; stroke:#c62828; stroke-width:1.6; }
.s-cond { fill:#fff8e1; stroke:#9a6700; }
@media (prefers-reduced-motion: reduce) { .legend { transition:none; } }
@media (max-width: 760px) { .layout { grid-template-columns:1fr; } .layout > .mv-split { display:none; } .tree { position:static; max-height:40vh; } }
'''

CODE_MAP_RENDER_TREE_JS = '''
(function () {
  var el = document.getElementById('code-map-data');
  if (!el) { return; }
  var data = JSON.parse(el.textContent), view = document.getElementById('main-view');
  var explain = null, seq = 0;
  var state = {type: 'dir', key: '', tab: 'content', fn: null, sc: null};
  var KIND = {ret: 'returns result', external: 'external system', ext: 'external system', db: 'storage', queue: 'queue', 'throw': 'exception',
    drop: 'check dropped', table: 'table', read: 'data read', write: 'data write', key: 'key',
    fn: 'own function', entry: 'entry function', other: 'function of another file', 'function': 'function',
    'class': 'class', file: 'file', dir: 'folder', cond: 'condition'};
  var ICON = {ret: 'output', external: 'external', ext: 'external', db: 'db', queue: 'queue', 'throw': 'throw', drop: 'drop',
    table: 'table', read: 'read', write: 'write', key: 'key', fn: 'function', entry: 'entry', other: 'function',
    'function': 'function', 'class': 'class', file: 'file', dir: 'folder', cond: 'cond'};
  var LEVEL = {crit: 'defect', warn: 'risk', minor: 'minor'};
  // The "Explanation" column is off (03.12: duplicates the file description); true — bring it back.
  var EXPLAIN = false;
  var NODE_FILL = [['hotcrit', '--n-crit'], ['hotwarn', '--n-warn'], ['hotminor', '--n-minor'], ['crit', '--n-crit'],
    ['warn', '--n-warn'], ['cond', '--n-cond'], ['entry', '--n-entry'], ['ext', '--n-ext'], ['data', '--n-data'],
    ['other', '--n-other'], ['fn', '--n-fn']];
  function esc(text) { var d = document.createElement('div'); d.textContent = String(text); return d.innerHTML; }
  function ico(name) { return data.icons[name] || ''; }
  function link(path, line) {
    if (!path || !line) { return ''; }
    var file = data.root ? data.root + '/' + path : path;
    return '<a class="ln" target="_blank" rel="noopener" title="open in IDE" href="' + data.ide + '?file=' +
      encodeURIComponent(file) + '&line=' + line + '">:' + line + '</a>';
  }
  function list(rows, fn) { return rows.length ? '<ul>' + rows.map(fn).join('') + '</ul>' : '<p class="sub">none</p>'; }
  function info() { return state.type === 'dir' ? data.dirs[state.key] : data.files[state.key]; }
  function mermaidReady() {
    return new Promise(function (ok, fail) {
      if (window.mermaid && window.mermaid.render) { ok(window.mermaid); return; }
      var s = document.createElement('script');
      s.src = data.mermaid;
      s.onload = function () { window.mermaid.initialize({startOnLoad: false}); ok(window.mermaid); };
      s.onerror = fail;
      document.head.appendChild(s);
    });
  }
  function draw(box, item) {
    box.textContent = 'drawing schema…';
    mermaidReady().then(function (m) { return m.render('code-map-view-' + (++seq), item.text); })
      .then(function (out) {
        box.innerHTML = out.svg;
        // Width follows the column: a narrow schema stretches (no more than 1.5× — otherwise the font
        // is huge), a wide one shrinks. The page never scrolls sideways — only down.
        var svg = box.querySelector('svg'), vb = svg && svg.viewBox && svg.viewBox.baseVal;
        if (vb && vb.width) { fit(svg, vb, box.clientWidth - 16); }
        // Function and path frames use the page color, not Mermaid yellow: in the dark theme the background is dark.
        if (svg) {
          svg.querySelectorAll('g.cluster > rect').forEach(function (rect) {
            rect.style.fill = 'var(--lane)'; rect.style.stroke = 'var(--line)'; });
          svg.querySelectorAll('g.cluster .cluster-label, g.cluster .cluster-label *').forEach(function (label) {
            label.style.color = 'var(--fg)'; label.style.fill = 'var(--fg)'; });
          svg.querySelectorAll('.edgeLabel, .edgeLabel *').forEach(function (label) {
            label.style.color = 'var(--fg)'; label.style.backgroundColor = 'var(--panel)'; });
          svg.querySelectorAll('.flowchart-link, .messageLine0, .messageLine1, path.relation').forEach(function (line) {
            line.style.stroke = 'var(--muted)'; });
          svg.querySelectorAll('marker path').forEach(function (head) {
            head.style.fill = 'var(--muted)'; head.style.stroke = 'var(--muted)'; });
          // Blocks use their kind color from the page palette (dark in the dark theme); a finding outranks the kind.
          svg.querySelectorAll('g.node').forEach(function (g) {
            var kind = NODE_FILL.filter(function (pair) { return g.classList.contains(pair[0]); })[0];
            if (!kind) { return; }
            // ⚠ Mermaid colors classes with !important rules — only another important can override them.
            g.querySelectorAll('rect, polygon, path, circle, ellipse').forEach(function (shape) {
              if (shape.closest('.label')) { return; }
              shape.style.setProperty('fill', 'var(' + kind[1] + ')', 'important'); });
            g.querySelectorAll('.nodeLabel, .nodeLabel *, text, tspan').forEach(function (label) {
              if (label.classList && label.classList.contains('hl')) { return; }
              label.style.setProperty('color', 'var(--fg)', 'important');
              label.style.setProperty('fill', 'var(--fg)', 'important'); });
          });
          iconify(svg, item.meta);
          highlight(svg);                     // after recoloring — otherwise the text color would erase the highlighting
        }
        if (svg) { clickable(svg, item.meta); }
      })
      .catch(function (e) { box.innerHTML = '<p class="sub">cannot draw the schema: ' + esc(e && e.message || e) +
        '</p><pre class="mono">' + esc(item.text) + '</pre>'; });
  }
  // Click on a node: the Mermaid node id contains our id ("flowchart-s3-12", "classId-C0-1") — by it
  // we fetch the explanation; in a sequence the arrow labels follow the entry order.
  function clickable(svg, meta) {
    if (Array.isArray(meta)) {
      svg.querySelectorAll('.messageText').forEach(function (text, i) {
        if (!meta[i]) { return; }
        text.classList.add('clickable');
        text.addEventListener('click', function () { pick(text); explainItem(meta[i]); });
      });
      return;
    }
    svg.querySelectorAll('g.node, g.cluster, g[id^=classId]').forEach(function (g) {
      var key = (g.id || '').split('-').filter(function (part) { return meta[part]; })[0];
      if (!key) { return; }
      g.classList.add('clickable');
      g.addEventListener('click', function (e) { e.stopPropagation(); pick(g); explainItem(meta[key]); });
    });
  }
  // The schema spans the column width but without an inflated font: scale at most 1.15, and the missing
  // width is taken by the sheet itself (wider viewBox), so function/path frames stretch to its full width.
  // Wider than the column — it shrinks. Never scrolls sideways.
  function fit(svg, vb, room) {
    var scale = Math.min(1.15, room / vb.width), wide = room / scale;
    if (wide > vb.width) {
      // Without frames (folder blocks, classes) — aligned to the column's left edge; with frames — centered: frames
      // already stretch to the full width. The function schema ("What it does" of a file) — also centered, like a flowchart.
      var middle = svg.querySelector('g.cluster') || (state.type === 'file' && state.tab === 'content');
      var x = middle ? vb.x - (wide - vb.width) / 2 : vb.x - 8;
      svg.setAttribute('viewBox', [x, vb.y, wide, vb.height].join(' '));
      svg.querySelectorAll('g.cluster > rect').forEach(function (rect) {
        rect.setAttribute('x', x + 6); rect.setAttribute('width', wide - 12);
      });
    }
    // Frame title (function name, path) — in the top-left corner of the frame, not centered above the blocks.
    svg.querySelectorAll('g.cluster').forEach(function (cluster) {
      var rect = cluster.querySelector(':scope > rect'), label = cluster.querySelector('.cluster-label');
      if (!rect || !label) { return; }
      var shift = label.transform.baseVal[0], top = shift ? shift.matrix.f : 0;
      label.setAttribute('transform', 'translate(' + (Number(rect.getAttribute('x')) + 12) + ', ' + top + ')');
    });
    svg.setAttribute('width', room); svg.style.width = room + 'px'; svg.style.maxWidth = '100%';
    svg.setAttribute('height', vb.height * scale); svg.style.height = 'auto';
  }
  // Name highlighting like in an editor: the name after the badge (▤ file, ▣ folder, function — function, ▶ entry, → ↗ call)
  // gets its own color, the description stays in the text color — names are visible against its background.
  var HL = {'▤': 'hl-file', '▣': 'hl-dir', 'function': 'hl-fn', '▶': 'hl-entry', '→': 'hl-fn', '↗': 'hl-fn'};
  function highlight(svg) {
    svg.querySelectorAll('.nodeLabel, .cluster-label .nodeLabel, .cluster-label span, .messageText, .actor tspan').forEach(function (el) {
      var walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), nodes = [];
      while (walker.nextNode()) { nodes.push(walker.currentNode); }
      nodes.forEach(function (node) {
        // ⚠ The script is a regular Python string: backslashes here are doubled.
        var m = /^(\\s*)(function|[▤▣▶→↗])([\\s\\u00a0]+)(\\S.*?)(?=$|\\s\\s)/.exec(node.nodeValue);
        if (!m || node.parentNode.classList && node.parentNode.classList.contains('hl')) { return; }
        // Tokens like in an editor (One Dark / One Light): the function badge is a keyword, the name gets the function
        // color (entry — its own), "(…)" is punctuation; file and folder share the color of their badge.
        var parts = [[m[2] + m[3], HL[m[2]]]];
        if (m[2] === 'function' || '▶→↗'.indexOf(m[2]) >= 0) {
          var call = /^(.*?)(\\(.*\\))?$/.exec(m[4]);
          parts = [[m[2] + m[3], 'hl-kw'], [call[1], m[2] === '▶' ? 'hl-entry' : 'hl-fn']];
          if (call[2]) { parts.push([call[2], 'hl-punct']); }
        } else {
          parts[0][0] += m[4];
        }
        var rest = node.nodeValue.slice(m[0].length), anchor = node;
        node.nodeValue = m[1];
        parts.forEach(function (part) {
          var span = document.createElement('span');
          span.className = 'hl ' + part[1];
          // ⚠ The Mermaid rule "#id .class * { color … !important }" outranks a class — set the color directly on the element.
          span.style.setProperty('color', 'var(--' + part[1] + ')', 'important');
          span.textContent = part[0];
          anchor.parentNode.insertBefore(span, anchor.nextSibling);
          anchor = span;
        });
        if (rest && rest.indexOf('▶') >= 0) {           // "▶ entry" after the name — in the entry color
          var mark = document.createElement('span');
          mark.className = 'hl hl-entry';
          mark.style.setProperty('color', 'var(--hl-entry)', 'important');
          mark.textContent = rest;
          anchor.parentNode.insertBefore(mark, anchor.nextSibling);
        } else if (rest) { anchor.parentNode.insertBefore(document.createTextNode(rest), anchor.nextSibling); }
      });
    });
  }
  // Kind icon at the start of a block label: "■" (the slot Mermaid already measured) is replaced with an SVG icon
  // of the kind; hover shows a tooltip: the block kind and its explanation (the same as in the legend).
  function iconify(svg, meta) {
    if (!meta || Array.isArray(meta)) { return; }
    svg.querySelectorAll('g.node').forEach(function (g) {
      var key = (g.id || '').split('-').filter(function (part) { return meta[part]; })[0];
      var kind = key && meta[key].k, name = ICON[kind];
      // Tooltip on every block: what kind it is (color and shape), under which condition it runs (dashed),
      // and the problem if any (defect, risk).
      var rows = key ? (meta[key].d || []) : [];
      var problems = rows.filter(function (row) { return row.indexOf('⚠') === 0; });
      if (key) {
        var lines = [(KIND[kind] || kind) + (data.kinds[kind] ? ' — ' + data.kinds[kind].replace(/^[▶→↗✖⚠↩ ]+/, '') : '')];
        rows.filter(function (row) { return row.indexOf('if ') === 0; }).forEach(function (row) {
          lines.push(kind === 'cond' ? 'checking: ' + row.slice(3) : 'runs only ' + row);   // for a diamond the condition is the check itself
        });
        lines = lines.concat(problems);
        var tip = document.createElementNS('http://www.w3.org/2000/svg', 'title');
        tip.textContent = lines.join('\\n');
        g.insertBefore(tip, g.firstChild);
        g.querySelectorAll('foreignObject div').forEach(function (div) { div.title = lines.join('\\n'); });
      }
      if (!name || !data.icons[name]) { return; }
      var walker = document.createTreeWalker(g, NodeFilter.SHOW_TEXT), node;
      while ((node = walker.nextNode())) {
        var at = node.nodeValue.indexOf('■');
        if (at < 0) { continue; }
        var span = document.createElement('span');
        span.className = 'node-ico';
        // Orange goes over the Mermaid !important rules (the block text color does not reach here).
        span.style.setProperty('color', 'var(--node-ico)', 'important');
        // ⚠ The Mermaid rule ".node path { fill … }" paints the icon lines too — put fill/stroke from the attributes
        // directly on the elements, otherwise the icon comes out as a solid white blob.
        span.innerHTML = data.icons[name];
        span.querySelector('svg').style.setProperty('color', 'inherit', 'important');   // not the .ico-* class color
        span.querySelectorAll('svg *').forEach(function (shape) {
          shape.style.setProperty('fill', shape.getAttribute('fill') || 'none', 'important');
          shape.style.setProperty('stroke', shape.getAttribute('stroke') || 'none', 'important');
        });
        span.title = (KIND[kind] || kind) + (data.kinds[kind] ? ' — ' + data.kinds[kind].replace(/^[▶→↗✖⚠↩ ]+/, '') : '') +
          (problems.length ? '\\n' + problems.join('\\n') : '');
        var after = node.splitText(at);
        after.nodeValue = after.nodeValue.slice(3);    // "■■" and a space — the icon slot in the frame
        node.parentNode.insertBefore(span, after);
        break;
      }
    });
  }
  // Divider between the function list and the schema: dragged with the mouse, the width is remembered in the browser
  // (localStorage; unavailable — just do not remember). After release the schema is redrawn to the width.
  // Left part width: dragged with the mouse by the divider and remembered in the browser (localStorage;
  // unavailable — just do not remember). One mechanism for two places: file tree | page and function list
  // | schema. After release the schema is redrawn to the new width.
  var SPLITS = {
    page: {key: 'code-map-tree-width', prop: '--tree-w', fallback: 300, min: 180, max: 0.5},
    left: {key: 'code-map-left-width', prop: '--left-w', fallback: 260, min: 140, max: 0.6}
  };
  function savedWidth(cfg) {
    try { return Number(localStorage.getItem(cfg.key)) || cfg.fallback; } catch (e) { return cfg.fallback; }
  }
  function split(grid, cfg) {
    cfg = cfg || SPLITS.left;
    var bar = grid && grid.querySelector(':scope > .mv-split');
    if (!bar) { return; }
    grid.style.setProperty(cfg.prop, savedWidth(cfg) + 'px');
    bar.addEventListener('pointerdown', function (e) {
      e.preventDefault();
      bar.setPointerCapture(e.pointerId);
      var start = e.clientX, from = savedWidth(cfg), width = from;
      bar.classList.add('drag');
      function move(ev) {
        width = Math.max(cfg.min, Math.min(grid.clientWidth * cfg.max, from + ev.clientX - start));
        grid.style.setProperty(cfg.prop, width + 'px');
      }
      function up() {
        bar.removeEventListener('pointermove', move); bar.removeEventListener('pointerup', up);
        bar.classList.remove('drag');
        try { localStorage.setItem(cfg.key, String(Math.round(width))); } catch (err) { /* no storage */ }
        render();
      }
      bar.addEventListener('pointermove', move); bar.addEventListener('pointerup', up);
    });
  }
  split(document.querySelector('.layout'), SPLITS.page);
  function pick(node) {
    view.querySelectorAll('.picked').forEach(function (n) { n.classList.remove('picked'); });
    node.classList.add('picked');
  }
  // Left column: what can be selected inside the selection — file functions, folder files, scenarios.
  function leftList(it) {
    if (state.tab === 'sequence') {
      if (state.sc === null || it.scenarios.indexOf(state.sc) < 0) { state.sc = it.scenarios.length ? it.scenarios[0] : null; }
      return '<h3>Scenarios</h3>' + list(it.scenarios, function (i) {
        return '<li><button type="button" class="pick' + (i === state.sc ? ' on' : '') + '" data-sc="' + i + '">' +
          ico('entry') + '<span>' + esc(data.seqs[i].label) + '</span></button></li>'; });
    }
    if (state.type === 'dir') { return ''; }
    var fns = it.fns, rows = [], cls = null;
    fns.forEach(function (id) {
      var f = data.flows[id];
      if (f.cls && f.cls !== cls) { cls = f.cls; rows.push('<li class="grp">' + ico('class') + '<span class="kw">' + esc(f.kw || 'class') + '</span><span>' + esc(cls) + '</span></li>'); }
      rows.push('<li><button type="button" class="pick' + (id === state.fn ? ' on' : '') + (f.cls ? ' in' : '') +
        '" data-fn="' + esc(id) + '">' + ico('function') + '<span>' + esc(f.name) + '()</span>' +
        (f.worst ? '<i class="dot ' + f.worst + '" title="finding here"></i>' : '') + '</button></li>');
    });
    return '<h3>' + (cls ? 'Class and functions' : 'Functions') + '</h3><ul>' + rows.join('') + '</ul>';
  }
  // Middle column: schema by tab and by the selection in the left list.
  function middle(it) {
    var tab = state.tab;
    if (tab === 'sequence') {
      return {item: state.sc === null ? null : data.seqs[state.sc], empty: 'no scenario passes through the selection'};
    }
    // A file always has a function with logic selected (there is no "all functions" button): the first by default.
    // By default — the function with the most serious finding (that is the one to look at), otherwise the first.
    if (state.type === 'file' && (!state.fn || it.fns.indexOf(state.fn) < 0)) {
      var rank = {crit: 0, warn: 1, minor: 2};
      var flagged = it.fns.filter(function (id) { return data.flows[id].worst; })
        .sort(function (a, b) { return rank[data.flows[a].worst] - rank[data.flows[b].worst]; });
      state.fn = flagged[0] || it.fns[0] || null;
    }
    // "What it does" of a file — the schema of the selected function with arrows and "yes/no" branches (the former
    // "Flowchart" tab: the same steps, only with transitions — the two tabs duplicated each other, 03.12).
    if (state.type === 'file' && tab === 'content') {
      return {item: state.fn ? data.flows[state.fn] : null, empty: 'no functions with steps in the file'};
    }
    return {item: it.views[tab], empty: tab === 'calls' ? 'no calls between functions' : 'no schema for this view'};
  }
  // Description of the selected function — above the schema, at the very top of the column: essence, what it receives, what it returns.
  function fnAbout() {
    var flow = state.type === 'file' && state.fn && data.flows[state.fn];
    var m = flow && flow.meta && flow.meta.st;
    if (!m || !m['in']) { return ''; }
    return '<div class="fn-about"><p class="fn-sum">' + ico('idea') + '<span>' + esc(m.t) + '</span></p>' +
      '<p class="io">' + ico('input') + '<span><b>receives:</b> ' + esc(m['in']) + '</span></p>' +
      '<p class="io">' + ico('output') + '<span><b>returns:</b> ' + esc(m.out) + '</span></p></div>';
  }
  function render() {
    var it = info();
    if (!it) { return; }
    // Folder overviews are off (dirs=False): the folder card has no views — do not show an empty stub.
    if (state.type === 'dir' && !Object.keys(it.views || {}).length && !(it.fns || []).length && !it.about) {
      view.innerHTML = ''; view.style.display = 'none'; return;
    }
    view.style.display = '';
    if (state.type === 'file' && state.fn && it.fns.indexOf(state.fn) < 0) { state.fn = null; }
    var name = state.key || (data.rootName || 'all code'), mid = middle(it), left = leftList(it);
    view.innerHTML = '<h2>' + ico(state.type === 'dir' ? 'folder-open' : 'file') + esc(name + (state.type === 'dir' ? '/' : '')) +
      '</h2>' + (it.about ? '<p class="about">' + ico('idea') + '<span>' + esc(it.about) + '</span></p>' : '') +

      '<div class="mv-grid' + (left ? '' : ' no-left') + (EXPLAIN ? '' : ' no-right') + '">' +
      (left ? '<nav class="mv-left">' + left + '</nav><div class="mv-split" role="separator" aria-orientation="vertical" ' +
        'title="drag to resize"></div>' : '') +
      '<div class="mv-mid">' + fnAbout() + '<div class="logic"></div></div>' +
      (EXPLAIN ? '<aside class="mv-right" id="explain"></aside>' : '') + '</div>';
    explain = view.querySelector('#explain');
    view.querySelectorAll('.mv-left [data-fn]').forEach(function (b) {
      b.addEventListener('click', function () { state.fn = b.dataset.fn || null; render(); }); });
    view.querySelectorAll('.mv-left [data-sc]').forEach(function (b) {
      b.addEventListener('click', function () { state.sc = Number(b.dataset.sc); render(); }); });
    if (left) { wire(view.querySelector('.mv-left')); split(view.querySelector('.mv-grid')); }
    var box = view.querySelector('.logic');
    if (mid.item && mid.item.text) { draw(box, mid.item); } else { box.innerHTML = '<p class="sub">' + esc(mid.empty) + '</p>'; }
    summary();
  }
  function finding(f, path) {
    return '<li><span class="pill ' + f.level + '">' + LEVEL[f.level] + '</span> ' + esc(f.text) + ' ' +
      (path ? '' : ico('file') + esc(f.file)) + link(path || f.file, f.line) + '</li>';
  }
  // Right column by default: what the selection is — a function (its actions) or a file/folder (summary).
  function summary() {
    if (!explain) { return; }
    var it = info(), file = state.type === 'file';
    if (file && state.fn && data.flows[state.fn]) {
      explainItem(data.flows[state.fn].meta.st, true);
      return;
    }
    if (state.tab === 'sequence' && state.sc !== null && data.seqs[state.sc]) {
      var sq = data.seqs[state.sc];
      explain.innerHTML = '<h3>Explanation</h3><div class="ex-head">' + ico('entry') + '<b>' + esc(sq.label) + '</b></div>' +
        '<p class="where">' + ico('file') + esc(sq.file) + link(sq.file, sq.line) + '</p><p class="sub">Click an arrow ' +
        'label — what the step is and where it lives in the code will appear here.</p>';
      return;
    }
    explain.innerHTML = '<h3>Explanation</h3><p class="sub">Click a schema element — what it is and where it lives ' +
      'in the code will appear here.</p><h3>Scenarios</h3>' + list(it.scenarios, function (i) {
        return '<li>' + ico('entry') + '<a class="ln" href="#" data-goto-sc="' + i + '">' + esc(data.scenarios[i]) + '</a></li>'; }) +
      '<h3>Findings</h3>' + list(it.findings, function (f) { return finding(f, file ? state.key : ''); });
    wire(explain);
  }
  function explainItem(m, quiet) {
    // There is no explanation column (it duplicated the description) — a click leads where the element points.
    if (!explain) {
      if (quiet) { return; }
      if (m.dir !== undefined && data.dirs[m.dir]) { select('dir', m.dir); return; }
      if (m.file && data.files[m.file] && !(state.type === 'file' && state.key === m.file)) { select('file', m.file); return; }
      if (m.fn && data.flows[m.fn]) {
        var f = data.flows[m.fn];
        if (!(state.type === 'file' && state.key === f.file)) { state.type = 'file'; state.key = f.file; markTree(); }
        state.fn = m.fn; render();
      }
      return;
    }
    var actions = '';
    if (m.fn && data.flows[m.fn] && !(quiet && state.tab === 'content')) {
      actions += '<button type="button" class="act" data-goto-fn="' + esc(m.fn) + '">' + ico('function') + 'Function schema</button>'; }
    if (m.dir !== undefined && data.dirs[m.dir]) {
      actions += '<button type="button" class="act" data-open-dir="' + esc(m.dir) + '">' + ico('folder') + 'Open folder</button>'; }
    if (m.file && data.files[m.file] && !(state.type === 'file' && state.key === m.file)) {
      actions += '<button type="button" class="act" data-open="' + esc(m.file) + '">' + ico('file') + 'Open file</button>'; }
    explain.innerHTML = '<h3>Explanation</h3><div class="ex-head">' + ico(ICON[m.k] || 'function') + '<b>' + esc(m.t) +
      '</b></div><span class="kind">' + esc(KIND[m.k] || m.k) + '</span>' +
      (m['in'] ? '<p class="io">' + ico('input') + '<span><b>receives:</b> ' + esc(m['in']) + '</span></p>' : '') +
      (m.out ? '<p class="io">' + ico('output') + '<span><b>returns:</b> ' + esc(m.out) + '</span></p>' : '') +
      (m.d && m.d.length ? (m['in'] ? '<h3>Steps</h3>' : '') + list(m.d, function (row) { return '<li>' + esc(row) + '</li>'; }) : '') +
      (m.f && m.l ? '<p class="where sub">' + ico('file') + 'in code ' + link(m.f, m.l) + '</p>' : '') +
      (m.model ? '<p class="model">' + ico('idea') + 'description written by the model from the code — verified against the lines</p>' : '') +
      (actions ? '<div class="acts-row">' + actions + '</div>' : '') +
      (quiet ? '' : '<p class="sub"><a class="ln" href="#" data-summary>← back to the selection</a></p>');
    wire(explain);
  }
  function wire(root) {
    root.querySelectorAll('[data-open]').forEach(function (a) {
      a.addEventListener('click', function (e) { e.preventDefault(); select('file', a.dataset.open); }); });
    root.querySelectorAll('[data-open-dir]').forEach(function (a) {
      a.addEventListener('click', function (e) { e.preventDefault(); select('dir', a.dataset.openDir); }); });
    root.querySelectorAll('[data-goto-fn]').forEach(function (a) {
      a.addEventListener('click', function () {
        var f = data.flows[a.dataset.gotoFn];
        if (f && !(state.type === 'file' && state.key === f.file)) { state.type = 'file'; state.key = f.file; markTree(); }
        state.fn = a.dataset.gotoFn; tab('content'); }); });
    root.querySelectorAll('[data-goto-sc]').forEach(function (a) {
      a.addEventListener('click', function (e) { e.preventDefault(); state.sc = Number(a.dataset.gotoSc); tab('sequence'); }); });
    root.querySelectorAll('[data-summary]').forEach(function (a) {
      a.addEventListener('click', function (e) { e.preventDefault(); summary(); }); });
  }
  function markTree() {
    document.querySelectorAll('.tree .sel').forEach(function (n) { n.classList.remove('sel'); });
    var button = document.querySelector(state.type === 'dir' ? '.tree [data-dir-path="' + state.key.replace(/"/g, '') + '"]'
      : '.tree .file[data-file="' + state.key.replace(/"/g, '') + '"]');
    if (button) { button.classList.add('sel'); }
  }
  function select(type, key) {
    if (!(type === 'dir' ? data.dirs[key] : data.files[key])) { return; }
    state.type = type; state.key = key; state.sc = null; state.fn = null;
    markTree();
    render();
    view.scrollIntoView({behavior: 'smooth', block: 'start'});
  }
  function tab(name) {
    state.tab = name;
    document.querySelectorAll('.tabs [role=tab]').forEach(function (b) {
      b.setAttribute('aria-selected', b.dataset.tab === name ? 'true' : 'false'); });
    render();
  }
  document.querySelectorAll('.tabs [role=tab]').forEach(function (b) {
    b.addEventListener('click', function () { tab(b.dataset.tab); }); });
  document.querySelector('.tree').addEventListener('click', function (e) {
    var toggle = e.target.closest('[data-toggle]');
    if (toggle) {
      var li = toggle.closest('li'), closed = li.classList.toggle('closed');
      toggle.textContent = closed ? '▸' : '▾';
      return;
    }
    var dir = e.target.closest('[data-dir-path]');
    if (dir) { select('dir', dir.dataset.dirPath); return; }
    var member = e.target.closest('.member');
    if (member) {
      var f = data.files[member.dataset.file], line = Number(member.dataset.line);
      var hit = Object.keys(data.flows).filter(function (id) { return data.flows[id].file === member.dataset.file; })
        .filter(function (id) { return (f.funcs.filter(function (x) { return x.line === line; })[0] || {}).name === id.split('::').pop(); })[0];
      select('file', member.dataset.file);
      if (hit) { state.fn = hit; render(); }
      return;
    }
    var file = e.target.closest('[data-file]');
    if (file) { select('file', file.dataset.file); }
  });
  var tabBtn = document.querySelector('.legend-tab'), legend = document.getElementById('legend');
  function legendOpen(on) {
    if (!legend) { return; }
    if (on) { legend.hidden = false; requestAnimationFrame(function () { legend.classList.add('open'); }); }
    else { legend.classList.remove('open'); setTimeout(function () { legend.hidden = true; }, 230); }
    tabBtn.setAttribute('aria-expanded', on ? 'true' : 'false');
  }
  if (tabBtn) { tabBtn.addEventListener('click', function () { legendOpen(!legend.classList.contains('open')); }); }
  if (legend) { legend.querySelector('.legend-close').addEventListener('click', function () { legendOpen(false); }); }
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { legendOpen(false); } });
  var root = document.querySelector('.tree [data-dir-path=""]');
  if (root) { root.classList.add('sel'); data.rootName = root.textContent.trim().replace(/[/]$/, ''); }
  // Static pre.mermaid blocks (top report sections, e.g. patterns): draw them once
  // with the same Mermaid loader as the tabs (`mermaidReady`: take `window.mermaid` or pull it
  // once), and recolor to the theme like the schemas in `draw()`. This way static schemas do not depend on
  // whether the CDN tag reached this line: the page load is single and it catches up after a failure.
  // `initialize` is not touched here — the page calls it (and `mermaidReady` when pulling).
  // Without such nodes (code_map without extra) the branch is silently skipped; without Mermaid at all (fragment,
  // CDN unavailable) the schema source remains — the documented artifact view.
  var statics = Array.prototype.slice.call(document.querySelectorAll('pre.mermaid'));
  if (statics.length) {
    var ROLE_FILL = [['pctx', '--n-entry'], ['pcontract', '--n-cond'], ['pimpl', '--n-fn'], ['ppart', '--n-ext']];
    function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name); }
    statics.forEach(function (box) { box.setAttribute('data-src', box.textContent); });
    mermaidReady().then(function (m) {
      if (!m.run) { throw new Error('mermaid.run missing'); }
      return m.run({nodes: statics});
    }).then(function () {
        statics.forEach(function (box) {
          var svg = box.querySelector('svg');
          if (!svg) { return; }
          svg.querySelectorAll('.edgeLabel, .edgeLabel *').forEach(function (l) {
            l.style.color = cssVar('--fg'); l.style.backgroundColor = cssVar('--panel'); });
          svg.querySelectorAll('.flowchart-link, path.relation').forEach(function (line) {
            line.style.stroke = cssVar('--muted'); });
          svg.querySelectorAll('marker path').forEach(function (head) {
            head.style.fill = cssVar('--muted'); head.style.stroke = cssVar('--muted'); });
          svg.querySelectorAll('g.node').forEach(function (g) {
            var role = ROLE_FILL.filter(function (pair) { return g.classList.contains(pair[0]); })[0];
            if (!role) { return; }
            g.querySelectorAll('rect, polygon, circle, ellipse').forEach(function (shape) {
              shape.style.setProperty('fill', cssVar(role[1]), 'important');
              shape.style.setProperty('stroke', cssVar('--line'), 'important'); });
            g.querySelectorAll('div, span, p, text, tspan').forEach(function (t) {
              t.style.color = cssVar('--fg'); });
          });
        });
    }).catch(function () {
      // Mermaid did not load or did not allow run — keep the text source (it is readable on its own).
      statics.forEach(function (box) { box.textContent = box.getAttribute('data-src'); });
    });
  }
  render();
})();
'''
