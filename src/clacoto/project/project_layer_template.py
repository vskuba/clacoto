"""
The canonical layer-bootstrap kit of a plugin: the resolver, the shell quartet, one renderer.

Search: canonical layer bootstrap template, plugin layer resolver generator, hook launcher
skeleton, clacoto_root stamp cache renderer, conftest skeleton fail closed floors first,
bootstrap kit drift check.
Documentation: project_layer_template

Every plugin that reaches the base carries the same small kit: one module that answers
"where is clacoto" (the resolver) and the shell that calls it from hooks (`hooks/hook.sh`,
`scripts/clacoto_root.sh`), plus the `conftest.py` that lays the floors for the suite. The
kits drifted copy by copy — different floors on `PYTHONPATH`, the pointer env read in three
places, one copy caching the answer and the others paying the resolver per hook. This module
owns the canonical text: `project_layer_template_render` turns its parameters into the four
files, `project_layer_template_drift` reports where a plugin's kit left the template, and the
CLI writes or checks a kit in place.

The parameters (a plugin's own shape, never hard-coded in the generated text):

* `name` — the plugin's distribution name, e.g. `clacoto-demo`; everything derived
  (module file `<slug>_layer.py`, the cache file, the docstrings) comes from it.
* `prefix` — the env prefix of the plugin's own root pointer, e.g. `CLACOTO_DEMO`;
  the kit reads `{prefix}_ROOT` and `{prefix}_HOOK_TARGET`, nothing else.
* `floor` — the directory the resolver module lives in, relative to the plugin root:
  `src/clacoto_demo` (the package floor) or `scripts` / `scripts/demo_` (the scripts floor).
* `env_policy` — who reads the explicit `CLACOTO_ROOT` pointer: `'caller'` (the conftest and
  the shell pass it to the resolver as an argument, so the env name stays owned by the caller)
  or `'env'` (the resolver reads it itself when the caller passed none).
* `stamp_cache` — whether `clacoto_root.sh` caches the resolved root in `~/.cache` (the
  mtime-validated stamp of the perf baseline) or runs the resolver every call.
* `page` — the documentation page name written as the resolver module's `Documentation:` line;
  empty omits the line.

The generated Python is stdlib-only and names no core module: the kit answers where the base
is, so it cannot lean on the base. Nothing here names a particular plugin — the parameters say
everything; the reference copies lived in plugin repositories (see `docs/rule/ecosystem.md` §2).
"""
import argparse
import re
import sys
from pathlib import Path

# The env the kit and the whole ecosystem read as the explicit base pointer; the name is a
# convention, only its READER differs per env_policy.
PROJECT_LAYER_ROOT_ENV = 'CLACOTO_ROOT'

# The four artifacts of the kit, keyed as `project_layer_template_render` returns them.
PROJECT_LAYER_ARTIFACTS = ('module', 'hook_sh', 'root_sh', 'conftest')

_ENV_POLICIES = ('caller', 'env')

