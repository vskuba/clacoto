"""
Deploy and check a project over clacoto with one command: the files plus readiness.

`init` lays out the scaffold, but files alone are not enough: each half of readiness fails its
own way — no `cct` at hand, a commented-out registry, a key missing from
`.env.local`, a hook absent from `settings.json`. People used to find these one by one by hand;
here it is `setup`: the same idempotent `init` (our own is untouched, everything created is
listed) plus a readiness checklist on the `clacoto.project.project_doctor` machinery:

* ✅ — it works;
* ❌ — something is broken or a required thing is not done; below the line — the exact command
  to fix it or the file to edit;
* ➖ — optional and not done yet (the reranker, a declaration example, an optional
  hook); fixing is not required, the exit code does not change.

The checklist counts keys by name (`<PREFIX>_<ENV>_<FIELD>` from the environment registry and the
`LogSource` auth keys) and checks they are present in the `.env`/`.env.local` layers; it never
prints values. With the `--claude-hooks` flag it appends the Claude Code hooks (the template is
`docs/guide/project_hooks.md`) into `settings.json` itself: a JSON merge without duplicates,
foreign keys and hooks stay byte for byte, a backup goes before the edit; commands are written
with the project's python (`.venv`), not with whatever happened to be at hand. Dependencies are
setup's business too: on bare python it creates `.venv` and installs `requirements-tools.txt`
itself (`clacoto.project.project_venv` and carries on inside it; `--no-venv` turns this off.

    python3 -m clacoto.project.project_tools setup [--root .] [--claude-hooks[=project|user]]
                                           [--force-bin] [--with-rerank] [--no-venv] [--json]
    .clacoto/core/src/clacoto/project/bin/cct_setup --claude-hooks   # the same from a bare project (the bash entry)

Exit codes: 0 — no ❌ at all, 1 — there is something to fix (the lines themselves say what);
a `.venv` never created or half installed — a red line and 1, the files being laid out all the same.

Search: deploy a project over clacoto, set up project readiness, init and check a project.
Documentation: project_setup
"""
import argparse
import importlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from clacoto.project.project_doctor import (DoctorCheck, project_doctor_local_env,
                                     project_doctor_rc, project_doctor_run,
                                     project_doctor_text)
from clacoto_tools.config_.config_root import config_root_layer_checkout
from clacoto.project.project import (CLACOTO_DIR, CLACOTO_LEGACY_ENTRY,                       # noqa: E402
                              PROJECT_LEGACY_ENTRY, clacoto_env_value,
                              clacoto_submodule_dirs, clacoto_tool_dirs)
from clacoto.project.project_venv import project_venv_ensure
# The file facts live in the leaf `project_files`: setup lays out and checks the same files the
# dispatcher runs, and importing the hub for them closed the ring the hub opens late for
# `setup`. The historical `project_tools_*` names answer through these binds, so the checklist
# below reads the same as before; the search-class resolver comes from the leaf too — its
# default is the hub's, registered at load, so setup never pulls the dispatcher back in.
from clacoto.project.project_files import (PROJECT_TOOLS_CLAUDE_MARK, PROJECT_TOOLS_DOCTOR_FILE,
                                    PROJECT_TOOLS_ENV_FILE,
                                    PROJECT_TOOLS_FIND_FILE, PROJECT_TOOLS_GITIGNORE,
                                    PROJECT_TOOLS_LOGS_FILE, PROJECT_TOOLS_NAME_ENV,
                                    PROJECT_TOOLS_NS, PROJECT_TOOLS_RELEASE_FILE,
                                    PROJECT_TOOLS_REPORT_FILE, PROJECT_TOOLS_RESOLVE_FILE,
                                    PROJECT_TOOLS_SERVICES_FILE,
                                    project_files_claude_state as project_tools_claude_state,
                                    project_files_declaration as project_tools_declaration,
                                    project_files_class_find,
                                    project_files_index as project_tools_index,
                                    project_files_init as project_tools_init,
                                    project_files_init_text as project_tools_init_text,
                                    project_files_legacy_notice as project_tools_legacy_notice,
                                    project_files_load as project_tools_load,
                                    project_files_project as project_tools_project)

# The Clacoto checkout this module runs from: its paths are what hooks merge against
# (hooks/, bin/, requirements*.txt live only in a checkout). A wheel install ships none
# of them — the constant is None there and every call site degrades instead of pointing
# into `lib/pythonX`.
PROJECT_SETUP_MODULES_DIR = config_root_layer_checkout(__file__)
# The `cct` entry point is not put into the project: the plugin gives it. Setup creates one link
# per machine — `~/.local/bin/cct` to the plugin's entry point; `--force-bin` recreates it.
PROJECT_SETUP_CCT_NAME = 'cct'
# The parts of a path that mean "this checkout does not outlive the session": a git worktree
# Claude Code made under `.claude/worktrees/`, or anything under a temporary directory. The
# machine-wide entry point must not point into either.
PROJECT_SETUP_WORKTREE_MARK = ('.claude', 'worktrees')
# The override of that rule, for the caller that built the checkout itself and knows it is
# disposable: a test's layer in a temporary directory. Declared by the caller, never by a
# machine — a person's environment does not carry it, so the refusal stands where it matters.
PROJECT_SETUP_HOME_LINK_ALLOW = 'CLACOTO_HOME_LINK_ALLOW'
# The plugin's name in `enabledPlugins` and the label of its hooks in the checklist: an enabled
# plugin brings the hooks with it (`hooks/hooks.json`), and setup writes no lines of its own.
PROJECT_SETUP_PLUGIN_NAME = 'clacoto'
PROJECT_SETUP_PLUGIN_LABEL = 'the clacoto plugin'
# The restart guard: a setup that created .venv continues itself with the new python;
# a marker in the environment keeps a second run from looping.
PROJECT_SETUP_REBOOT_ENV = 'PROJECT_SETUP_VENV_REBOOT'
# Finding a `cct` interpreter is not enough — it must import the layer and its parts:
# the probe runs the chosen python with the same PYTHONPATH as bin.sh.tmpl and imports these
# modules; the first name is the layer itself (it catches an interpreter that is too old), the
# rest are dependencies (dotenv — where a run on bare python3 starts failing).
PROJECT_SETUP_INTERPRETER_MODULES = ('clacoto.project.project_tools', 'dotenv', 'PIL', 'numpy',
                                     'cryptography', 'Crypto')
PROJECT_SETUP_INTERPRETER_PROBE = '''
import sys
missing = []
for name in sys.argv[1:]:
    try:
        __import__(name)
    except Exception as exc:
        missing.append(f'{name}: {exc}')
if missing:
    print('; '.join(missing))
    sys.exit(1)
'''
# The retired group dispatcher: its file stands only as a notice for projects that have not
# re-run `cct setup --claude-hooks` yet. Setup recognizes its commands by this path and sweeps
# them — the checks behind them answer from the core dispatcher now.
PROJECT_SETUP_RETIRED_DISPATCH_FILE = 'src/clacoto/hook_/claude_hook/claude_hook_dispatch.py'
PROJECT_SETUP_RETIRED_GROUPS = ('pre-write', 'pre-bash', 'post-bash')

# The read permission setup grants together with the hooks: searching and listing tools change
# nothing, the agent calls them every turn and asking for leave every time is noise. Running the
# tools themselves is granted nothing: a tool may touch the database — a person decides that on the spot.
PROJECT_SETUP_READ_ALLOW = tuple(f'Bash({PROJECT_SETUP_CCT_NAME} {verb}:*)'
                                 for verb in ('find', 'list'))

# The hooks a project needs on top of Clacoto: the template is docs/guide/project_hooks.md.
# Since M3 every one of them is an event of the core dispatcher — the table below is derived
# from `CLACOTO_HOOK_EVENTS`, one row is one command. The session hooks (name, goal,
# goal stop) graduated with the session machinery — an extension plugin registers its own.

