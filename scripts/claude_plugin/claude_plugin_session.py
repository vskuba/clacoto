"""
The plugin's SessionStart: one hint into the session context, without a single extra second.

Search: session start hook hint, quick context message at session start, session start without slowing the session
Documentation: claude_plugin_runtime

The hook must fit into a second — it stands at the beginning of every session on any machine.
Parsing stdin and finding the project marks is the cheap part. A working plugin venv serves the
session at once, even when its stamp is for another version or digest; the line then names the
update command. Only a machine without any working venv starts the background build of the
versioned `venvs/<stamp>` — the first install; the hook never waits and never builds itself.

What goes into `additionalContext`:

* **a project without Clacoto** (no `.clacoto/`, `project_ai/`, `clacoto/`, `py_modules/`) —
  two or three lines reminding that the plugin is silent here, while `cct find` is available anyway;
  the checkpoints in such projects are not written and do not fire (`claude_plugin_hook`), so
  a plugin install into the user scope does not suddenly start blocking code writes
  everywhere;
* **a Clacoto project** — 5–8 lines: where to search (`cct find`), where the project and
  universal tools live and where to commit them (the plugin copy is a read-only cache).
  If `CLAUDE.md` already has the `clacoto:begin` section (laid out by `cct_setup`),
  there is nothing to repeat — the block is skipped;
* **the data-directory venv is behind this plugin version** — the working venv stays in use and
  one quiet line names the update command; the stamp is `<manifest version>@<sha256 of
  requirements-pinned.txt>`, so every plugin update is named. An explicit update installs
  `venvs/<stamp>`, carries the user's own distributions over, verifies the imports and switches
  `venvs/current` atomically; a failure leaves the old venv active with one clear line. A
  brand-new machine has no venv yet, so the first build starts in the background (the log is in
  the data directory, a flock keeps simultaneous sessions to one build).

⚠ The `CLAUDE.md` of the Claude Code plugin is not loaded — this is the channel of short instructions
together with the skills `/clacoto:find`, `/clacoto:setup`, `/clacoto:tool-new`.
"""
import json
import shlex
import shutil
from pathlib import Path

from claude_plugin.claude_plugin_launcher import (CLAUDE_PLUGIN_LAUNCHER_MARKS,
                                                   CLAUDE_PLUGIN_ROOT,
                                                   claude_plugin_launcher_data_dir,
                                                   claude_plugin_launcher_everywhere,
                                                   claude_plugin_launcher_project)
from claude_plugin.claude_plugin_venv import (claude_plugin_venv_ensure,
                                              claude_plugin_venv_command_install,
                                              claude_plugin_venv_refresh_start,
                                              claude_plugin_venv_requirements_hash,
                                              claude_plugin_venv_stamp,
                                              claude_plugin_venv_stamp_read)

# The tools-section marker in CLAUDE.md — the same one as `project_tools` (checked by
# substring, so as not to pull the heavy module for one constant).
CLAUDE_PLUGIN_SESSION_CLAUDE_MARK = 'clacoto:begin'

# The legacy mirror in the data directory: the sha256 of the requirements under which the
# versioned venv was installed (kept for the old layout's tools and for the shell fast path).
CLAUDE_PLUGIN_SESSION_HASH_FILE = 'venv-requirements.sha256'

# The pinned requirements the plugin venv is built from: the committed `uv export` of the lock
# (docs/rule/ecosystem.md, pinned dependencies). Every rebuild installs the SAME versions — the lock
# is the source, this export is what pip/uv reads. The unpinned floors remain only as a fallback
# for an older plugin cache that carries no export yet.
CLAUDE_PLUGIN_SESSION_PINNED = 'requirements-pinned.txt'
CLAUDE_PLUGIN_SESSION_REQUIREMENTS = ('requirements-tools.txt', 'requirements-doc.txt')

# Reminder for projects without Clacoto: short and to the point.
CLAUDE_PLUGIN_SESSION_REMINDER = (
    'clacoto plugin: this project is not connected to the shared layer — the checkpoints are silent here.\n'
    'Quick from any directory: `cct find "<what you need>"` — search over the layer, `cct list` — the list.')

