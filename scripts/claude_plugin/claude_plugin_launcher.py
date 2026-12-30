"""
Launcher of the Clacoto plugin hooks: which python, whether to stay silent, whether this is the clacoto project.

The plugin is installed into the user scope and lives in the read-only cache (`${CLAUDE_PLUGIN_ROOT}`),
where there is neither a `.venv` nor state: every hook must choose the interpreter itself and itself
decide whether to stay silent. The rules are gathered in one place — both the hooks and `bin/cct`
choose the same way.

Three questions per hook:

* **is this the project?** — `.clacoto/`, `project_ai/`, `clacoto/` or `py_modules/` (see
  `CLACOTO_SUBMODULE_DIR` and its former neighbour in `project/project.py`). In a project without
  the layer the checkpoints stay silent: a "whole machine" plugin install must not start blocking
  code writes in projects that live their own life;
* **is this same hook already run from settings.json?** — the hook copy in the plugin is NOT
  deduplicated with the same line in the settings, both are called. Until the project migrates,
  the hook looks for its registration in three settings.json by the script name (a cheap check,
  §6 of `docs/guide/plugin.md`); found — stays silent, no double check of the event;
* **with which python?** — the project's `.venv`, else the plugin venv in the data directory, else
  `python3`. For the layer's checkpoints "python3" is not an interpreter: without dotenv and the layer itself they
  fall on import, so they cannot be forced onto the system python — instead the hook
  stays silent (better an under-check than a broken session).

⚠ Standalone hooks (the file name as argument) run on bare python3: they are stdlib ones,
and `claude_hook` on its own breakage passes through itself.

The data directory — `~/.claude/plugins/data/{id}/`, in hooks available as
`${CLAUDE_PLUGIN_DATA}`. Outside hooks (the Bash tool, `bin/cct`) the variable is absent, so
the directory is searched by the name pattern `clacoto*`; for tests and exotics — `CLAUDE_PLUGIN_DATA`.

Search: plugin launcher which python, is this a clacoto project, plugin hook stays silent
Documentation: claude_plugin_runtime
"""
import fnmatch
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# The layer directory (the plugin root) — from here: scripts/claude_plugin/<this file>.
CLAUDE_PLUGIN_ROOT = Path(__file__).resolve().parents[2]

# The plugin name and its data-directory patterns: an id like `clacoto@clacoto` is put on disk
# with `@` replaced by `-`, so it is searched by prefix — under both the old and the new id.
CLAUDE_PLUGIN_LAUNCHER_NAME = 'clacoto'
CLAUDE_PLUGIN_LAUNCHER_DATA_GLOBS = ('clacoto-*', 'clacoto')

# Marks of a Clacoto project: the current layout, the former one, and both submodule names.
CLAUDE_PLUGIN_LAUNCHER_MARKS = ('.clacoto', 'project_ai', 'clacoto', 'py_modules')

# The group names of the retired group route: `pre-write`, `pre-bash` and `post-bash` are
# neither event targets nor hook files. A project that has not re-run `cct setup --claude-hooks`
# yet still carries them in settings.json; the launcher passes them in silence — the checks
# behind them answer from the core dispatcher's targets now.
CLAUDE_PLUGIN_LAUNCHER_RETIRED_GROUPS = ('pre-write', 'pre-bash', 'post-bash')

# The settings files where hook registrations and enabled plugins live.
CLAUDE_PLUGIN_LAUNCHER_SETTINGS = ('.claude/settings.local.json', '.claude/settings.json')

# The core dispatcher (`clacoto.clacoto.clacoto_hook`) answers to event targets, `Event` or
# `Event:matcher`. The shape is checked here, the table inside the module is the truth of which
# targets are wired (an unknown one exits 0 in silence). The check is hand-written on purpose —
# the launcher must not import the core on every hook call, same reason as the retired list above.
CLAUDE_PLUGIN_LAUNCHER_TARGET_RE = re.compile(r'^[A-Za-z]+(?::[^:]*)?$')
CLAUDE_PLUGIN_LAUNCHER_CORE_DISPATCH = 'clacoto_hook.py'

