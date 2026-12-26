"""The rule-9 channel guard: cross-layer literals and env names outside the registry.

Search: cross layer literal guard, hard-coded port of another layer, hardcoded state path of
another owner, rule 9 channel check, foreign declared port in code, undeclared env in shell.
Documentation: code_eco

Rule 9 (`docs/rule/ecosystem.md` §1.1): files on disk, env variables, HTTP
ports and command calls are dependencies too, each with ONE owner that declares its name — a
consumer asks, never hard-codes. The import side of the boundary is `code_deps` (`--layers`);
the extension-NAME side is `code_eco`; this guards the **literal** side, generically: no
extension name lives here, only the shape of a declaration. The declarations come from
`config_.config_channel` (the base ledger plus what a repo file, an installed distribution, or
the machine's plugin registry shows; the plugin is named by its registry key — a value, not a
constant of this code), and the guard reports per site:

* `path` — a literal naming another zone's declared folder: a universal tool writing a
  core-owned state path (the non-import twin of the tool→core import reach — rule 2), a plugin
  hard-coding the base's cache folder (rule 3/9: ask the owner), or the base naming an installed
  plugin's folder (rule 6 — the registry says who installed `~/.local/state/<name>` even when
  that plugin declared nothing);
* `port` — a literal of a port another repo declared (an env row whose name ends in `PORT`, or
  a `channels` row): a statusline repeating the page server's declared port is the textbook
  site. Only declared ports are judged — a number nobody owns says nothing;
* `env` — a variable read whose namespace the registry speaks but whose name no registry
  declares, in the files the lint's `env_registry` rule does not reach: shell, js and html
  (the lint parses Python only) and Python TEST files (the lint skips tests). One finding, one
  report line: a production Python read belongs to the lint, not here.

The stop/look split is the `code_deps` model: a literal on a new or changed line is `stop`, an
existing site is `look` — the debt the one-owner steps pay down, kept visible. Two honest
exemptions, no silent blanks: a **ledger file** (`config_env.py`, `config_channel.py`, a repo's
`.clacoto/env.json`) declares channels by carrying them — that is the layout decision this
guard rests on, the registry holds every layer's names as data, everybody else asks; and a
deliberate foreign literal carries a `# channel-owner: why` mark on its line (a test pinning a
foreign wire format, a bootstrap that cannot ask yet).

    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_channel .               # debt survey
    PYTHONPATH=src:. python -m clacoto.clacoto.code_.code_channel . --base origin/master
"""
import re
import os
import sys

from pathlib import Path

# The file is also run by path (`python3 clacoto/clacoto/code_/code_channel.py`). Then the
# file's own directory is first on the path, and `import code_` finds the sibling module
# instead of the package.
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

from clacoto_tools.file_.file_walk import FILE_WALK_SKIP, file_walk
from clacoto_tools.config_.config_channel import (CONFIG_CHANNEL_PATH, CONFIG_CHANNEL_PORT,
                                           CONFIG_CHANNEL_STATE_ROOTS, CONFIG_ZONE_CORE,
                                           CONFIG_ZONE_PLUGIN, CONFIG_ZONE_TOOL,
                                           config_channel_records, config_channel_foreign_names,
                                           config_channel_self_name)
from clacoto_tools.config_.config_env import CONFIG_ENV_MACHINE_CARRIED, config_env_known
from clacoto.project.project import project_code_packages
from clacoto.code_.code_change import code_change_map, code_change_stops
from clacoto.clacoto.code_.code_deps import (CODE_DEPS_LOOK, CODE_DEPS_STOP, code_deps_is_test)

# The floors the scan walks: the code of the repository plus the shell, web and manifest
# surfaces that carry the same dependencies as Python does. A tree with none of them (a plain
# project) is walked from its root instead.
CODE_CHANNEL_SPOTS = ('src', 'hooks', 'scripts', 'bin')
CODE_CHANNEL_SUFFIXES = ('.py', '.sh', '.js', '.html')