# The block for Clacoto projects (when CLAUDE.md has no section of its own).
CLAUDE_PLUGIN_SESSION_CONTEXT = (
    'clacoto plugin — the shared tools layer; the order is the same as in the layer\'s CLAUDE.md:\n'
    '1. Before editing code and instead of new helpers: `cct find "<what you need>"` (in the project '
    '— `cct find`, if it is there); `cct list` — the whole list.\n'
    '2. Project tools — `.clacoto/tools/<topic>_/`, universal — the submodule '
    '`.clacoto/core/` '
    '(the installed plugin — its read-only cache: edits only in the git copy of the layer).\n'
    '3. New tool — `/clacoto:tool-new`, spread the layer into the project — `/clacoto:setup`.')


def claude_plugin_session_run(payload: bytes) -> int:
    """One SessionStart call: print the additionalContext, launch the venv build.

    Search: one SessionStart call print context, build the session start additional context payload, launch venv build on session start

    Args:
        payload: the hook stdin — JSON with `cwd`, `source` and optional `agent_id`/`agent_type`.

    Returns:
        int: always 0; own breakages — quiet, the session is not to blame.
    """
    try:
        data = json.loads(payload.decode('utf-8', errors='replace') or '{}')
        lines = claude_plugin_session_say(str(data.get('cwd') or '') or None, data)
        if lines:
            print(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart',
                                                     'additionalContext': lines}},
                             ensure_ascii=False))
    except Exception:                                   # noqa: BLE001 — silently and 0
        pass
    return 0


def claude_plugin_session_say(cwd=None, payload=None) -> str:
    """What to say at the start of the session: '' — stay silent (including "everything is already said in CLAUDE.md").

    Search: what to say at session start, session start hint variant by project, silent when CLAUDE.md already has the section

    Args:
        cwd: the session directory from the hook input.
        payload: the parsed hook input; `agent_id`/`agent_type` mark a subagent session.

    Returns:
        str: the `additionalContext` text (empty — nothing to print).
    """
    registry_data = _registry_data()
    venv_line = _ensure_venv()
    offer = _offer_text(cwd, payload, registry_data)
    if offer:
        return '\n'.join(part for part in (offer, venv_line) if part)
    _register_project(cwd, registry_data)   # an installed project registers itself, silently
    root = _launcher_project(cwd, registry_data)
    if root is None:
        if claude_plugin_launcher_everywhere():       # the checkpoints are on everywhere
            reminder = CLAUDE_PLUGIN_SESSION_REMINDER.replace(
                'the checkpoints are silent here', 'but the checkpoints work here too')
        else:
            reminder = CLAUDE_PLUGIN_SESSION_REMINDER
        return '\n'.join(part for part in (reminder, venv_line) if part)
    parts = []
    if not _has_claude_section(root):
        parts.append(CLAUDE_PLUGIN_SESSION_CONTEXT)
    if venv_line:
        parts.append(venv_line)
    return '\n'.join(parts)


# ------------------------------------------------------------------ internals

def _launcher_project(cwd, registry_data):
    """The project root for the hook; a known main checkout answers without the launcher's git call."""
    if cwd:
        try:
            real = str(Path(cwd).resolve())
        except (OSError, RuntimeError):
            real = ''
        if registry_data and (real in registry_data['projects']
                              or real in registry_data['declined']):
            here = Path(real)
            if any((here / mark).is_dir() for mark in CLAUDE_PLUGIN_LAUNCHER_MARKS):
                return here
            return None
    return claude_plugin_launcher_project(cwd)


def _registry_data():
    """One read of the machine registry for the whole SessionStart call; None when it is unavailable."""
    try:
        from clacoto.project.project_registry import project_registry_read
        return project_registry_read()
    except Exception:                       # noqa: BLE001 — the session is not broken
        return None


def _offer_text(cwd, payload, registry_data) -> str:
    """The once-only offer for a repository without Clacoto; '' when it is not offered.

    Search: offer clacoto once, ask connect clacoto to this project, session start offer.

    A subagent or teammate payload is never offered. The registry read is shared with
    the rest of the hook: a registered or declined root answers without a git call.
    """
    if _session_is_subagent(payload):
        return ''
    try:
        from clacoto.project.project import project_entry_shown
        from clacoto.project.project_registry import project_registry_offer
        main = project_registry_offer(cwd, data=registry_data)
    except Exception:                       # noqa: BLE001 — the session is not broken
        return ''
    if not main:
        return ''
    command = project_entry_shown()
    where = shlex.quote(str(main))
    return (
        'This repository has no Clacoto. Ask the person once: '
        '"Connect Clacoto to this project?"\n'
        f'- Yes: run `cd {where} && {command} init` in the main checkout and say '
        'which files were made.\n'
        f'- No: run `cd {where} && {command} projects decline`.\n'
        f'Do not run `{command} init` without the person\'s yes.'
    )