# The resolver module: the one place a plugin answers "where is clacoto". The order and every
# probe are the canonical ones — a copy under `.claude/worktrees/` or `/tmp` must answer what
# the main checkout answers.
_MODULE_TEXT = '''"""Where the clacoto base layer lives: one search for every entry point of the @@NAME@@ plugin.

Search: find the clacoto base root, base layer search, @@SLUG@@ layer resolver.@@PAGE@@

The conftest, the hook launcher (`hooks/hook.sh` through `scripts/clacoto_root.sh`) and any
future entry ask this module instead of guessing separately — a copy under `.claude/worktrees/`
or `/tmp` must find the same layer the main checkout does.

Order, top to bottom:

1. the explicit pointer — `CLACOTO_ROOT`, @@POINTER@@;
2. the dev checkout — a directory named `clacoto` next to this plugin: along the ancestors of
   the plugin root, and, when the checkout is a linked `git worktree`, along the ancestors of
   the MAIN repository too;
3. what Claude Code installed — the `installPath` of a `clacoto@...` card of
   `<settings dir>/plugins/installed_plugins.json` (the settings dir is `$HOME/.claude`, or
   `CLAUDE_CONFIG_DIR`);
4. the core `clacoto` package this interpreter can already import — the layer root around its
   `__init__.py`, never the universal `clacoto_tools` directory (the library may sit in
   site-packages while the core lives in a checkout laid on the path).

The dev checkout stands above the installed card on purpose: this plugin is written against
the current layer, while the installed snapshot may be an older copy.

Run directly — `python3 @@MODULE_PATH@@ [start] [env_root]` — it prints the layer root, or
says nothing and exits 1 (the contract `scripts/clacoto_root.sh` expects).
"""
import importlib.util
import json
import os
import sys
from pathlib import Path

# The base's name, the explicit base pointer and the settings-dir override. The sign of a
# real root is the logic launcher in its place; the old layout (`harness/`) is a fallback for
# one more release, so an older install is not cut off.
LAYER_NAME = 'clacoto'
LAYER_ROOT_ENV = 'CLACOTO_ROOT'
LAYER_SETTINGS_DIR_ENV = 'CLAUDE_CONFIG_DIR'
_MARKER_NEW = ('scripts', 'claude_plugin', 'claude_plugin_hook.py')
_MARKER_OLD = ('harness', 'claude_', 'plugin', 'claude_plugin_hook.py')
# How far up the ancestor chains reach looking for the `clacoto` neighbour: a checkout of a
# checkout is two floors deep, ten is a generous margin and keeps a stray `/clacoto` out of reach.
LAYER_WALK_UP = 10


def @@P@@_layer_root(start=None, home=None, env_root=''):
    """The clacoto base root, in the order of the module docstring; None when nothing is found.

    Search: find the clacoto base root, resolve the base layer for the @@SLUG@@ plugin.

    Args:
        start: any file or directory inside this plugin — a hook's `__file__`, a test's path.
            Empty — this module's own plugin root.
        home: the home whose plugin registry is read at the third step; empty — `$HOME`.
        env_root: the explicit pointer to the base; empty — @@POINTER_SHORT@@.
    """
@@ENV_READ@@
    if env_root and @@P@@_layer_is_root(env_root):
        return Path(env_root).resolve()

    plugin = @@P@@_layer_plugin_root(start)
    roots = [plugin]
    main = _layer_main_repo(plugin)
    if main:
        roots.append(main)
    dev = _layer_dev_clacoto(roots)
    if dev:
        return dev

    installed = _layer_installed(home)
    if installed:
        return installed
    return _layer_importable()


def @@P@@_layer_is_root(candidate) -> bool:
    """Whether the directory is a clacoto root: the logic launcher in its place.

    Search: is this directory a clacoto root, clacoto root marker.
    """
    path = Path(candidate)
    return any(path.joinpath(*parts).is_file()
               for parts in (_MARKER_NEW, _MARKER_OLD))


def @@P@@_layer_plugin_root(start=None) -> Path:
    """The root of this plugin that owns `start` (a file or a directory inside the plugin).

    Search: find the plugin root, plugin root by manifest signs, worktree copy root.

    Recognized by the plugin's own signs — the manifest and `hooks/hooks.json` — not by a
    directory name: a worktree copy is renamed. Without a hit the fallback is this file's
    own root (`@@MODULE_PATH@@` — @@DEPTH@@ floors below the repository root).
    """
    here = Path(start) if start else Path(__file__)
    here = Path(os.path.abspath(str(here)))
    if here.is_file():
        here = here.parent
    for base in (here, *here.parents):
        if (base / '.claude-plugin' / 'plugin.json').is_file() and (base / 'hooks' / 'hooks.json').is_file():
            return base
    return Path(os.path.abspath(str(Path(__file__).resolve().parents[@@DEPTH@@])))


def @@P@@_layer_setup(start=None, home=None, env_root=''):
    """Put the found root on `sys.path` and add its `src`, `hooks`, `scripts` floors; the root or None.

    Search: lay the clacoto floors out for the plugin, set up the base import path.

    The core is a regular `src/clacoto` package and the hook floors stay explicit; the
    `clacoto_tools.path` helper only expands the root, so the floors are inserted here.
    """
    root = @@P@@_layer_root(start, home=home, env_root=env_root)
    if root is None:
        return None
    text = str(root)
    if text in sys.path:
        sys.path.remove(text)
    sys.path.insert(0, text)
    for name in ('src', 'hooks', 'scripts'):
        floor = str(root / name)
        if os.path.isdir(floor) and floor not in sys.path:
            sys.path.insert(0, floor)
    try:
        # The frozen `clacoto_tools.path` face name: the installed tools package stays importable.
        from clacoto_tools.path import clacoto_path_expand  # noqa: PLC0415,E402
    except ImportError:
        return root                       # the root is known; its tools package is absent
    clacoto_path_expand(text)
    return root


def @@P@@_layer_main(argv=None) -> int:
    """The CLI of `scripts/clacoto_root.sh`: print the root, or say nothing and exit 1.

    Search: print the clacoto root for the shell launcher, layer resolver CLI.

    argv contract: `[start] [env_root]` — a path inside the plugin, then the explicit
    `CLACOTO_ROOT` pointer the shell read. Both optional.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    start = args[0] if args else None
    env_root = args[1] if len(args) > 1 else ''
    root = @@P@@_layer_root(start, env_root=env_root)
    if root is None:
        return 1
    print(root)
    return 0


def _layer_main_repo(root: Path):
    """The main repository of a linked `git worktree`; None for a main checkout (and for no git at all).

    In a linked copy `.git` is not a directory but a file, `gitdir: <main>/.git/worktrees/<name>`;
    the main repository is the floor above the `.git` floor of that path. Read by hand, not by
    `git rev-parse`: a hook runs on a bare `PATH`, and starting a process per hook costs more
    than reading one short file.
    """
    pointer = root / '.git'
    try:
        text = pointer.read_text(encoding='utf-8').strip()
    except OSError:
        return None
    if not text.startswith('gitdir:'):
        return None
    gitdir = Path(text[len('gitdir:'):].strip())
    if not gitdir.is_absolute():
        gitdir = root / gitdir
    gitdir = Path(os.path.normpath(str(gitdir)))
    for part in (gitdir, *gitdir.parents):
        if part.name.endswith('.git'):
            return part.parent
    return None


def _layer_dev_clacoto(roots):
    """The dev checkout: the `clacoto` neighbour of one of the roots or of their ancestors; None if none."""
    for root in roots:
        for parent in list(root.parents)[:LAYER_WALK_UP]:
            candidate = parent / LAYER_NAME
            if _layer_is_dev_checkout(candidate):
                return candidate.resolve()
    return None


def _layer_is_dev_checkout(candidate) -> bool:
    """The `clacoto` neighbour of a checkout: a clacoto root whose manifest, when it has one, says `clacoto`.

    Both signs matter: the launcher alone would accept any directory named `clacoto` (the
    cache of installed plugins holds one), the manifest alone would accept a checkout of
    something else.
    """
    if not candidate.is_dir() or not @@P@@_layer_is_root(candidate):
        return False
    try:
        manifest = json.loads((candidate / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return True                                   # no readable manifest: the marker already answered
    name = manifest.get('name') if isinstance(manifest, dict) else None
    return not isinstance(name, str) or name == LAYER_NAME


def _layer_installed(home=None):
    """The install registry: the `installPath` of a `clacoto@<marketplace>` card — a list or a dict."""
    base = os.environ.get(LAYER_SETTINGS_DIR_ENV, '').strip()
    settings = Path(base) if base else (Path(home) if home else Path.home()) / '.claude'
    try:
        with open(settings / 'plugins' / 'installed_plugins.json', encoding='utf-8') as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None

    found = []

    def walk(node):
        if isinstance(node, dict):
            for key, val in node.items():
                if isinstance(key, str) and '@' in key and key.split('@', 1)[0] == LAYER_NAME:
                    for card in (val if isinstance(val, list) else [val]):
                        if isinstance(card, dict):
                            path = card.get('installPath') or card.get('path')
                            if path:
                                found.append(path)
                else:
                    walk(val)
        elif isinstance(node, list):
            for val in node:
                walk(val)

    walk(data if isinstance(data, dict) else {})
    for one in found:
        if @@P@@_layer_is_root(one):
            return Path(one).resolve()
    return None


def _layer_importable():
    """The last guess: the layer root around the core `clacoto` package this interpreter sees.

    `clacoto_tools` is the universal library, not the layer: it may be installed as a wheel in
    site-packages while the core `clacoto` package lives in a base checkout laid on the path
    (a snapshot, a dev checkout). Walk up from the core's `__init__.py` to the root marker; a
    wheel-only install has no layer root — None.
    """
    try:
        spec = importlib.util.find_spec('clacoto')
    except (ImportError, ValueError):
        return None
    origin = getattr(spec, 'origin', '') or ''
    if not origin.endswith('.py') or origin.startswith('frozen'):
        return None
    for candidate in Path(origin).resolve().parents:
        if @@P@@_layer_is_root(candidate):
            return candidate
    return None


if __name__ == '__main__':
    sys.exit(@@P@@_layer_main())
'''

