"""
The plugin's SessionStart: one hint into the session context, without a single extra second.

Search: session start hook hint, quick context message at session start, session start without slowing the session

The hook must fit into a second — it stands at the beginning of every session on any machine.
Parsing stdin and finding the project marks is the cheap part. The first venv build (a brand-new
machine with no venv yet) stays in the background, in a separate process; an existing venv whose
stamp is behind this plugin version is the one synchronous expense, and it runs before this hook
returns so no hook or consumer sees the old venv.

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
* **the data-directory venv is not fresh for this plugin version** — when the venv exists it is
  synced synchronously to the pinned runtime deps before this hook returns (and before any other
  hook or consumer uses it): the stamp is `<manifest version>@<sha256 of requirements-pinned.txt>`,
  so every plugin update re-syncs even with an unchanged pinned file. The sync verifies
  `import clacoto_tools` and the alias `clacoto.text_`; a failure leaves one line with the exact
  fix hint. A brand-new machine has no venv yet, so the first build stays in the background (the
  log is in the data directory, a lock file keeps simultaneous sessions to one build).

⚠ The `CLAUDE.md` of the Claude Code plugin is not loaded — this is the channel of short instructions
together with the skills `/clacoto:find`, `/clacoto:setup`, `/clacoto:tool-new`.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from claude_plugin.claude_plugin_launcher import (CLAUDE_PLUGIN_ROOT,
                                                   claude_plugin_launcher_data_dir,
                                                   claude_plugin_launcher_everywhere,
                                                   claude_plugin_launcher_project)
from claude_plugin.claude_plugin_venv import (CLAUDE_PLUGIN_VENV_PROBE,
                                              claude_plugin_venv_ensure,
                                              claude_plugin_venv_install_command,
                                              claude_plugin_venv_probe_env,
                                              claude_plugin_venv_requirements_hash,
                                              claude_plugin_venv_stamp,
                                              claude_plugin_venv_stamp_read)

# The tools-section marker in CLAUDE.md — the same one as `project_tools` (checked by
# substring, so as not to pull the heavy module for one constant).
CLAUDE_PLUGIN_SESSION_CLAUDE_MARK = 'clacoto:begin'

# The age of the lock file after which the build is considered abandoned (the session died midway).
CLAUDE_PLUGIN_SESSION_LOCK_STALE = 4 * 3600

# The file in the data directory: the sha256 of the requirements under which the venv was installed. Mismatch —
# background reinstall (the venv is reused, pip delivers what is missing).
CLAUDE_PLUGIN_SESSION_HASH_FILE = 'venv-requirements.sha256'

# The pinned requirements the plugin venv is built from: the committed `uv export` of the lock
# (docs/guide/ecosystem.md, pinned dependencies). Every rebuild installs the SAME versions — the lock
# is the source, this export is what pip/uv reads. The unpinned floors remain only as a fallback
# for an older plugin cache that carries no export yet.
CLAUDE_PLUGIN_SESSION_PINNED = 'requirements-pinned.txt'
CLAUDE_PLUGIN_SESSION_REQUIREMENTS = ('requirements-tools.txt', 'requirements-doc.txt')

# Reminder for projects without Clacoto: short and to the point.
CLAUDE_PLUGIN_SESSION_REMINDER = (
    'clacoto plugin: this project is not connected to the shared layer — the checkpoints are silent here.\n'
    'Quick from any directory: `cct find "<what you need>"` — search over the layer, `cct list` — the list.\n'
    'Connect the layer to the project — `/clacoto:setup` (git submodule + `cct`).')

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
        payload: the hook stdin — JSON with `cwd` and `source`.

    Returns:
        int: always 0; own breakages — quiet, the session is not to blame.
    """
    try:
        data = json.loads(payload.decode('utf-8', errors='replace') or '{}')
        lines = claude_plugin_session_say(str(data.get('cwd') or '') or None)
        if lines:
            print(json.dumps({'hookSpecificOutput': {'hookEventName': 'SessionStart',
                                                     'additionalContext': lines}},
                             ensure_ascii=False))
    except Exception:                                   # noqa: BLE001 — silently and 0
        pass
    return 0


