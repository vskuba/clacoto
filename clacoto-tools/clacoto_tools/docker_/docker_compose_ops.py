"""Service restart with confirmation and a journal by pattern: without sleep and without grep by hand.

Search: docker compose restart with wait, service journal by pattern, restart confirmation, logs since the edit.
Documentation: docker_compose

«After the code edit — restart the panel» — is a duty, and a blind restart — is half of a
check. `docker compose restart` returns before the service comes up:
without waiting, the next command (a page probe, a suite) will bump into a dead port and
start lying about the edit, not about the restart. And the journal too: «did it reach the
container» and «what did it say since the last edit» is now a `docker
compose logs <svc> | grep` with a guessed `--since`.

`docker_echo` measures deliverability with numbers, `compose_x` gives the container a
command; here — the life cycle: bring up, prove, and read what it said.

⚠ The waiting — by a ready line or by the container status, but not by
`sleep`: sleep guarantees nothing and is always simultaneously too short and too long.
"""
import argparse
import json
import re
import subprocess
import sys
import time
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser


def docker_compose_restart_wait(service: str, ready: str = '', timeout: float = 90.0,
                                root: str = '') -> dict:
    """Restart the service and wait until it says it is alive.

    Search: restart the service and wait until alive, compose restart with readiness wait, wait for uvicorn startup line

    Args:
        service: the compose-stack service name.
        ready: the regular expression of the ready line in the service journal ('Uvicorn running',
            'Application startup complete'); empty — believe the container status
            (running, and — if set — health=healthy).
        timeout: the waiting ceiling in seconds.
        root: the project root with the `docker-compose.yml`; empty — the current directory.

    Returns:
        {'ok': bool, 'state': str, 'log': [the last journal lines after the
        restart], 'error': str}. `ok=False` — not an exception: a timeout and
        a fallen service are an answer, not an accident of the caller.

    ⚠ The journal for the `ready` check is taken since the restart (`--since` from
    it), otherwise the «ready marks» of the service's past life fall into it and
    ok=True returns before the service has come up this time.
    """
    t0 = time.time()
    try:
        r = subprocess.run(['docker', 'compose', 'restart', service],
                           capture_output=True, text=True, timeout=timeout,
                           cwd=root or None)
    except subprocess.TimeoutExpired:
        # A hanging command — an answer, not an accident of the caller: the docstring
        # promises «ok=False — not an exception» on the timeout too.
        return {'ok': False, 'state': 'restart-timeout', 'log': [],
                'error': f'`docker compose restart` did not finish '
                         f'in {timeout:g} s: the service «{service}»'}
    if r.returncode != 0:
        return {'ok': False, 'state': 'restart-failed', 'log': [],
                'error': (r.stderr or r.stdout).strip() or
                         f'compose did not bring up the service «{service}»'}
    cid = _container_id(service, root)
    if not cid:
        return {'ok': False, 'state': 'no-container', 'log': [],
                'error': f'the service container «{service}» is not found — is the stack up?'}
    pattern = re.compile(ready) if ready else None
    # ⚠ the counting — by monotonic: `t0` is an epoch, comparing it with the
    # uptime clock means waiting forever
    deadline = time.monotonic() + timeout
    state, log = '', []
    while time.monotonic() < deadline:
        log, _ = _logs_since(cid, t0, tail=0)
        if pattern:
            if any(pattern.search(line) for line in log):
                return {'ok': True, 'state': 'ready', 'log': log[-15:], 'error': ''}
        status = subprocess.run(
            ['docker', 'inspect', '-f',
             '{{if .State.Health}}{{.State.Health.Status}}{{else}}'
             '{{.State.Status}}{{end}}', cid],
            capture_output=True, text=True, timeout=10).stdout.strip()
        state = status or state
        if not pattern and status in ('running', 'healthy'):
            return {'ok': True, 'state': status, 'log': log[-15:], 'error': ''}
        if status == 'exited':
            return {'ok': False, 'state': status, 'log': log[-15:],
                    'error': f'the service «{service}» fell after the restart'}
        time.sleep(1.0)
    return {'ok': False, 'state': state or 'waiting', 'log': log[-15:],
            'error': f'not ready in {timeout:g} s: the service «{service}» '
                     f'did not say {ready!r}' if pattern else
                     f'in {timeout:g} s the service «{service}» did not come up'}