# The hook launcher: find the base, pick an interpreter, call the logic through the base
# dispatcher — dedup with project hooks and "stay silent in a foreign project" are inherited.
_HOOK_SH_TEXT = '''#!/bin/sh
# hook.sh — launcher of the @@NAME@@ plugin hooks: find clacoto, pick an interpreter, call the
# logic through the base dispatcher (`scripts/claude_plugin/claude_plugin_hook.py`), so dedup
# with project hooks and "stay silent in a foreign project" are inherited.
# hooks.json lists each event as one `${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh` entry with the
# event target as the argument; the target lands on this plugin's dispatcher, which runs the
# event's checks in the base engine — one process per event, one merged answer.
# Clacoto not found — a silent 0: without it this plugin does nothing and has no right to
# break the session.
set -u
SELF=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
# The launcher sits in `hooks/` next to hooks.json: the root is one floor above the file.
ROOT=$(dirname -- "$SELF")

@@PREFIX@@_ROOT=$ROOT
export @@PREFIX@@_ROOT
. "$ROOT/scripts/clacoto_root.sh"
CLACOTO=$(clacoto_root) || exit 0

# The interpreter — in the same order as clacoto's: the userConfig `python` answer
# (CLAUDE_PLUGIN_OPTION_PYTHON) or the legacy env (CLACOTO_PLUGIN_PYTHON, CLACOTO_PYTHON),
# the project .venv (it is at hand in cwd), the clacoto venv in the data directory (a glob
# by name; this plugin's own data dir is not the base's), otherwise python3.
PY=""
for cand in "${CLAUDE_PLUGIN_OPTION_PYTHON:-}" "${CLACOTO_PLUGIN_PYTHON:-}" "${CLACOTO_PYTHON:-}"; do
    [ -n "$cand" ] && [ -x "$cand" ] && PY="$cand" && break
done
[ -z "$PY" ] && [ -x "$PWD/.venv/bin/python" ] && PY="$PWD/.venv/bin/python"
if [ -z "$PY" ]; then
    for c in "$HOME"/.claude/plugins/data/clacoto*/venvs/current/bin/python \
             "$HOME"/.claude/plugins/data/clacoto*/venv/bin/python; do
        case $c in *@@SLUG@@*) continue ;; esac   # our own data dir is not the base's venv
        [ -x "$c" ] && PY=$c && break
    done
fi
[ -n "$PY" ] || PY=python3

# PYTHONPATH: our own floors before anything (`hooks/`, `scripts/`, `src/` — whichever exist
# here, our package lives in the floor the kit was parameterized with), then the clacoto
# root — its sitecustomize/clacoto_tools.path lays out the layer's floors itself. Ours first: the
# layer's enabledPlugins layout must not override the files of this repository.
export PYTHONPATH="$ROOT/hooks:$ROOT/scripts:$ROOT/src:$CLACOTO${PYTHONPATH:+:$PYTHONPATH}"
# The old clacoto layout (before the move to floors): its code lay in `harness/` — a release fallback.
[ -d "$CLACOTO/harness" ] && export PYTHONPATH="$PYTHONPATH:$CLACOTO/harness"

# The clacoto dispatcher: the new layout, and for the old one a fallback path for one more release.
DISP=$CLACOTO/scripts/claude_plugin/claude_plugin_hook.py
[ -f "$DISP" ] || DISP=$CLACOTO/harness/claude_/plugin/claude_plugin_hook.py

case ${1:-} in
    /*)         TARGET=$1 ;;                  # absolute hook path — the wiring of an old host list
    */*|*.py)   TARGET=$ROOT/$1 ;;            # relative hook path — the same, written from the root
    *)          TARGET=$ROOT/@@DISPATCHER@@
                # An event target. The base launcher forwards only the file it runs, never a
                # second argument, so the target rides in the env; without it the dispatcher
                # derives the row from the input's own hook_event_name and tool_name.
                @@PREFIX@@_HOOK_TARGET=${1:-}
                export @@PREFIX@@_HOOK_TARGET ;;
esac
shift
# The hook file is missing (renamed, while the host still holds the old list) — a silent 0:
# otherwise python3 answers with code 2, and that blocks every call.
[ -f "$TARGET" ] || exit 0
exec "$PY" "$DISP" "$TARGET" "$@" || exit 0
'''