# The argument for a whole event, the form that stands in the plugin's `hooks/hooks.json`.
CLAUDE_PLUGIN_LAUNCHER_EVERY = 'every:'

# Environment variables with an explicit interpreter — the userConfig `python` answer first,
# then the deprecated envs (both are read, the order is from new to old).
CLAUDE_PLUGIN_LAUNCHER_PYTHON_ENV = ('CLAUDE_PLUGIN_OPTION_PYTHON', 'CLACOTO_PLUGIN_PYTHON',
                                     'CLACOTO_PYTHON', 'PROJECT_AI_PYTHON')

# How many seconds to wait for the import probe: a broken venv must not hang the hook.
CLAUDE_PLUGIN_LAUNCHER_PROBE_TIMEOUT = 3

# The userConfig option `everywhere` and the former env it replaces: truthful values
# of a boolean option (Claude Code exports them as strings — "1", "true", "yes", "on").
CLAUDE_PLUGIN_LAUNCHER_EVERYWHERE_ENVS = ('CLAUDE_PLUGIN_OPTION_EVERYWHERE',
                                          'CLACOTO_PLUGIN_EVERYWHERE')
CLAUDE_PLUGIN_LAUNCHER_OPTION_TRUE = ('1', 'true', 'yes', 'on')


def claude_plugin_launcher_everywhere() -> bool:
    """Whether the checkpoints are on in all folders: the userConfig answer or the deprecated env.

    Search: checkpoints on in all folders, plugin works everywhere not only projects, userConfig answer for all folders

    The one place is `clacoto.hook_.hook_cli.clacoto_hook_everywhere` (the `clacoto-hook`
    script shares it); this name stays for the launchers.
    """
    from clacoto.hook_.hook_cli import clacoto_hook_everywhere                # noqa: PLC0415
    return clacoto_hook_everywhere()


def claude_plugin_launcher_hook_target(arg: str) -> bool:
    """Whether the launcher argument is a core-dispatcher event target, not a path or a group.

    Search: launcher event target shape, Event matcher argument, core dispatcher routing
    """
    return (bool(CLAUDE_PLUGIN_LAUNCHER_TARGET_RE.match(str(arg or '')))
            and arg != 'session' and arg not in CLAUDE_PLUGIN_LAUNCHER_RETIRED_GROUPS
            and not str(arg).endswith('.py'))


def claude_plugin_launcher_project(cwd=None) -> Path:
    """The Clacoto project root by cwd: cwd, else the git repository root; none — None.

    Search: clacoto project root by cwd, detect the project from the git root, project root for the hook

    The one place is `clacoto.hook_.hook_cli.clacoto_hook_project` (the `clacoto-hook`
    script shares it); this name stays for the launchers.
    """
    try:
        from clacoto.hook_.hook_cli import clacoto_hook_project              # noqa: PLC0415
    except ImportError:
        src = str(Path(__file__).resolve().parents[2] / 'src')
        if src not in sys.path:
            sys.path.insert(0, src)
        from clacoto.hook_.hook_cli import clacoto_hook_project              # noqa: PLC0415
    return clacoto_hook_project(cwd)


