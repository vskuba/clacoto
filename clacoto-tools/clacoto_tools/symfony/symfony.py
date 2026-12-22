"""
Symfony project console commands (php-fpm in docker-compose) from Python: run, one-off php84 run.

Search: bin/console from python, symfony console in the php-fpm container, console command of a docker symfony project, check verify validate monolog handler levels in the built Symfony container, check monolog handler levels in the built Symfony container
Documentation: symfony

"bin/console from the host shell is unusable: the container's config cache is built
at `compose up`, and a one-off `docker run` without memory_limit/xdebug gives
`Allowed memory exhausted` or xdebug.start_with_request" — the entry point is the
same php-fpm container and the same build, not the host php; v2 `docker compose` is
preferred — v1 `docker-compose` breaks container recreation with
`KeyError: 'ContainerConfig'`.

The module knows nothing about any specific project: it looks for the root via
`bin/console`, and the container and console-binary path come from arguments
(defaults — the payment-gateway stack).
"""
import os
import re
import shutil
import subprocess

# ── constants ──

SYMFONY_CONSOLE_BIN = '/usr/src/app/bin/console'  # path of the console binary INSIDE the container
SYMFONY_PHP_CONTAINER = 'php-fpm'  # name of the php-fpm service in the project's docker-compose
SYMFONY_PHP84_INI = ('memory_limit=2048M', 'error_reporting=2437', 'xdebug.mode=debug',
                     'xdebug.start_with_request=yes')  # "php84: memory_limit=2048M, error_reporting=2437, xdebug.mode=debug"

# ── module public API ──


def symfony_project_root(cwd: str = None, max_up: int = 8) -> tuple:
    """Find a Symfony project root: the directory with `bin/console`, walking up.

    Search: find the symfony project root, walk up to the bin/console directory, where is this symfony project on disk

    Args:
        cwd: start directory (os.getcwd() by default).
        max_up: how many directories up to walk.

    Returns:
        (path, None) or (None, 'error text').
    """
    root = os.path.abspath(cwd or os.getcwd())
    for _ in range(max_up):
        if os.path.isfile(os.path.join(root, 'bin', 'console')):
            return root, None
        parent = os.path.dirname(root)
        if parent == root:
            break
        root = parent
    return None, f'Symfony root not found (up to {max_up}): no bin/console in {cwd or os.getcwd()}'


def symfony_console_run(args: str, cwd: str = None, timeout: int = 180,
                        container: str = SYMFONY_PHP_CONTAINER,
                        console_bin: str = SYMFONY_CONSOLE_BIN, env: dict = None) -> tuple:
    """Run a console command in the php-fpm container (compose exec, v2 preferred).

    Search: run a symfony console command, bin console in the live container, doctrine command without memory exhausted, check verify validate monolog handler levels in the built Symfony container, check monolog handler levels in the built Symfony container

    "php-fpm from docker-compose exec: the container's config cache is built at
    `up`, while a one-off `docker run` without memory_limit/xdebug.mode=debug
    fatals at the first `$this->getDoctrine()`" — hence exec of a live
    container, not run.

    Args:
        args: argument string after `bin/console` (`-e=test` and options go here).
        cwd: project directory (find it by default).
        timeout: process timeout, seconds.
        container: name of the php-fpm service in the project's docker-compose.
        console_bin: path of the console binary inside the container.
        env: environment for the child process (os.environ by default).

    Returns:
        (rc, stdout, err) — err None when rc==0; err is text when the command never ran.
    """
    root, err = symfony_project_root(cwd)
    if err:
        return None, None, err
    compose = 'docker compose' if shutil.which('docker') and _symfony_compose_v2() else 'docker-compose'
    # ⚠ `cd {root} &&`, as in symfony_compose_run and symfony_console_php84_run:
    # compose looks for its stack from the current process directory — without the
    # cd it takes a foreign one (or refuses), even though the root is already found.
    argv = f'cd {root} && {compose} exec -T {container} php {console_bin} {args}'
    proc = subprocess.run(argv, shell=True, capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, **(env or {})})
    if proc.returncode != 0:
        return proc.returncode, proc.stdout, f'console returned {proc.returncode}: ' \
                                            f'{(proc.stderr or proc.stdout).strip()[:300]}'
    return proc.returncode, proc.stdout, None


