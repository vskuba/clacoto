"""Tail of a systemd unit's journal: the last log lines, locally and on the farm.

Search: tail of a systemd unit journal, last log lines of a service, why a service died journalctl, journal from a host over ssh
Documentation: systemd_status

Looking at why a service died is always the same: `journalctl -u ... -n 50`
and eyeballs. The agent has no eyeballs: journalctl output is a sheet with
timestamps a hundred lines long, while what is needed is the tail, preferably
filtered and preferably from that same example.net. An explicit trap of routine
inspection: `journalctl -f` never terminates, and a process called from a tool
would hang until the ceiling.

Journal access is not a birthright: without the `adm` group foreign units are
not readable, and this must be visible in the answer as a word, not an empty
list — emptiness reads as "the log is clean".

The question is not always by unit: a foreign daemon's unit name can be
anything, or even started by hand — but the number of the process listening on
a port is always visible. So the selection is narrowed by either `unit`, or
`pid` (journald's `_PID` field), or both at once.
"""

# Default tail — like `tail`: a lot for the eye, little for the context window.
SYSTEMD_JOURNAL_LINES = 50

# The ceiling is short: the journal is read from disk, there is nowhere to hang;
# a long ceiling would only mean the farm is asleep.
SYSTEMD_JOURNAL_TIMEOUT = 90.0

# How many lines we pull when filtering: the journal may have been clean all
# along and the tail after the filter empty; we take a margin and cut on our side.
SYSTEMD_JOURNAL_SCAN = 5000


def systemd_journal_tail(unit: str = '', *, pid: int = 0,
                         lines: int = SYSTEMD_JOURNAL_LINES,
                         since: str = '', grep: str = '', host: str = '',
                         user: bool = False,
                         timeout: float = SYSTEMD_JOURNAL_TIMEOUT) -> dict:
    """Fetch the last journal lines — own ones or from a farm host.

    Search: logs after a rollout; what the logs say after a rollout; error
    count in the log over the last hour; read a unit's journal; journalctl tail;
    systemd service logs.

    Args:
        unit: unit name, an instance — with the at sign (`app@home.service`).
        pid: process number (journald's `_PID`) — when there is no unit name. A
            foreign daemon's unit is called anything, or even started by hand,
            but the number of the process listening on a port is always visible.
            Together with `unit` the filters combine: this process's lines inside
            the unit.
        lines: how many last lines; with `grep` — after the filter.
        since: the `--since` cutoff as journalctl understands it (`'1 hour ago'`,
            `'2026-02-19 14:00'`); empty — no cutoff.
        grep: substring, keep only lines containing it (filter on our side,
            case-insensitive).
        host: a target in `ssh_x` format; empty — own machine.
        user: the user manager (`--user`).
        timeout: ceiling in seconds; exhausted — `code` = -1.

    Returns:
        {'code': rc, 'lines': [str], 'error': str}; empty `lines` with `code` = 0
        means truly empty; with a non-empty `error` — access denied (no `adm`
        group), the unit was silent, or whose journal is needed was not stated.

    ⚠ No `-f`: a journal-following process does not terminate on its own, and
    called from a tool it would hang until the timeout, holding the channel.

    ⚠ The kernel hands out process numbers in a circle while the journal remembers
    them all: a selection by `pid` without `since` may bring lines from a foreign
    life of the same number.
    """
    if not unit and not pid:
        return {'code': -1, 'lines': [], 'error': 'whose journal is not stated: neither unit nor pid'}
    scope = '--user ' if user else ''
    taken = SYSTEMD_JOURNAL_SCAN if grep else max(1, lines)
    target = _target(unit, pid)
    parts = [f'journalctl {scope}-q {" ".join(target)} -n {taken} --no-pager -a']
    if since:
        parts.append(f'--since {_quote(since)}')
    if host:
        from clacoto_tools.ssh_.ssh_x import ssh_x
        raw = ssh_x(host, ' '.join(parts), timeout=timeout)
    else:
        raw = _local(scope, target, taken, since, timeout)
    kept = [line for line in (raw['output'] or '').splitlines()
            if not grep or grep.lower() in line.lower()]
    return {'code': raw['code'], 'lines': kept[-max(1, lines):], 'error': raw['error']}


# ── implementation details ──

def _target(unit: str, pid: int) -> list:
    """What narrows the selection: the unit — by flag, the process — by journald field."""
    return (['-u', unit] if unit else []) + ([f'_PID={int(pid)}'] if pid else [])


def _local(scope: str, target: list, taken: int, since: str, timeout: float) -> dict:
    """Own machine's journal with the same set of flags as the trip script."""
    import subprocess
    cmd = ['journalctl'] + (['--user'] if scope else []) + \
          ['-q'] + target + ['-n', str(taken), '--no-pager', '-a']
    if since:
        cmd += ['--since', since]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=timeout)
        return {'code': r.returncode, 'output': r.stdout, 'error': r.stderr}
    except FileNotFoundError:
        return {'code': -1, 'output': '', 'error': 'journalctl not found'}
    except subprocess.TimeoutExpired:
        return {'code': -1, 'output': '',
                'error': f'journalctl did not respond within {timeout:g} s'}


def _quote(text: str) -> str:
    """Quoting for the trip line — only for it, argv needs no quotes.

    The name without the file prefix (`shlex_quote`) called the reader outside,
    as if it were someone's shared wrapper; it is called only from here and only
    for `ssh_x`.
    """
    import shlex
    return shlex.quote(text)


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(
        description='tail of a systemd unit or process journal; empty lines '
                    'with code 0 — the journal is clean, with error — access denied.')
    ap.add_argument('unit', nargs='?', default='', help='unit name')
    ap.add_argument('--pid', type=int, default=0,
                    help='process number instead of a unit (the _PID field)')
    ap.add_argument('-n', '--lines', type=int, default=SYSTEMD_JOURNAL_LINES,
                    help='tail lines (after --grep)')
    ap.add_argument('--since', default='', help='journalctl --since cutoff')
    ap.add_argument('-g', '--grep', default='', help='keep lines with the substring')
    ap.add_argument('--host', default='', help='target in ssh_x format; empty — locally')
    ap.add_argument('--user', action='store_true', help='the user manager')
    ap.add_argument('--timeout', type=float, default=SYSTEMD_JOURNAL_TIMEOUT)
    ns = ap.parse_args()
    out = systemd_journal_tail(ns.unit, pid=ns.pid, lines=ns.lines,
                               since=ns.since, grep=ns.grep, host=ns.host,
                               user=ns.user, timeout=ns.timeout)
    if out['error']:
        print(out['error'])
    for line in out['lines']:
        print(line)
    raise SystemExit(0 if out['code'] == 0 else 1)
