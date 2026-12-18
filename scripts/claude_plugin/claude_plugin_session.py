"""
The plugin's SessionStart: one hint into the session context, without a single extra second.

Search: session start hook hint, quick context message at session start, session start without slowing the session

The hook must fit into a second — it stands at the beginning of every session on any machine.
So there are exactly two expenses here: parse stdin and find the project marks; everything
expensive — in the background, in a separate process.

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
* **the data-directory venv is not fresh yet** (the requirements hash did not match or is not stored) —
  one line saying the environment is being built in the background into the plugin's data directory (the log is there too),
  with a pointer to the log; reinstall — only when the requirements hash changes, the venv
  is reused. The build runs as a separate process with a lock file: there are many simultaneous
  sessions, the venv must be built once.

⚠ The `CLAUDE.md` of the Claude Code plugin is not loaded — this is the channel of short instructions
together with the skills `/clacoto:find`, `/clacoto:setup`, `/clacoto:tool-new`.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from claude_plugin.claude_plugin_launcher import (CLAUDE_PLUGIN_ROOT,
                                                   claude_plugin_launcher_data_dir,
                                                   claude_plugin_launcher_everywhere,
                                                   claude_plugin_launcher_project)

# The tools-section marker in CLAUDE.md — the same one as `project_tools` (checked by
# substring, so as not to pull the heavy module for one constant).
CLAUDE_PLUGIN_SESSION_CLAUDE_MARK = 'clacoto:begin'

# The age of the lock file after which the build is considered abandoned (the session died midway).
CLAUDE_PLUGIN_SESSION_LOCK_STALE = 4 * 3600

# The file in the data directory: the sha256 of the requirements under which the venv was installed. Mismatch —
# background reinstall (the venv is reused, pip delivers what is missing).
CLAUDE_PLUGIN_SESSION_HASH_FILE = 'venv-requirements.sha256'

# The pinned requirements the plugin venv is built from: the committed `uv export` of the lock
# (docs/ecosystem.md, pinned dependencies). Every rebuild installs the SAME versions — the lock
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
    """A line about the background venv build (or ''), if the build is due to start.

    The data-directory venv is always built:requirements are installed under its hash, the hash lies
    nearby — matched, the venv is fresh and we stay silent; mismatched (the requirements changed) — background
    reinstall, the venv is reused. The build — one process per machine: a lock file
    in the data directory, an abandoned one older than `..._LOCK_STALE` — an abandoned build.
    """
    data = claude_plugin_launcher_data_dir()
    try:
        data.mkdir(parents=True, exist_ok=True)
    except OSError:
        return ''
    want = _venv_requirements_hash()
    if want and _venv_hash_stored(data) == want:
        return ''                                    # the venv is fresh — no line needed
    lock = data / 'venv-install.lock'
    log = data / 'venv-install.log'
    if not _acquire_lock(lock):
        return f'clacoto layer: the environment is already being built in the background — {log}.'
    install = _venv_install_command(data)
    script = (f'trap "rm -f {lock}" EXIT; {sys.executable} -m venv {data}/venv && '
              f'{install} && '
              f"printf %s '{want}' > {data}/{CLAUDE_PLUGIN_SESSION_HASH_FILE}")
    with open(log, 'ab') as log_file:
        subprocess.Popen(['/bin/sh', '-c', script], stdout=log_file, stderr=log_file,
                         stdin=subprocess.DEVNULL, start_new_session=True,
                         env={**os.environ, 'HOME': str(Path.home())})
    return (f'clacoto layer: the venv with dependencies is being built in the background in {data}/venv '
            f'(log {log.name}, ~a minute); until then `cct find` works on bare python3.')


def _venv_install_command(data: Path) -> str:
    """The shell fragment that installs the venv's dependencies FROM the pinned lock export.

    Search: install plugin venv from pinned requirements, uv pip install pinned export.

    The committed `requirements-pinned.txt` (the `uv export` of the lock) is the source: every
    rebuild installs the same versions. `uv pip install --python …` is preferred when uv is on
    PATH (fast, and it works without pip in the venv); otherwise the venv's own pip reads the same
    pinned file. An older plugin cache with no export falls back to the unpinned floors so the
    venv still builds — the pin arrives with the next plugin update.
    """
    venv_python = f'{data}/venv/bin/python'
    pinned = CLAUDE_PLUGIN_ROOT / CLAUDE_PLUGIN_SESSION_PINNED
    if pinned.is_file():
        if shutil.which('uv'):
            return f'uv pip install --python {venv_python} -q -r {pinned}'
        return f'{venv_python} -m pip install -q -r {pinned}'
    floors = CLAUDE_PLUGIN_ROOT / CLAUDE_PLUGIN_SESSION_REQUIREMENTS[0]
    return f'{venv_python} -m pip install -q -r {floors}'


def _venv_requirements_hash() -> str:
    """The sha256 of the pinned export (the lock's install face); empty — nothing to read.

    The pinned `requirements-pinned.txt` is what the venv installs, so its hash is the freshness
    stamp: a regenerated lock changes the export, the hash moves, the venv rebuilds. An older
    cache without the export falls back to the hash of the unpinned floors (the former stamp).
    """
    pinned = CLAUDE_PLUGIN_ROOT / CLAUDE_PLUGIN_SESSION_PINNED
    try:
        return hashlib.sha256(pinned.read_bytes()).hexdigest()
    except OSError:
        pass
    parts = []
    for name in CLAUDE_PLUGIN_SESSION_REQUIREMENTS:
        try:
            parts.append((CLAUDE_PLUGIN_ROOT / name).read_bytes())
        except OSError:
            continue
    return hashlib.sha256(b'\n'.join(parts)).hexdigest() if parts else ''


def _venv_hash_stored(data: Path) -> str:
    """Which requirements hash is stored next to the venv (empty — not stored or not readable)."""
    try:
        return (data / CLAUDE_PLUGIN_SESSION_HASH_FILE).read_text(encoding='utf-8').strip()
    except OSError:
        return ''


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
