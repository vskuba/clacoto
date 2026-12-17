"""
The generated fact blocks of `docs/about/clacoto.html` — the About page's numbers come from code.

Search: about page facts, namespace catalog, hook checks table renderer, entry points roster

The About page itself is hand-written (layout, prose, SVG diagrams); every fact list on it is a
docs_blocks block, so a changed module updates the page on the next `--docs` run instead of
leaving the page lying. Five blocks live in `docs/about/clacoto.html`:

    about-glance        the count strip — namespaces, modules, tests, hook checks, events, skills
    about-namespaces    one row per namespace under `src/clacoto`, subject from its docstring
    about-hooks         the hook checks table, rendered from CLACOTO_HOOK_CHECKS / EVENTS
    about-entry-points  console scripts, cct commands, skills, hook targets — from the files
    about-extensions    the extension seams, rendered from the discovery modules' constants

The renderers walk the tree with `os`, `ast`, `json` and `tomllib` only and never import the
code they describe. A missing directory degrades to a note row, never a crash; the same tree
always renders the same bytes, so a regenerated page never drifts on its own.
"""
import ast
import json
import os
import tomllib
from pathlib import Path

# The page these blocks render into — registered in `docs_blocks.DOCS_BLOCKS`.
DOCS_ABOUT_PAGE = 'docs/about/clacoto.html'

# The module the hook tables live in, relative to the tree root.
DOCS_ABOUT_HOOK_MODULE = 'src/clacoto/clacoto/clacoto_hook.py'
DOCS_ABOUT_EXT_MODULE = 'src/clacoto/clacoto/clacoto_extensions.py'
DOCS_ABOUT_PLUGIN_EXT_MODULE = 'scripts/claude_plugin/claude_plugin_ext.py'
DOCS_ABOUT_DISPATCHER = 'src/clacoto/project/project_tools.py'


# --- The public renderers (one per registered block) ---

def docs_about_glance(root) -> str:
    """The count strip: how big the layer is, one stat card per number.

    Search: about page counts, layer size numbers, stat cards renderer

    Counts namespaces, modules and tests under `src/clacoto`, the hook checks and event rows
    of the dispatcher, and the skills. A tree without `src/clacoto` degrades to a note row.
    """
    src = Path(root) / 'src' / 'clacoto'
    if not src.is_dir():
        return _note('no `src/clacoto` under the tree — no counts to render')
    namespaces = _about_namespaces(root)
    modules = tests = 0
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = [d for d in dirnames if d != '__pycache__']
        for name in filenames:
            if name.endswith('.py'):
                modules += 1
                if name.endswith('_test.py'):
                    tests += 1
    stats = [('namespaces', len(namespaces)), ('modules', modules), ('tests', tests)]
    hook_tables = _about_hook_tables(root)
    if hook_tables is not None:
        checks, events = hook_tables
        stats += [('hook checks', len(checks)), ('event rows', len(events))]
    stats += [('skills', len(_about_skills(root)))]
    cards = ''.join(f'<div class="stat"><b>{value}</b><span>{_esc(label)}</span></div>'
                    for label, value in stats)
    return f'<div class="stats">{cards}</div>'


def docs_about_namespaces(root) -> str:
    """The namespace catalog: one row per namespace, subject from its own docstring.

    Search: namespace catalog table, layer namespaces inventory, subject line per package

    Each row is a directory under `src/clacoto`; the subject is the first line of the first
    docstring line of a representative module — the module named after the namespace when one
    exists, otherwise the first module in alphabetical order. Tests are skipped as sources.
    """
    namespaces = _about_namespaces(root)
    if not namespaces:
        return _note('no namespaces under `src/clacoto` — nothing to catalog')
    rows = []
    for name, path in namespaces:
        subject = _about_subject(_about_representative(path))
        rows.append(f'<tr><td><code>{_esc(name)}</code></td>'
                    f'<td>{_code(subject) if subject else _em()}</td></tr>')
    caption = (f'{len(namespaces)} namespaces under `src/clacoto` — the subject is the first '
               'docstring line of a representative module')
    return (_about_caption(caption)
            + '<div class="tablewrap"><table class="fact"><thead><tr>'
              '<th>Namespace</th><th>Subject</th></tr></thead><tbody>'
              + ''.join(rows) + '</tbody></table></div>')