def _session_is_subagent(payload) -> bool:
    """Whether the session is a subagent, a teammate or a card of the task board: nobody to ask there.

    Search: subagent session hook, agent_id payload, skip offer in subagent.

    The common input fields `agent_id` and `agent_type` identify a subagent; a card is known by
    the marks the journal knows it by (its session id, its worktree, its shell).
    """
    payload = payload if isinstance(payload, dict) else {}
    if str(payload.get('agent_id') or '').strip() or str(payload.get('agent_type') or '').strip():
        return True
    from clacoto.clacoto.clacoto_journal import (_clacoto_journal_synthetic_origin_env,
                                                 clacoto_journal_synthetic_origin)
    known = clacoto_journal_synthetic_origin(str(payload.get('session_id') or ''), str(payload.get('cwd') or ''))
    return known.startswith('dsh') or _clacoto_journal_synthetic_origin_env() == 'dsh-subagent'


def _register_project(cwd, data=None) -> None:
    """Register an installed project that is not in the registry yet — silently, failure-soft.

    Search: session start register installed project, hook registers project silently.

    The common case is one read of the registry file (already registered — no git
    call); a first session in an installed project registers it. A repository
    without Clacoto does nothing: running init there creates files, so the caller
    that would run init is `cct init` itself, or a first-session hint.
    """
    if not cwd:
        return
    try:
        from clacoto.project.project_registry import project_registry_session_start
        project_registry_session_start(str(cwd), data=data)
    except Exception:                       # noqa: BLE001 — the session is not broken
        pass


def _has_claude_section(root: Path) -> bool:
    """Whether CLAUDE.md has the layer tools section (then nothing to repeat)."""
    try:
        return CLAUDE_PLUGIN_SESSION_CLAUDE_MARK in (root / 'CLAUDE.md').read_text(
            encoding='utf-8', errors='replace')
    except OSError:
        return False


def _ensure_venv() -> str:
    """The SessionStart venv check: a working venv is used at once, the first build stays background.

    The stamp is `<manifest version>@<sha256 of requirements-pinned.txt>`. A working venv serves
    the session right away even when its stamp is newer, older or different — the line then names
    the update command. A background build starts only for a first install: no working venv at
    all. A checkout that is not the installed plugin never writes the data directory; its line
    names the update command instead.
    """
    data = claude_plugin_launcher_data_dir()
    want = _venv_stamp()
    if not want:
        return ''
    report = claude_plugin_venv_ensure(CLAUDE_PLUGIN_ROOT, data)
    if report.get('action') != 'absent':
        return str(report.get('line') or '')
    log = data / 'venv-install.log'
    if not claude_plugin_venv_refresh_start(CLAUDE_PLUGIN_ROOT, data):
        return f'clacoto layer: the environment is already being built in the background — {log}.'
    return (f'clacoto layer: the venv with dependencies is being built in the background in '
            f'{data}/venvs (log {log.name}, ~a minute); until then `cct find` works on bare python3.')


def _venv_install_command(data: Path) -> str:
    """The shell fragment that installs the venv's dependencies FROM the pinned lock export.

    Search: install plugin venv from pinned requirements, uv pip install pinned export.
    """
    return claude_plugin_venv_command_install(data, CLAUDE_PLUGIN_ROOT, which=shutil.which)


def _venv_requirements_hash() -> str:
    """The sha256 of the pinned export (the lock's install face); empty — nothing to read."""
    return claude_plugin_venv_requirements_hash(CLAUDE_PLUGIN_ROOT)


def _venv_stamp() -> str:
    """The freshness stamp: manifest version plus the pinned export hash."""
    return claude_plugin_venv_stamp(CLAUDE_PLUGIN_ROOT)


def _venv_hash_stored(data: Path) -> str:
    """Which version/requirements stamp is stored next to the venv (empty — not stored or not readable)."""
    return claude_plugin_venv_stamp_read(data)
