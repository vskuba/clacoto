"""
The task panel over a worktree: raise it, wait for health, take it down — and the links stay intact.

Search: raise task worktree panel, task server over a worktree, php suites on a copy, worktree test run.
Documentation: project_worktree

The task checkout is temporary: the container mounts its directory instead of the repository, and
while the directory has no links to host paths (`.env`, `.venv`, the shared layer), the container
sees an empty `/app` and dies with `Could not import module`, which says nothing about a vanished
worktree. The links and the directory variable were substituted by hand, a new compose network was
created — and the machine, which already has nearly thirty bridge networks, answered with "all
predefined address pools have been fully subnetted".

Here the whole circle is: check the links, raise the service from the root of the **main**
checkout (compose remembers the project by its directory — the network is taken ready-made), pass
the task directory path through a variable, wait for `/health`, return the base url for the suites.
On the way out — take the service down before the directory is deleted.

The second path is `project_worktree_test`: a **one-off** server for one's own copy and a test run
against it. There is one task service per machine (the QA pipeline), while there may be several
parallel copies (tasks handed to subagents with `--worktree`) — each of them needs its own.

The third is for PHP projects, which have no permanent task service: the suite (`phpunit`,
`behat`, `phpcs`, `psalm`) is run by a php-fpm container over the copy, not over the main checkout
where `compose exec` habitually mounts it. The mechanics —
`php_/php_worktree.py`.

```bash
python3 -m clacoto.project.project_worktree test tests/test_x.py --worktree <copy>
python3 -m clacoto.project.project_worktree test <repo> --worktree <copy> --suite phpunit --filter AcmePay
```
"""
import argparse
import asyncio
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile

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
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto_tools.http_.http_pool import http_pool_client
from clacoto_tools.config_.config_root import config_root_git
from clacoto_tools.php_.php_worktree import php_worktree_test, php_worktree_up

# What must be a link in the task directory: compose mounts the task directory
# wholesale, and symlinks from the main checkout do not travel into it — without them `.env`
# is empty, the interpreter is the wrong one, the shared layer is invisible.
PROJECT_WORKTREE_LINKS = ('.env', '.env.local', '.venv', 'clacoto', 'py_modules')

# The name of the variable compose takes the task directory from. Another project calls it by its
# own name — which is why the name is shareable rather than hard-coded.
PROJECT_WORKTREE_DIR_VAR = 'PROJECT_TASK_WORKTREE_DIR'


async def project_worktree_up(worktree: str = '', service: str = 'uvicorn_task',
                              dir_var: str = PROJECT_WORKTREE_DIR_VAR,
                              links: tuple = PROJECT_WORKTREE_LINKS,
                              timeout: float = 120) -> str:
    """Raise the task server over the task directory and return its base url.

    Search: raise the task server over a worktree, task panel url from a copy, php stack over a worktree.

    The service is looked for in the compose project of the **main** checkout (its root is the
    shared `.git` of the task directory, not the place of the module; that is why the network is
    taken ready-made instead of a new one being created), it is raised with the task directory in
    `dir_var`, waits for `/health` and gives out the address of its published port — the same way
    the suites take `BASE_URL`. PHP projects (composer.json, a php service in compose, no task
    service) take another path: a permanent server does not exist there — the stack of the main
    checkout is raised, and a one-off container runs the suite
    (`php_worktree_up`).

    Args:
        worktree: the task directory; empty — the current one (usually it is the one taken down).
        service: a substring of the task compose service name.
        dir_var: the name of the environment variable compose takes the directory from.
        links: what the task directory lacks from the main checkout root.
        timeout: seconds for the raise and for health.

    Returns:
        the base url of the raised task panel — for the `BASE_URL` of the suites.

    ⚠⚠ The task directory is temporary: the service outlives its directory and mounts the point
    again on the next start. Removed the directory — take the service down with
    `project_worktree_down()` instead of leaving a container over an empty `/app`.
    """
    wt = Path(worktree or Path.cwd()).resolve()
    root = _main_of(wt)
    if (root / 'composer.json').is_file() and service not in _compose_services(root):
        # A PHP/Symfony project: its compose has no task service (the python default) —
        # the copy symlink links are not needed either, the suite mounts everything itself.
        return php_worktree_up(str(root))
    _ensure_links(wt, root, links)

    env = {**os.environ, dir_var: str(wt)}
    row = _found(_ps(root), service)
    name = _name(row) if row else service
    cmd = ['restart', name] if row else ['up', '-d', service]
    subprocess.run(['docker', 'compose', *cmd], cwd=str(root), env=env,
                   check=True, capture_output=True, text=True, timeout=timeout)

    return await _alive(_base(_found(_ps(root), name)), timeout=timeout)