# Service branches of the walk; `scratchpad` is drafts (the `code_deps` skip shape).
CODE_CHANNEL_SKIP = FILE_WALK_SKIP + ('scratchpad',)

# The root of a home path may be spelled `~`, `$HOME` or `${HOME}` in source; all three name
# the same dependency.
_HOME_LITERAL = re.compile(r'(?:~|\$\{?HOME\}?)/[A-Za-z0-9._\-/{}$]+')

# The joined spelling — `Path.home() / ".local/state/<x>/token"` — carries no home marker: a
# state root opened by its own name is the same literal, and the `~` is implied by the root.
_STATE_FRAGMENT = re.compile(r'(?<![\w/.~-])\.(?:cache|config|local/state|local/share)'
                             r'/[A-Za-z0-9._\-/{}$]+')
_ABS_LITERAL = re.compile(r'(?<![\w/.~-])/[A-Za-z0-9._\-][A-Za-z0-9._\-/]{4,}')

# `~/.cache/<name>/…` and the other state roots: the first folder under a state root names its
# owner even where that owner declared no channel — the machine's plugin registry answers whose
# `<name>` it is (`config_channel_foreign_names`). The roots come from the registry, not here.
_STATE_SHAPE = re.compile(
    r'^~/(?:' + '|'.join(re.escape(one[2:]) for one in CONFIG_CHANNEL_STATE_ROOTS) +
    r')/([A-Za-z0-9._-]+)(?:/|$)')

# A comment mark that waives one line, with a reason required (`cyrillic-key:` convention).
CODE_CHANNEL_ALLOW_MARK = re.compile(r'(?:#|//|<!--)\s*channel-owner:\s*(?P<why>\S.*)')

# Ports: a localhost call (`127.0.0.1:<n>`, `localhost:<n>`, `http://…:<n>/`) or an explicit
# bind (`DASHBOARD_PORT = <n>`, `--port <n>`, `port: <n>`). Both are judged ONLY against a
# declared port — digits nobody owns are noise, never a finding.
_PORT_LITERAL = re.compile(r'(?:127\.0\.0\.1|localhost|\[::1\]|0\.0\.0\.0)[:/](\d{2,5})\b'
                           r'|\b(?:[A-Z][A-Z0-9_]*_PORT|[a-z][a-z0-9_]*_port|port|--port)\b'
                           r'\s*[:=]?\s*(\d{4,5})\b')

# The reader shapes `code_lint._env_reads` knows — used here only for Python TEST files, which
# the lint skips. A production Python read stays under the lint's `env_registry` rule: the same
# problem reported under one report line, not two.
_PY_READERS = ('getenv', 'config_local_get', 'config_get', 'config_setting')
_PY_DICTS = ('os.environ', 'environ')

_SHELL_ENV = re.compile(r'\$\{?([A-Z][A-Z0-9_]{2,})\}?')
_SHELL_ASSIGN = re.compile(r'^\s*(?:local\s+|export\s+|readonly\s+)?([A-Z][A-Z0-9_]{2,})=')
_JS_ENV = re.compile(r'process\.env\.([A-Z][A-Z0-9_]{2,})')

# An env name the shape of a variable, not a partial word.
_ENV_SHAPE = re.compile(r'[A-Z][A-Z0-9_]{2,}\Z')