def claude_plugin_session_say(cwd=None) -> str:
    """What to say at the start of the session: '' — stay silent (including "everything is already said in CLAUDE.md").

    Search: what to say at session start, session start hint variant by project, silent when CLAUDE.md already has the section

    Args:
        cwd: the session directory from the hook input.

    Returns:
        str: the `additionalContext` text (empty — nothing to print).
    """
    # The data-directory venv is built in any session — the hooks and `cct` take it from any project.
    venv_line = _ensure_venv()
    root = claude_plugin_launcher_project(cwd)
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

def _has_claude_section(root: Path) -> bool:
    """Whether CLAUDE.md has the layer tools section (then nothing to repeat)."""
    try:
        return CLAUDE_PLUGIN_SESSION_CLAUDE_MARK in (root / 'CLAUDE.md').read_text(
            encoding='utf-8', errors='replace')
    except OSError:
        return False


def _ensure_venv() -> str:
    """Sync the existing plugin venv to this plugin version before use; first build stays background.

    The stamp is `<manifest version>@<sha256 of requirements-pinned.txt>`: a plugin update moves
    it, and an existing venv is synced synchronously right here — before any hook or consumer of
    this session uses it — with the import probe (`import clacoto_tools`, `clacoto.text_`). The
    first build (no venv yet) stays in the background so a session start stays fast; its lock
    file keeps simultaneous sessions to one build.
    """
    data = claude_plugin_launcher_data_dir()
    try:
        data.mkdir(parents=True, exist_ok=True)
    except OSError:
        return ''
    want = _venv_stamp()
    if not want:
        return ''
    venv_python = data / 'venv' / 'bin' / 'python'
    if (data / 'venv').is_dir():
        report = claude_plugin_venv_ensure(CLAUDE_PLUGIN_ROOT, data, create_missing=True,
                                           probe_current=True)
        return str(report.get('line') or '')
    lock = data / 'venv-install.lock'
    log = data / 'venv-install.log'
    if not _acquire_lock(lock):
        return f'clacoto layer: the environment is already being built in the background — {log}.'
    install = _venv_install_command(data)
    probe_cmd = (f'{shlex.quote(str(venv_python))} -c '
                 f'{shlex.quote(CLAUDE_PLUGIN_VENV_PROBE)}')
    script = (f'trap "rm -f {shlex.quote(str(lock))}" EXIT; '
              f'{shlex.quote(sys.executable)} -m venv {shlex.quote(str(data / "venv"))} && '
              f'{install} && {probe_cmd} && '
              f"printf %s {shlex.quote(want)} > "
              f"{shlex.quote(str(data / CLAUDE_PLUGIN_SESSION_HASH_FILE))}")
    with open(log, 'ab') as log_file:
        subprocess.Popen(['/bin/sh', '-c', script], stdout=log_file, stderr=log_file,
                         stdin=subprocess.DEVNULL, start_new_session=True,
                         env={**claude_plugin_venv_probe_env(CLAUDE_PLUGIN_ROOT),
                              'HOME': str(Path.home())})
    return (f'clacoto layer: the venv with dependencies is being built in the background in {data}/venv '
            f'(log {log.name}, ~a minute); until then `cct find` works on bare python3.')


def _venv_install_command(data: Path) -> str:
    """The shell fragment that installs the venv's dependencies FROM the pinned lock export.

    Search: install plugin venv from pinned requirements, uv pip install pinned export.
    """
    return claude_plugin_venv_install_command(data, CLAUDE_PLUGIN_ROOT, which=shutil.which)


def _venv_requirements_hash() -> str:
    """The sha256 of the pinned export (the lock's install face); empty — nothing to read."""
    return claude_plugin_venv_requirements_hash(CLAUDE_PLUGIN_ROOT)


def _venv_stamp() -> str:
    """The freshness stamp: manifest version plus the pinned export hash."""
    return claude_plugin_venv_stamp(CLAUDE_PLUGIN_ROOT)


def _venv_hash_stored(data: Path) -> str:
    """Which version/requirements stamp is stored next to the venv (empty — not stored or not readable)."""
    return claude_plugin_venv_stamp_read(data)


def _acquire_lock(lock: Path) -> bool:
    """Take the build lock file: O_EXCL, with cleaning up of the abandoned build."""
    try:
        if lock.exists() and time.time() - lock.stat().st_mtime > CLAUDE_PLUGIN_SESSION_LOCK_STALE:
            lock.unlink(missing_ok=True)
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except OSError:
        return False