# The root finder the shell calls. The search itself is not here — it lives in the resolver
# module; repeating the order in sh is how a copy under `.claude/worktrees/` came to answer
# differently from the main checkout.
_ROOT_SH_TEXT = '''#!/bin/sh
# clacoto_root.sh — find the clacoto root: shared by the hook launcher (hook.sh).
# Expects @@PREFIX@@_ROOT — the root of this plugin; calls `clacoto_root`, which prints the
# clacoto root path or stays silent and returns 1.
#
# The search itself is not here: it lives in `@@MODULE_PATH@@` — the one place this plugin
# answers "where is clacoto" (the same answer conftest gets: the explicit CLACOTO_ROOT
# pointer → the dev checkout along this checkout's ancestors and, for a linked
# `git worktree`, the main repository's → the install registry → the core `clacoto` package
# this interpreter imports, never the universal `clacoto_tools` directory).
@@CACHE_NOTE@@
#
# No python3, no clacoto: a silent 1 — the launcher then exits 0 and the session lives.

clacoto_root() {
    # @@PREFIX@@_ROOT is the caller's own root; without it there is nothing to start the
    # search from — the launcher always sets it.
    probe=${@@PREFIX@@_ROOT:-}
    [ -n "$probe" ] && [ -d "$probe" ] || return 1       # unset, or a pointer to a removed copy
@@CACHE_BODY@@
    command -v python3 >/dev/null 2>&1 || return 1       # the search itself needs it
@@RESOLVE@@
    [ -n "$found" ] || return 1
@@CACHE_WRITE@@
    printf '%s\\n' "$found"
    return 0
}
'''

