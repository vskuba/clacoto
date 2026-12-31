"""The log of a docker container on another host: a period, a filter, a tail — in one call over ssh.

Search: read docker logs of a production container, worker container logs on production, docker logs on a remote host over ssh
Documentation: docker_compose

`docker_compose_ops logs` reads the stack of this machine. The log people ask for most lives on a
server, and there it was `ssh host "docker logs … | grep '…'"` by hand: quotes are eaten on the way,
and `docker logs` writes half of the log to stderr, so a grep without `2>&1` silently misses it.

    cct docker_.docker_remote_logs prod-host app-worker --since 2h --grep 'ERROR|Traceback'
    cct docker_.docker_remote_logs prod-host app-worker --since 2026-12-31T08:00:00 --until 2026-12-31T09:00:00

Read-only: the only command run on the host is `docker logs`. The filter works here, not on the
host, so the pattern is a Python regular expression.
"""
import re
import shlex
import sys

from clacoto_tools.cli_.cli_argparse import ToolArgumentParser
from clacoto_tools.ssh_.ssh_x import ssh_x

# The ceiling of one trip: a log of a busy container for hours is read for tens of seconds.
DOCKER_REMOTE_LOGS_TIMEOUT = 120.0


def docker_remote_logs(target: str, container: str, *, since: str = '1h', until: str = '',
                       pattern: str = '', tail: int = 200,
                       timeout: float = DOCKER_REMOTE_LOGS_TIMEOUT) -> dict:
    """The log lines of a container on a remote host for a period, filtered by a regular expression.

    Search: read docker logs of a production container, read worker container logs on production,
    prod docker logs filtered by text, container logs filtered by time window on a remote host

    Args:
        target: where to go — an ssh alias or `user@host` with flags in one string (as in `ssh_x`).
        container: the container name or id on that host.
        since: the start of the period in the docker format (`30m`, `2h`, `2026-12-31T08:00:00`).
        until: the end of the period in the same format; empty — up to now.
        pattern: a Python regular expression; empty — every line.
        tail: no more than this number of lines in the answer, the freshest ones; 0 — all.
        timeout: the ceiling of the trip in seconds.

    Returns:
        {'lines': [...], 'total': how many lines matched, 'error': str}. A refusal — no such
        container, a silent host — is `error` with no lines, not an exception.

    Raises:
        re.error: the pattern is not a regular expression; the host is not asked.
    """
    wanted = re.compile(pattern)
    command = ['docker', 'logs', '--timestamps', '--since', since]
    if until:
        command += ['--until', until]
    # `docker logs` splits the container's stdout and stderr: both are the log
    got = ssh_x(target, shlex.join([*command, '--', container]) + ' 2>&1', timeout=timeout)
    if got['code'] != 0:
        reason = (got['error'].strip() or got['output'].strip()).splitlines()
        return {'lines': [], 'total': 0, 'error': reason[-1] if reason else f"ssh code {got['code']}"}
    lines = [line for line in got['output'].splitlines() if wanted.search(line)]
    return {'lines': lines[-tail:] if tail else lines, 'total': len(lines), 'error': ''}


def _cli(argv=None) -> int:
    """The command line: the lines to stdout, the count and a refusal to stderr."""
    ap = ToolArgumentParser(description='The log of a docker container on a remote host.')
    ap.add_argument('target', help='an ssh alias or user@host with flags in one string')
    ap.add_argument('container', help='the container name or id')
    ap.add_argument('--since', default='1h', help='the start of the period, docker format')
    ap.add_argument('--until', default='', help='the end of the period, docker format')
    ap.add_argument('--grep', default='', help='a regular expression a line must match')
    ap.add_argument('--tail', type=int, default=200, help='the freshest N lines; 0 - all')
    ap.add_argument('--timeout', type=float, default=DOCKER_REMOTE_LOGS_TIMEOUT)
    ns = ap.parse_args(argv)
    got = docker_remote_logs(ns.target, ns.container, since=ns.since, until=ns.until,
                             pattern=ns.grep, tail=ns.tail, timeout=ns.timeout)
    if got['error']:
        print(got['error'], file=sys.stderr)
        return 1
    print('\n'.join(got['lines']))
    print(f"shown {len(got['lines'])} of {got['total']}", file=sys.stderr)
    return 0


if __name__ == '__main__':
    raise SystemExit(_cli())