def project_worktree_down(service: str = 'uvicorn_task') -> str:
    """Take the task service down: the container no longer hangs over a deleted directory.

    Search: take the task service down, containers gone over a deleted directory, tear down the worktree services
    """
    root = _main_of(Path.cwd())
    row = _found(_ps(root), service)
    name = _name(row) if row else service
    for cmd in (['stop', name], ['rm', '-f', name]):
        subprocess.run(['docker', 'compose', *cmd], cwd=str(root),
                       check=True, capture_output=True, text=True, timeout=60)

    return f'the service {name} is down'


def project_worktree_test(targets: list, worktree: str = '', service: str = 'uvicorn_task',
                          pytest_args: list = None, timeout: float = 120,
                          test_timeout: float = 1800) -> dict:
    """Run the tests on the code of one's own copy of the repo: a one-off server of one's own, the suite against it, cleanup.

    Search: run the suite against an isolated server copy, tests of this worktree with its own server, one-off test run for the copy

    The server is a container of the same image as `service` in the main checkout compose, with the
    same network, variables and command, but with the copy instead of `/app`, on a free loopback
    port and under its own name: parallel copies disturb neither each other nor the common task
    server. The suite runs from the host with the main checkout interpreter (`.venv`), `BASE_URL`
    points at this server; the container is taken down whatever the outcome.

    Args:
        targets: what to run — test files/directories relative to the copy.
        worktree: the copy directory; empty — the current one.
        service: the compose service whose description is taken as the pattern.
        pytest_args: extra pytest flags (`['-k', 'x']`).
        timeout: seconds for raising the server; test_timeout for the suite itself.

    Returns:
        `{code, output, base}` — the pytest exit code (0 — green), the tail of output, the address.

    ⚠ The database is shared with the main stand: the tests, as always, create and clean their
    data themselves. ⚠ The `.env` secrets go into the container as a 600 file, not as `docker run`
    arguments: a command line is visible in `ps`.
    """
    wt = Path(worktree or Path.cwd()).resolve()
    root = _main_of(wt)
    _ensure_links(wt, root, PROJECT_WORKTREE_LINKS)
    spec, network = _service_spec(root, service, wt)
    name = f'{service}-{secrets.token_hex(3)}'
    shared = _empty_submodules(wt, root)
    _run_container(name, spec, network, wt, shared)
    try:
        try:
            base = asyncio.run(_alive(_published(name), timeout=timeout))
        except (TimeoutError, ValueError) as error:
            logs = subprocess.run(['docker', 'logs', '--tail', '25', name], capture_output=True,
                                  text=True, timeout=20)
            raise TimeoutError(f'{error}\nthe container journal:\n{(logs.stdout + logs.stderr)[-3000:]}') from error
        env = {**os.environ, 'BASE_URL': base}
        shim = tempfile.mkdtemp(prefix='worktree-shim-')
        env['PYTHONPATH'] = _host_pythonpath(spec, root, shared, shim, env.get('PYTHONPATH', ''))
        python = str(root / '.venv' / 'bin' / 'python3')
        done = subprocess.run([python, '-m', 'pytest', *targets, '-q', *(pytest_args or [])],
                              cwd=str(wt), env=env, capture_output=True, text=True, timeout=test_timeout)
        output = (done.stdout + done.stderr)[-6000:]
        return {'code': done.returncode, 'output': output, 'base': base}
    finally:
        _give_back(name, shared)
        subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=60)
        if 'shim' in locals():
            shutil.rmtree(shim, ignore_errors=True)