def docs_about_hooks(root) -> str:
    """The hook checks table: check, kind, budget, tools, where it runs, its valve.

    Search: hook checks table renderer, dispatcher table from code, gate record show inventory

    Rendered from the two registration tables of `clacoto_hook.py` — `CLACOTO_HOOK_CHECKS`
    (what each check is) and `CLACOTO_HOOK_EVENTS` (the wiring, which says where each check
    runs) — parsed with `ast`, never imported. A tree without the module degrades to a note.
    """
    tables = _about_hook_tables(root)
    if tables is None:
        return _note(f'no `{DOCS_ABOUT_HOOK_MODULE}` — no hook tables to render')
    checks, events = tables
    runs = {}
    for (event, matcher), names in sorted(events.items()):
        label = f'{event}:{matcher}' if matcher else event
        for name in names:
            runs.setdefault(name, []).append(label)
    rows = []
    for name in sorted(checks):
        spec = checks[name]
        kind = str(spec.get('kind', '?'))
        by_event = spec.get('kind_by_event') or {}
        if by_event:
            kind += ' · ' + '; '.join(f'{k} on {ev}'
                                      for ev, k in sorted(by_event.items()))
        if spec.get('cancel_once'):
            kind += ' (cancel once)'
        tools = ', '.join(spec.get('tools') or ()) or _em()
        where = ', '.join(runs.get(name) or ['—'])
        valve = spec.get('valve') or '—'
        rows.append(f'<tr><td><code>{_esc(name)}</code></td><td>{_esc(kind)}</td>'
                    f'<td>{spec.get("budget_ms", "?")} ms</td><td>{_esc(tools)}</td>'
                    f'<td>{_esc(where)}</td><td><code>{_esc(valve)}</code></td></tr>')
    caption = (f'{len(checks)} checks · {len(events)} event rows — rendered from '
               '`CLACOTO_HOOK_CHECKS` and `CLACOTO_HOOK_EVENTS` in `clacoto_hook.py`')
    return (_about_caption(caption)
            + '<div class="tablewrap"><table class="fact"><thead><tr>'
              '<th>Check</th><th>Kind</th><th>Budget</th><th>Answers for</th>'
              '<th>Runs on</th><th>Valve</th></tr></thead><tbody>'
              + ''.join(rows) + '</tbody></table></div>')


def docs_about_entry_points(root) -> str:
    """The entry-point roster: console scripts, cct commands, skills, hook targets.

    Search: entry points table renderer, cct commands inventory, skills roster from frontmatter

    Four short tables, all from files: `[project.scripts]` of `pyproject.toml`, the command
    comparisons of the cct dispatcher, the frontmatter of every `skills/*/SKILL.md`, and the
    wiring of `hooks/hooks.json`. A missing source skips its table with a note, never a crash.
    """
    parts = []
    scripts = _about_scripts(root)
    if scripts:
        rows = ''.join(f'<tr><td><code>{_esc(name)}</code></td>'
                       f'<td><code>{_esc(target)}</code></td></tr>'
                       for name, target in sorted(scripts.items()))
        parts.append('<h4>Console scripts</h4><div class="tablewrap"><table class="fact">'
                     '<thead><tr><th>Command</th><th>Entry</th></tr></thead><tbody>'
                     + rows + '</tbody></table></div>')
    else:
        parts.append('<h4>Console scripts</h4>' + _note('no `[project.scripts]` — none declared'))
    commands = _about_commands(root)
    if commands:
        chips = ''.join(f'<span class="chip"><code>{_esc(c)}</code></span>' for c in commands)
        parts.append('<h4>cct commands</h4><p class="chips">' + chips + '</p>'
                     + _note('Anything else is a module name: `cct <module> [args…]` runs it directly.'))
    else:
        parts.append('<h4>cct commands</h4>' + _note(f'no `{DOCS_ABOUT_DISPATCHER}`'))
    skills = _about_skills(root)
    if skills:
        rows = ''.join(f'<tr><td><code>/clacoto:{_esc(name)}</code></td>'
                       f'<td>{_code(desc)}</td></tr>' for name, desc in skills)
        parts.append('<h4>Skills (slash commands)</h4><div class="tablewrap">'
                     '<table class="fact"><thead><tr><th>Slash command</th>'
                     '<th>What it says</th></tr></thead><tbody>'
                     + rows + '</tbody></table></div>')
    else:
        parts.append('<h4>Skills (slash commands)</h4>' + _note('no `skills/` — none found'))
    targets = _about_hook_targets(root)
    if targets:
        rows = ''.join(f'<tr><td><code>{_esc(event)}</code></td>'
                       f'<td>{_esc(matcher)}</td><td><code>{_esc(args)}</code></td></tr>'
                       for event, matcher, args in targets)
        parts.append('<h4>Hook entries</h4><div class="tablewrap"><table class="fact">'
                     '<thead><tr><th>Event</th><th>Matcher</th><th>Target</th></tr></thead>'
                     '<tbody>' + rows + '</tbody></table></div>'
                     + _note('Generated from the two registration tables of `clacoto_hook.py` — `hooks/hooks.json` is never edited by hand.'))
    else:
        parts.append('<h4>Hook entries</h4>' + _note('no `hooks/hooks.json` — none found'))
    return ''.join(parts)


