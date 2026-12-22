"""A command in the stack container: the account from `.env` in the arguments, the output without noise.

Search: run a command in the compose container, mysql password from env not in process list, docker compose exec without noise, utf8mb4 client in the stack
Documentation: docker_compose

When the panel's database lives in a container, the question «what is in the database line»
turns into `docker compose exec -T <service> mysql -p"$(grep '^MYSQL_PASSWORD=' .env |
cut -d= -f2-)" --default-character-set=utf8mb4 …`: the password is grepped by hand in
every call and glows in the process list, the encoding is forgotten — and Cyrillic
JSON keys fall with «Invalid JSON path expression», while a client `[Warning]`
pollutes the output that the numbers are read from.

`compose_x` takes this over: a value of the form `'$MYSQL_PASSWORD'` is substituted
from the project environment (the `.env` is already in it — `config` put it there), `[Warning]`
is hushed, the return code is returned, not raised: a command that did not bring up
the service — is an answer too.
"""
import os
import subprocess

# The ceiling for one command to the container. A database dump and a migration run for minutes, so
# it is generous; its point is not the speed but that a call from automation must
# come back eventually: `docker compose exec` without a ceiling hangs forever if
# the service did not come up and the daemon waits for it.
COMPOSE_X_TIMEOUT = 600.0


def compose_x(service, cmd, *, args=None, quiet=('[Warning]',),
              timeout: float = COMPOSE_X_TIMEOUT) -> dict:
    """Run a command in a compose-stack service from the project root.

    Search: run a command in a compose service, docker compose exec from python, substitute the password from the project env

    Args:
        service: the service name (`app_mysql`, `app_uvicorn`, …).
        cmd: the command to the container: a string (one, with the arguments separated
            by spaces is not split — it is one element) or a list `[binary, arg...]`.
        args: flags to the binary: {'-p': '$MYSQL_PASSWORD', '--db': True} —
            a string value `'$NAME'` is substituted from the project environment
            (`.env`); `True` — a bare flag without a value.
        quiet: noise substrings, such output lines are dropped.
        timeout: the ceiling in seconds; used up — `code` = -1 and a word in `error`.

    Returns:
        {'code': rc, 'output': stdout without noise, 'error': stderr without noise}.

    ⚠ A timeout — is an answer just like a nonzero code: `{'code': -1}` and a string
    in `error`, not an exception. Otherwise a loop calling the container round after round
    breaks on the first service that did not come up.
    """
    argv = ['docker', 'compose', 'exec', '-T', service]
    parts = list(cmd) if isinstance(cmd, (list, tuple)) else [cmd]
    for flag, value in (args or {}).items():
        if value is True:
            argv.append(flag)
            continue
        v = str(value)
        argv += [flag, os.environ.get(v[1:], '') if v.startswith('$') else v]
    argv += parts
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {'code': -1, 'output': '',
                'error': f'did not answer in {timeout:g} s: the service «{service}» '
                         f'is not up or the command does not finish itself'}
    except FileNotFoundError:
        return {'code': -1, 'output': '', 'error': 'docker not found in PATH'}
    return {'code': r.returncode,
            'output': _quiet(r.stdout, quiet), 'error': _quiet(r.stderr, quiet)}


def _quiet(text: str, marks) -> str:
    """Drop the noise output lines.

    The twin copy in `ssh_/ssh_x.py` is deliberate: there are exactly two copies, and a common file
    for three lines would tie docker to ssh, which should not know each other. When a third caller like this appears —
    that is when the pattern comes (`rule/code_structure.md`, §3).
    """
    return '\n'.join(line for line in text.splitlines()
                     if not any(m in line for m in marks))


if __name__ == '__main__':
    import argparse
    import json
    ap = argparse.ArgumentParser(
        description='a command in a compose-stack service from the project root; '
                    'the output — JSON without the client noise (--no-quiet does not hush).')
    ap.add_argument('service', help='the service name (app_mysql, …)')
    ap.add_argument('-a', '--arg', action='append', default=[],
                    metavar='flag=value',
                    help='a flag to the container; a $NAME value is taken from the environment; '
                         'without «=» — a bare flag; repeatable')
    ap.add_argument('cmd', nargs='+', help='the binary and arguments to the container')
    ap.add_argument('--no-quiet', action='store_true',
                    help='do not drop the noise lines from the output')
    ap.add_argument('--timeout', type=float, default=COMPOSE_X_TIMEOUT,
                    help='the ceiling in seconds; used up — code -1 and a word in error')
    ns = ap.parse_args()
    args = {}
    for a in ns.arg:
        flag, _, value = a.partition('=')
        args[flag] = value or True
    out = compose_x(ns.service, ns.cmd, args=args, timeout=ns.timeout,
                    quiet=() if ns.no_quiet else ('[Warning]',))
    print(json.dumps(out, ensure_ascii=False))
    raise SystemExit(0 if out['code'] == 0 else 1)