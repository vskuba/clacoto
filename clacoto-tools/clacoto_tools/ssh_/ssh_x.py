"""A command to a remote stack: the script arrives as is, quotes are not eaten.

Search: a command to a remote stack, quotes survive the ssh hop, docker exec inside ssh without eating quotes, prod server state containers and files, prod server state: containers and files
Documentation: ssh_fleet

The farm is a second computer, and until now every trip to it rewrote the
incantation from scratch: `ssh host "docker exec -i container sh -c '...'"`.
Quotes inside the command get eaten twice on the way (the ssh shell, then the
container's sh), a grep pattern with `$` or a quote broke in the middle, and
values from `.env` showed up in `ps` arguments. `compose_x` is for such cases
but for the LOCAL compose stack: it substitutes `$NAME` from the environment
yet runs it on its own machine.

`ssh_x` is the same trick but to a remote stack: the script (a string or lines)
goes to that machine as is, via stdin, bypassing any quoting layer; `args` is
`{'NAME': '$VARIABLE'}`, the name is prepended to the script as an export, the
value is substituted HERE from the environment and never leaves as a flag.
Session noise (`Warning: Permanently added…`) is dropped from the output.
"""
import os
import shlex
import subprocess

# Ceiling for a trip to the farm. Training and weight uploads run long, so it
# is generous; the point is that ssh to a sleeping machine must return: without
# a ceiling it hangs until the kernel TCP timeout, i.e. tens of minutes.
SSH_X_TIMEOUT = 900.0


def ssh_x(target: str, script, *, container: str = '', args: dict = None,
          quiet=('Warning: Permanently added',),
          timeout: float = SSH_X_TIMEOUT) -> dict:
    """Execute a script on a remote host (or in a container of its stack).

    Search: ssh to production; ssh into prod; run a command on a server over ssh;
    check prod server state over ssh; run a script on a remote host; remote command over ssh; execute script in remote container; ssh stdin script;
    prod server state, containers and files on the prod server; prod server state: containers and files.

    The script goes as is, via stdin: no quotes are eaten on the way, values
    do not show up in the process list.

    Args:
        target: where to go — `user@host` with flags and key in one string
            (like `photo_train_ssh_target()`): the string is split on spaces
            and goes into argv as is.
        script: the script: a string or a list of lines; arrives as is, via stdin.
        container: a stack container on that host (`comfyui-gb10`); empty — the
            host itself runs the script.
        args: {'NAME': 'value'} — prepended to the script as exports; a value
            of `'$NAME'` is taken from the local environment (`.env`).
        quiet: noise substrings; such output lines are dropped.
        timeout: ceiling in seconds; exhausted — `code` = -1 and a word in `error`.
            A nonzero ssh exit keeps ssh's own code (usually 255).

    Returns:
        {'code': rc, 'output': stdout without noise, 'error': stderr without noise};
        the exit code is part of the answer, not an exception. A timeout or a missing
        `ssh` binary is `-1`; ssh's own connection failure keeps its exit code (often 255).

    ⚠ A timeout (or a missing `ssh` binary) answers the same way: `{'code': -1}` and
    a line in `error`. A farm that went to sleep would otherwise hang the caller until
    the kernel TCP timeout.
    """
    head = []
    for name, value in (args or {}).items():
        val = str(value)
        if val.startswith('$'):
            val = os.environ.get(val[1:], '')
        head.append(f'export {name}={shlex.quote(val)}')
    body = script if isinstance(script, str) else '\n'.join(script)
    stdin_data = '\n'.join(head + [body])
    remote = f'docker exec -i {container} sh -s' if container else 'sh -s'
    try:
        # ⚠ `ClearAllForwardings`: the script never needs port forwarding, and an alias
        # with `LocalForward` on a busy port answers "Could not request local
        # forwarding" and executes nothing (ExampleAi prod, 03.12.2026).
        r = subprocess.run(['ssh', '-o', 'ClearAllForwardings=yes', *str(target).split(),
                            remote], input=stdin_data,
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=timeout)
    except subprocess.TimeoutExpired:
        return {'code': -1, 'output': '',
                'error': f'farm did not respond within {timeout:g} s: the machine is asleep '
                         f'or the command does not finish on its own'}
    except FileNotFoundError:
        return {'code': -1, 'output': '', 'error': 'ssh not found in PATH'}
    return {'code': r.returncode, 'output': _quiet(r.stdout, quiet),
            'error': _quiet(r.stderr, quiet)}


def _quiet(text: str, marks) -> str:
    """Drop noise lines from the output.

    The identical copy in `docker_/compose_x.py` is deliberate — the reason is
    there (`rule/code_structure.md`, §3): two copies are not yet a pattern, and a shared
    file for three lines would tie ssh to docker.
    """
    return '\n'.join(line for line in text.splitlines()
                     if not any(m in line for m in marks))


if __name__ == '__main__':
    import argparse
    import json
    import sys
    ap = argparse.ArgumentParser(
        description='script to a remote stack as is, via stdin; output — '
                    'JSON without noise (--no-quiet to keep it).')
    ap.add_argument('target', help='where to go: address with flags and key '
                                   'in one string')
    ap.add_argument('script', help='the script; "-" — read from stdin')
    ap.add_argument('--container', default='', help='a stack container on that '
                                                    'host')
    ap.add_argument('--var', action='append', default=[], metavar='NAME=value',
                    help='export at the top of the script; a $NAME value is taken '
                         'from the environment; repeatable')
    ap.add_argument('--no-quiet', action='store_true',
                    help='do not drop noise lines from the output')
    ap.add_argument('--timeout', type=float, default=SSH_X_TIMEOUT,
                    help='ceiling in seconds; exhausted — code -1 and a word in error')
    ns = ap.parse_args()
    body = sys.stdin.read() if ns.script == '-' else ns.script
    out = ssh_x(ns.target, body, container=ns.container, timeout=ns.timeout,
                args=dict(v.split('=', 1) for v in ns.var),
                quiet=() if ns.no_quiet else ('Warning: Permanently added',))
    print(json.dumps(out, ensure_ascii=False))
    raise SystemExit(0 if out['code'] == 0 else 1)
