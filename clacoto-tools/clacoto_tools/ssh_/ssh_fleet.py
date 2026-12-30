"""One command to several hosts at once: the fleet answers as a dict keyed by aliases.

Search: one command to several hosts, poll the farm as a dict by aliases, two servers answered at once
Documentation: ssh_fleet

A farm is not one host but two or more, and polling them is always pairwise:
"what's up on example.net and gpu-4". Without this module every poll was written
as a shell loop, the loop swallowed errors of a machine that stalled out of
nowhere, and the answers of two hosts merged into one sheet where you cannot
tell whose is whose.

`ssh_x` is the trip primitive: the script arrives via stdin as is. `ssh_fleet_run`
lays parallelism on top of it (threads, delivery order does not matter — the
answer is keyed by alias) and the main thing: **an unreachable host is a record
in the answer, not an exception**. A farm that went to sleep must not break the
poll of the rest.
"""
from concurrent.futures import ThreadPoolExecutor

from clacoto_tools.ssh_.ssh_x import ssh_x

# The trip ceiling is the same as the single `ssh_x`: a sleeping machine must be
# crossed out in reasonable time, not hang the fleet poll until the kernel TCP timeout.
SSH_FLEET_TIMEOUT = 900.0

# Parallelism ceiling: fleets have only a handful of hosts so far, but keeping a
# thread per host is a habit from the times when threads were cheap.
SSH_FLEET_PARALLEL = 8


def ssh_fleet_run(hosts, script, *, container: str = '', args: dict = None,
                  timeout: float = SSH_FLEET_TIMEOUT) -> dict:
    """Execute one script on several hosts in parallel — the answer keyed by aliases.

    Search: ssh into several prod hosts; one script on a host fleet; parallel ssh command
    of several hosts; run one script on multiple hosts; check two hosts at once.

    Args:
        hosts: where to go — an iterable of targets in `ssh_x` format (`user@example.net`,
            an alias from `~/.ssh/config`, a target with flags and key in one string).
        script: the script: a string or a list of lines; arrives to each as is,
            via stdin — quotes are not eaten.
        container: a stack container on each host; empty — the host itself runs
            the script.
        args: {'NAME': 'value'} — exported at the top of the script; a value of
            `'$NAME'` is taken from the local environment.
        timeout: ceiling in seconds per host; exhausted — `code` = -1.

    Returns:
        {alias: {'code', 'output', 'error'}} — the answer shape exactly like
        `ssh_x`, only wrapped in the host key. A dead host is a record with
        `code` = -1 alongside the live ones.

    ⚠ The answer key is **the target string as passed**, not the host name from it:
    `user@example.net` and `example.net` are two keys for one machine. Name targets
    consistently, or you will not find your own host's answer.
    """
    names = [str(h) for h in hosts]
    with ThreadPoolExecutor(max_workers=max(1, min(len(names), SSH_FLEET_PARALLEL))) as pool:
        futures = {name: pool.submit(_one, name, script, container, args, timeout)
                   for name in names}
        return {name: fut.result() for name, fut in futures.items()}


# ── implementation details ──

def _one(target: str, script, container: str, args: dict, timeout: float) -> dict:
    """A trip to one host: any error of it folds into an answer record."""
    try:
        return ssh_x(target, script, container=container, args=args, timeout=timeout)
    except Exception as error:            # a sleeping host must not break the rest
        return {'code': -1, 'output': '', 'error': f'{type(error).__name__}: {error}'}


if __name__ == '__main__':
    import argparse
    import json
    import sys
    ap = argparse.ArgumentParser(
        description='one script to several hosts in parallel; output — JSON '
                    '{alias: {code, output, error}}; exit code — the number '
                    'of hosts that did not answer.')
    ap.add_argument('hosts', nargs='+', help='targets in ssh_x format, repeatable')
    ap.add_argument('script', help='the script; "-" — read from stdin')
    ap.add_argument('--container', default='', help='a stack container on each host')
    ap.add_argument('--var', action='append', default=[], metavar='NAME=value',
                    help='export at the top of the script; repeatable')
    ap.add_argument('--timeout', type=float, default=SSH_FLEET_TIMEOUT,
                    help='ceiling in seconds per host')
    ns = ap.parse_args()
    body = sys.stdin.read() if ns.script == '-' else ns.script
    answers = ssh_fleet_run(ns.hosts, body, container=ns.container,
                            timeout=ns.timeout,
                            args=dict(v.split('=', 1) for v in ns.var))
    print(json.dumps(answers, ensure_ascii=False, indent=1))
    raise SystemExit(sum(1 for a in answers.values() if a['code'] != 0))