# The cached stamp of the resolved root, the harness stamp-cache pattern generalized: one stamp
# plugin root under ~/.cache, trusted only while its inputs hold.
_CACHE_BODY = '''
    # The stamp: keyed by the plugin root (cksum of the path; the path itself is stored and
    # compared too, so a checksum collision cannot serve another copy's answer).
    stamp=''
    if [ -n "${HOME:-}" ]; then
        key=$(printf '%s' "$probe" | cksum 2>/dev/null) || key=''
        stamp="${HOME}/.cache/@@NAME@@-root.${key%% *}"
    fi
    registry="${CLAUDE_CONFIG_DIR:-${HOME:-}/.claude}/plugins/installed_plugins.json"
    resolver="$probe/@@MODULE_PATH@@"
    s_probe='' s_registry='' s_env='' s_cfg='' s_root=''
    if [ -n "$stamp" ] && [ -f "$stamp" ]; then
        { IFS= read -r s_probe; IFS= read -r s_registry; IFS= read -r s_env
          IFS= read -r s_cfg; IFS= read -r s_root; } < "$stamp"
        if [ "$s_probe" = "$probe" ] && [ "$s_registry" = "$registry" ] \\
           && [ "$s_env" = "${CLACOTO_ROOT:-}" ] && [ "$s_cfg" = "${CLAUDE_CONFIG_DIR:-}" ] \\
           && [ -n "$s_root" ] && [ -d "$s_root" ] \\
           && [ ! "$registry" -nt "$stamp" ] && [ ! "$resolver" -nt "$stamp" ]; then
            printf '%s\\n' "$s_root"
            return 0
        fi
    fi
'''

_CACHE_NOTE = '''#
# The answer is cached: the python run costs ~30-40 ms and every hook pays it. The resolved
# root goes into a stamp file under ~/.cache, one per plugin root (a single slot would thrash
# between the installed copy and the dev checkouts). The stamp is trusted only while its
# inputs hold: the same plugin root, the same CLACOTO_ROOT/CLAUDE_CONFIG_DIR, the install
# registry (installed_plugins.json) not newer than the stamp, the resolver module not newer
# than the stamp, and the resolved root still a directory. Anything else — a missing or stale
# stamp — goes through the resolver again; there is no second resolver. A dev checkout
# appearing beside an ancestor while the registry stays untouched is the accepted blind spot
# of mtime validation: the next registry edit or root removal re-resolves.'''

