"""
Domain code from outside the container: with the same environment of the task panel, but addresses reachable from the host.

Search: domain code from outside the container, panel environment with host reachable addresses, run project code with panel settings
Documentation: project_probe_ssh

Running a domain function by a one-off script needs the same environment as the panel has:
`MYSQL_HOST`, `REDIS_URL`... Only, inside the container they point at service names
(`app_mysql`), outside those names do not resolve, and the internal port is not the published
one. Assembling this loop by hand is error after error: a guessed variable name, an internal
address instead of the external one, a port not from the publication table.

The tool makes the loop itself: it reads the environment of the raised container, replaces the
service names in it with `127.0.0.1` and the internal ports with the published ones (from
`docker compose ps`), and executes a piece of code with the project interpreter.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402  — the tools bootstrap; the floors are explicit

from clacoto_tools.config_.config_root import config_root_main_root
from clacoto.project.project import (CLACOTO_SUBMODULE_DIR, CLACOTO_SUBMODULE_HOME,
                               PROJECT_LEGACY_SUBMODULE_DIR, clacoto_tool_dirs,
                               project_python)


def project_probe_env(service: str = 'uvicorn', root=None) -> dict:
    """The environment of the panel container, but with addresses reachable from the host.

    Search: panel container environment on the host, reachable addresses instead of container names, env for running domain code outside

    The compose service names in the values (hosts, URLs) change to `127.0.0.1`, the internal ports
    to the ones the same container published.

    Args:
        service: a substring of the service name whose environment is taken (the panel is `uvicorn`).
        root: the project root; empty — the one this module lies in (in a project it is the right
            one; in a standalone checkout name it explicitly).

    Returns:
        dict of environment variables; ⚠ variables not named after hosts are carried as they are —
        service names are always replaced here, even where it is redundant: code outside will not
        notice it, and inside it does not happen.
    """
    base = Path(root) if root else config_root_main_root()
    try:
        ps = subprocess.run(['docker', 'compose', 'ps', '--format', 'json'],
                            cwd=str(base), capture_output=True,
                            text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        ps = None
    if not ps or ps.returncode != 0:
        raise RuntimeError('compose did not answer ps — is the panel raised?')
    services = {}
    for line in ps.stdout.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        first = (row.get('Names') or [''])[0]
        name = row.get('Service') or (first.get('Name', '') if isinstance(first, dict)
                                      else first)
        ports = {str(p['TargetPort']): str(p['PublishedPort']) for p in
                 row.get('Publishers') or []
                 if p.get('TargetPort') and p.get('PublishedPort')}
        if name:
            services[name] = ports
    running = subprocess.run(['docker', 'ps', '--format', '{{.Names}}'],
                             capture_output=True, text=True, timeout=10)
    names = [n for n in running.stdout.split() if service in n
             and any(s in n for s in services)]
    if not names:
        raise RuntimeError(f'the container of the service {service!r} is not raised — run up first')
    raw = subprocess.run(['docker', 'inspect', '-f', '{{json .Config.Env}}',
                          names[0]], capture_output=True, text=True,
                         timeout=10).stdout
    env = dict(item.split('=', 1) for item in json.loads(raw) if '=' in item)
    for key, value in list(env.items()):
        fixed = value
        for name, ports in services.items():
            # a service name changes only as a separate word of the address: as a substring it also
            # hit the scheme (`redis://redis` — that is a protocol, not a host)
            fixed = re.sub(rf'(?<![\w.+-]){re.escape(name)}(?![\w.-])(?!://)',
                           '127.0.0.1', fixed)
            for internal, published in ports.items():
                if fixed == internal:
                    fixed = published  # a bare port: MYSQL_PORT=3306 is 3321 from outside.
                else:
                    fixed = fixed.replace(f':{internal}', f':{published}')
        env[key] = fixed
    env.pop('PYTHONPATH', None)
    return {**os.environ, **env}


def project_probe(code: str, service: str = 'uvicorn', root=None,
                  is_async: bool = None) -> str:
    """Run a piece of domain code with the panel environment (outside the container) and return the output.

    Search: run domain code with the panel environment, one-off script in the project context, execute code as the panel would

    The body is written as if it were already inside a coroutine: an `await` in the code and the
    `asyncio.run` wrapper is added itself.

    Args:
        code: the text of the program (usually a call of a domain function + print).
        service: whose environment to run with (the panel by default).
        root: the project root; empty — the one this module lies in.
        is_async: None — decide by the word `await` in the code.

    Returns:
        The stdout of the process.

    Raises:
        RuntimeError: the service is not raised; a process return code ≠ 0 — the tail of stderr goes into the error text.
    """
    base = Path(root) if root else config_root_main_root()
    if is_async is None:
        is_async = 'await ' in code
    body = ('\n'.join('    ' + l for l in code.splitlines()) or '    pass')
    source = ('import asyncio\n\n\nasync def _main():\n' + body +
              '\n\n\nasyncio.run(_main())\n') if is_async else code
    python = base / '.venv' / 'bin' / 'python'
    python = python if python.is_file() else project_python()
    env = project_probe_env(service, root)
    env['PYTHONPATH'] = os.pathsep.join(                    # the layer: the layout, the submodule (the old one too)
        [str(base), str(base / CLACOTO_SUBMODULE_HOME), str(base / CLACOTO_SUBMODULE_DIR),
         str(base / PROJECT_LEGACY_SUBMODULE_DIR), *map(str, clacoto_tool_dirs(base))])
    done = subprocess.run([str(python), '-u', '-c', source], cwd=str(base),
                          env=env, capture_output=True, text=True, timeout=120)
    if done.returncode != 0:
        raise RuntimeError(f'the code exited with {done.returncode}: '
                           f'{done.stderr.strip()[-500:]}')
    return done.stdout


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='A piece of domain code with the environment of a raised panel, outside the container.')
    ap.add_argument('-a', '--async-code', required=True, metavar='CODE',
                    help='the code (a coroutine body is wrapped itself)')
    ap.add_argument('--service', default='uvicorn')
    ap.add_argument('--root', default='', help='the project root; empty — from the module')
    ns = ap.parse_args()
    try:
        print(project_probe(ns.async_code, ns.service, ns.root or None), end='')
    except (RuntimeError, ValueError) as err:
        raise SystemExit(f'error: {err}')
