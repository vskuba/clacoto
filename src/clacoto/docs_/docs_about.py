"""
The generated fact blocks of `docs/reference/clacoto_about.html` — the About page's numbers come from code.

Search: about page facts, namespace catalog, hook checks table renderer, entry points roster
Documentation: docs_blocks

The About page itself is hand-written (layout, prose, SVG diagrams); every fact list on it is a
docs_blocks block, so a changed module updates the page on the next `--docs` run instead of
leaving the page lying. Five blocks live in `docs/reference/clacoto_about.html`:

    about-glance        the count strip — namespaces, modules, tests, hook checks, events, skills
    about-namespaces    one row per namespace under `src/clacoto`, subject from its docstring
    about-hooks         the hook checks table, rendered from CLACOTO_HOOK_CHECKS / EVENTS
    about-entry-points  console scripts, cct commands, skills, hook targets — from the files
    about-extensions    the extension seams from the discovery modules' constants, plus the
                        installed extension list rendered from discovery (never a hardcoded name)

`docs_` is core-in-place (`docs/rule/ecosystem.md` §1): the About page renders the layer's own
facts, so reading the core's registration tables and constants is core reading core. The
seam tables and constants are still parsed from the tree with `ast` (a docs run describes the
tree it is pointed at, and is never broken by importing the code it reads); the installed
extension list alone comes from live discovery — the `clacoto.extensions` entry-point group
and the enabled clacoto-dependent plugins through the core plugin-registry helpers. The tools
figures come from the committed manifest next to this page (`DOCS_ABOUT_TOOLS_MANIFEST`), never
from whichever interpreter's importable `clacoto_tools`; a missing or malformed manifest raises
loudly instead of rendering 0. A missing directory degrades to a note row, never a crash; the
same tree always renders the same bytes, so a regenerated page never drifts on its own.
"""
import ast
import json
import os
import tomllib
from pathlib import Path

from clacoto.docs_.docs_paths import CLACOTO_DOCS_DIR

# The page these blocks render into — registered in `docs_blocks.DOCS_BLOCKS`.
DOCS_ABOUT_PAGE = f'{CLACOTO_DOCS_DIR}/reference/clacoto_about.html'

# The copy shipped inside the package so a pip/wheel install (which carries no `docs/`) still
# serves the About page beside the stats report. `docs_about_packaged_sync` mirrors the generated
# page here on every `--docs` run; a test guards the two byte-for-byte. The package-data glob
# `**/*.html` ships it; `docs_about_packaged` reads it via importlib.resources.
DOCS_ABOUT_PACKAGED = 'src/clacoto/docs_/about/clacoto.html'

# The committed manifest of the pinned `clacoto-tools` distribution's universal namespaces.
# The About blocks render the tools figures from this file, so every interpreter — with or
# without an importable `clacoto_tools` — produces the same bytes; absent, the renderer raises.
DOCS_ABOUT_TOOLS_MANIFEST = 'src/clacoto/docs_/about/clacoto_tools.json'

# The module the hook tables live in, relative to the tree root.
DOCS_ABOUT_HOOK_MODULE = 'src/clacoto/clacoto/clacoto_hook.py'
DOCS_ABOUT_EXT_MODULE = 'src/clacoto/clacoto/clacoto_extensions.py'
DOCS_ABOUT_TOOLS_COLLECTIONS_MODULE = 'src/clacoto/tool_/tool_collections.py'
DOCS_ABOUT_API_MODULE = 'src/clacoto/clacoto/clacoto_api.py'
DOCS_ABOUT_PLUGIN_EXT_MODULE = 'src/clacoto/claude_/claude_plugin_ext.py'
DOCS_ABOUT_DISPATCHER = 'src/clacoto/project/project_tools.py'

# The subject families the namespace map groups chips into, in display order. This is a
# presentation grouping of the real namespaces (which come from the tree), not a code fact.
DOCS_ABOUT_FAMILIES = (
    'core & runtime', 'data & storage', 'web & browser', 'media & documents',
    'messaging & services', 'AI & agents', 'system & infra', 'dev tooling',
)