# ── implementation details ──

def _service_spec(root: Path, service: str, worktree: Path) -> tuple:
    """The service description from `docker compose config` of the main checkout and the name of its network."""
    env = {**os.environ, PROJECT_WORKTREE_DIR_VAR: str(worktree)}
    done = subprocess.run(['docker', 'compose', '--profile', '*', 'config', '--format', 'json'],
                          cwd=str(root), env=env, capture_output=True, text=True, timeout=60)
    config = json.loads(done.stdout or '{}')
    spec = (config.get('services') or {}).get(service)
    if not spec:
        raise ValueError(f'there is no service {service!r} in the compose of the main checkout {root}')
    if not spec.get('image') and spec.get('build'):
        # ⚠ A service described only by `build:`: `config --format json` does not fill in **the
        # default name of its image**, while `docker run` wants it — a KeyError out of nowhere.
        # Compose names such an image `<project>-<service>`, where the project is the `name:` from
        # the file or the directory; we take the same rule. The image must be built
        # (`compose build`), otherwise `docker run` says so in words.
        spec['image'] = f"{config.get('name') or root.name.lower()}-{service}"
    nets = list((spec.get('networks') or {}).keys())
    network = ((config.get('networks') or {}).get(nets[0]) or {}).get('name') if nets else None
    return spec, network


def _empty_submodules(worktree: Path, root: Path) -> list:
    """Submodules (`.gitmodules`) that are empty in the copy — `git worktree add` does not create them — but alive in the main checkout.

    ⚠ Not as a link in the copy: git would see a substituted directory, the copy turns "dirty" —
    the cleanup would not remove it and `land` would carry it into a commit. They are supplied by
    mounting and by `PYTHONPATH`.
    """
    names = config_root_git(root, 'config', '--file', '.gitmodules', '--get-regexp', r'\.path$') or ''
    paths = [line.split(maxsplit=1)[1] for line in names.splitlines() if ' ' in line]
    rows = []
    for one in dict.fromkeys([*paths, *PROJECT_WORKTREE_LINKS]):
        here, there = worktree / one, root / one
        if here.is_dir() and not here.is_symlink() and not any(here.iterdir()) and there.is_dir():
            rows.append(one)
    return rows


def _host_pythonpath(spec: dict, root: Path, shared: list, shim: str, inherited: str) -> str:
    """The suite `PYTHONPATH` on the host — the same layout the application has inside the container.

    Submodules that are empty in the copy are laid in through links into a temporary `shim`
    folder: the package (`dashboard.src…`) is found through it, and the copy stays untouched. The
    container `PYTHONPATH` entries of the form `/app/<submodule>` (`/app/clacoto`) are directories
    of the main checkout. ⚠ Not the whole submodule root: `dashboard` has its own `src` inside and
    it would shadow the project `src` — `No module named 'src.ai'`.
    """
    for one in shared:
        link = os.path.join(shim, one)               # a nested path (`.clacoto/core`) — with its parents
        os.makedirs(os.path.dirname(link), exist_ok=True)
        os.symlink(root / one, link)
    rows = [shim]
    for entry in _container_pythonpath(spec).split(':'):
        name = entry[len('/app/'):] if entry.startswith('/app/') else ''
        if name in shared:
            rows.append(str(root / name))
    return os.pathsep.join([*rows, inherited]).rstrip(os.pathsep)


def _container_pythonpath(spec: dict) -> str:
    """The application `PYTHONPATH`: from the service description, and if it is not there — from the image itself."""
    value = (spec.get('environment') or {}).get('PYTHONPATH')
    if value:
        return str(value)
    done = subprocess.run(['docker', 'image', 'inspect', spec.get('image') or '', '--format',
                           '{{range .Config.Env}}{{println .}}{{end}}'],
                          capture_output=True, text=True, timeout=30)
    for line in (done.stdout or '').splitlines():
        if line.startswith('PYTHONPATH='):
            return line.split('=', 1)[1]
    return ''