# The core dispatcher module: where the migrated events are registered now — one row of its
# `CLACOTO_HOOK_EVENTS` is one spec below, and `target` is the argument the dispatcher answers to.
PROJECT_SETUP_CORE_DISPATCH_FILE = 'src/clacoto/clacoto/clacoto_hook.py'

# Human labels for the dispatcher specs — the table gives names, the checklist gives sentences.
# A row added to the table without a label here still wires itself, under the generated one.
PROJECT_SETUP_CORE_LABELS = {
    # the same stray_file as the pre-bash hook: the baseline at the first prompt, the reminder at turn end.
    'UserPromptSubmit': 'the stray-file baseline, the tool statistics and the stats report '
                        'self-refresh at the prompt',
    'PostToolUse:Write|Edit|MultiEdit': 'the code-review hook on written code',
    'Stop': 'the stray-file reminder at the turn end',
    'PreToolUse:Write|Edit|MultiEdit|NotebookEdit': 'the write hooks: search first, a ready tool, '
                                                    'a same-named twin',
    'PreToolUse:Bash': 'the Bash hooks: search first, the deploy hook, the stray file',
    'PostToolUse:Bash': 'the recipe hint and the tool_usage journal',
}

# The events the layer is pointless without: without them the agent writes without searching,
# and the turn leaves no trace. These are the events the retired group rows marked required;
# the rest (the reminder, the review) are nice to have and are marked ➖ while unwired.
PROJECT_SETUP_CORE_REQUIRED = ('PreToolUse:Write|Edit|MultiEdit|NotebookEdit',
                               'PreToolUse:Bash', 'PostToolUse:Bash')


def project_setup_dispatcher_specs() -> tuple:
    """One wiring spec per core-dispatcher target: the checks' table is the registration.

    Returns:
        tuple: one spec dict per migrated target — file, target, label, event, matcher, checks.

    Search: which events the core dispatcher answers for; derive hook specs from the checks table
    """
    from clacoto.clacoto.clacoto_hook import (CLACOTO_HOOK_CHECKS,                     # noqa: PLC0415
                                             CLACOTO_HOOK_EVENTS)
    out = []
    for (event, matcher), names in sorted(CLACOTO_HOOK_EVENTS.items()):
        target = f'{event}:{matcher}' if matcher else event
        out.append({'file': PROJECT_SETUP_CORE_DISPATCH_FILE, 'target': target,
                    'label': PROJECT_SETUP_CORE_LABELS.get(
                        target) or f'the {event} checks of the core dispatcher ({", ".join(names)})',
                    'event': event, 'matcher': matcher, 'required': target in PROJECT_SETUP_CORE_REQUIRED,
                    'checks': [str(CLACOTO_HOOK_CHECKS[name].get('file') or '')
                               for name in names if name in CLACOTO_HOOK_CHECKS]})
    return tuple(out)


# The full table the hooks machinery walks: one row per core-dispatcher target — the checks'
# table is the registration, and an event joins or leaves the list by a row there.
PROJECT_SETUP_HOOKS = project_setup_dispatcher_specs()

# The project's declaration files: a path, a label, what proves "declared", whether it is required.
# `probe` gets the loaded module; instance markers are compared by the class name —
# an instance may have been built by a copy of the import (the same trick as in project_logs).
PROJECT_SETUP_DECLARATIONS = (
    {'file': PROJECT_TOOLS_FIND_FILE, 'label': 'the search class', 'required': True,
     'probe': lambda m: _project_setup_subclass(m, 'ToolFindProject')},
    {'file': PROJECT_TOOLS_RESOLVE_FILE, 'label': 'the rename hook', 'required': False,
     'probe': lambda m: callable(getattr(m, 'clacoto_resolve', None)) or
                       callable(getattr(m, 'project_ai_resolve', None))},
    {'file': PROJECT_TOOLS_ENV_FILE, 'label': 'the environment registry', 'required': False,
     'probe': lambda m: _project_setup_instance(m, 'EnvRegistry')},
    {'file': PROJECT_TOOLS_SERVICES_FILE, 'label': 'the service registry',
     'required': False, 'probe': lambda m: _project_setup_instance(m, 'ServiceRegistry')},
    {'file': PROJECT_TOOLS_DOCTOR_FILE, 'label': 'the doctor checks', 'required': False,
     'probe': lambda m: callable(getattr(m, 'clacoto_doctor_checks', None)) or
                       callable(getattr(m, 'project_ai_doctor_checks', None))},
    {'file': PROJECT_TOOLS_LOGS_FILE, 'label': 'the log sources', 'required': False,
     'probe': lambda m: _project_setup_instance(m, 'LogSource')},
    {'file': PROJECT_TOOLS_REPORT_FILE, 'label': 'the report publisher', 'required': False,
     'probe': lambda m: any(callable(getattr(m, name, None)) for name in
                            ('clacoto_report_publisher', 'clacoto_report_rules',
                             'project_ai_report_publisher', 'project_ai_report_rules'))},
    {'file': PROJECT_TOOLS_RELEASE_FILE, 'label': 'the release flow', 'required': False,
     'probe': lambda m: callable(getattr(m, 'clacoto_release_flow', None)) or
                       callable(getattr(m, 'project_ai_release_flow', None))},
)


def project_setup_checks(root='.', with_rerank=False) -> list:
    """
    The list of the project's readiness checks — one checklist line per `DoctorCheck`.

    Search: checking a project's readiness; the checklist after installing clacoto;
    what the project has not configured.

    Args:
        root: the project root.
        with_rerank: make the reranker required (installing it — before the call, see main).

    Returns:
        list[DoctorCheck]: the order — files, declarations, search, keys, claude code, options.
    """
    root = Path(root).resolve()
    checks = [
        DoctorCheck(name=PROJECT_SETUP_CCT_NAME, group='files',
                    run=lambda: _project_setup_cct_link(root),
                    hint='the `~/.local/bin/cct` link to the plugin entry point — one per machine; '
                         'setup creates it, setup --force-bin recreates it (a foreign file is untouched)'),
        DoctorCheck(name=f'interpreter of {PROJECT_SETUP_CCT_NAME}', group='files',
                    run=lambda: _project_setup_interpreter(root),
                    hint='CLACOTO_PYTHON, .venv/bin/python or python3 in PATH; the dependencies '
                         'setup installs itself into .venv (requirements-tools.txt); by hand: '
                         'python3 -m venv .venv && .venv/bin/python3 -m pip install -r '
                         'clacoto/requirements-tools.txt'),
        DoctorCheck(name='.gitignore', group='files',
                    run=lambda: _project_setup_gitignore(root),
                    hint='setup appends the missing lines'),
        project_doctor_local_env(root),
        DoctorCheck(name='CLAUDE.md: the tools section', group='files',
                    run=lambda: _project_setup_claude_md(root),
                    hint='setup appends the section or replaces it with the template of the layer'),
    ]
    for decl in PROJECT_SETUP_DECLARATIONS:
        checks.append(DoctorCheck(
            name=f'declaration: {decl["label"]}', group='declarations',
            run=_project_setup_declaration(root, decl),
            hint=_project_setup_declaration_hint(decl)))
    checks.append(DoctorCheck(
        name='search by words', group='search',
        run=lambda: _project_setup_search(root),
        hint=f'the roots are set in {PROJECT_TOOLS_FIND_FILE}; by hand: '
             f'{PROJECT_SETUP_CCT_NAME} find "greet"'))
    checks.append(DoctorCheck(
        name='environment keys', group='keys',
        run=lambda: _project_setup_keys(root),
        hint='the key names go in .env.local of the project root (not in git), mode 0600'))
    checks.extend(_project_setup_hook_checks(root))
    checks.append(DoctorCheck(
        name='CLACOTO_NAME', group='options',
        run=lambda: _project_setup_name(root),
        hint='write CLACOTO_NAME into .clacoto/.env if the directory name and the project '
             'name disagree'))
    checks.append(DoctorCheck(
        name='the universal reranker', group='options',
        run=lambda: _project_setup_rerank(with_rerank),
        hint=f'{_project_setup_requirements_cmd("requirements-rerank.txt", "rerank")} (in a venv only) '
             '+ llama-server --reranking, the address is LLM_RERANK_API_URL in .clacoto/.env; '
             'or setup --with-rerank'))
    return checks