# Which family each namespace reads as. A namespace not listed falls into `other`, so a new
# package still shows up on the map without a code change here.
DOCS_ABOUT_FAMILY_OF = {
    'clacoto': 'core & runtime', 'project': 'core & runtime', 'config_': 'core & runtime',
    'cli_': 'core & runtime', 'journal_': 'core & runtime', 'logging_': 'core & runtime',
    'event_': 'core & runtime', 'state_': 'core & runtime', 'setting_': 'core & runtime',
    'async_': 'core & runtime', 'thread_': 'core & runtime', 'worker_': 'core & runtime',
    'queue_': 'core & runtime', 'round_': 'core & runtime', 'function_': 'core & runtime',
    'data_': 'core & runtime', 'json_': 'core & runtime', 'file_': 'core & runtime',
    'text_': 'core & runtime', 'datetime_': 'core & runtime', 'i18n_': 'core & runtime',
    'dictionary_': 'core & runtime', 'translate_': 'core & runtime',
    'mysql_': 'data & storage', 'sql_': 'data & storage', 'sqlite3_': 'data & storage',
    'redis_': 'data & storage', 'qdrant': 'data & storage', 'opensearch_': 'data & storage',
    'rabbitmq_': 'data & storage', 'google_drive_': 'data & storage', 'geo_': 'data & storage',
    'browser': 'web & browser', 'web_': 'web & browser', 'http_': 'web & browser',
    'page_': 'web & browser', 'useragent_': 'web & browser', 'uvicorn_': 'web & browser',
    'socketio_': 'web & browser', 'js_': 'web & browser', 'php_': 'web & browser',
    'symfony': 'web & browser', 'cloudflare_': 'web & browser', 'auth_': 'web & browser',
    'net_': 'web & browser', 'evm_': 'web & browser', 'x402_': 'web & browser',
    'image_': 'media & documents', 'video': 'media & documents', 'pdf_': 'media & documents',
    'docx_': 'media & documents', 'microphone_': 'media & documents',
    'telegram_': 'messaging & services', 'whatsapp': 'messaging & services',
    'slack_': 'messaging & services', 'insta_': 'messaging & services',
    'tiktok': 'messaging & services', 'email_': 'messaging & services',
    'mail_': 'messaging & services', 'phone_': 'messaging & services',
    'confluence_': 'messaging & services',
    'ai_': 'AI & agents', 'claude_': 'AI & agents', 'mcp_': 'AI & agents',
    'comfyui_': 'AI & agents', 'person': 'AI & agents', 'osint_': 'AI & agents',
    'docker_': 'system & infra', 'systemd_': 'system & infra', 'ssh_': 'system & infra',
    'tmux': 'system & infra', 'x11': 'system & infra', 'gnome': 'system & infra',
    'adb_': 'system & infra', 'apk_': 'system & infra', 'gpu': 'system & infra',
    'proc_': 'system & infra', 'crypto_': 'system & infra',
    'code_': 'dev tooling', 'tool_': 'dev tooling', 'deploy_': 'dev tooling',
    'docs_': 'dev tooling', 'tests_': 'dev tooling', 'git_': 'dev tooling',
    'github_': 'dev tooling', 'commit_': 'dev tooling', 'jira_': 'dev tooling',
    'sentry_': 'dev tooling', 'cronicle_': 'dev tooling', 'circleci_': 'dev tooling',
    'jetbrains': 'dev tooling',
}


# --- The public renderers (one per registered block) ---