def _give_back(name: str, shared: list) -> None:
    """Hand back to the owner of the copy what the container (root) created there: the `data/log` journals and the rest.

    ⚠ Otherwise `git worktree remove` fails with "Permission denied" and the copy cleanup stops.
    The main checkout submodules mounted into `/app` are not touched.
    """
    skip = ' '.join(f"-path /app/{one} -prune -o" for one in shared)
    script = f"find /app -xdev {skip} -user 0 -print0 | xargs -0 -r chown {os.getuid()}:{os.getgid()}"
    subprocess.run(['docker', 'exec', name, 'sh', '-c', script], capture_output=True, timeout=120)


def _run_container(name: str, spec: dict, network: str, worktree: Path, shared: list = ()) -> None:
    """`docker run -d` from the service description: the copy at `/app`, a free loopback port."""
    cmd = ['docker', 'run', '-d', '--name', name, '-p', '127.0.0.1::8000']
    if network:
        cmd += ['--network', network]
    for volume in spec.get('volumes') or []:
        source = str(worktree) if volume.get('target') == '/app' else volume.get('source')
        cmd += ['-v', f"{source}:{volume['target']}"]
    root = _main_of(worktree)
    for one in shared:
        cmd += ['-v', f'{root / one}:/app/{one}']
    for host in spec.get('extra_hosts') or []:
        cmd += ['--add-host', host.replace('=', ':', 1)]
    with tempfile.NamedTemporaryFile('w', suffix='.env', delete=False) as handle:
        os.chmod(handle.name, 0o600)
        for key, value in (spec.get('environment') or {}).items():
            if value is not None and '\n' not in str(value):
                handle.write(f'{key}={value}\n')
    try:
        command = spec.get('command') or []
        subprocess.run(cmd + ['--env-file', handle.name, spec['image'], *command],
                       check=True, capture_output=True, text=True, timeout=120)
    finally:
        os.unlink(handle.name)


def _published(name: str) -> str:
    """The loopback address of the container by its published port 8000."""
    done = subprocess.run(['docker', 'port', name, '8000/tcp'], capture_output=True, text=True, timeout=20)
    line = (done.stdout or '').splitlines()[0] if done.stdout else ''
    if not line:
        raise ValueError(f'the container {name} has no published port')
    return f'http://127.0.0.1:{line.rsplit(":", 1)[-1]}'


def _main_of(checkout: Path) -> Path:
    """The main checkout root for this checkout — the parent of the shared `.git`.

    ⚠ Not `config_root_main_root()`: that one takes the root from the place of the **module**, while
    here the root of the **checkout passed in** is needed — git answers `--git-common-dir` from the
    copy itself, wherever this module was loaded from.
    """
    common = config_root_git(checkout, 'rev-parse', '--git-common-dir')
    if not common:
        return checkout
    path = Path(common)
    if not path.is_absolute():
        path = (checkout / path).resolve()
    return path.parent if path.name == '.git' else checkout


def _ensure_links(worktree: Path, root: Path, links: tuple) -> None:
    """Whatever the task directory lacks from the main checkout becomes its symlink to the host."""
    for one in links:
        here, there = worktree / one, root / one
        if here.is_symlink() or here.exists() or not there.exists():
            continue
        here.symlink_to(there)


def _ps(root: Path) -> list:
    """The lines of `docker compose ps --format json` from the main checkout root."""
    done = subprocess.run(['docker', 'compose', 'ps', '--format', 'json'],
                          cwd=str(root), capture_output=True, text=True,
                          timeout=20)
    rows = []
    for line in (done.stdout or '').splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def _compose_services(root: Path) -> list:
    """The service names of the compose project from the `root` directory; no compose — an empty list."""
    done = subprocess.run(['docker', 'compose', 'config', '--services'],
                          cwd=str(root), capture_output=True, text=True, timeout=60)
    return (done.stdout or '').split()


def _found(rows: list, service: str) -> dict:
    """The raised ps line by a substring of the service name; empty — the service is not raised."""
    for row in rows:
        if service in _name(row):
            return row
    return {}