def project_setup_settings_files(root='.') -> list:
    """
    The Claude Code settings files where hooks live: the project's and the user's.

    Search: claude settings files where hooks live, project and user settings paths, which settings files matter for setup

    Args:
        root: the project root.

    Returns:
        list[Path]: [.claude/settings.local.json and the project's .claude/settings.json, ~/.claude/settings.json]; a file
        that does not exist stays on the list — the check tells "no such file" from "empty".
    """
    return [Path(root) / '.claude' / 'settings.local.json', Path(root) / '.claude' / 'settings.json',
            Path.home() / '.claude' / 'settings.json']


def project_setup_hook_state(root='.') -> dict:
    """
    Which of the table's hooks are already registered: per spec — in which settings.json or in the plugin.

    Search: check a project's hooks; whether a hook is registered in settings.json.

    Args:
        root: the project root.

    Returns:
        dict: {'where': {the spec's key — its dispatcher target or its file:
                             'project local'|'project'|'user'|''|PROJECT_SETUP_PLUGIN_LABEL},
               'files': {a path: 'no such file' | '' | 'not JSON'},
               'commands': {the spec's key: the command found},} — matched by the
        hook path as a substring of commands (for grouped ones — by the dispatcher command with the group
        name, for migrated ones — by the core dispatcher command with the target), the order of
        registration and foreign hooks change nothing; hooks found
        in no settings.json yet enabled together with the clacoto plugin get the plugin
        label.
    """
    where, files, commands = {}, {}, {}
    for file, label in zip(project_setup_settings_files(root), ('project local', 'project', 'user')):
        if not file.is_file():
            files[str(file)] = 'no such file'
            continue
        try:
            found_commands = _project_setup_settings_commands(json.loads(file.read_text(encoding='utf-8')))
        except (ValueError, TypeError):
            files[str(file)] = 'not JSON'
            continue
        files[str(file)] = ''
        for spec in PROJECT_SETUP_HOOKS:
            key = _project_setup_spec_key(spec)
            if not where.get(key):
                hit = next((cmd for cmd in found_commands if _project_setup_spec_hit(spec, cmd)), '')
                if hit:
                    where[key] = label
                    commands.setdefault(key, hit)
    for spec in PROJECT_SETUP_HOOKS:
        where.setdefault(_project_setup_spec_key(spec), '')
    if project_setup_plugin_enabled(root):
        # The plugin enables the same hooks from its own hooks.json — for the checklist that is
        # "registered" too, and a command in settings.json is not needed for it.
        for spec in PROJECT_SETUP_HOOKS:
            if not where.get(_project_setup_spec_key(spec)):
                where[_project_setup_spec_key(spec)] = PROJECT_SETUP_PLUGIN_LABEL
    return {'where': where, 'files': files, 'commands': commands}