def code_channel_findings(root='.', base='', records=None, foreign=None) -> list:
    """Every rule-9 channel finding of a repository: foreign literals and undeclared env names.

    Search: cross layer literal findings, foreign port in code, undeclared env vars of a tree.

    Args:
        root: the repository root whose floors are walked.
        base: git ref the stop/look split compares against (empty — HEAD and the index only).
        records: the declared channels to judge against; None — the discovery of
            `config_channel_records(root)` (the precheck passes nothing; tests inject).
        foreign: names of the other installed owners of state folders; None — the plugin
            registry of this machine (`config_channel_foreign_names`); tests inject.

    Returns:
        list[dict]: `{'file', 'line', 'kind', 'name', 'level', 'what'}` per site, sorted by
        place; `kind` is `path`, `port` or `env`, `name` the literal found, `what` the owner it
        belongs to. A site in a ledger file, covered by the line's own `channel-owner:` mark,
        or naming a channel the tree owns is not a finding at all. The `env` lane reads the
        shell/web surfaces Python linting never parses; a name is judged only when its first
        word is a namespace the registries already speak (`CLACOTO_…`, `TOOL_…`) — ordinary
        shell words (`$PWD`, a loop variable) are not channels — and never when it is machine
        carried (`PATH`, `HOME`: plumbing that travels with a shell, not with a project).
    """
    top = Path(root)
    records = tuple(config_channel_records(top) if records is None else records)
    is_layer = _is_layer_tree(top)
    own = _code_channel_own_repos(top)
    state_owners = set(config_channel_foreign_names(top) if foreign is None else foreign)
    env_heads = _code_channel_env_heads(top)

    changes = code_change_map(top, base or None)
    index = _code_channel_index(records, own)
    out, seen = [], set()

    for path in _code_channel_files(top):
        if _code_channel_is_ledger(path):
            continue                          # a ledger declares channels by carrying them
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue
        zone = _code_channel_zone(top, path, is_layer)
        assigned = _code_channel_shell_assigns(lines) if path.suffix == '.sh' else set()
        env_lines = _code_channel_env_lines(path, lines, assigned)
        for lineno, text in enumerate(lines, 1):
            if CODE_CHANNEL_ALLOW_MARK.search(text):
                continue                      # a deliberate, reasoned foreign literal
            for kind, name, owner in _code_channel_literals(text, index, state_owners, zone):
                key = (str(path), lineno, kind, name)
                if key in seen:
                    continue
                seen.add(key)
                out.append({'file': str(path), 'line': lineno, 'kind': kind, 'name': name,
                            'level': _code_channel_level(changes, str(path), lineno),
                            'what': f'hard-coded {kind} of another owner `{owner}` '
                                    f'(rule 9: ask the owner, do not name it)'})
            for name in env_lines.get(lineno, ()):
                if name in CONFIG_ENV_MACHINE_CARRIED or config_env_known(name, str(path)) \
                        or not _code_channel_namespace(name, env_heads):
                    continue
                key = (str(path), lineno, 'env', name)
                if key in seen:
                    continue
                seen.add(key)
                out.append({'file': str(path), 'line': lineno, 'kind': 'env', 'name': name,
                            'level': _code_channel_level(changes, str(path), lineno),
                            'what': 'env read no registry declares — declare it in config_env '
                                    'or this repo\'s .clacoto/env.json (rule 9)'})
    return sorted(out, key=lambda one: (one['file'], one['line'], one['kind'], one['name']))


def code_channel_findings_format(found) -> str:
    """The channel report in words; no findings — every channel is asked, not named.

    Search: channel guard report text, cross layer literal report.
    """
    if not found:
        return 'No cross-layer literals; every env read is declared.'
    stop = sum(1 for one in found if one['level'] == CODE_DEPS_STOP)
    out = [f'{len(found)} rule-9 channel finding(s), of them stop {stop}.']
    for one in found[:40]:
        out.append(f"  {one['level']:5} {_shown(one['file'])}:{one['line']} "
                   f"{one['kind']} `{one['name']}`: {one['what']}")
    if len(found) > 40:
        out.append(f'  … and {len(found) - 40} more')
    return '\n'.join(out)


def _code_channel_files(top: Path) -> list:
    """The walked files: the conventional floors and a pyproject package, the root otherwise."""
    names = [one for one in CODE_CHANNEL_SPOTS if (top / one).is_dir()]
    names += [one for one in project_code_packages(top) if one not in names]
    spots = [top / one for one in names]
    if not spots:
        spots = [top]
    out = []
    for spot in spots:
        out += file_walk(spot, CODE_CHANNEL_SUFFIXES, skip=CODE_CHANNEL_SKIP,
                         prune=_is_nested_checkout)
    root_py = [one for one in top.iterdir()
               if one.is_file() and one.suffix in CODE_CHANNEL_SUFFIXES] if top.is_dir() else []
    return sorted(set(out) | set(root_py))