def _name(row: dict) -> str:
    """The service name from a ps line: `Service`, and in older formats — from `Names`."""
    if row.get('Service'):
        return row['Service']
    return (row.get('Names') or [''])[0].lstrip('/')


def _base(row: dict) -> str:
    """The http address of the panel from its ps line: the first published port.

    ⚠ `Ports` in this format is the string `'0.0.0.0:8013->8000/tcp, ...'`, not a list: walking it
    character by character finds nothing in the `->` and loses the port.
    """
    ports = row.get('Ports') or ''
    for part in (ports if isinstance(ports, str) else ','.join(ports)).split(','):
        if '->' in part:
            return f'http://127.0.0.1:{part.split("->")[0].rsplit(":", 1)[-1]}'
    raise ValueError(f'the panel {_name(row)!r} has no published port in ps')


async def _alive(base: str, timeout: float) -> str:
    """Wait for a `/health` answer: any answer is a sign of a live application.

    ⚠ The task panel runs under a guardian and answers **401** on `/health`: waiting for 2xx the
    way `uvicorn_dev_health` does means never waiting it out. Here connection refused is the true
    sign of death, while any HTTP answer means alive.
    """
    deadline = asyncio.get_running_loop().time() + timeout
    last = ''
    while True:
        try:
            async with http_pool_client(timeout=3) as c:
                await c.get(f'{base}/health')
            return base                      # any HTTP answer means the panel is alive
        except Exception as err:
            last = str(err) or type(err).__name__
        if asyncio.get_running_loop().time() >= deadline:
            raise TimeoutError(f'the panel {base} gave no sign of life within '
                               f'{timeout:g} s: {last}')
        await asyncio.sleep(0.5)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='The task panel over a worktree: raise it and wait for '
                    'health, take it down.')
    ap.add_argument('command', choices=['up', 'down', 'test'],
                    help='up — raise it over the directory and return the base url '
                         '(for a PHP project — the stack of the main checkout); '
                         'down — take the service down; test — own server and tests on it')
    ap.add_argument('targets', nargs='*', help='test: test files or directories; '
                    'up: the task directory (like --worktree too)')
    ap.add_argument('-k', default='', help='test: the pytest -k filter')
    ap.add_argument('--worktree', default='', help='the task directory; empty — '
                    'the current one')
    ap.add_argument('--service', default='uvicorn_task',
                    help='a substring of the compose service name')
    ap.add_argument('--suite', choices=['phpunit', 'behat', 'phpcs', 'psalm'], default='',
                    help='test: a PHP suite over the copy instead of a server with pytest; '
                         'the positional argument is the main checkout of the repo')
    ap.add_argument('--filter', default='', help='test --suite: phpunit --filter / behat --name')
    ap.add_argument('--path', default='', help='test --suite: the feature/suite path (behat, phpunit)')
    ap.add_argument('--timeout', type=float, default=None,
                    help='seconds (120 for the server, 3600 for a PHP suite)')
    ns = ap.parse_args()
    try:
        if ns.command == 'test' and ns.suite:
            result = php_worktree_test(*(ns.targets or [''])[:1], ns.worktree, ns.suite,
                                       ns.filter, ns.path, ns.timeout or 3600)
            print(result['digest'])
            print(f'journal: {result["log"]}')
            raise SystemExit(result['code'])
        if ns.command == 'test':
            result = project_worktree_test(ns.targets or ['tests'], ns.worktree, ns.service,
                                           ['-k', ns.k] if ns.k else None, timeout=ns.timeout or 120)
            print(result['output'])
            raise SystemExit(result['code'])
        if ns.command == 'up':
            wt = ns.worktree or next((one for one in ns.targets
                                      if one and Path(one).is_dir()), '')
            print(asyncio.run(project_worktree_up(
                wt, ns.service, timeout=ns.timeout or 120)))
        else:
            print(project_worktree_down(ns.service))
    except (RuntimeError, TimeoutError, ValueError) as err:
        raise SystemExit(f'error: {err}')