def claude_plugin_launcher_registered(cwd, arg: str) -> bool:
    """Whether this same hook is already in settings.json (the plugin has no dedup — both copies are called).

    Search: hook already registered in settings.json, plugin hook deduplication by script name

    A cheap check — a substring over the text of three settings files: the script name in the hook's
    command will meet in any entry format (new path, old, direct file run instead of the dispatcher).
    A dispatcher target is met by the core dispatcher's module with this very target: the checks
    behind it are the dispatcher's business, not entries of their own. The retired group commands
    are met by nothing on purpose — the stub behind them runs no checks, so the plugin route is
    the one that still runs them.

    Args:
        cwd: the project directory (from the hook input).
        arg: the launcher argument — an event target, a hook path, or `session`.

    Returns:
        bool: whether its own registration was found.
    """
    if arg == 'session':
        return False                                    # this is not written in settings.json
    if arg in CLAUDE_PLUGIN_LAUNCHER_RETIRED_GROUPS:
        return False                                    # the group route is retired, nothing is registered
    texts = _launcher_settings_text(cwd)
    if not texts:
        return False
    if claude_plugin_launcher_hook_target(arg):
        # A settings entry of the core dispatcher: its command names the module and carries
        # this very target (quoted or not) — the checks behind it belong to the dispatcher.
        return any(CLAUDE_PLUGIN_LAUNCHER_CORE_DISPATCH in text
                   and (f' {arg}' in text or f" '{arg}'" in text) for text in texts)
    return any(Path(arg).name in text for text in texts)


def claude_plugin_launcher_data_dir() -> Path:
    """The plugin data directory: `${CLAUDE_PLUGIN_DATA}`, else a search by the name pattern.

    Search: plugin data directory location, find the plugin venv data dir, data dir from env or name pattern

    In hook processes the variable is there; in the Bash tool and `bin/cct` it is not — there
    the directory is found by the glob `~/.claude/plugins/data/clacoto*`; empty — the canonical
    path (SessionStart will create it, when the venv was not built yet).
    """
    env = os.environ.get('CLAUDE_PLUGIN_DATA', '').strip()
    if env:
        return Path(env)
    root = Path.home() / '.claude' / 'plugins' / 'data'
    if root.is_dir():
        for name in sorted(os.listdir(root)):
            if any(fnmatch.fnmatch(name, g) for g in CLAUDE_PLUGIN_LAUNCHER_DATA_GLOBS):
                if (root / name).is_dir():
                    return root / name
    return root / f'{CLAUDE_PLUGIN_LAUNCHER_NAME}-{CLAUDE_PLUGIN_LAUNCHER_NAME}'


def claude_plugin_launcher_plugin_python() -> str:
    """The interpreter of the plugin environment only: `<data>/venvs/current`, then `<data>/venv`; '' — none.

    Search: plugin venv python, interpreter of the plugin environment, add-ons installed only there

    Add-ons are installed only into the plugin environment, so a whole event — where every
    add-on joins — runs on it before the project's `.venv`, which may not have them.
    """
    data = claude_plugin_launcher_data_dir()
    for venv in (data / 'venvs' / 'current' / 'bin', data / 'venv' / 'bin'):
        for name in ('python', 'python3'):
            one = venv / name
            if one.is_file() and os.access(one, os.X_OK):
                return str(one)
    return ''


def claude_plugin_launcher_python(root=None, need_deps=True, whole_event: bool = False) -> str:
    """The interpreter for the layer code: env, the project's `.venv`, the plugin venv; none — ''.

    Search: which python should the hook use, pick the interpreter for the plugin hook, project venv else plugin venv interpreter

    Args:
        root: the project root; empty — the current directory.
        need_deps: demand a venv (`''` if there is no venv) or settle for this process.
        whole_event: a whole `every:<Event>` run — the plugin environment first, so the add-ons
            installed only there join; a single row keeps the project's `.venv` first.

    Returns:
        str: the path to python or '' — meaning "on your own": `need_deps` and nothing is there.
    """
    for name in CLAUDE_PLUGIN_LAUNCHER_PYTHON_ENV:
        value = os.environ.get(name, '').strip()
        if value and Path(value).is_file() and os.access(value, os.X_OK):
            _launcher_alias_warn(name)
            return value
    if whole_event:
        plugin = claude_plugin_launcher_plugin_python()
        if plugin:
            return plugin
    bases = _launcher_bases(Path(root or Path.cwd()))
    for base in bases:
        for name in ('python', 'python3'):
            one = base / '.venv' / 'bin' / name
            if one.is_file() and os.access(one, os.X_OK):
                return str(one)
    plugin = claude_plugin_launcher_plugin_python()
    if plugin:
        return plugin
    return '' if need_deps else sys.executable