_CACHE_WRITE = '''
    # Remember the answer for the next hook: best effort, atomic (tmp + mv), never fatal —
    # an unwritable cache dir only means the next run resolves again.
    if [ -n "$stamp" ] && mkdir -p "${HOME}/.cache" 2>/dev/null; then
        tmp="$stamp.tmp.$$"
        if printf '%s\\n' "$probe" "$registry" "${CLACOTO_ROOT:-}" "${CLAUDE_CONFIG_DIR:-}" "$found" \\
                > "$tmp" 2>/dev/null; then
            mv -f "$tmp" "$stamp" 2>/dev/null || rm -f "$tmp" 2>/dev/null
        fi
    fi
'''

# The resolver call: the caller policy passes the pointer as the second argument (the env
# name stays owned by the caller), the env policy calls the module by file and lets it read.
_RESOLVE_CALLER = ('    found=$(PYTHONPATH="$probe/@@FLOOR_BASE@@${PYTHONPATH:+:$PYTHONPATH}" \\\n'
                   '        python3 -m @@MODULE_DOTTED@@ "$probe" "${CLACOTO_ROOT:-}" 2>/dev/null) || return 1')
_RESOLVE_ENV = '    found=$(python3 "$probe/@@MODULE_PATH@@" "$probe" 2>/dev/null) || return 1'

# The suite bootstrap: floors first (the repository's own package wins over a stale install),
# the one search of the plugin, and the fail-closed guard — never run on the real HOME.
_CONFTEST_TEXT = '''"""pytest paths for the @@NAME@@ suite: the repository root is also the plugin root.

The one search of this plugin is `@@MODULE_PATH@@` — the explicit `CLACOTO_ROOT` pointer, the
dev checkout along this repository's ancestors and its main repository's for a `git worktree`
copy, the install registry, an importable core `clacoto` package. The found root's floors are laid out
for the hook tests; our own floor stands in front of all of them. The shared isolation (a
temporary home, the clean console environment) is the base's `clacoto_tools.tests_.tests_isolation`,
adopted below — and the file refuses the whole run when it did not load.
"""
import os
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent

# Our own floor first: `@@IMPORT@@` must resolve to this repository, not to a stale install.
_OWN = str(_REPO / '@@FLOOR_BASE@@')
if _OWN not in sys.path:
    sys.path.insert(0, _OWN)
from @@MODULE_DOTTED@@ import @@P@@_layer_setup  # noqa: E402

@@SETUP@@
if _OWN in sys.path:
    sys.path.remove(_OWN)
sys.path.insert(0, _OWN)
try:
    import clacoto  # noqa: F401 — an installed base answers for itself
except ImportError:
    if _base is not None and str(_base / 'src') not in sys.path:
        sys.path.insert(1, str(_base / 'src'))

# The shared isolation of the base: temp HOME/XDG, no agent session id, probe flag.
# Declared UNCONDITIONALLY: whichever interpreter runs the suite, the isolation loads.
pytest_plugins = ['clacoto_tools.tests_.tests_isolation']


def pytest_configure(config):
    """Fail closed: refuse to run when the shared isolation did not load — never on the real HOME."""
    if not config.pluginmanager.has_plugin('clacoto_tools.tests_.tests_isolation'):
        import pytest
        raise pytest.UsageError('@@NAME@@ tests need the clacoto isolation plugin '
                                '(clacoto_tools.tests_.tests_isolation) — refusing to run on the real HOME')
'''

_SETUP_CALLER = ("_base = @@P@@_layer_setup(start=_REPO, env_root=os.environ.get('CLACOTO_ROOT', '').strip())")
_SETUP_ENV = '_base = @@P@@_layer_setup(start=_REPO)'


