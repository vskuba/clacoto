"""Install a systemd **user** unit from a template: a stable ExecStart, a backup, reload, enable.

Search: install systemd user unit, render unit template ExecStart, daemon-reload enable now,
Documentation: systemd_status
timestamped unit backup, console script beside the interpreter, user service installer.

The mechanics every plugin's server installer needs, in one place: the unit's `ExecStart` is a
console script of the venv the plugin is installed into (beside the interpreter — stable across
plugin updates, never a dev checkout and never a versioned plugin cache path), the template's
`@EXEC_START@` token is filled with it, a differing previous unit is backed up with a timestamp
before the rewrite, and `systemctl --user daemon-reload` + `enable --now <service>` bring it up.
The caller owns the template text, the unit file name and the service name; this module owns the
copy/backup/reload/enable discipline and the dry-run that writes nothing and runs nothing.

The runner is injectable (tests mock systemctl); the default runs the command and captures its
output. `now` is injectable so the backup stamp is deterministic in tests.
"""
import os
import shutil
import subprocess
import time
from pathlib import Path

# The one token a unit template carries: the rendered ExecStart command replaces it.
SYSTEMD_UNIT_EXEC_TOKEN = '@EXEC_START@'


def systemd_unit_exec_start(python: str, script: str) -> str:
    """The console script `script` beside the interpreter `python`; '' when it is not there.

    Search: console script beside interpreter, stable ExecStart of a venv, unit exec start.

    The stable path a user unit runs: the script pip installs into the venv's `bin/`, next to
    `python`. A caller without the script falls back to its own `python -m <module>` — that
    fallback is the caller's, this helper only answers "is the script installed beside it".

    ⚠ The path is made absolute but its symlinks are NOT resolved: a real venv's `bin/python`
    is a symlink to the system interpreter, and resolving it would leave the venv — the script
    beside the symlink disappears, the answer is '', and the unit silently runs the caller's
    `-m` fallback instead of the console script.
    """
    candidate = Path(os.path.abspath(python)).parent / script
    return str(candidate) if candidate.is_file() else ''


def systemd_unit_render(template: str, exec_start: str) -> str:
    """Fill the `@EXEC_START@` token of a unit template with the ExecStart command.

    Search: render unit template, fill ExecStart token, unit template substitution.
    """
    return template.replace(SYSTEMD_UNIT_EXEC_TOKEN, exec_start)


def systemd_unit_backup(path: Path, now=None) -> Path:
    """Copy `path` to a timestamped `.bak.<stamp>` sibling and return the backup path.

    Search: timestamped backup of a file, bak stamp copy, backup before rewrite.

    The stamp is local time (`%Y%m%d-%H%M%S`); `now` (epoch seconds) pins it for tests.
    """
    stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(time.time() if now is None else now))
    backup = path.with_name(f'{path.name}.bak.{stamp}')
    shutil.copy2(path, backup)
    return backup


def systemd_unit_install(unit_path: Path, text: str, service: str, *, dry_run: bool = False,
                         now=None, runner=None, skip_unchanged: bool = False,
                         enable: bool = True) -> dict:
    """Write a user unit, back up a differing previous one, reload and enable it; returns a report.

    Search: install user unit, write systemd unit file, daemon-reload enable now service,
    dry run unit install.

    Args:
        unit_path: the unit file, e.g. `~/.config/systemd/user/<service>`.
        text: the rendered unit content (the caller filled the template).
        service: the unit/service name for `enable --now`.
        dry_run: announce the writes and the systemctl commands, write nothing, run nothing.
        now: epoch seconds for the backup stamp (tests).
        runner: `runner(argv, **kwargs)` instead of `subprocess.run` (tests mock systemctl).
        skip_unchanged: an identical previous unit is left alone — no write, no backup, the
            action says 'unchanged' (systemctl still runs: the service must be enabled).
            False — the unit is rewritten every call, as this function always did.
        enable: run `enable --now <service>` after `daemon-reload`; False — only the reload,
            for a service unit a timer enables (or a unit installed beside its timer).

    Returns:
        dict: `{action, dest, backup, commands}` — `action` is 'written', 'would write'
        (dry-run) or 'unchanged' (`skip_unchanged` on an identical file), `dest` the unit
        path, `backup` the timestamped copy of a differing previous unit (else None),
        `commands` the systemctl lines (printed by the caller, run here unless dry).

    ⚠ An identical previous unit is left byte-identical and makes no backup (idempotent re-run).
    """
    run = runner or _systemd_unit_runner
    commands = ['systemctl --user daemon-reload']
    if enable:
        commands.append(f'systemctl --user enable --now {service}')
    dest = Path(unit_path)
    differs = dest.is_file() and dest.read_text(encoding='utf-8') != text
    unchanged = skip_unchanged and dest.is_file() and not differs
    if dry_run:
        return {'action': 'unchanged' if unchanged else 'would write',
                'dest': str(dest), 'backup': None, 'commands': commands}
    backup = None
    if differs:
        backup = systemd_unit_backup(dest, now)
    if not unchanged:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding='utf-8')
    run(['systemctl', '--user', 'daemon-reload'])
    if enable:
        run(['systemctl', '--user', 'enable', '--now', service])
    return {'action': 'unchanged' if unchanged else 'written', 'dest': str(dest),
            'backup': str(backup) if backup else None, 'commands': commands}


def _systemd_unit_runner(args, **kwargs):
    """The default systemctl runner: run the command, capture its output, never raise on rc."""
    return subprocess.run(args, capture_output=True, text=True, check=False, **kwargs)