def docs_about_extensions(root) -> str:
    """The extension seams: the names and constants an extension builds against.

    Search: extension seams table, entry point group from code, base version contract

    Rendered from the discovery modules themselves — the entry-point group and contract of
    `clacoto_extensions.py`, the module families of `claude_plugin_ext.py` — plus a walk over
    every `pyproject.toml` in the tree for extensions that declare themselves here. The tree
    declares none by design: extensions live in their own repositories.
    """
    base = _about_constants(root, DOCS_ABOUT_EXT_MODULE,
                            ('CLACOTO_EXTENSIONS_GROUP', 'CLACOTO_EXTENSIONS_CONTRACT',
                             'CLACOTO_BASE_VERSION'))
    plugin = _about_constants(root, DOCS_ABOUT_PLUGIN_EXT_MODULE,
                              ('CLAUDE_PLUGIN_EXT_SESSION', 'CLAUDE_PLUGIN_EXT_HOOK'))
    if not base and not plugin:
        return _note('no extension discovery modules — no seams to render')
    group = base.get('CLACOTO_EXTENSIONS_GROUP', '—')
    contract = base.get('CLACOTO_EXTENSIONS_CONTRACT', '—')
    version = base.get('CLACOTO_BASE_VERSION', '—')
    session = plugin.get('CLAUDE_PLUGIN_EXT_SESSION', '—')
    hook = plugin.get('CLAUDE_PLUGIN_EXT_HOOK', '—')
    rows = [
        ('Entry-point group', f'<code>{_esc(str(group))}</code>',
         'an extension declares its tool roots and registration; discovered by '
         '`clacoto.clacoto.clacoto_extensions`'),
        ('Contract', f'<code>{_esc(str(contract))}</code>',
         'the registration contract number an extension must carry'),
        ('Base version', f'<code>{_esc(str(version))}</code>',
         'what an extension\'s `min_base_version` is checked against'),
        ('Session family', f'<code>{_esc(str(session))}</code>',
         'session panels and tables — modules named `claude_session_ext_<name>` on any floor'),
        ('Hook family', f'<code>{_esc(str(hook))}</code>',
         'hooks and usage signals — modules named `claude_hook_ext_<name>` on any floor'),
    ]
    body = ''.join(f'<tr><td>{_esc(label)}</td><td>{value}</td><td>{_code(what)}</td></tr>'
                   for label, value, what in rows)
    declared = _about_declared(root)
    if declared:
        names = ', '.join(name for name, _ in declared)
        tail = _note(f'Declared in this tree: {names}.')
    else:
        tail = _note('None declared in this tree — extensions live in their own repositories '
                 '(clacoto-dsh, clacoto-session, clacoto-patterns) and join through the group above.')
    return ('<div class="tablewrap"><table class="fact"><thead><tr><th>Seam</th>'
            '<th>Declared as</th><th>What it carries</th></tr></thead><tbody>'
            + body + '</tbody></table></div>' + tail)


# --- The private helpers ---

def _about_namespaces(root):
    """The namespace directories under `src/clacoto`, sorted, as (name, path) pairs."""
    src = Path(root) / 'src' / 'clacoto'
    if not src.is_dir():
        return []
    found = [(d.name, d) for d in src.iterdir()
             if d.is_dir() and not d.name.startswith('_')]
    return sorted(found, key=lambda pair: pair[0])


def _about_representative(namespace_dir):
    """The module a namespace is described by: the one named after it, else the first."""
    preferred = namespace_dir / f'{namespace_dir.name}.py'
    if preferred.is_file():
        return preferred
    for path in sorted(namespace_dir.glob('*.py')):
        if not path.name.endswith('_test.py') and path.name != '__init__.py':
            return path
    return preferred


def _about_subject(module_path):
    """The first docstring line of a module, or None when it has none."""
    if module_path is None or not Path(module_path).is_file():
        return None
    try:
        tree = ast.parse(Path(module_path).read_text(encoding='utf-8', errors='replace'))
    except (OSError, SyntaxError, ValueError):
        return None
    doc = ast.get_docstring(tree)
    if not doc:
        return None
    return doc.strip().splitlines()[0].strip()