def docker_compose_logs_grep(service: str, pattern: str = '',
                             since: str = '10m', tail: int = 80,
                             root: str = '') -> dict:
    """The service journal lines for a period, filtered by a regular expression.

    Search: service logs filtered by a regex, compose logs for the last ten minutes, find a line in the container journal

    Args:
        service: the service name.
        pattern: the regular expression; empty — the whole tail as is.
        since: the period back in the docker format (`10m`, `1h`, `2006-01-02T15:04:05`).
        tail: no more than this number of lines in the answer (the fresh — the last).
        root: the project root.

    Returns:
        {'lines': [...], 'total': how many lines matched, 'error': str}.
    """
    cid = _container_id(service, root)
    if not cid:
        return {'lines': [], 'total': 0,
                'error': f'the service container «{service}» is not found'}
    lines, err = _logs_since(cid, since, tail=0)
    if err:
        return {'lines': [], 'total': 0, 'error': err}
    if pattern:
        rx = re.compile(pattern)
        lines = [line for line in lines if rx.search(line)]
    return {'lines': lines[-tail:], 'total': len(lines), 'error': ''}


def _container_id(service: str, root: str) -> str:
    """The id of the running service container; empty — the service is not in the stack."""
    r = subprocess.run(['docker', 'compose', 'ps', '-q', service],
                       capture_output=True, text=True, timeout=20,
                       cwd=root or None)
    return (r.stdout or '').split('\n')[0].strip()


def _logs_since(cid: str, since, tail: int) -> tuple:
    """The container journal since a moment: `since` — an epoch second or a docker string.

    Returns:
        `(lines, error)`. The regular output of `docker logs` — only stdout:
        messages about a wrong flag in stderr — are not journal lines, but a refusal
        to read; they must not be mixed, otherwise «usage in the journal» looks like data.

    ⚠ The `--no-color` flag does not exist for `docker logs` — with it the whole output
    turns into a usage hint.
    """
    stamp = (since if isinstance(since, str)
             else time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(since)) + 'Z')
    r = subprocess.run(['docker', 'logs', '--since', stamp, cid],
                       capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        return [], (r.stderr or r.stdout).strip()
    lines = (r.stdout or '').splitlines()
    return (lines if not tail else lines[-tail:]), ''


if __name__ == '__main__':
    ap = ToolArgumentParser(
        description='Service restart with ready waiting and a journal by pattern.')
    sub = ap.add_subparsers(dest='mode', required=True)
    up = sub.add_parser('restart', help='restart and wait until the service is alive')
    up.add_argument('service')
    up.add_argument('--ready', default='', help='the ready regular expression in the journal')
    up.add_argument('--timeout', type=float, default=90.0)
    log = sub.add_parser('logs', help='journal lines for a period')
    log.add_argument('service')
    log.add_argument('--grep', default='', help='the filter regular expression')
    log.add_argument('--since', default='10m', help='the period back (docker format)')
    log.add_argument('--tail', type=int, default=80)
    ns = ap.parse_args()
    if ns.mode == 'restart':
        got = docker_compose_restart_wait(ns.service, ready=ns.ready,
                                          timeout=ns.timeout)
        print(json.dumps(got, ensure_ascii=False))
        raise SystemExit(0 if got['ok'] else 1)
    else:
        got = docker_compose_logs_grep(ns.service, ns.grep, since=ns.since,
                                       tail=ns.tail)
        for line in got['lines']:
            print(line)
        if got['error']:
            print(got['error'], file=sys.stderr)
            raise SystemExit(1)