def _code_channel_index(records, own: set) -> dict:
    """Foreign channels: declared paths by longest prefix, declared ports by number.

    A record the scanned tree declares for itself (`repo` in `own`) is the owner at home and
    never enters the index. Everything else does, WITH its zone, because the verdict needs the
    direction (the matrix in `_code_channel_path_owner`): the base ledger stays in the index
    even when the base is scanned — its core rows are what a universal tool must not name.
    """
    paths, ports = [], {}
    for one in records:
        if one.repo in own:
            continue
        zone = _code_channel_zone_of(one)
        if one.kind == CONFIG_CHANNEL_PORT:
            ports.setdefault(one.name, (_code_channel_label(one), zone))
        elif one.kind == CONFIG_CHANNEL_PATH:
            paths.append((_code_channel_key(one.name), _code_channel_label(one), zone))
    paths.sort(key=lambda one: -len(one[0]))
    return {'path': paths, 'port': ports}


def _code_channel_zone_of(one) -> str:
    """The zone a record belongs to: declared, or read from the owner's package.

    A plugin record is plugin by definition. A base record derived from an env row arrives with
    an empty zone — the registry (`config_`, a universal tool) must not name the core list
    (rule 2), so the classification lives here: the owner's first path word against
    `CODE_DEPS_CORE`, the mechanical mirror of the core statement in `docs/guide/clacoto.md`.
    """
    from clacoto_tools.config_.config_channel import CONFIG_ZONE_PLUGIN, config_channel_owner_head
    if one.repo != '<base>':
        return CONFIG_ZONE_PLUGIN
    if one.zone:
        return one.zone
    return _code_channel_record_zone(config_channel_owner_head(one.owner))


def _code_channel_label(one) -> str:
    """The owner words for a finding: the base ledger says so, a plugin says its name."""
    return 'the base registry' if one.repo == '<base>' else one.repo


def _code_channel_literals(text: str, index: dict, state_owners: set, zone: str) -> list:
    """Foreign channel literals inside one line: `(kind, literal, owner)` per site."""
    out = []
    for regex in (_HOME_LITERAL, _ABS_LITERAL):
        for match in regex.finditer(text):
            name = match.group(0)
            owner = _code_channel_path_owner(name, index, state_owners, zone)
            if owner:
                out.append((CONFIG_CHANNEL_PATH, name, owner))
    for match in _STATE_FRAGMENT.finditer(text):
        name = '~/' + match.group(0)
        owner = _code_channel_path_owner(name, index, state_owners, zone)
        if owner:
            out.append((CONFIG_CHANNEL_PATH, name, owner))
    for match in _PORT_LITERAL.finditer(text):
        port = match.group(1) or match.group(2)
        hit = index['port'].get(port)
        if not hit:
            continue
        owner, record_zone = hit
        if record_zone == CONFIG_ZONE_CORE and zone == CONFIG_ZONE_CORE:
            continue                        # the core serves its own declared port
        if record_zone == CONFIG_ZONE_TOOL and zone in (CONFIG_ZONE_CORE, CONFIG_ZONE_TOOL):
            continue                        # a tool's port is shared ground inside the layer
        out.append((CONFIG_CHANNEL_PORT, port, owner))
    return out


