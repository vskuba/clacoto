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
from datetime import datetime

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

    Search: is a systemd unit active, unit memory and pid and restarts, service state over ssh,
    check a systemd user service or timer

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


# The fields the combined read asks for: enough to name the unit, map its state and date it.
SYSTEMD_STATUS_UNITS_PROPS = ('Id', 'LoadState', 'ActiveState', 'SubState',
                              'StateChangeTimestamp', 'ActiveEnterTimestamp',
                              'InactiveEnterTimestamp')


def systemd_status_units_get(units, *, user: bool = False,
                             timeout: float = SYSTEMD_STATUS_TIMEOUT,
                             runner=None) -> dict:
    """Tell about several systemd units in ONE `systemctl show` call.

    Search: several systemd units one call, unit state change timestamp, show many units.

    Args:
        units: iterable of unit names.
        user: user-manager units (`--user`).
        timeout: ceiling in seconds for the single poll.
        runner: a replacement for `subprocess.run`; tests inject a recording fake.

    Returns:
        dict: unit name -> `{code, state, sub, load, since, error}`. `since` is the unix
        second of the last state change (None when unreadable); a missing systemctl, a
        timeout or a failed command returns every unit as `unknown` without raising.
    """
    names = [str(unit) for unit in units if str(unit)]
    if not names:
        return {}
    cmd = (['systemctl'] + (['--user'] if user else []) + ['show', *names,
           '--timestamp=unix'] + [f'--property={p}' for p in SYSTEMD_STATUS_UNITS_PROPS])
    run = runner or subprocess.run
    try:
        result = run(cmd, capture_output=True, text=True, encoding='utf-8',
                     errors='replace', timeout=timeout)
    except FileNotFoundError:
        return _systemd_units_unknown(names, 'systemctl not found')
    except subprocess.TimeoutExpired:
        return _systemd_units_unknown(
            names, f'systemctl did not respond within {timeout:g} s')
    except Exception as err:  # noqa: BLE001 — a broken command is an unknown state, not a crash
        return _systemd_units_unknown(names, f'{type(err).__name__}: {err}')
    if getattr(result, 'returncode', 0) != 0:
        error = getattr(result, 'stderr', '') or (
            f'systemctl exited {getattr(result, "returncode", 0)}')
        return _systemd_units_unknown(names, str(error).strip())
    blocks = _parse_blocks(getattr(result, 'stdout', '') or '')
    out = {}
    for index, block in enumerate(blocks):
        unit = block.get('Id') or (names[index] if index < len(names) else '')
        if not unit:
            continue
        state = block.get('ActiveState') or 'unknown'
        since = _systemd_status_timestamp(block.get('StateChangeTimestamp'))
        if since is None:
            fallback = ('ActiveEnterTimestamp'
                        if state in ('active', 'activating', 'reloading')
                        else 'InactiveEnterTimestamp')
            since = _systemd_status_timestamp(block.get(fallback))
        out[unit] = {'code': 0, 'state': state,
                     'sub': block.get('SubState') or 'unknown',
                     'load': block.get('LoadState') or '',
                     'since': since, 'error': ''}
    for name in names:
        out.setdefault(name, _systemd_unit_unknown())
    return out


# ── implementation details ──

def _systemd_units_unknown(names, error: str) -> dict:
    return {name: _systemd_unit_unknown(error) for name in names}


def _systemd_unit_unknown(error: str = '') -> dict:
    return {'code': -1, 'state': 'unknown', 'sub': 'unknown', 'load': '',
            'since': None, 'error': error}


def _parse_blocks(text: str) -> list:
    """Split a multi-unit `systemctl show` answer into one dict per unit."""
    blocks, current = [], {}
    for line in (text or '').splitlines():
        if not line.strip():
            if current:
                blocks.append(current)
                current = {}
            continue
        key, sep, value = line.partition('=')
        if not sep:
            continue
        key = key.strip()
        if key == 'Id' and current:
            blocks.append(current)
            current = {}
        current[key] = value.strip()
    if current:
        blocks.append(current)
    return blocks


def _systemd_status_timestamp(value):
    """A systemd timestamp as unix seconds; empty or unreadable is None."""
    text = str(value or '').strip()
    if not text:
        return None
    if text.startswith('@'):
        text = text[1:]
    try:
        return float(text)
    except ValueError:
        pass
    iso = text[:-1] + '+00:00' if text.endswith('Z') else text
    try:
        return datetime.fromisoformat(iso).timestamp()
    except ValueError:
        pass
    for fmt in ('%a %Y-%m-%d %H:%M:%S %Z', '%a %Y-%m-%d %H:%M:%S',
                '%Y-%m-%d %H:%M:%S %Z', '%Y-%m-%d %H:%M:%S'):
        try:
            return datetime.strptime(text, fmt).timestamp()
        except ValueError:
            continue
    return None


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