def docs_about_glance(root) -> str:
    """The count strip: how big the layer is, one stat card per number.

    Search: about page counts, layer size numbers, stat cards renderer

    Counts core namespaces, modules and tests under `src/clacoto`, the tools namespaces from the
    committed `clacoto-tools` manifest, the hook checks and event rows of the dispatcher, and the
    skills. A tree without `src/clacoto` degrades to a note row; a tree without the manifest
    raises (`docs_about_tools_manifest`) instead of rendering 0 tools namespaces.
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
    stats = [('namespaces', len(namespaces)),
             ('tools namespaces', len(_about_tools_namespaces(root))),
             ('modules', modules), ('tests', tests)]
    hook_tables = _about_hook_tables(root)
    if hook_tables is not None:
        checks, events = hook_tables
        stats += [('hook checks', len(checks)), ('event rows', len(events))]
    stats += [('skills', len(_about_skills(root)))]
    cards = ''.join(f'<div class="stat"><b>{value}</b><span>{_esc(label)}</span></div>'
                    for label, value in stats)
    return f'<div class="stats">{cards}</div>'


def docs_about_namespaces(root) -> str:
    """The namespace map: chips grouped into subject families, subject on hover/tap.

    Search: namespace family map, namespace chips grouped by subject, layer namespaces visual inventory

    Every directory under `src/clacoto` is a chip, grouped into a handful of subject families
    (a presentation grouping, `DOCS_ABOUT_FAMILY_OF`). A chip's subject is the first docstring
    line of the package's `__init__.py`, else of the module named after the namespace; where
    neither exists the chip shows only its name — never a guessed line. The full alphabetical
    list sits behind a `show all` toggle.
    """
    namespaces = _about_namespaces(root)
    if not namespaces:
        return _note('no namespaces under `src/clacoto` — nothing to map')
    subjects = {name: _about_ns_subject(path) for name, path in namespaces}
    grouped = {}
    for name, _path in namespaces:
        family = DOCS_ABOUT_FAMILY_OF.get(name, 'other')
        grouped.setdefault(family, []).append(name)
    families = [f for f in DOCS_ABOUT_FAMILIES if grouped.get(f)]
    if grouped.get('other'):
        families.append('other')
    blocks = []
    for family in families:
        members = grouped[family]
        chips = ''.join(_about_ns_chip(name, subjects.get(name)) for name in members)
        blocks.append(f'<div class="fam"><div class="fam-head">{_esc(family)}'
                      f'<span class="fam-n">{len(members)}</span></div>'
                      f'<div class="fam-chips">{chips}</div></div>')
    caption = (f'{len(namespaces)} namespaces under `src/clacoto`, grouped by subject — '
               'hover or tap a chip for its subject line')
    all_chips = ''.join(_about_ns_chip(name, subjects.get(name)) for name, _ in namespaces)
    show_all = (f'<details class="showall"><summary>Show all {len(namespaces)} namespaces '
                f'(alphabetical)</summary><div class="fam-chips">{all_chips}</div></details>')
    tools_note = _about_tools_note(root)
    return (_about_caption(caption) + tools_note + '<div class="fammap">' + ''.join(blocks)
            + '</div>' + show_all)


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
        tools = ', '.join(spec.get('tools') or ()) or '—'
        where = ', '.join(runs.get(name) or ['—'])
        valve = spec.get('valve')
        valve_cell = (f'<code class="valve" title="{_esc(valve)}">{_esc(_about_valve_short(valve))}</code>'
                      if valve else '—')
        rows.append(f'<tr><td><code>{_esc(name)}</code></td><td>{_esc(kind)}</td>'
                    f'<td>{spec.get("budget_ms", "?")} ms</td><td>{_esc(tools)}</td>'
                    f'<td>{_esc(where)}</td><td>{valve_cell}</td></tr>')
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


def docs_about_extensions(root, *, live=False) -> str:
    """The extension seams: the names and constants an extension builds against.

    Search: extension seams table, entry point group from code, base version contract

    Rendered from the discovery modules themselves — the entry-point group and contract of
    `clacoto_extensions.py`, the module families of `claude_plugin_ext.py` — plus a walk over
    every `pyproject.toml` in the tree for extensions that declare themselves here. The base
    names no extension: the page lists whatever is declared, and a neutral generic line when
    there is none (the public repository ships that state).

    `live` adds the installed extension list from discovery (`_about_installed_extensions`:
    the entry-point group and the enabled clacoto-dependent plugins). It is opt-in because the
    committed block must be reproducible from the tree on every machine — live installed
    plugins are machine state, not tree state, so the registered (committed/drift-checked)
    renderer leaves them out and a local live view passes `live=True` to list what is installed.
    """
    base = _about_constants(root, DOCS_ABOUT_EXT_MODULE,
                            ('CLACOTO_EXTENSIONS_GROUP', 'CLACOTO_EXTENSIONS_CONTRACT',
                             'CLACOTO_BASE_VERSION'))
    api = _about_constants(root, DOCS_ABOUT_API_MODULE, ('CLACOTO_API_LEVEL',))
    collections = _about_constants(root, DOCS_ABOUT_TOOLS_COLLECTIONS_MODULE,
                                   ('TOOL_COLLECTIONS_GROUP',))
    plugin = _about_constants(root, DOCS_ABOUT_PLUGIN_EXT_MODULE,
                              ('CLAUDE_PLUGIN_EXT_SESSION', 'CLAUDE_PLUGIN_EXT_HOOK'))
    if not base and not plugin:
        return _note('no extension discovery modules — no seams to render')
    group = base.get('CLACOTO_EXTENSIONS_GROUP', '—')
    contract = base.get('CLACOTO_EXTENSIONS_CONTRACT', '—')
    version = base.get('CLACOTO_BASE_VERSION', '—')
    level = api.get('CLACOTO_API_LEVEL', '—')
    session = plugin.get('CLAUDE_PLUGIN_EXT_SESSION', '—')
    hook = plugin.get('CLAUDE_PLUGIN_EXT_HOOK', '—')
    collections_group = collections.get('TOOL_COLLECTIONS_GROUP', '—')
    rows = [
        ('Entry-point group', f'<code>{_esc(str(group))}</code>',
         'an extension declares its tool roots and registration; discovered by '
         '`clacoto.clacoto.clacoto_extensions`'),
        ('Contract', f'<code>{_esc(str(contract))}</code>',
         'the registration contract number an extension must carry'),
        ('Base version', f'<code>{_esc(str(version))}</code>',
         'what an extension\'s `min_base_version` is checked against'),
        ('API level', f'<code>{_esc(str(level))}</code>',
         'what an extension\'s `min_api_level` is checked against (`clacoto_api_check`)'),
        ('Tool collections', f'<code>{_esc(str(collections_group))}</code>',
         'a distribution registers its regular tools package as a search collection; discovered by '
         '`clacoto.tool_.tool_collections` as one root `[name version]`'),
        ('Session family', f'<code>{_esc(str(session))}</code>',
         'session panels and tables — modules named `claude_session_ext_<name>` on any floor'),
        ('Hook family', f'<code>{_esc(str(hook))}</code>',
         'hooks and usage signals — modules named `claude_hook_ext_<name>` on any floor'),
    ]
    body = ''.join(f'<tr><td>{_esc(label)}</td><td>{value}</td><td>{_code(what)}</td></tr>'
                   for label, value, what in rows)
    declared = _about_declared(root)
    installed = _about_installed_extensions() if live else []
    lines = []
    if declared:
        lines.append('Declared in this tree: ' + ', '.join(name for name, _ in declared))
    if installed:
        lines.append('Installed: ' + ', '.join(installed))
    if lines:
        tail = _note('. '.join(lines) + '.')
    else:
        tail = _note('None declared in this tree — extensions live in their own repositories '
                     'and join through the group above.')
    return ('<div class="tablewrap"><table class="fact"><thead><tr><th>Seam</th>'
            '<th>Declared as</th><th>What it carries</th></tr></thead><tbody>'
            + body + '</tbody></table></div>' + tail)


# --- The packaged copy ---

def docs_about_packaged_sync(root) -> bool:
    """Mirror the generated About page into the package so a wheel ships it; True when written.

    Search: sync about page into package, packaged about copy, wheel about page

    The checkout page (`DOCS_ABOUT_PAGE`) is the source; this copies it byte-for-byte to
    `DOCS_ABOUT_PACKAGED` under `src/clacoto`, which the package-data glob ships and
    `docs_about_packaged` reads in a wheel install. Already current — no write,
    False; the source absent — False, never a crash. `docs_blocks_regenerate` calls it after the
    blocks land, and a test asserts the two files never drift.
    """
    src = Path(root) / DOCS_ABOUT_PAGE
    dst = Path(root) / DOCS_ABOUT_PACKAGED
    if not src.is_file():
        return False
    data = src.read_bytes()
    if dst.is_file() and dst.read_bytes() == data:
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    return True


# --- The public reader ---

def docs_about_packaged() -> bytes | None:
    """The About page shipped inside the package (a wheel has no `docs/`); None when absent.

    Search: about page package data, importlib.resources about clacoto html, packaged about bytes

    The copy lives at `clacoto/docs_/about/clacoto.html`, mirrored from `docs/reference/clacoto_about.html`
    by `docs_about_packaged_sync` so the wheel and the checkout never drift. This is the public
    reader the report renderers use (the base cache and the dashboard) so the About sources live
    in one place. Frozen in `CLACOTO_API_NAMES` for the dashboard's About route.
    """
    try:
        from importlib.resources import files               # noqa: PLC0415 — the rare refresh path
        return files('clacoto').joinpath('docs_', 'about', 'clacoto.html').read_bytes()
    except (OSError, ValueError, ModuleNotFoundError, FileNotFoundError):
        return None


def docs_about_html(folder: str = '') -> str:
    """The About page HTML — the content of the standalone About page, freshest source first.

    Search: about page html source, read the about clacoto page html, dashboard about route content

    The About page is a page of its own (model 19): the dashboard's page server answers it at
    `/about.html`, and a report written to disk links to the sibling `about.html` copy the base's
    cache write lays down. The sources, freshest first: the checkout's `docs/reference/clacoto_about.html`,
    the package copy `clacoto/docs_/about/clacoto.html`, then a copy already beside the report
    (`folder`). Empty when none is available — the menu item hides. This is the public seam the
    base and the dashboard share — the About content stays the base's, no renderer re-parses it.
    Frozen in `CLACOTO_API_NAMES` for the dashboard's About route.
    """
    from clacoto_tools.config_.config_root import config_root_layer_checkout  # noqa: PLC0415
    checkout = config_root_layer_checkout(__file__)
    if checkout:
        src = checkout / DOCS_ABOUT_PAGE
        try:
            if src.is_file():
                return src.read_text(encoding='utf-8')
        except OSError:
            pass
    data = docs_about_packaged()
    if data is not None:
        try:
            return data.decode('utf-8')
        except UnicodeDecodeError:
            pass
    if folder:
        try:
            sibling = Path(folder) / 'about.html'
            if sibling.is_file():
                return sibling.read_text(encoding='utf-8')
        except OSError:
            pass
    return ''


def docs_about_package_count(root) -> int:
    """How many core packages the tree holds: the namespace directories under `src/clacoto`.

    Search: package count of the tree, how many packages src/clacoto holds, the number a doc states

    The same count the About page shows for the core (`_about_namespaces` below), so a figure
    written into prose can be checked against the tree instead of typed by hand:
    `docs_blocks_prose_numbers` compares a stated number with this one and stops on a drift.
    Universal tool packages come from the committed `clacoto-tools` manifest — in a monorepo
    checkout the workspace member is what that manifest mirrors — and are counted separately
    (`_about_tools_namespaces`), never as if they lived under `src/clacoto`.
    """
    return len(_about_namespaces(root))


def docs_about_tools_manifest(root) -> dict:
    """The pinned `clacoto-tools` figures from the committed manifest, or a loud error.

    Search: tools namespaces manifest, pinned clacoto-tools count, deterministic about tools

    The manifest carries the distribution version, the pinned revision and the sorted universal
    namespace names. Reading it instead of `importlib.util.find_spec('clacoto_tools')` makes
    every interpreter render the same figures, with or without an importable tools package. A
    missing, unreadable or empty manifest raises `RuntimeError` — the renderer must never fall
    back to 0 when the tools source is absent.
    """
    path = Path(root) / DOCS_ABOUT_TOOLS_MANIFEST
    if not path.is_file():
        raise RuntimeError(
            f'no `{DOCS_ABOUT_TOOLS_MANIFEST}` — the About tools figures come from the committed '
            'clacoto-tools manifest, not from whichever interpreter can import clacoto_tools')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f'`{DOCS_ABOUT_TOOLS_MANIFEST}` is unreadable: {exc}') from exc
    if not isinstance(data, dict):
        raise RuntimeError(f'`{DOCS_ABOUT_TOOLS_MANIFEST}` must hold a JSON object')
    namespaces = data.get('namespaces')
    if (not isinstance(namespaces, list) or not namespaces
            or not all(isinstance(one, str) and one for one in namespaces)):
        raise RuntimeError(
            f'`{DOCS_ABOUT_TOOLS_MANIFEST}` carries no non-empty namespaces list')
    version = data.get('version')
    if not isinstance(version, str) or not version:
        raise RuntimeError(f'`{DOCS_ABOUT_TOOLS_MANIFEST}` carries no distribution version')
    return {'distribution': str(data.get('distribution') or 'clacoto-tools'),
            'version': version,
            'revision': str(data.get('revision') or ''),
            'namespaces': list(namespaces)}


# --- The private helpers ---

def _about_namespaces(root):
    """The namespace directories under `src/clacoto` that hold Python files, sorted, as (name, path) pairs."""
    return _about_namespaces_in(Path(root) / 'src' / 'clacoto')


def _about_namespaces_in(src):
    """Namespace directories with Python files directly inside, sorted, as (name, path) pairs."""
    src = Path(src)
    if not src.is_dir():
        return []
    # a directory with no .py of its own (a leftover __pycache__ of a removed package) is not one
    found = [(d.name, d) for d in src.iterdir()
             if d.is_dir() and not d.name.startswith('_') and any(d.glob('*.py'))]
    return sorted(found, key=lambda pair: pair[0])


def _about_tools_namespaces(root):
    """The universal namespace names listed by the committed `clacoto-tools` manifest."""
    return docs_about_tools_manifest(root)['namespaces']


def _about_tools_note(root):
    """A short line naming the manifest's universal namespaces and distribution version.

    Search: universal namespaces note, workspace member wording, separate tools root line

    In a monorepo checkout the committed figures mirror the workspace member beside the core,
    and the line says so; a split-era tree names the separate root instead — same figures.
    """
    manifest = docs_about_tools_manifest(root)
    namespaces = manifest['namespaces']
    home = ('the workspace member `clacoto-tools`, package `clacoto_tools`'
            if (Path(root) / 'clacoto-tools' / 'clacoto_tools').is_dir()
            else 'the separate `clacoto_tools` root')
    return (_about_caption(f'{len(namespaces)} universal namespaces come from {home}, '
                           f'distribution `clacoto-tools` {manifest["version"]}'))


def _about_ns_subject(namespace_dir):
    """A namespace's subject: its `__init__.py` docstring, else the eponymous module's.

    Only these two reliable sources are read; when neither carries a docstring the answer is
    None and the chip shows just its name — never a guess from an arbitrary module.
    """
    for candidate in (namespace_dir / '__init__.py',
                      namespace_dir / f'{namespace_dir.name}.py'):
        subject = _about_subject(candidate)
        if subject:
            return subject
    return None


def _about_ns_chip(name, subject):
    """One namespace chip: the name, with the subject on hover (title) and tap (data)."""
    if subject:
        return (f'<button class="nschip" type="button" title="{_esc(subject)}" '
                f'data-subject="{_esc(subject)}">{_esc(name)}</button>')
    return f'<button class="nschip" type="button">{_esc(name)}</button>'


def _about_valve_short(valve):
    """The distinctive part of a `CLAUDE_HOOK_<NAME>_PASS` valve; the full name stays on hover.

    The old `CLAUDE_GATE_<NAME>_PASS` spelling of a valve strips the same way.
    """
    for prefix in ('CLAUDE_HOOK_', 'CLAUDE_GATE_'):
        if valve.startswith(prefix) and valve.endswith('_PASS'):
            return valve[len(prefix):-len('_PASS')]
    return valve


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


def _about_hook_module(path):
    """The hook module loaded by path, or None: the tables are derived from `HOOKS` now."""
    import importlib.util                                   # noqa: PLC0415 — one load per call

    path = Path(path)
    if not path.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location('_clacoto_hook_tables', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception:                                       # noqa: BLE001 — a broken module: no tables
        return None
    return module


def _about_hook_tables(root):
    """(checks, events) from the loaded hook module, or None when the module is absent."""
    module = _about_hook_module(Path(root) / DOCS_ABOUT_HOOK_MODULE)
    checks = getattr(module, 'CLACOTO_HOOK_CHECKS', None) if module else None
    events = getattr(module, 'CLACOTO_HOOK_EVENTS', None) if module else None
    if not isinstance(checks, dict) or not isinstance(events, dict):
        return None
    return checks, events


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


def _about_installed_extensions() -> list:
    """The installed extension names from live discovery — never a hardcoded list.

    Search: installed extensions for the about page, discover extension names, entry point
    and enabled plugin extension list.

    Two sources mirror the two installation modes (`docs/rule/extension_sections.md` §3): the
    `clacoto.extensions` entry-point group (`clacoto_extensions`) and the enabled Claude Code
    plugins that depend on clacoto (the core plugin-registry helpers — the same ones the
    stats-renderer discovery uses). Failure-soft: a missing registry, a broken entry point or
    an absent helper degrades to "none", never a crash. Sorted and deduplicated; the base
    names no extension, it lists whatever it finds.
    """
    names = set()
    try:
        from clacoto.clacoto.clacoto_extensions import clacoto_extensions  # noqa: PLC0415
        for extension in clacoto_extensions():
            name = str(extension.get('name') or '').strip()
            if name:
                names.add(name)
    except Exception:  # noqa: BLE001 — no metadata backend / broken install: nothing discovered
        pass
    try:
        from clacoto.clacoto.clacoto_extensions import (  # noqa: PLC0415
            clacoto_plugin_depends_on, clacoto_plugin_enabled,
            clacoto_plugin_registry_entries)
        for name, install in clacoto_plugin_registry_entries(str(Path.home())):
            if clacoto_plugin_depends_on(install) and clacoto_plugin_enabled(name):
                names.add(name)
    except Exception:  # noqa: BLE001 — no plugin registry: nothing discovered
        pass
    return sorted(names)


def _about_caption(text):
    return f'<p class="fact-caption">{_code(text)}</p>'


def _note(text):
    return f'<p class="fact-note">{_code(text)}</p>'


def _em():
    return '<em>—</em>'


def _esc(text):
    return (str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
            .replace('"', '&quot;'))


def _code(text):
    """Escape, then wrap every `span` of the text in a `<code>` element."""
    escaped = _esc(text)
    parts = escaped.split('`')
    if len(parts) % 2 == 0:  # an odd count of backticks: an unterminated span, keep it plain
        return escaped
    return ''.join(f'<code>{part}</code>' if i % 2 else part
                   for i, part in enumerate(parts))