def project_layer_template_render(name, prefix, floor='', env_policy='caller', stamp_cache=False,
                                 dispatcher='', page=''):
    """The four files of a plugin's layer-bootstrap kit, rendered from its parameters.

    Search: render the layer bootstrap kit, generate layer resolver hook.sh, bootstrap files
    from parameters, canonical conftest floors first.

    `page` names the plugin's page for the resolver module: its `Documentation:` line.

    Returns:
        {relative path: text} for the resolver module, `hooks/hook.sh`,
        `scripts/clacoto_root.sh` and `conftest.py`; the paths are relative to the plugin root.

    Raises:
        ValueError: a parameter no kit can be built from (a name outside `[a-z0-9-]`, a lower
            case prefix, an absolute or escaping floor, an unknown env policy, a page that is
            not a snake_case name).
    """
    slug = _project_layer_slug(name)
    import_name = slug.replace('-', '_')
    floor = _project_layer_in_root(floor, 'floor') if floor else ''
    floor = floor.strip('/') or f'src/{import_name}'
    _project_layer_check(floor, env_policy, prefix, page)
    module_path = f'{floor}/{slug}_layer.py'
    floor_base = floor.split('/')[0]
    # The importable name: the floor base stands on PYTHONPATH, so it is not a package floor.
    module_dotted = module_path[len(floor_base) + 1:-3].replace('/', '.')
    dispatcher = _project_layer_in_root(dispatcher, 'dispatcher') if dispatcher else ''
    target = dispatcher or f'hooks/{import_name}/hook.py'
    depth = len([part for part in floor.split('/') if part])
    read_env = env_policy == 'env'

    tokens = {
        '@@NAME@@': name,
        '@@SLUG@@': slug,
        '@@PAGE@@': f'\nDocumentation: {page}' if page else '',
        '@@P@@': import_name,
        '@@IMPORT@@': import_name,
        '@@PREFIX@@': prefix,
        '@@MODULE_PATH@@': module_path,
        '@@MODULE_DOTTED@@': module_dotted,
        '@@FLOOR_BASE@@': floor_base,
        '@@DISPATCHER@@': target,
        '@@DEPTH@@': str(depth),
        '@@POINTER@@': ('read by this module itself from `CLACOTO_ROOT` when the caller passed none'
                        if read_env else
                        'read by the caller and passed as `env_root`; this module reads no pointer '
                        'env itself, so the name stays owned by the caller\'s registry'),
        '@@POINTER_SHORT@@': ('read from CLACOTO_ROOT here' if read_env else
                              'the caller read from CLACOTO_ROOT and passed'),
        '@@ENV_READ@@': ('    if not env_root:\n'
                         '        env_root = os.environ.get(LAYER_ROOT_ENV, \'\').strip()'
                         if read_env else ''),
    }
    # The parts are assembled before the fill: the cache and resolve blocks carry the same
    # tokens as the body, and the whole text is filled in one pass at the end.
    root_sh = (_ROOT_SH_TEXT
               .replace('@@CACHE_NOTE@@', _CACHE_NOTE if stamp_cache else
                        '# No stamp cache: the resolver is a few milliseconds of Python.')
               .replace('@@CACHE_BODY@@', _CACHE_BODY if stamp_cache else '')
               .replace('@@CACHE_WRITE@@', _CACHE_WRITE if stamp_cache else '')
               .replace('@@RESOLVE@@', _RESOLVE_ENV if read_env else _RESOLVE_CALLER))
    conftest = _CONFTEST_TEXT.replace('@@SETUP@@', _SETUP_CALLER if not read_env else _SETUP_ENV)
    return {
        module_path: _project_layer_fill(_MODULE_TEXT, tokens),
        'hooks/hook.sh': _project_layer_fill(_HOOK_SH_TEXT, tokens),
        'scripts/clacoto_root.sh': _project_layer_fill(root_sh, tokens),
        'conftest.py': _project_layer_fill(conftest, tokens),
    }


def project_layer_template_drift(root, name, prefix, floor='', env_policy='caller', stamp_cache=False,
                                dispatcher='', page=''):
    """Where a plugin's bootstrap kit left the template: one finding per file that differs.

    Search: bootstrap kit drift check, layer template byte compare, regenerate plugin kit.

    The byte compare wave C puts beside each plugin: an empty answer means the kit is exactly
    what `project_layer_template_render` renders for these parameters; a renamed or edited
    file is a finding naming the file and the command that fixes it.
    """
    findings = []
    for path, text in project_layer_template_render(name, prefix, floor=floor, env_policy=env_policy,
                                                    stamp_cache=stamp_cache, dispatcher=dispatcher,
                                                    page=page).items():
        target = Path(root) / path
        if not target.is_file():
            findings.append(f'{path}: missing — regenerate the kit '
                            f'(python -m clacoto.project.project_layer_template --write)')
        elif target.read_text(encoding='utf-8') != text:
            findings.append(f'{path}: differs from the canonical template — regenerate '
                            f'(python -m clacoto.project.project_layer_template --write)')
    return findings


