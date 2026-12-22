"""Systemd service state as numbers: alive or not, heavy or not, which process.

Search: systemd service state as numbers, is the unit alive and how heavy, restart counter of a service, systemctl show for the farm
Documentation: systemd_status

Looking at a service by hand (`systemctl status`) is useless for the agent: the
output has to be retold by eye, and "how much it weighs" there is a
human-readable string depending on the systemd version. Meanwhile the question
is always the same and always about several services: is the unit alive, how
much memory it holds, whether it restarts without stopping. The answers come
from `systemctl show` — a machine format where every field has a name, and
`NRestarts` is right there: a service that "works" and restarts every minute
looks alive until the first number.

`host` — the same format as `ssh_x`: a trip to the farm is no different from a
local look, the answer has the same dict shape.
"""
import subprocess

# The ceiling is short: `show` does not wait or follow, it answers from disk at
# once; a long ceiling would only mean the farm is asleep and we waited.
SYSTEMD_STATUS_TIMEOUT = 90.0

# Poll fields. `NRestarts` is one of those without which the picture lies: the
# "active" of a service that came up anew for the tenth time is indistinguishable
# from live work.
SYSTEMD_STATUS_PROPS = ('ActiveState', 'SubState', 'UnitFileState', 'MainPID',
                        'MemoryCurrent', 'NRestarts', 'Description')

# `MemoryCurrent` without a value systemd draws as -1 as an unsigned number;
# on GB10 without an accounting control group this is normal, not zero memory.
SYSTEMD_MEMORY_UNSET = 18446744073709551615


def systemd_status_get(unit: str, *, host: str = '', user: bool = False,
                       timeout: float = SYSTEMD_STATUS_TIMEOUT) -> dict:
    """Tell about a systemd unit: active or not, heavy or not, which process, and whether it restarts.

    Search: is a systemd unit active, unit memory and pid and restarts, service state over ssh

    Args:
        unit: unit name; an instance — as is, with the at sign and the angle
            (`app@home.service`).
        host: where to look: a target in `ssh_x` format (`example.net`); empty —
            own machine.
        user: a unit of the user manager (`--user`), not the system one.
        timeout: ceiling in seconds for the poll; exhausted — `code` = -1.

    Returns:
        {'code': rc, 'state', 'sub', 'enabled', 'pid': int, 'memory': int|None,
        'restarts': int, 'description': str}; `memory` — bytes, `None` — the unit
        is outside accounting (normal on GB10). `state`: `active` / `inactive`
        / `failed` / `activating` / `unknown` (no such unit).

    ⚠ A unit frozen by the `SIGSTOP` signal is `active` + `running`, the port is
    open, memory not released: by these fields it is alive. The freeze marker is
    `T` in `/proc/<pid>/stat`, and it must be asked for separately.
    """
    props = [f'--property={p}' for p in SYSTEMD_STATUS_PROPS]
    scope = '--user ' if user else ''
    if host:
        from clacoto_tools.ssh_.ssh_x import ssh_x
        script = f'systemctl {scope}show {unit} ' + ' '.join(props)
        raw = ssh_x(host, script, timeout=timeout)
    else:
        cmd = ['systemctl'] + (['--user'] if user else []) + ['show', unit, *props]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True,
                               encoding='utf-8', errors='replace', timeout=timeout)
            raw = {'code': r.returncode, 'output': r.stdout, 'error': r.stderr}
        except FileNotFoundError:
            raw = {'code': -1, 'output': '', 'error': 'systemctl not found'}
        except subprocess.TimeoutExpired:
            raw = {'code': -1, 'output': '',
                   'error': f'systemctl did not respond within {timeout:g} s'}
    fields = _parse(raw['output'])
    return {'code': raw['code'],
            'state': fields.get('ActiveState', 'unknown'),
            'sub': fields.get('SubState', 'unknown'),
            'enabled': fields.get('UnitFileState', ''),
            'pid': _number(fields.get('MainPID')),
            'memory': _memory(fields.get('MemoryCurrent')),
            'restarts': _number(fields.get('NRestarts')),
            'description': fields.get('Description', ''),
            'error': raw['error']}


# ── implementation details ──

def _parse(text: str) -> dict:
    """`Key=value` per line; the value may contain its own `=` (a description)."""
    out = {}
    for line in (text or '').splitlines():
        key, _, value = line.partition('=')
        if _:
            out[key.strip()] = value.strip()
    return out


def _number(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _memory(value):
    value = _number(value)
    return None if value in (0, SYSTEMD_MEMORY_UNSET) else value


if __name__ == '__main__':
    import argparse
    import json
    ap = argparse.ArgumentParser(
        description='systemd unit state: state/pid/memory/restarts; '
                    'empty host — own machine, otherwise a trip over ssh.')
    ap.add_argument('unit', help='unit name, an instance — with the at sign')
    ap.add_argument('--host', default='', help='target in ssh_x format; empty — locally')
    ap.add_argument('--user', action='store_true', help='the user manager (--user)')
    ap.add_argument('--timeout', type=float, default=SYSTEMD_STATUS_TIMEOUT)
    ns = ap.parse_args()
    out = systemd_status_get(ns.unit, host=ns.host, user=ns.user, timeout=ns.timeout)
    print(json.dumps(out, ensure_ascii=False))
    raise SystemExit(0 if out['code'] == 0 else 1)