def _code_channel_path_owner(name: str, index: dict, state_owners: set, zone: str) -> str:
    """The foreign owner of a path literal under the direction matrix, or ''.

    A declared channel covers a literal when the literal equals it or sits inside it (a file of
    a declared folder). The verdict is the rule matrix, per direction:

    * a `core` record named by a `core` file — the owner at home, nothing (and the ledger files
      are exempt before this point anyway); named by a `tool` file it is the non-import
      universal→core reach (rule 2), by a plugin file — a consumer copying the owner's value
      (rules 3/9): a finding both ways;
    * a `tool` record is shared ground inside the layer (rules 1/2: core may use tools, tools
      use each other), but a plugin naming a tool's folder hard-codes what it should ask — a
      finding for plugin files only;
    * a `plugin` record: the base naming it is reverse knowledge (rule 6), one plugin naming
      another is forbidden contact (rule 5) — a finding for every file zone.

    The state-folder shape answers for owners that declared nothing: a first folder under
    `~/.cache/<name>/` (or the config/state/share roots) that belongs to an INSTALLED plugin is
    that plugin's territory by installation, and naming it from another tree is the same reach.
    """
    key = _code_channel_key(name)
    for declared, owner, record_zone in index['path']:
        if not _code_channel_covers(declared, key):
            continue
        if record_zone == CONFIG_ZONE_CORE and zone == CONFIG_ZONE_CORE:
            return ''
        if record_zone == CONFIG_ZONE_TOOL and zone in (CONFIG_ZONE_CORE, CONFIG_ZONE_TOOL):
            return ''
        return owner
    shape = _STATE_SHAPE.match(key)
    if shape and shape.group(1) in state_owners:
        return shape.group(1)
    return ''


def _code_channel_covers(declared: str, key: str) -> bool:
    """Does a declared channel cover a literal: equal, or the literal continues inside it."""
    head = declared.rstrip('/')
    if len(head) < 4:
        return False
    return key == head or key.startswith(head + '/')


def _code_channel_key(name: str) -> str:
    """The comparable spelling of a path: one home marker, no trailing slash."""
    key = re.sub(r'^\$\{?HOME\}?', '~', name.strip())
    return key.rstrip('/')


def _code_channel_own_repos(top: Path) -> set:
    """The repo names the scanned tree declares itself by — its rows are own, never foreign.

    Search: which channel repos does this tree own, self name of the scanned checkout.

    Only the tree's own name: the base ledger is NOT own even inside the base checkout — its
    core rows must stay in the index so a universal tool naming a core folder is seen (the
    matrix decides the direction); core files name them freely and get nothing.
    """
    name = config_channel_self_name(top) if top.exists() else ''
    return {name} if name else set()


def _is_layer_tree(top: Path) -> bool:
    """Is the scanned tree the layer checkout: the nested core package is the sure marker."""
    return (top / 'src' / 'clacoto' / 'clacoto').is_dir()


def _code_channel_zone(top: Path, path: Path, is_layer: bool) -> str:
    """The zone of a scanned file: `core` / `tool` inside the layer, `plugin` anywhere else.

    Inside the layer checkout a file under `src/clacoto/<pkg>` is core when the package is the
    nested one or a core-in-place floor (`code_deps.CODE_DEPS_CORE`), a universal tool
    otherwise; `hooks/`, `scripts/`, `bin/` and the root files are the layer's own floors —
    core. In any other repository (an extension, a project) every scanned file stands in the
    plugin zone: the whole tree is one owner there.
    """
    if not is_layer:
        return CONFIG_ZONE_PLUGIN
    try:
        rel = path.resolve().relative_to(top.resolve())
    except ValueError:
        return CONFIG_ZONE_CORE
    parts = rel.parts
    if parts[:2] == ('src', 'clacoto') and len(parts) > 2:
        return _code_channel_record_zone(parts[2])
    return CONFIG_ZONE_CORE


def _code_channel_record_zone(pkg: str) -> str:
    """Zone of a package name: core by the one core list, tool otherwise (`CODE_DEPS_CORE`)."""
    from clacoto.clacoto.code_.code_deps import CODE_DEPS_CORE
    return CONFIG_ZONE_CORE if (pkg == 'clacoto' or pkg in CODE_DEPS_CORE
                                or pkg in ('hooks', 'scripts', 'bin')) else CONFIG_ZONE_TOOL


