"""The public **unit-install seam**: an idempotent user-unit installer plugins call directly.

Search: public unit install seam, idempotent systemd user unit install, install systemd service unit backup on change, install a service without rewriting it
Documentation: systemd_status

A plugin's installer used to keep these mechanics itself — read the unit, compare, back up a
differing previous file with a timestamp, write, `daemon-reload`, `enable --now`, and the same
once more for the dry-run that must not touch anything. This module is that discipline
promoted: the unit templates, file names and paths stay the caller's parameters, the seam owns
the compare/backup/write/run order. It is `systemd_unit_install` with `skip_unchanged` on:
an identical unit is left byte-identical — no write, no backup — yet systemctl still runs,
because the service has to be enabled whether or not the file moved. The module is named for
the object it installs — a service — §1 rule 4 keeps the action off a new file's name.
"""
from pathlib import Path

from clacoto_tools.systemd_.systemd_unit import systemd_unit_install


def systemd_service_install(dest, text: str, service: str, *, dry_run: bool = False, now=None,
                            runner=None) -> dict:
    """Install a user service unit idempotently: back up only on change, dry-run touches nothing.

    Search: idempotent user unit install, install service unit backup only on change, daemon-reload enable now seam, dry run install unit

    Args:
        dest: the unit file path, e.g. `~/.config/systemd/user/<service>.service`.
        text: the rendered unit content — the caller owns the template and filled it.
        service: the unit/service name for `systemctl --user enable --now`.
        dry_run: announce, write nothing, run nothing; an identical unit is announced
            'unchanged', a new or differing one — 'would write'.
        now: epoch seconds pinning the backup stamp (tests).
        runner: `runner(argv, **kwargs)` instead of `subprocess.run` (tests mock systemctl).

    Returns:
        dict: the `systemd_unit_install` report — `{action, dest, backup, commands}` with
        `action` one of 'written', 'unchanged', 'would write'.
    """
    return systemd_unit_install(Path(dest), text, service, dry_run=dry_run, now=now,
                                runner=runner, skip_unchanged=True)