def claude_plugin_launcher_python_ready(py: str, timeout=CLAUDE_PLUGIN_LAUNCHER_PROBE_TIMEOUT) -> bool:
    """Whether the interpreter is fit for the layer: it imports the layer (PYTHONPATH=plugin) and dotenv.

    Search: is the interpreter fit for the layer, probe python imports layer and dotenv, interpreter ready check before running hooks

    The same set as `PROJECT_SETUP_INTERPRETER_MODULES`, but shorter: dotenv — the narrow
    place of bare python3, and the layer import catches too old a venv. The probe — one run
    with a timeout: a hung interpreter must not hang the session.
    """
    if not py:
        return False
    env = {**os.environ, 'CLACOTO_PATH_ROOT': str(CLAUDE_PLUGIN_ROOT),
           'PYTHONPATH': os.pathsep.join(str(CLAUDE_PLUGIN_ROOT / one)
                                         for one in ('src', 'hooks', 'scripts', ''))
           + os.pathsep + os.environ.get('PYTHONPATH', '')}
    try:
        return subprocess.run([py, '-c', 'import clacoto.project.project_tools, clacoto_tools.path, dotenv'],
                              capture_output=True, env=env, timeout=timeout).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def claude_plugin_launcher_plugin_enabled(cwd) -> bool:
    """Whether the clacoto plugin is enabled in any settings (`enabledPlugins: clacoto@…`).

    Search: is the clacoto plugin enabled in settings, skip writing hooks when the plugin is enabled, enabledPlugins check for the launcher

    By the same mark `cct_setup --claude-hooks` skips writing the hooks: the plugins
    bring a copy of the hooks with them, and writing them into the settings is not needed.
    """
    for text in _launcher_settings_text(cwd):
        try:
            plugins = json.loads(text).get('enabledPlugins')
        except ValueError:
            continue
        if isinstance(plugins, dict) and any(str(key).startswith(f'{CLAUDE_PLUGIN_LAUNCHER_NAME}@')
                                             and value for key, value in plugins.items()):
            return True
    return False


# ------------------------------------------------------------------ internals

def _launcher_bases(here: Path) -> list:
    """Candidate directories for "this is a Clacoto project": the cwd and its project root."""
    bases = [here]
    try:
        from clacoto_tools.config_.config_root import config_root_project  # noqa: PLC0415
        place = config_root_project(here)
        project = Path(place['project_root']) if place['project_root'] is not None else None
        if project is not None and project != here:
            bases.append(project)
    except Exception:                    # noqa: BLE001 — the launcher must not break on a missing layer
        try:
            top = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=str(here),
                                 capture_output=True, text=True, timeout=2).stdout.strip()
            if top and Path(top) != here:
                bases.append(Path(top))
        except (OSError, subprocess.TimeoutExpired):
            pass
    return bases


def _launcher_settings_text(cwd) -> list:
    """The texts of the settings files where the hooks and enabled plugins live (missing ones — out)."""
    files = [Path(cwd) / rel for rel in CLAUDE_PLUGIN_LAUNCHER_SETTINGS]
    files.append(Path.home() / '.claude' / 'settings.json')
    texts = []
    for file in files:
        try:
            texts.append(file.read_text(encoding='utf-8', errors='replace'))
        except OSError:
            continue
    return texts


def _launcher_alias_warn(name: str) -> None:
    """Warn once if `name` is a registered deprecated env that just supplied a value.

    Silent without the layer (the launcher may run under the system python before the
    interpreter is chosen) and under a probe — the registry's own valve decides.
    """
    try:
        from clacoto.clacoto.clacoto_alias import clacoto_alias_env_warn
    except ImportError:
        return
    clacoto_alias_env_warn(name)