def _code_channel_is_ledger(path: Path) -> bool:
    """Is this file a declaration ledger: the registry files and a repo declaration file.

    Search: ledger exemption for channel literals, env.json not a consumer site.

    `env.json` counts inside its `.clacoto/` folder only — the route the discovery walks; a
    stray `env.json` elsewhere (a test fixture) is an ordinary file and stays judged.
    """
    if path.name in ('config_env.py', 'config_channel.py', 'clacoto.env.json'):
        return True
    return path.name == 'env.json' and path.parent.name == '.clacoto'


def _code_channel_level(changes, file: str, line: int) -> str:
    """`stop` on a line new or changed in the diff, `look` on existing debt (`code_deps` model).

    No repository to compare against (`code_change_map` gave None) — everything is fresh and
    stops; a file the diff does not list is untouched debt.
    """
    if changes is None:
        return CODE_DEPS_STOP
    change = changes.get(str(Path(file).resolve()))
    if change is None:
        return CODE_DEPS_LOOK
    return CODE_DEPS_STOP if code_change_stops(change, line) else CODE_DEPS_LOOK


def _code_channel_py_reads(path: Path) -> list:
    """`(lineno, NAME)` for every statically named env read of a Python file, docstrings out.

    The reader shapes are the `code_lint._env_reads` set (`os.environ`, `getenv`, the config
    getters); a dynamic key cannot be named and stays with the registry families, as in the
    lint. Docstring lines drop: prose is not a dependency (`code_deps` walks the same rule).
    """
    import ast
    out = []
    try:
        tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
    except (SyntaxError, ValueError, OSError, UnicodeDecodeError):
        return out
    consts = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            try:
                consts[node.targets[0].id] = ast.literal_eval(node.value)
            except (ValueError, SyntaxError, TypeError):
                pass
    docs = _code_channel_docstring_lines(tree)
    for node in ast.walk(tree):
        name = None
        if isinstance(node, ast.Call):
            func = node.func
            base = ast.unparse(func.value) if isinstance(func, ast.Attribute) else ''
            attr = getattr(func, 'attr', '')
            ident = getattr(func, 'id', '')
            direct = ((base in _PY_DICTS and attr in ('get', 'setdefault', 'pop'))
                      or (base == 'os' and attr == 'getenv') or ident in _PY_READERS)
            if direct and node.args:
                got = _code_channel_const(node.args[0], consts)
                name = got if isinstance(got, str) else None
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            value = node.value
            if (isinstance(value, ast.Attribute) and ast.unparse(value) in _PY_DICTS) \
                    or (isinstance(value, ast.Name) and value.id == 'environ'):
                got = _code_channel_const(node.slice, consts)
                name = got if isinstance(got, str) else None
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 \
                and isinstance(node.ops[0], (ast.In, ast.NotIn)):
            right = node.comparators[0]
            if (isinstance(right, ast.Attribute) and ast.unparse(right) in _PY_DICTS) \
                    or (isinstance(right, ast.Name) and right.id == 'environ'):
                got = _code_channel_const(node.left, consts)
                name = got if isinstance(got, str) else None
        if isinstance(name, str) and '*' not in name and _ENV_SHAPE.match(name.upper()) \
                and node.lineno not in docs and name.upper() not in CONFIG_ENV_MACHINE_CARRIED:
            out.append((node.lineno, name.upper()))
    return out


def _code_channel_docstring_lines(tree) -> set:
    """Line numbers inside module/class/function docstrings — prose, not dependency."""
    import ast
    out = set()
    for node in ast.walk(tree):
        body = getattr(node, 'body', None)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                and body and isinstance(body[0], ast.Expr) \
                and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            out.update(range(body[0].lineno, (body[0].end_lineno or body[0].lineno) + 1))
    return out