def project_layer_template_main(argv=None) -> int:
    """The CLI: render a kit into a plugin root (`--write`) or report its drift (`--check`).

    Search: regenerate layer bootstrap kit cli, bootstrap kit check exit code.

    `--name`, `--prefix` are required; `--floor` (the directory of the resolver module),
    `--env-policy` (`caller` or `env`), `--stamp-cache`, `--dispatcher` and `--page` parameterize the
    kit the way the plugin's shape asks. Exit 0 when clean or written, 1 on any finding.
    """
    parser = argparse.ArgumentParser(prog='project_layer_template',
                                     description='render or check a plugin layer-bootstrap kit')
    parser.add_argument('--root', default='.', help='the plugin root to write or check')
    parser.add_argument('--name', required=True, help='the plugin distribution name')
    parser.add_argument('--prefix', required=True, help='the env prefix of the plugin root pointer')
    parser.add_argument('--floor', default='', help='the directory of the resolver module (default src/<import>)')
    parser.add_argument('--env-policy', default='caller', choices=_ENV_POLICIES,
                        help='who reads CLACOTO_ROOT: the caller passes it, or the module reads it')
    parser.add_argument('--stamp-cache', action='store_true', help='cache the resolved root in ~/.cache')
    parser.add_argument('--dispatcher', default='', help='the dispatcher file, relative to the root')
    parser.add_argument('--page', default='', help='the documentation page the resolver module names')
    parser.add_argument('--write', action='store_true', help='write the rendered files (default: check)')
    args = parser.parse_args(argv)

    files = project_layer_template_render(args.name, args.prefix, floor=args.floor,
                                          env_policy=args.env_policy, stamp_cache=args.stamp_cache,
                                          dispatcher=args.dispatcher, page=args.page)
    if args.write:
        for path, text in files.items():
            target = Path(args.root) / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding='utf-8')
            print(f'wrote {path}')
        return 0
    findings = []
    for path, text in files.items():
        target = Path(args.root) / path
        if not target.is_file():
            findings.append(f'{path}: missing')
        elif target.read_text(encoding='utf-8') != text:
            findings.append(f'{path}: differs from the canonical template')
    for line in findings:
        print(line)
    return 1 if findings else 0


def _project_layer_slug(name: str) -> str:
    """The plugin's short name: the `clacoto-` floor dropped; the module and cache name from it."""
    text = str(name).strip().lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9]*(-[a-z0-9]+)*', text):
        raise ValueError(f'a plugin name must be lowercase words joined by dashes, got {name!r}')
    return text[len('clacoto-'):] if text.startswith('clacoto-') else text


def _project_layer_check(floor: str, env_policy: str, prefix: str, page: str = '') -> None:
    """The parameters a kit cannot be built wrong from: an in-root floor and a known policy."""
    if not re.fullmatch(r'[A-Z][A-Z0-9_]*', prefix):
        raise ValueError(f'the env prefix must be uppercase words, got {prefix!r}')
    if floor.startswith('/') or '..' in Path(floor).parts:
        raise ValueError(f'the floor must stay inside the plugin root, got {floor!r}')
    if env_policy not in _ENV_POLICIES:
        raise ValueError(f'env_policy is one of {_ENV_POLICIES}, got {env_policy!r}')
    if page and not re.fullmatch(r'[a-z][a-z0-9_]*', page):
        raise ValueError(f'the page must be a snake_case page name, got {page!r}')


def _project_layer_in_root(value: str, what: str) -> str:
    """A kit path that must stay inside the plugin root: backslashes normalized, absolute and `..` refused."""
    normalized = value.replace('\\', '/')
    if normalized.startswith('/') or '..' in Path(normalized).parts:
        raise ValueError(f'the {what} must stay inside the plugin root, got {value!r}')
    return normalized


def _project_layer_fill(text: str, tokens: dict) -> str:
    """One pass of `@@TOKEN@@` substitution; a token left unbound is a bug, not content.

    ⚠ The texts are assembled from parts (the cache block rides into the root finder before
    the fill), so every token resolves in this single pass. No artifact text ever carries a
    literal `@@`, so a leftover here always means an unbound token.
    """
    for token, value in tokens.items():
        text = text.replace(token, value)
    if '@@' in text:
        raise ValueError(f'an unbound token survived the render: {text[:80]!r}')
    return text


if __name__ == '__main__':
    sys.exit(project_layer_template_main())
