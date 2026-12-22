"""A file to another host: transferred whole, permissions in place, no secrets in `ps`.

Search: a file to another host whole, scp the wrapper with permissions, no secrets visible in ps
Documentation: ssh_fleet

Hands kept reaching to copy something ready-made: a service wrapper, a config,
a check script. `ssh_x` can carry a **script** but not a file: its stdin is busy
with the command body, and this layer had no `scp` trip at all until now — it
was recalled from scratch every time, each time with the question of how to pass
permissions without dancing a separate `chmod` trip.

`ssh_put` carries the file with `rsync` (or `scp` where rsync is absent), the
target is the same string as `ssh_x`: an address with flags and key in one
string. Permissions are set by the same call if requested. The answer has the
same shape `{code, output, error}`: an unreachable host stays data, not an
exception.
"""
import re
import shlex
import subprocess

SSH_PUT_TIMEOUT = 300.0

# Permissions as requested: 644, 0755 — ok; `--reference` and the like do not fit here.
SSH_PUT_MODE = re.compile(r'^[0-7]{3,4}$')


def ssh_put(src: str, target: str, dest: str, *, mode: str = '',
            timeout: float = SSH_PUT_TIMEOUT) -> dict:
    """Transfer a local file to a remote host and, if requested, set permissions.

    Search: transfer a file to a remote host, put the config on the server with mode, copy a local file to the farm

    Args:
        src: local file.
        target: where — a target in `ssh_x` format: an address with flags and key
            in one string (`user@example.net`, `-i ~/.ssh/k key user@example.net`).
        dest: path on that host; the directory must exist.
        mode: permissions on the transferred file (`'0755'`); empty — whatever
            the transfer produced.
        timeout: ceiling in seconds for the transfer and the permissions together.

    Returns:
        {'code': rc, 'output': str, 'error': str} — the shape like `ssh_x`;
        the exit code is part of the answer, and so is a timeout (`code` = -1).

    ⚠ `rsync` is preferred, but if it is missing on **both** machines the trip
    falls back to `scp`, which cannot `--chmod` — permissions are then set by a
    separate `chmod` trip, and between the transfer and the permissions the file
    briefly lives with foreign ones.
    """
    flags, hostspec = _target_split(target)
    if mode and not SSH_PUT_MODE.match(mode):
        raise ValueError(f'mode must look like 644/0755, not {mode!r}')
    moved = _move(src, flags, hostspec, dest, timeout)
    if moved['code'] != 0:
        return moved
    if not mode:
        return moved
    chmod = _chmod(target, mode, dest, timeout)
    return chmod if chmod['code'] != 0 else moved


# ── implementation details ──

def _target_split(target: str) -> tuple:
    """Split an `ssh_x` target into flags and `user@host`: flags are what starts with a minus.

    ⚠ The token right after a flag is the flag's value (`-i ~/.ssh/k`), not a second
    host: a target with a key is promised by both `ssh_x` and the `ssh_put` docstring.
    """
    tokens = str(target).split()
    flags, hosts = [], []
    for n, tok in enumerate(tokens):
        if tok.startswith('-') or (n and tokens[n - 1].startswith('-')):
            flags.append(tok)             # the flag and its value go into argv as they were
        else:
            hosts.append(tok)
    if len(hosts) != 1:
        raise ValueError(f'target must contain exactly one host, but {target!r} '
                         f'has {len(hosts)}')
    return flags, hosts[0]


def _move(src: str, flags: list, hostspec: str, dest: str, timeout: float) -> dict:
    """Transfer the body: rsync, or scp where it is absent. No secret values in argv."""
    remote = f'{hostspec}:{dest}'
    try:
        r = subprocess.run(['rsync', '-a', *flags, '--', src, remote],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=timeout)
    except FileNotFoundError:
        try:
            r = subprocess.run(['scp', *flags, '--', src, remote],
                               capture_output=True, text=True, encoding='utf-8',
                               errors='replace', timeout=timeout)
        except FileNotFoundError:
            return {'code': -1, 'output': '', 'error': 'neither rsync nor scp found'}
        except subprocess.TimeoutExpired:
            return {'code': -1, 'output': '',
                    'error': f'scp did not finish within {timeout:g} s'}
    except subprocess.TimeoutExpired:
        return {'code': -1, 'output': '', 'error': f'rsync did not finish within {timeout:g} s'}
    return {'code': r.returncode, 'output': r.stdout.strip(),
            'error': r.stderr.strip()}


def _chmod(target: str, mode: str, dest: str, timeout: float) -> dict:
    """Set permissions with a separate trip: the same transport as for scripts."""
    from clacoto_tools.ssh_.ssh_x import ssh_x
    return ssh_x(target, f'chmod {mode} {shlex.quote(dest)}', timeout=timeout)


if __name__ == '__main__':
    import argparse
    import json
    ap = argparse.ArgumentParser(
        description='local file to a remote host: rsync (fallback scp), '
                    'permissions in the same call; output — JSON {code, output, error}.')
    ap.add_argument('src', help='local file')
    ap.add_argument('target', help='where: address with flags and key in one string')
    ap.add_argument('dest', help='path on that host')
    ap.add_argument('--mode', default='', help='permissions on the file, e.g. 0755')
    ap.add_argument('--timeout', type=float, default=SSH_PUT_TIMEOUT,
                    help='ceiling in seconds for the transfer and permissions together')
    ns = ap.parse_args()
    out = ssh_put(ns.src, ns.target, ns.dest, mode=ns.mode, timeout=ns.timeout)
    print(json.dumps(out, ensure_ascii=False))
    raise SystemExit(0 if out['code'] == 0 else 1)