def _code_channel_const(node, consts):
    """Resolve a read's key to a string (module constants, concatenations); dynamic — None."""
    import ast
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.Name):
        got = consts.get(node.id)
        return got if isinstance(got, str) else None
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'str' \
            and node.args:
        return _code_channel_const(node.args[0], consts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _code_channel_const(node.left, consts)
        right = _code_channel_const(node.right, consts)
        return left + right if isinstance(left, str) and isinstance(right, str) else None
    return None


def _code_channel_shell_assigns(lines: list) -> set:
    """Names a shell script assigns itself: its locals are not the registry's business."""
    out = set()
    for text in lines:
        got = _SHELL_ASSIGN.match(text)
        if got:
            out.add(got.group(1))
    return out


def _code_channel_env_lines(path: Path, lines: list, assigned: set) -> dict:
    """`{lineno: (NAME, …)}` of env READS in the languages the Python lint does not parse.

    Shell (`$NAME`, `${NAME:-x}`) and web (`process.env.NAME`); a name the same script assigns
    is a local word, not a channel. Python reads are `code_lint`'s `env_registry` rule — except
    in test files, where the lint does not run the rule: those are parsed here so a suite cannot
    mint an undeclared variable unnoticed.
    """
    out = {}
    if path.suffix == '.py':
        if not code_deps_is_test(path):
            return out
        for lineno, name in _code_channel_py_reads(path):
            out.setdefault(lineno, []).append(name)
        return {line: tuple(dict.fromkeys(names)) for line, names in out.items()}
    regex = _JS_ENV if path.suffix in ('.js', '.html') else _SHELL_ENV
    for lineno, text in enumerate(lines, 1):
        names = [one.group(1) for one in regex.finditer(text)
                 if one.group(1) not in assigned and _ENV_SHAPE.match(one.group(1))]
        if names:
            out[lineno] = tuple(dict.fromkeys(names))
    return out


def _code_channel_env_heads(top: Path) -> set:
    """The first words the registries speak: the namespace check of the shell env lane.

    Search: env namespace gate, which env prefixes belong to the layer.

    `CLACOTO_…`, `TOOL_…`, `LLM_…` are the layer's namespaces — an undeclared one of those is a
    rule-9 finding; `$JAVA_HOME` or `$SOME_LOOP` is not the registry's business. The heads come
    from the declared names (exact and family), the extension records and this repo's file.
    """
    from clacoto_tools.config_.config_env import (CONFIG_ENV_VARS, config_env_extension_vars,
                                            config_env_names, config_env_repo_vars)
    # A variable of the system (`XDG_DATA_HOME`) opens no namespace: `XDG_…` stays the system's.
    system = {one.name for one in CONFIG_ENV_VARS if one.owner == '(os)'}
    names = [one for one in config_env_names() if one not in system]
    names += [one.name for one in config_env_extension_vars()]
    names += [one.name for one in config_env_repo_vars(str(top))]
    return {one.split('_', 1)[0] for one in names if one}


def _code_channel_namespace(name: str, heads: set) -> bool:
    """Does this env name carry a namespace the registries already use."""
    return bool(heads) and name.split('_', 1)[0] in heads


def _is_nested_checkout(folder: Path) -> bool:
    """A second repository under this one (a worktree, a plugin cache copy): never walked twice."""
    return (folder / '.git').exists()


def _shown(file) -> str:
    """A path for the report: relative to the current directory when it fits."""
    try:
        return str(Path(file).resolve().relative_to(Path.cwd()))
    except ValueError:
        return str(file)


def _main(argv) -> int:
    """CLI: `code_channel [root] [--base REF]`; the exit code is the stop count."""
    args = list(argv)
    base = ''
    if '--base' in args:
        index = args.index('--base')
        base = args[index + 1] if index + 1 < len(args) else ''
        del args[index:index + 2]
    root = args[0] if args else '.'
    found = code_channel_findings(root, base)
    print(code_channel_findings_format(found))
    return sum(1 for one in found if one['level'] == CODE_DEPS_STOP)


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