def symfony_console_php84_run(args: str, cwd: str = None, timeout: int = 300,
                              ini: tuple = SYMFONY_PHP84_INI, memory_limit: str = '2048M',
                              image: str = '', env: dict = None) -> tuple:
    """One-off console run outside the container: `docker run --rm -i` with php84 ini (pass-through).

    Search: one-off console run without bringing the stack up, docker run symfony console, console in a fresh checkout or ci

    When the container is not up (fresh checkout, CI) — `docker compose up` is
    expensive, while `docker run --rm -i php -d memory_limit=2048M,... bin/console`
    gives the same php84+xdebug without bringing the stack up.

    Args:
        args: argument string after `bin/console`.
        cwd: project directory (find it by default).
        timeout: process timeout, seconds.
        ini: php ini flags (one `-d` per flag).
        memory_limit: `memory_limit=` for `-d` (0 — no limit).
        image: php image; empty — take `image:` from docker-compose.yml.
        env: environment for the child process.

    Returns:
        (rc, stdout, err) — err None when rc==0.
    """
    root, err = symfony_project_root(cwd)
    if err:
        return None, None, err
    if not image:
        image, err = _symfony_php_image(root)
        if err:
            return None, None, err
    # ⚠ memory_limit — a `memory_limit=…` directive, and IT LANDS LAST: php
    # applies the last `-d`, and a bare `4096M` without the key is also a format
    # error; in the old order the limit from `ini` overrode the requested one.
    flags = tuple(f for f in ini if not str(f).startswith('memory_limit='))
    if memory_limit:
        flags += (f'memory_limit={memory_limit}',)
    ini_argv = ' '.join(f'-d {flag}' for flag in flags)
    argv = f'cd {root} && docker run --rm -i {image} php {ini_argv} {SYMFONY_CONSOLE_BIN} {args}'
    proc = subprocess.run(argv, shell=True, capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, **(env or {})})
    if proc.returncode != 0:
        return proc.returncode, proc.stdout, f'console (one-off) returned {proc.returncode}: ' \
                                             f'{(proc.stderr or proc.stdout).strip()[:300]}'
    return proc.returncode, proc.stdout, None


def symfony_compose_run(argv: str, cwd: str = None, timeout: int = 180, env: dict = None) -> tuple:
    """Run an arbitrary command inside the php-fpm service (`compose run`/`exec`).

    Search: run an arbitrary command in php-fpm, compose exec in the symfony service, composer command inside the container

    Args:
        argv: argument string after `exec -T php-fpm`.
        cwd: project directory.
        timeout: process timeout, seconds.
        env: environment for the child process.

    Returns:
        (rc, stdout, err) — err None when rc==0.
    """
    root, err = symfony_project_root(cwd)
    if err:
        return None, None, err
    compose = 'docker compose' if shutil.which('docker') and _symfony_compose_v2() else 'docker-compose'
    proc = subprocess.run(f'cd {root} && {compose} exec -T {SYMFONY_PHP_CONTAINER} {argv}',
                          shell=True, capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, **(env or {})})
    if proc.returncode != 0:
        return proc.returncode, proc.stdout, f'{argv.split()[0]} returned {proc.returncode}: ' \
                                            f'{(proc.stderr or proc.stdout).strip()[:300]}'
    return proc.returncode, proc.stdout, None



# ── implementation details ──


def _symfony_compose_v2() -> bool:
    """Is the v2 `docker compose` plugin there (v1 breaks recreation on ContainerConfig)."""
    return subprocess.run('docker compose version >/dev/null 2>&1', shell=True).returncode == 0


def _symfony_php_image(root: str) -> tuple:
    """Find the php image in the project's docker-compose.yml (image: of the php-fpm service)."""
    for compose_file in ('docker-compose.yml', 'docker-compose.yaml', 'docker-compose.override.yml'):
        path = os.path.join(root, compose_file)
        if not os.path.isfile(path):
            continue
        try:
            text = open(path, 'r', encoding='utf-8').read()
        except OSError as err:
            return None, f'docker-compose.yml unreadable ({path}): {err}'
        block = text.replace('\r\n', '\n')
        m = re.search(rf'^\s*{SYMFONY_PHP_CONTAINER}\s*:\s*$(?:\n\s+#.*$)*\n\s+image:\s*(\S+)',
                       block, re.M)
        if m:
            return m.group(1), None
    return None, f'php image not found in docker-compose.yml ({root}): add image to {SYMFONY_PHP_CONTAINER}'


if __name__ == '__main__':
    import argparse
    import sys

    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('cmd', choices=('root', 'run'), help='what to show')
    _P.add_argument('--args', default='', help='console arguments (after bin/console)')
    _P.add_argument('--cwd', default=None, help='project directory')
    _C = _P.parse_args()
    if _C.cmd == 'root':
        _root, _err = symfony_project_root(_C.cwd)
        if _err:
            print(f'error: {_err}', file=sys.stderr)
            raise SystemExit(1)
        print(_root)
    else:
        _rc, _out, _err = symfony_console_run(_C.args, _C.cwd)
        if _err:
            print(f'error: {_err}', file=sys.stderr)
            raise SystemExit(1)
        print(_out, end='')
    raise SystemExit(0)