def project_setup_plugin_enabled(root='.') -> bool:
    """Whether the clacoto plugin is enabled in the Claude Code settings (`enabledPlugins: "clacoto@…": true`).

    Search: is the clacoto plugin enabled in settings, enabledPlugins state of the plugin, does claude code load the plugin

    An enabled plugin brings the table's hooks with it — from `hooks/hooks.json` — and a copy of
    a plugin hook alongside a settings.json entry is not deduplicated: every hook would be
    called twice. So setup writes no hooks by this sign, and the checklist marks them registered
    with a reference to the plugin.
    """
    for file in project_setup_settings_files(root):
        try:
            data = json.loads(file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        plugins = data.get('enabledPlugins') if isinstance(data, dict) else None
        if isinstance(plugins, dict) and any(str(key).startswith(f'{PROJECT_SETUP_PLUGIN_NAME}@')
                                             and value for key, value in plugins.items()):
            return True
    return False


def project_setup_python(root='.') -> str:
    """The project's interpreter for entry points and hooks: userConfig `python`, CLACOTO_PYTHON, .venv, this process.

    Search: which python a hook runs with; the project interpreter of an entry point;
    CLACOTO_PYTHON and `.venv` precedence.

    The same order as `cct` uses: a hook setup wrote must run with the project's python, not with
    whatever was at hand when setup started (bare system python3 imports neither dotenv nor the
    layer itself).
    """
    option_py = os.environ.get('CLAUDE_PLUGIN_OPTION_PYTHON', '').strip()
    if option_py:
        return option_py
    env_py = clacoto_env_value('CLACOTO_PYTHON').strip()
    if env_py:
        return env_py
    venv_py = Path(root).resolve() / '.venv' / 'bin' / 'python'
    if venv_py.is_file() and os.access(venv_py, os.X_OK):
        return str(venv_py)
    return sys.executable


def project_setup_settings_write(path, owned, backup=True) -> dict:
    """
    Write `owned` into a settings file without losing what is already there — one rule for every writer.

    Every writer of a settings file (`settings.local.json`, `settings.json`, the user's
    `~/.claude/settings.json`) goes through here, so no writer ever puts a fresh dict over an
    existing file: the file is read whole and `owned` is deep-merged over it — a foreign key
    (`statusLine`, `model`, another plugin, `env`) survives a merge of someone else's keys. Before
    an existing file changes a copy goes next to it (`settings.json.bak-clacoto-<timestamp>`), and
    the new content is written to a temporary file in the same directory and moved in place — a
    reader never sees half a file. A file that does not parse is left as it is: a `ValueError`
    instead of an overwrite, because a broken file is a person's work, not setup's to erase.

    Args:
        path: the settings file to write.
        owned: the keys this writer owns — merged over what is already there.
        backup: False — no copy before the edit (a file that did not exist is never backed up).

    Returns:
        dict: {'file': the path written, 'backup': the copy or ''} — the backup is empty when there
        was nothing to back up.

    Raises:
        ValueError: the file exists and is not a JSON object — it is reported, not overwritten.

    Search: write settings.json without losing keys, deep-merge owned settings, safe settings write.
    """
    path = Path(path)
    data = dict(owned)
    backup_path = ''
    if path.is_file():
        try:
            old = json.loads(path.read_text(encoding='utf-8') or '{}')
        except ValueError as exc:
            raise ValueError(f'{path} is not JSON ({exc}) — the file is left as it is, fix it by hand') \
                from exc
        if not isinstance(old, dict):
            raise ValueError(f'{path} holds {type(old).__name__}, not a settings object — '
                             'the file is left as it is')
        data = _project_setup_settings_merge(owned, old)
        if backup:
            stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
            backup_path = str(path.with_name(f'{path.name}.bak-clacoto-{stamp}'))
            count = 1
            while Path(backup_path).exists():        # two writes in one second — both copies stay
                backup_path = str(path.with_name(f'{path.name}.bak-clacoto-{stamp}-{count}'))
                count += 1
            shutil.copy2(path, backup_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'{path.name}.tmp-{os.getpid()}')
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    os.replace(tmp, path)
    return {'file': str(path), 'backup': backup_path}


def project_setup_claude_hooks(root='.', target='project', settings_file=None,
                               python=None, modules=None) -> dict:
    """
    Append the layer's hooks to settings.json: a JSON merge without duplicates, with a copy before the edit.

    Foreign keys and hooks stay as they were: the file is read whole, only missing entries are
    appended. Since M3 every entry is one command of the core dispatcher —
    `clacoto_hook.py <Event[:matcher]>`, one per row of its events table — and our own older
    entries of that event are swept away in the same pass: the separate calls of its checks by
    file, and the commands of the retired group dispatcher, whose file is a notice now. Foreign
    commands are left alone. Hook commands are absolute: the project's python (CLACOTO_PYTHON, else
    `.venv/bin/python`, else the current one) and this clacoto checkout; our own entries with a
    stale interpreter are rewritten in place.

    Args:
        root: the project root.
        target: 'project' — `<root>/.claude/settings.local.json` (not in git), 'user' — `~/.claude/settings.json`.
        settings_file: an explicit file instead of the choice by target (for tests).
        python: the interpreter in hook commands; empty — the project's python (`project_setup_python`).
        modules: the clacoto directory for the hooks' absolute paths.

    Returns:
        dict: {'file', 'added': [labels of what was appended], 'skipped': [labels of what already was],
               'updated': how many of our own entries were rewritten with the new interpreter,
               'backup': the copy file or '', 'env': always '' (setup adds no environment
               variables; the session hooks' variable travelled with the session machinery),
               'permissions': [the read-permission commands appended now]} — or
        {'plugin': True, 'skipped': every label}: the clacoto plugin is enabled, the file untouched.
        The file does not change when there is nothing to append — a repeated call creates
        neither an entry nor a copy.

    Raises:
        ValueError: settings.json does not parse as JSON — setup does not edit someone else's
            broken file, a person fixes it themselves.

    Search: install the layer hooks, append hooks to settings.json, register Claude hooks without duplicates.
    """
    root = Path(root).resolve()
    if project_setup_plugin_enabled(root):
        # The plugin already enables these hooks itself, and alongside a settings.json entry its
        # copy is not deduplicated — every hook would be called twice. The file stays untouched.
        return {'file': '', 'added': [], 'skipped': [spec['label'] for spec in PROJECT_SETUP_HOOKS],
                'updated': 0, 'backup': '', 'env': '', 'permissions': [], 'plugin': True}
    modules = Path(modules) if modules else PROJECT_SETUP_MODULES_DIR
    if modules is None:
        raise ValueError('hook merging needs a clacoto checkout: a wheel install ships no hooks/; '
                         'pass modules=<the checkout> or enable the clacoto plugin')
    python = str(python or project_setup_python(root))
    file = Path(settings_file) if settings_file else (
        # the project level is settings.local.json: its commands hold this machine's absolute
        # paths, and a project's settings.json is usually committed — a neighbour's would not match
        Path(root) / '.claude' / 'settings.local.json' if target == 'project'
        else Path.home() / '.claude' / 'settings.json')
    had = file.is_file()
    data = {}
    if had:
        try:
            data = json.loads(file.read_text(encoding='utf-8') or '{}')
        except ValueError as exc:
            raise ValueError(f'{file}: not JSON ({exc}) — fix it by hand, setup leaves it alone')
        if not isinstance(data, dict):
            raise ValueError(f'{file}: a settings object is expected')
    hooks = data.setdefault('hooks', {})
    if not isinstance(hooks, dict):
        raise ValueError(f'{file}: the hooks key is not an object')

    # Our own older entries may hold an interpreter from past days (setup sometimes runs on bare
    # system python) — we compare and rewrite only the first token of our own commands, foreign
    # lines stay byte for byte. Deduplication by the hook path does not do this: an entry
    # "already there" is, to it, the same as an entry "with the right python".
    refreshed = 0
    for event_groups in hooks.values():
        for group in event_groups if isinstance(event_groups, list) else []:
            for entry in (group.get('hooks', []) if isinstance(group, dict) else []):
                if not isinstance(entry, dict) or not entry.get('command'):
                    continue
                fresh = _project_setup_command_refresh(str(entry['command']), python, modules)
                if fresh:
                    entry['command'] = fresh
                    refreshed += 1

    added, skipped, replaced = [], [], []
    registered: set = set()                 # the targets whose command this file already sees
    for spec in PROJECT_SETUP_HOOKS:
        groups = hooks.setdefault(spec['event'], [])
        if not isinstance(groups, list):
            raise ValueError(f'{file}: hooks.{spec["event"]} is not a list')
        group = next((g for g in groups
                      if isinstance(g, dict) and g.get('matcher', '') == spec['matcher']), None)
        if group is None:
            group = {'matcher': spec['matcher'], 'hooks': []}
            groups.append(group)
        entries = group.setdefault('hooks', [])
        if not isinstance(entries, list):
            raise ValueError(f'{file}: hooks.{spec["event"]} — an item with no hooks list')

        if spec.get('target'):
            # One command calls the core dispatcher with the target. What is ours and older is
            # swept then: the per-file entries of the event's checks (the dispatcher runs them
            # itself) and the commands of the retired group dispatcher (its file is a notice now).
            target = spec['target']
            # The sweep covers every group of the event: a stale entry sits under the matcher
            # its author wrote, which is rarely the one the table names.
            if _project_setup_sweep_ours(groups, spec.get('checks') or []):
                replaced.append(target)
            if any(_project_setup_target_hit(spec, cmd)
                   for cmd in _project_setup_event_commands(groups)):
                skipped.append(spec['label'])
                continue
            hook_path = modules / spec['file']
            if not hook_path.is_file():
                skipped.append(spec['label'])      # this checkout has no core dispatcher — nothing to write
                continue
            entries.append({'type': 'command',
                            'command': f'{shlex.quote(python)} {shlex.quote(str(hook_path))} '
                                       f'{shlex.quote(target)}'})
            added.append(spec['label'])
            continue

        if any(spec['file'] in cmd for cmd in _project_setup_event_commands(groups)):
            skipped.append(spec['label'])
            continue
        hook_path = modules / spec['file']
        if not hook_path.is_file():
            skipped.append(spec['label'])      # this checkout has no such hook — nothing to write
            continue
        entry = {'type': 'command',
                 'command': f'{shlex.quote(python)} {shlex.quote(str(hook_path))}'}
        if spec.get('timeout'):
            entry['timeout'] = spec['timeout']
        entries.append(entry)
        added.append(spec['label'])

    # The right to `find`/`list` without asking goes to permissions.allow of the same file;
    # foreign entries stay, duplicates never happen. The structure is different (a hand-made
    # file) — hands off.
    perms_added = []
    perms = data.get('permissions')
    if perms is None:
        perms_added = list(PROJECT_SETUP_READ_ALLOW) + list(_legacy_read_allow(root))
        data['permissions'] = {'allow': perms_added}
    elif isinstance(perms, dict):
        allow = perms.setdefault('allow', [])
        if isinstance(allow, list):
            perms = PROJECT_SETUP_READ_ALLOW + _legacy_read_allow(root)
            perms_added = [cmd for cmd in perms if cmd not in allow]
            allow.extend(perms_added)
        else:
            perms_added = []

    written = {}
    if added or replaced or refreshed or perms_added:
        # One write path for every settings file: a merge over what is already there, a copy
        # before the edit, an atomic move in place (project_setup_settings_write).
        written = project_setup_settings_write(file, data)
    return {'file': str(file), 'added': added, 'skipped': skipped, 'updated': refreshed,
            'backup': written.get('backup', ''), 'env': '', 'permissions': perms_added}


def project_setup_run(root='.', claude_hooks='', force_bin=False, with_rerank=False,
                      as_json=False, no_venv=False, venv=None) -> int:
    """
    One command to "deploy and check": venv, init, then the readiness checklist.

    Search: one command deploy and check, venv init and readiness checklist, bring the project to ready state

    Args:
        root: the project root.
        claude_hooks: '' — only check the hooks; 'project'/'user' — append them to the
            matching settings.json (the `--claude-hooks[=...]` flag).
        force_bin: recreate the `~/.local/bin/cct` link to the plugin entry point (a
            foreign file is untouched).
        with_rerank: install the reranker into the current venv and make it required.
        as_json: one JSON out instead of text.
        no_venv: do not create .venv and do not install dependencies (the `--no-venv` flag).
        venv: an already finished `project_venv_ensure` verdict (the CLI passes its own, with a restart);
            empty — do the verdict here, without restarting.

    Returns:
        int: 0 — no ❌ at all; 1 — there is something to fix (the lines show what).
    """
    root = Path(root).resolve()
    if venv is None:
        venv = project_venv_ensure(root, no_venv=no_venv)
    report = project_tools_init(root)
    notice = project_tools_legacy_notice(root)   # exactly one line per run, before the checklist
    if notice:
        print(notice, file=sys.stderr)
    cct_fix = _project_setup_cct_ensure(force=force_bin)
    hooks_report = {}
    if claude_hooks:
        try:
            hooks_report = project_setup_claude_hooks(root, claude_hooks)
        except ValueError as exc:
            hooks_report = {'error': str(exc)}
    if with_rerank:
        _project_setup_rerank_install()
    results = project_doctor_run(project_setup_checks(root, with_rerank=with_rerank))
    rc = project_doctor_rc(results)
    if venv['error']:
        rc = rc or 1                       # the files are laid out, the environment is not — not 0
    if as_json:
        print(json.dumps({'ok': rc == 0, 'root': str(root),
                          'init': [{'file': rel, 'action': action} for rel, action in report],
                          'venv': {k: v for k, v in venv.items() if k != 'reboot'},
                          'hooks': hooks_report, 'checks': results},
                         ensure_ascii=False, default=str, indent=2))
        return rc
    print(project_tools_init_text(report))
    if cct_fix:
        print(cct_fix, file=sys.stderr)
    print(f'done: {PROJECT_SETUP_CCT_NAME} list; check it with {PROJECT_SETUP_CCT_NAME} '
          'hello_world && pytest', file=sys.stderr)
    print()
    print(project_doctor_text(results))
    if venv['error']:
        # a red line is part of the checklist: the environment is not there, even with the files in place
        print(f'❌ {venv["error"]}')
    if hooks_report.get('error'):
        print(f'⚠ hooks are not written: {hooks_report["error"]}', file=sys.stderr)
    if hooks_report.get('plugin'):
        print('  hooks are not written: the clacoto plugin is enabled — it brings the same hooks itself, '
              'a second copy in settings.json would call each of them twice')
    if hooks_report.get('permissions'):
        print('  permissions without asking — read only: ' + ', '.join(hooks_report['permissions']))
    return rc


def project_setup_main(root, argv=None) -> int:
    """CLI `setup`: the readiness flags parsed on top of `project_setup_run`.

    Search: setup cli with readiness flags, run setup and parse flags, project readiness from the command line
    """
    ap = argparse.ArgumentParser(
        prog='project_tools setup',
        description='Deploy tools idempotently and show readiness: ✅/❌/➖ '
                    'with a fix command on every failed line.')
    ap.add_argument('--claude-hooks', nargs='?', const='project', default='',
                    choices=('project', 'user'),
                    help='append the Claude Code hooks: to the project .claude/settings.local.json '
                         '(by default) or to ~/.claude/settings.json')
    ap.add_argument('--force-bin', action='store_true',
                    help='recreate the ~/.local/bin/cct link to the plugin entry point (a foreign file is untouched)')
    ap.add_argument('--with-rerank', action='store_true',
                    help='install the reranker into the current venv and make it required')
    ap.add_argument('--no-venv', action='store_true',
                    help='do not create .venv and do not install dependencies (diagnosis only)')
    ap.add_argument('--json', action='store_true', dest='as_json', help='the answer as one JSON')
    # --root is accepted after the command too (the module docstring promises it): the default is
    # the root the dispatcher passed, overridden by what follows `setup`.
    ap.add_argument('--root', default=str(root), help='the project root')
    args = list(sys.argv[1:] if argv is None else argv)
    ns = ap.parse_args(args)
    # Dependencies are setup's business, not a person's: a run on bare system python
    # first creates .venv (see clacoto.project.project_venv) and continues itself inside it —
    # otherwise the checklist and the hooks would probe an interpreter that has nothing yet.
    venv = project_venv_ensure(ns.root, no_venv=ns.no_venv)
    if venv['reboot'] and not os.environ.get(PROJECT_SETUP_REBOOT_ENV):
        os.environ[PROJECT_SETUP_REBOOT_ENV] = '1'
        path = os.environ.get('PYTHONPATH', '')
        extra = ':'.join([str(d) for d in clacoto_tool_dirs(ns.root)]
                         + ([str(PROJECT_SETUP_MODULES_DIR)]
                            if PROJECT_SETUP_MODULES_DIR is not None else [])
                         + ([path] if path else []))
        try:
            os.execve(venv['python'], [venv['python'], '-m', 'clacoto.project.project_setup', *args,
                                       '--root', str(Path(ns.root).resolve())],
                      dict(os.environ, PYTHONPATH=extra))
        except OSError as exc:                        # execv failed — we carry on with this python
            print(f'⚠ restarting into .venv failed: {exc}', file=sys.stderr)
    return project_setup_run(ns.root, claude_hooks=ns.claude_hooks, force_bin=ns.force_bin,
                             with_rerank=ns.with_rerank, as_json=ns.as_json, no_venv=ns.no_venv,
                             venv=venv)


def _legacy_read_allow(root) -> tuple:
    """If the entry point still lives at the old path — the read permission covers it too (before migrate)."""
    return tuple(f'Bash({rel} {verb}:*)'
                 for rel in (CLACOTO_LEGACY_ENTRY, PROJECT_LEGACY_ENTRY)
                 for verb in ('find', 'list') if (Path(root) / rel).is_file())


# -------------------------------------------------------------- the checklist checks

def _project_setup_plugin_bin() -> Path:
    """The plugin entry point — the file setup points the `~/.local/bin/cct` link at.

    The order: `CLACOTO_PLUGIN_BIN` (tests and plumbing point this way), the entry point of the
    layer this module runs from, and, last of all, a `cct` found in PATH.
    """
    env = os.environ.get('CLACOTO_PLUGIN_BIN', '').strip()
    checkout_bin = (PROJECT_SETUP_MODULES_DIR / 'bin' / 'cct'
                    if PROJECT_SETUP_MODULES_DIR is not None else None)
    for cand in (Path(env) if env else None, checkout_bin):
        if cand and cand.is_file():
            return cand
    found = shutil.which(PROJECT_SETUP_CCT_NAME)
    return Path(found) if found else None


def _project_setup_home_link_risk(target) -> str:
    """Why this entry point must not become the machine-wide link, or '' when it may.

    `~/.local/bin/cct` is the command a person types from anywhere, so it has to point at the
    checkout that lives on the machine. A checkout under `.claude/worktrees/` is a session's
    worktree: it is deleted when the session ends and the command dies with it (one incident: a
    test running inside a worktree repointed the real link there). A path under a temporary
    directory is the same trap with a shorter fuse.

    `CLACOTO_HOME_LINK_ALLOW` is the way out for a caller that built the disposable checkout with
    its own hands — a test's layer in a temporary directory — and is set by nothing on a machine.
    """
    if not target or os.environ.get(PROJECT_SETUP_HOME_LINK_ALLOW, '').strip():
        return ''                                     # declared by the caller: the risk is its own
    try:
        resolved = Path(target).resolve()             # a link is judged by where it lands
    except OSError:                                   # a path that cannot be resolved is nobody's promise
        return ''
    parts = resolved.parts
    mark = PROJECT_SETUP_WORKTREE_MARK
    for i in range(len(parts) - len(mark) + 1):       # the pair, anywhere in the path
        if parts[i:i + len(mark)] == mark:
            return f'{resolved} is a session worktree ({"/".join(mark)}/)'
    for root in {Path(tempfile.gettempdir()), Path('/tmp'), Path('/var/tmp')}:
        root = root.resolve()
        if len(root.parts) > 1 and resolved.parts[:len(root.parts)] == root.parts:
            return f'{resolved} is under a temporary directory ({root})'
    return ''


def _project_setup_cct_link(root: Path):
    """The `~/.local/bin/cct` link to the plugin entry point: one per machine, no entry point in the project.

    A former project entry point (`bin/project_ai`, `.clacoto/bin/cct`) is not a breakdown yet but
    a migration marker: the check is soft, migrate sweeps it. A `.clacoto/bin/` of its own is an
    error: the layout creates no entry point there, the folder is from the past. A link that lands
    on a session worktree or a temp checkout is an error too — the checkout does not outlive the
    session, and the machine is left without `cct`.
    """
    if (root / CLACOTO_DIR / 'bin').exists():
        return False, f'{CLACOTO_DIR}/bin/ — the entry point is retired, migrate sweeps it (`git rm -r`)'
    for rel in (CLACOTO_LEGACY_ENTRY, PROJECT_LEGACY_ENTRY):
        if (root / rel).is_file():
            return None, 'the old entry point is in place — migrate moves it'
    link = Path.home() / '.local' / 'bin' / PROJECT_SETUP_CCT_NAME
    want = _project_setup_plugin_bin()
    if want is None:
        return False, 'the plugin entry point was not found — the clacoto plugin or CLACOTO_PLUGIN_BIN'
    if link.is_symlink() and link.resolve() == want.resolve():
        risk = _project_setup_home_link_risk(want)
        if risk:
            return False, (f'{link} -> {want} — {risk}; the machine-wide link has to point at '
                           f'the checkout that stays (setup --force-bin from it)')
        return True, f'{link} -> {want}'
    if link.is_symlink():
        return False, f'{link} — a link to a different entry point ({os.readlink(link)}); setup --force-bin'
    if link.exists():
        return False, f'{link} — a foreign file, we do not overwrite it; sort it out by hand'
    return False, f'there is no link {link} — setup (which is init as well) creates it'


def _project_setup_cct_ensure(force=False) -> str:
    """Create (or, with `force`, repair) the `~/.local/bin/cct` link; the line says what was done.

    Idempotent: our own link to the same entry point stays as it is; a foreign file or a link to
    another entry point is left completely alone without `force` — the check tells a person.

    A risky entry point — a session worktree or a temp checkout, see `_project_setup_home_link_risk`
    — is never linked, with or without `force`: the line warns and the machine keeps the link that
    works. A test run inside a worktree is exactly how a machine loses its `cct`.
    """
    link = Path.home() / '.local' / 'bin' / PROJECT_SETUP_CCT_NAME
    want = _project_setup_plugin_bin()
    if want is None:
        return ''
    risk = _project_setup_home_link_risk(want)
    if risk:
        return (f'⚠ {link} left as it is — {risk}; the machine-wide link has to point at the '
                f'checkout that stays, run setup from it')
    if link.is_symlink() and link.resolve() == want.resolve():
        return ''
    if link.exists() and not link.is_symlink():
        return f'⚠ {link} — not a link, a move leaves it alone; decide by hand'
    if link.is_symlink() and not force:
        return ''
    try:
        link.parent.mkdir(parents=True, exist_ok=True)
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(want)
    except OSError as exc:
        return f'⚠ {link}: {exc}'
    return f'- {link} -> {want}'


def _project_setup_interpreter(root: Path):
    """Which python `cct` takes: userConfig `python` (CLAUDE_PLUGIN_OPTION_PYTHON) or
    CLACOTO_PYTHON, the project .venv, the plugin venv, python3.

    An executable is not enough: the probe checks that the chosen interpreter imports the layer and
    its dependencies — otherwise the first run of any tool dies with ModuleNotFoundError.
    """
    env_py = (os.environ.get('CLAUDE_PLUGIN_OPTION_PYTHON', '').strip()
              or clacoto_env_value('CLACOTO_PYTHON').strip())
    if env_py:
        if not (Path(env_py).is_file() and os.access(env_py, os.X_OK)):
            return False, (f'CLAUDE_PLUGIN_OPTION_PYTHON/CLACOTO_PYTHON={env_py} — not executable')
        source, py = 'userConfig python / CLACOTO_PYTHON', env_py
    else:
        venv = root / '.venv' / 'bin' / 'python'
        if venv.is_file() and os.access(venv, os.X_OK):
            source, py = 'the project .venv', str(venv)
        else:
            which = shutil.which('python3')
            if not which:
                return False, 'neither CLACOTO_PYTHON, nor .venv/bin/python, nor python3 in PATH'
            source, py = 'python3', which
    ok, detail = _project_setup_interpreter_probe(py, root)
    if not ok:
        return False, (f'{source} → {py}: the layer dependencies do not import ({detail}); '
                       'setup without --no-venv creates .venv and installs them; by hand: '
                       'python3 -m venv .venv && .venv/bin/python3 -m pip install -r '
                       'clacoto/requirements-tools.txt — or CLACOTO_PYTHON='
                       '<an interpreter with the dependencies>')
    return True, f'{source} → {py}'


def _project_setup_interpreter_probe(py: str, root: Path):
    """The probe: the chosen python imports the layer and the dependencies with the PYTHONPATH of `cct`."""
    env = dict(os.environ, PYTHONPATH=':'.join(
        [str(d) for d in clacoto_tool_dirs(root)] +
        [str(d) for d in clacoto_submodule_dirs(root)] +
        ([str(PROJECT_SETUP_MODULES_DIR)] if PROJECT_SETUP_MODULES_DIR is not None else [])))
    try:
        done = subprocess.run([py, '-c', PROJECT_SETUP_INTERPRETER_PROBE,
                               *PROJECT_SETUP_INTERPRETER_MODULES],
                              capture_output=True, text=True, timeout=120, env=env, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f'the probe did not start: {exc}'
    if done.returncode != 0:
        detail = done.stdout.strip() or (done.stderr.strip().splitlines() or [''])[-1]
        return False, detail or f'exit code {done.returncode}'
    return True, ''


def _project_setup_gitignore(root: Path):
    """`.gitignore` closes off everything local: keys, recipes, venv."""
    file = root / '.gitignore'
    have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
    missing = [mark for mark in PROJECT_TOOLS_GITIGNORE if mark not in have]
    if missing:
        return False, 'not covered: ' + ', '.join(missing)
    return True, ', '.join(PROJECT_TOOLS_GITIGNORE)


def _project_setup_claude_md(root: Path):
    """The tools section of `CLAUDE.md`: the project agent must see it — and a current one."""
    found, fresh = project_tools_claude_state(root)
    if not found:
        return False, ('the "Tools" section is missing' if (root / 'CLAUDE.md').is_file()
                       else 'no such file')
    if not fresh:
        return None, 'the section is stale — setup replaces its text, the rest is untouched'
    return True, 'the section is in place, its text matches the layer template'


def _project_setup_declaration(root: Path, decl):
    """One declaration check: declared / an example / does not load / no such file."""
    def run():
        file = project_tools_declaration(root, decl['file'])   # the new path or, before migrate, src/
        if not file.is_file():
            if decl['required']:
                return False, 'no such file'
            return None, 'no such file (optional)'
        module = project_tools_load(file, f'{PROJECT_TOOLS_NS}{file.stem}')
        if module is None:
            return False, 'the file is there but does not load (the reason is above)'
        if decl['probe'](module):
            return True, 'declared'
        return None, 'still a commented-out example'
    return run


def _project_setup_declaration_hint(decl) -> str:
    """The hint of a declaration: required things are fixed at once, optional ones as needed."""
    if decl['required']:
        return f'setup creates it; the design — docs/guide/project_tools.md §2'
    return f'uncomment and fill in {decl["file"]} (the example is in the file); ' \
           'not needed — let it stay an example'


def _project_setup_search(root: Path):
    """Search by words in action: the project class run on a probe taken from the example or the project name."""
    finder = project_files_class_find(root)
    roots = [str(r) for r in finder.roots()]
    if not roots:
        return False, (f'no search roots: declare them in {PROJECT_TOOLS_FIND_FILE} '
                       f'(the search class returns an empty roots list)')
    query = _project_setup_probe(root)
    try:
        hits = finder.search(query)
    except Exception as exc:  # noqa: BLE001 — the reason beats a traceback
        return False, f'search broke: {type(exc).__name__}: {exc}'
    if not hits:
        return False, f'probe "{query}" — not a single hit'
    found = _project_setup_plural(len(hits), 'hit', 'hits', 'hits')
    return True, f'{found} by probe "{query}"; roots: {", ".join(roots)}'


def _project_setup_probe(root: Path) -> str:
    """The search probe: the first word of the example tool's summary, else the project name."""
    for rec in project_tools_index(root):
        if rec['module'] == 'hello_.hello_world' and rec['summary']:
            return rec['summary'].split()[0].strip('.,;:!?')
    return project_tools_project(root)


def _project_setup_keys(root: Path):
    """The required key names against the .env/.env.local layers; values are never printed."""
    names, why = _project_setup_key_names(root)
    if names is None:
        return None, why
    if why:
        return False, why
    if not names:
        return True, 'the environment registry has no key fields — there is nothing to ask for'
    try:
        from clacoto.project.project_keys import project_keys
        values = project_keys(str(root))
    except ImportError as exc:
        return False, f'{exc.name} does not import — the .env layers cannot be read: ' \
                      f'{_project_setup_requirements_cmd("requirements-tools.txt", "tools")}'
    missing = [name for name in names if not str(values.get(name, '')).strip()]
    mode_note = _project_setup_env_mode(root)
    if missing:
        return False, (f'{len(missing)} are not set: ' + ', '.join(missing) + mode_note)
    return True, f'all {len(names)} names are set' + mode_note


def _project_setup_key_names(root: Path):
    """The required names `<PREFIX>_<ENV>_<FIELD>`: the registry mysql fields + the log auth keys."""
    try:
        from clacoto.project.project_env import project_env_registry
        from clacoto.project.project_logs import project_logs_sources
    except ImportError as exc:
        return None, f'{exc.name} does not import — the .env layers cannot be read'
    reg = project_env_registry(str(root))
    if reg is None:
        return None, 'the environment registry is not uncommented yet — there is nothing to derive key names from'
    prefix = str(getattr(reg, 'key_prefix', '') or '').upper()
    if not prefix:
        return None, 'EnvRegistry has no key_prefix — there is nothing to derive key names from'
    names = set()
    if reg.databases:
        names |= {f'{prefix}_{env.upper()}_{field.upper()}'
                  for env in reg.envs for field in ('mysql_user', 'mysql_password')}
    for source in project_logs_sources(str(root)):
        if getattr(source, 'kind', '') == 'opensearch' and getattr(source, 'env', ''):
            for field in (getattr(source, 'auth_key', ''), getattr(source, 'auth_saml_key', '')):
                if field:
                    names.add(f'{prefix}_{source.env.upper()}_{str(field).upper()}')
    return sorted(names), ''


def _project_setup_env_mode(root: Path) -> str:
    """A note about the mode of .env.local: a file with secrets must be 0600."""
    local = root / '.env.local'
    if local.is_file() and local.stat().st_mode & 0o077:
        return f' (the mode of .env.local is {oct(local.stat().st_mode & 0o777)} — narrow it: ' \
               'chmod 0600 .env.local)'
    return ''


def _project_setup_hook_checks(root: Path) -> list:
    """One line per hook of the table: where it is registered, what to append if it is not."""
    state = project_setup_hook_state(root)
    # Registered is not the same as alive: an entry from past days may call a system python
    # without the layer dependencies; refresh is what clears that — it changes only our own and
    # only when the first token differs from the project python.
    python = project_setup_python(root)
    state['stale'] = {file for file, cmd in state['commands'].items()
                      if cmd and _project_setup_command_refresh(cmd, python,
                                                                PROJECT_SETUP_MODULES_DIR)}
    broken = [path for path, note in state['files'].items() if note == 'not JSON']
    checks = []
    if broken:
        checks.append(DoctorCheck(
            name='settings.json parses', group='claude code',
            run=lambda: (False, 'it does not parse: ' + ', '.join(broken)),
            hint='fix the JSON by hand — setup does not touch a broken file'))
    for spec in PROJECT_SETUP_HOOKS:
        checks.append(_project_setup_hook_check(spec, state))
    return checks


def _project_setup_hook_check(spec, state) -> DoctorCheck:
    """One hook: ✅ where it was found, ❌ a required one is missing, ➖ an optional one is missing."""
    def run():
        key = _project_setup_spec_key(spec)
        found = state['where'].get(key, '')
        if found == PROJECT_SETUP_PLUGIN_LABEL:
            return True, 'from the clacoto plugin (enabledPlugins)'
        if found:
            if key in state.get('stale', ()):
                return None, (f'in the {found} settings.json, the interpreter in the command is stale — '
                              'setup --claude-hooks rewrites it')
            return True, f'in the {found} settings.json'
        if spec['required']:
            return False, 'not registered'
        return None, 'not registered (optional)'
    return DoctorCheck(
        name=f'hook: {spec["label"]} ({spec["event"]}{" " + spec["matcher"] if spec["matcher"] else ""})',
        group='claude code', run=run,
        hint='setup --claude-hooks appends it (to the project .claude/settings.local.json; '
             '--claude-hooks=user — to ~/.claude/settings.json)')


def _project_setup_name(root: Path):
    """The effective project name and where it comes from: .env, the environment (a value ≠ the directory), the directory.

    The dispatcher itself writes `CLACOTO_NAME` into the environment before starting, so the
    variable being present says nothing: an explicit name is a value from `.env`/`.env.local` or
    an environment value that differs from the directory name.
    """
    value = project_tools_project(root)
    try:
        from clacoto_tools.config_.config_local import CONFIG_LOCAL_DIR, CONFIG_LOCAL_FILE, config_local_values
        if str(config_local_values(str(root / CONFIG_LOCAL_DIR / CONFIG_LOCAL_FILE))
               .get(PROJECT_TOOLS_NAME_ENV, '')).strip():
            return True, f'"{value}" — from {CONFIG_LOCAL_DIR}/{CONFIG_LOCAL_FILE}'
    except ImportError:  # noqa: BLE001 — without dotenv the app layers answer for the name
        pass
    try:
        from clacoto.project.project_keys import project_keys
        if str(project_keys(str(root)).get(PROJECT_TOOLS_NAME_ENV, '')).strip():
            return True, f'"{value}" — from .env/.env.local'
    except ImportError:
        pass
    if os.environ.get(PROJECT_TOOLS_NAME_ENV, '').strip() and value != root.name:
        return True, f'"{value}" — from the environment'
    return None, f'"{value}" — by the directory name, not set explicitly'


def _project_setup_rerank(with_rerank: bool):
    """The reranking reranker: optional by default, required with `--with-rerank`."""
    try:
        rerank = importlib.import_module('clacoto_tools.ai_.ai_llm_rerank')
    except ImportError as exc:
        if with_rerank:
            return False, f'it does not import after installing: {exc.name}'
        return None, 'not installed — optional; search never calls it'
    try:
        from clacoto_tools.config_.config_ import config_get
        url = str(config_get('LLM_RERANK_API_URL') or '')
    except Exception:  # noqa: BLE001 — without dotenv the address is simply unset
        url = os.environ.get('LLM_RERANK_API_URL', '')
    verdict = rerank.ai_llm_rerank('test', ['text'])    # the module never raises
    if url:
        detail = f'the address {url}: ' + ('answers, reranking is alive' if verdict else
                                          'did not answer — the universal client stays off')
        return True, detail
    return True, ('it imports; the address is unset (LLM_RERANK_API_URL is empty) — '
                  'the universal client is off')


def _project_setup_rerank_install() -> None:
    """Installing the reranker into the current interpreter: the command goes before the run, a venv is required."""
    if sys.prefix == sys.base_prefix:
        print(f'⚠ --with-rerank refused: the interpreter {sys.executable} is system python, '
              'not a venv. Create the project .venv and repeat from it: '
              'python3 -m venv .venv && .clacoto/core/src/clacoto/project/bin/cct_setup --with-rerank',
              file=sys.stderr)
        return
    if PROJECT_SETUP_MODULES_DIR is not None:
        cmd = [sys.executable, '-m', 'pip', 'install', '-r',
               str(PROJECT_SETUP_MODULES_DIR / 'requirements-rerank.txt')]
    else:
        cmd = [sys.executable, '-m', 'pip', 'install', 'clacoto[rerank]']
    print('+', ' '.join(cmd), file=sys.stderr, flush=True)
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        print(f'⚠ pip did not pass (code {done.returncode}): {done.stderr.strip()[-300:]}',
              file=sys.stderr)
        return
    print('  the reranker model (Qwen3-Reranker-0.6B, Q8, ~0.6 GB) downloads once '
          'for llama-server --reranking; the address is LLM_RERANK_API_URL in .env.local',
          file=sys.stderr)
    importlib.invalidate_caches()


# ------------------------------------------------------------------ internals

def _project_setup_requirements_cmd(name: str, extra: str) -> str:
    """The pip command for a layer requirements file: by path in a checkout, by extra in a wheel.

    The requirements files live only in a checkout; a wheel declares the same dependencies
    in its metadata, so the installed layer is fixed by the extra, not by a file path.
    """
    if PROJECT_SETUP_MODULES_DIR is not None:
        return f'{sys.executable} -m pip install -r {PROJECT_SETUP_MODULES_DIR / name}'
    return f'{sys.executable} -m pip install "clacoto[{extra}]"'


def _project_setup_plural(n: int, one: str, few: str, many: str) -> str:
    """A count with the right form of the noun: 1 hit, 2 hits, 5 hits."""
    tail = n % 10
    form = one if tail == 1 and n != 11 else few if 2 <= tail <= 4 and n not in (12, 13, 14) else many
    return f'{n} {form}'


def _project_setup_subclass(module, name: str) -> bool:
    """The module defines a subclass of `name` (by MRO, without importing the base)."""
    return any(isinstance(value, type) and value.__module__ == module.__name__
               and any(getattr(base, '__name__', '') == name for base in value.__mro__[1:])
               for value in vars(module).values())


def _project_setup_instance(module, name: str) -> bool:
    """The module has an instance of class `name` (compared by class name, not isinstance)."""
    return any(not isinstance(value, type) and type(value).__name__ == name
               for value in vars(module).values())


def _project_setup_command_refresh(cmd: str, python: str, modules: Path | None) -> str:
    """This checkout's own hook command with the new interpreter; a foreign one — ''.

    The layout move goes with it: the submodule updated but the command calls the old address
    `harness/claude_/hook/`, `plugin/claude_/hook/` or the flat `claude_/hook/` — if that file is
    gone and the new one (`src/clacoto/hook_/claude_hook/`) is in place, the path is fixed. In foreign
    commands our path is not ours — hands off. Hook names moved with the layout
    (`gate/claude_gate_*` and `gate/claude_hook_gate_*` → `claude_hook_*`): the old name becomes
    the new one, out of the old `gate/` folder — when the old file is already gone and the new one
    is in place.
    `modules` None (a wheel install) — no checkout to refresh against, ''.
    """
    if modules is None or str(modules) not in cmd \
            or ('/claude_/hook/' not in cmd and '/gate/claude_gate_' not in cmd
                and '/gate/claude_hook_gate_' not in cmd
                and PROJECT_SETUP_CORE_DISPATCH_FILE not in cmd):
        return ''
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        return ''
    moved = False
    for i, token in enumerate(tokens):
        better = token.replace('/harness/claude_/hook/', '/src/clacoto/hook_/claude_hook/')
        better = better.replace('/plugin/claude_/hook/', '/src/clacoto/hook_/claude_hook/')
        better = better.replace(f'{modules}/claude_/hook/', f'{modules}/src/clacoto/hook_/claude_hook/')
        better = better.replace('/gate/claude_hook_gate_', '/claude_hook_')
        better = better.replace('/gate/claude_gate_', '/claude_hook_')
        if token != better and not Path(token).exists() and Path(better).exists():
            tokens[i] = better
            moved = True
    if len(tokens) < 2 or (tokens[0] == python and not moved):
        return ''
    tokens[0] = python
    return ' '.join(shlex.quote(token) for token in tokens)


def _project_setup_retired_group_hit(cmd: str) -> bool:
    """Whether a command line is our own call of the retired group dispatcher.

    The line is `python .../claude_hook_dispatch.py <group>`; the group name must be one of the
    three the route knew. Such an entry answers nothing today — its file is a notice — so setup
    removes it where the core dispatcher takes the event: leaving it would only print a line
    about retirement on every call.
    """
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        return False
    return (bool(tokens) and tokens[-1] in PROJECT_SETUP_RETIRED_GROUPS
            and (PROJECT_SETUP_RETIRED_DISPATCH_FILE in cmd
                 or 'claude_/hook/claude_hook_dispatch.py' in cmd))


def _project_setup_older_ours(entry, files) -> bool:
    """Whether an entry is our own debris of the dispatcher era: a check called by file, or the retired group."""
    if not isinstance(entry, dict):
        return False
    cmd = str(entry.get('command', ''))
    # A command that already names the core dispatcher is the registration this walk looks for,
    # not debris; anything else of ours predates it.
    return (bool(cmd) and PROJECT_SETUP_CORE_DISPATCH_FILE not in cmd
            and (any(one in cmd for one in files) or _project_setup_retired_group_hit(cmd)))


def _project_setup_sweep_ours(groups, own) -> int:
    """Our own older entries of one event, dropped from every group of it; how many went away.

    Two kinds of "ours and older": an entry that calls a check of the event by its file — the
    dispatcher runs those itself now — and an entry of the retired group route, which decides
    nothing anymore. A stale entry sits under the matcher its author wrote, rarely the one the
    table names — hence the walk over the whole event, not one group. The lists are emptied in
    place: the caller holds a reference to one of them and appends its new command right after.

    Search: sweep per-file hook entries, retired group dispatcher entry sweep, stale matcher group
    """
    files = [one for one in own if one]
    gone = 0

    for row in groups:
        items = row.get('hooks') if isinstance(row, dict) else None
        if not isinstance(items, list):
            continue
        drop = [at for at, entry in enumerate(items) if _project_setup_older_ours(entry, files)]
        for at in reversed(drop):
            del items[at]
        gone += len(drop)

    return gone


def _project_setup_spec_key(spec) -> str:
    """The key a spec is tracked by: the dispatcher target for the migrated events, the file else."""
    return spec.get('target') or spec['file']


def _project_setup_target_hit(spec, cmd: str) -> bool:
    """Whether a command line is our own dispatcher call of this exact target.

    The registration line is `python .../clacoto_hook.py <target>`; the target is the last word:
    one dispatcher command must not cover events the table does not list under it.
    """
    target = str(spec.get('target') or '')
    if not target or PROJECT_SETUP_CORE_DISPATCH_FILE not in cmd:
        return False
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        return tokens and tokens[-1] in (target, f'"{target}"', f"'{target}'")
    return len(tokens) >= 2 and tokens[-1] == target


def _project_setup_spec_hit(spec, cmd: str) -> bool:
    """One command, one spec: a dispatcher target, or — for a hook outside the table — its file."""
    if spec.get('target'):
        return _project_setup_target_hit(spec, cmd)
    return spec['file'] in cmd


def _project_setup_event_commands(groups) -> list:
    """The hook commands of one event — across every matcher group: registration is sought by event."""
    commands = []
    for group in groups if isinstance(groups, list) else []:
        entries = group.get('hooks', []) if isinstance(group, dict) else []
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, dict) and entry.get('command'):
                commands.append(str(entry['command']))
    return commands


def _project_setup_settings_commands(data) -> list:
    """Every settings hook command in one list — registration is looked for in them."""
    commands = []
    hooks = data.get('hooks') if isinstance(data, dict) else None
    for groups in (hooks or {}).values() if isinstance(hooks, dict) else []:
        commands.extend(_project_setup_event_commands(groups))
    return commands


def _project_setup_settings_merge(owned, base) -> dict:
    """`owned` over `base`: dictionaries merge key by key, anything else replaces the value."""
    merged = dict(base)
    for key, value in owned.items():
        mine = merged.get(key)
        merged[key] = (_project_setup_settings_merge(value, mine)
                       if isinstance(mine, dict) and isinstance(value, dict) else value)
    return merged


if __name__ == '__main__':
    sys.exit(project_setup_main('.'))