def _about_hook_tables(root):
    """(checks, events) parsed with `ast.literal_eval`, or None when the module is absent."""
    path = Path(root) / DOCS_ABOUT_HOOK_MODULE
    if not path.is_file():
        return None
    try:
        tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
    except (OSError, SyntaxError, ValueError):
        return None
    tables = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name):
            continue
        if target.id not in ('CLACOTO_HOOK_CHECKS', 'CLACOTO_HOOK_EVENTS'):
            continue
        try:
            tables[target.id] = ast.literal_eval(node.value)
        except (ValueError, TypeError, SyntaxError):
            continue
    if 'CLACOTO_HOOK_CHECKS' not in tables or 'CLACOTO_HOOK_EVENTS' not in tables:
        return None
    return tables['CLACOTO_HOOK_CHECKS'], tables['CLACOTO_HOOK_EVENTS']


def _about_scripts(root):
    """The console scripts of `[project.scripts]`, or an empty dict."""
    path = Path(root) / 'pyproject.toml'
    if not path.is_file():
        return {}
    try:
        data = tomllib.loads(path.read_text(encoding='utf-8'))
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    scripts = data.get('project', {}).get('scripts', {})
    return {str(name): str(target) for name, target in scripts.items()}


def _about_commands(root):
    """The cct subcommands, collected from the dispatcher's own comparisons."""
    path = Path(root) / DOCS_ABOUT_DISPATCHER
    if not path.is_file():
        return []
    try:
        tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
    except (OSError, SyntaxError, ValueError):
        return []
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or node.name != 'project_tools_main':
            continue
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Compare):
                continue
            sides = [sub.left, *sub.comparators]
            if not any(isinstance(s, ast.Name) and s.id == 'command' for s in sides):
                continue
            for side in sides:
                if isinstance(side, ast.Constant) and isinstance(side.value, str):
                    if not side.value.startswith('-') and side.value != 'help':
                        found.add(side.value)
    return sorted(found)


def _about_skills(root):
    """The skills as (name, description) pairs from `skills/*/SKILL.md` frontmatter."""
    skills_dir = Path(root) / 'skills'
    if not skills_dir.is_dir():
        return []
    found = []
    for directory in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
        manifest = directory / 'SKILL.md'
        if not manifest.is_file():
            continue
        name = desc = None
        inside = False
        try:
            lines = manifest.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue
        for line in lines:
            if line.strip() == '---':
                if inside:
                    break
                inside = True
                continue
            if not inside:
                continue
            if line.startswith('name:') and name is None:
                name = line.split(':', 1)[1].strip()
            elif line.startswith('description:') and desc is None:
                desc = line.split(':', 1)[1].strip()
        found.append((name or directory.name, desc or '—'))
    return found


def _about_hook_targets(root):
    """The hook wiring as (event, matcher, target args) rows from `hooks/hooks.json`."""
    path = Path(root) / 'hooks' / 'hooks.json'
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    rows = []
    for event in sorted(data.get('hooks', {})):
        for entry in data['hooks'][event]:
            matcher = str(entry.get('matcher') or '—')
            args = ', '.join(str(arg) for hook in entry.get('hooks', [])
                             for arg in hook.get('args', [])) or '—'
            rows.append((event, matcher, args))
    return rows


def _about_constants(root, relpath, names):
    """The module-level string/int constants of one file, as a name → value dict."""
    path = Path(root) / relpath
    if not path.is_file():
        return {}
    try:
        tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
    except (OSError, SyntaxError, ValueError):
        return {}
    found = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name) or target.id not in names:
            continue
        try:
            found[target.id] = ast.literal_eval(node.value)
        except (ValueError, TypeError, SyntaxError):
            continue
    return found


def _about_declared(root):
    """The extensions declared by any `pyproject.toml` in the tree, as (name, target) pairs."""
    found = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in ('.git', '.venv', 'node_modules', '__pycache__')]
        if 'pyproject.toml' not in filenames:
            continue
        try:
            data = tomllib.loads((Path(dirpath) / 'pyproject.toml')
                                 .read_text(encoding='utf-8'))
        except (OSError, tomllib.TOMLDecodeError):
            continue
        group = data.get('project', {}).get('entry-points', {}).get('clacoto.extensions', {})
        for name, target in group.items():
            found.add((str(name), str(target)))
    return sorted(found)


def _about_caption(text):
    return f'<p class="fact-caption">{_code(text)}</p>'


def _note(text):
    return f'<p class="fact-note">{_code(text)}</p>'


def _em():
    return '<em>—</em>'


def _esc(text):
    return (str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;'))


def _code(text):
    """Escape, then wrap every `span` of the text in a `<code>` element."""
    escaped = _esc(text)
    parts = escaped.split('`')
    if len(parts) % 2 == 0:  # an odd count of backticks: an unterminated span, keep it plain
        return escaped
    return ''.join(f'<code>{part}</code>' if i % 2 else part
                   for i, part in enumerate(parts))