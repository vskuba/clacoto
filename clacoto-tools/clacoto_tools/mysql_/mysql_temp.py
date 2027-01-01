"""
A throwaway MySQL container for tests: one command up, one command down, nothing to keep by hand.

Search: throwaway mysql container for tests, run a mysql container in memory, temporary test database, tmpfs mysql, disposable database
Documentation: mysql_sync

Every project started a throwaway MySQL by hand for tests — a `docker run` on a
tmpfs, a wait loop, a `docker rm` at the end — and every hand copy drifts. This tool is the
one copy: `mysql_temp_up` starts a container on a tmpfs (its data never touches the disk), waits
until a real query works over TCP inside the container, and returns the connection URL;
`mysql_temp_down` removes only a container this tool started, and `mysql_temp_list`
shows those containers.

The wait copies `mysql_rehearse_doctrine`: the image restarts its server once during
initialisation, so a ping through the socket answers for the temporary server too early.
The probe is `SELECT 1` over TCP (`-h127.0.0.1`) as the given user into the given
database, inside the container — only the real server with grants answers it.

Passwords are throwaway by design. Every docker call is an argument list, never a shell,
so a password or an option cannot be split or expanded by accident. The label
`clacoto.mysql_temp=1` marks what this tool owns: `down` refuses a container without
it, and a network is removed only when it carries the label and no other container
uses it. There is never a `prune`.

CLI:

    python -m clacoto_tools.mysql_.mysql_temp up testdb --network tests-net
    python -m clacoto_tools.mysql_.mysql_temp down testdb
    python -m clacoto_tools.mysql_.mysql_temp list
"""
import argparse
import json
import re
import subprocess
import sys
import time
from urllib.parse import quote

MYSQL_TEMP_IMAGE = 'mysql:8.0'  # the disposable database image; --image overrides
MYSQL_TEMP_DATABASE = 'project'
MYSQL_TEMP_USER = 'developer'
MYSQL_TEMP_PASSWORD = 'password'
MYSQL_TEMP_TIMEOUT = 120  # seconds for the container to become ready
MYSQL_TEMP_LABEL = 'clacoto.mysql_temp'  # the mark of a container/network this tool owns
MYSQL_TEMP_LABEL_VALUE = '1'
MYSQL_TEMP_POLL_SECONDS = 1.0  # pause between readiness probes
MYSQL_TEMP_NAME_OK = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]*\Z')


def mysql_temp_up(name, *, image=MYSQL_TEMP_IMAGE, database=MYSQL_TEMP_DATABASE,
                  user=MYSQL_TEMP_USER, password=MYSQL_TEMP_PASSWORD, port=0,
                  network='', alias='mysql', options=(), timeout=MYSQL_TEMP_TIMEOUT) -> dict:
    """Start a throwaway MySQL container and wait until a real query works inside it.

    Search: start a throwaway mysql container, temporary mysql for tests on tmpfs, disposable test database up, run mysql in memory for a test, make a fresh throwaway mysql database, create a disposable mysql database for a test, recreate a throwaway mysql database

    Args:
        name: the container name; a container with this name must not exist yet.
        image: the mysql image to start.
        database: the database created inside the container.
        user: the application user created inside the container.
        password: the throwaway password for `user` (and for root).
        port: the host port to publish on 127.0.0.1; 0 lets docker pick a free one,
            and the real port is read back.
        network: a docker network to attach to; a missing network is created with
            the same label. Empty — no network, no alias.
        alias: the `--network-alias` for this container on `network`.
        options: extra arguments passed to mysqld after the image, for example
            `--sql-mode=NO_ENGINE_SUBSTITUTION`.
        timeout: seconds to wait for the first successful `SELECT 1`.

    Returns:
        `{'name', 'host', 'port', 'database', 'user', 'url', 'seconds'}` — the
        host is always `127.0.0.1` and the url is
        `mysql://<user>:<password>@127.0.0.1:<port>/<database>`.

    Raises:
        ValueError: the name is empty or not a docker container name.
        RuntimeError: a container with this name already exists, docker failed, or
            the container stopped or did not become ready. A failed start leaves nothing
            behind, and the error carries the tail of the server's log.
    """
    if not name or not MYSQL_TEMP_NAME_OK.fullmatch(str(name)):
        raise ValueError(f'container name {name!r} is not a docker container name')
    started = time.monotonic()
    if _container_inspect(name) is not None:
        raise RuntimeError(f'container {name!r} already exists — it is not touched; '
                           f'pick another name or remove it first')
    made_network = _ensure_network(network) if network else False
    argv = ['docker', 'run', '-d', '--name', name,
            '--tmpfs', '/var/lib/mysql',
            '--label', f'{MYSQL_TEMP_LABEL}={MYSQL_TEMP_LABEL_VALUE}',
            '-p', f'127.0.0.1:{int(port)}:3306',
            '-e', f'MYSQL_DATABASE={database}']
    if user != 'root':
        argv += ['-e', f'MYSQL_USER={user}', '-e', f'MYSQL_PASSWORD={password}']
    argv += ['-e', f'MYSQL_ROOT_PASSWORD={password}']
    if network:
        argv += ['--network', network]
        if alias:
            argv += ['--network-alias', alias]
    argv += [image, *options]
    mine = True
    try:
        done = _run(argv, timeout=timeout + 60)
        if done.returncode != 0:
            mine = 'already in use by container' not in (done.stderr or '')    # someone took the name meanwhile
            raise RuntimeError(f'docker run {name}: {(done.stderr or done.stdout).strip()[:300]}')
        problem = _wait_ready(name, user, password, database, timeout)
        if problem:
            tail = _logs_tail(name)
            raise RuntimeError(f'mysql container {name!r} {problem}' + (f'\n{tail}' if tail else ''))
        real_port = int(port) if int(port) else _read_port(name)
    except BaseException:                    # an interrupt too: a failed start leaves nothing behind
        if mine:
            _remove_container(name)
        if made_network:
            _run(['docker', 'network', 'rm', network], timeout=30)
        raise
    url = (f'mysql://{quote(str(user), safe="")}:{quote(str(password), safe="")}'
           f'@127.0.0.1:{real_port}/{database}')
    return {'name': name, 'host': '127.0.0.1', 'port': real_port,
            'database': database, 'user': user, 'url': url,
            'seconds': round(time.monotonic() - started, 3)}


def mysql_temp_down(name) -> dict:
    """Remove a container started by `mysql_temp_up` — only one that carries the label.

    Search: remove a throwaway mysql container, stop a temporary test database, tear down a tmpfs mysql, down a disposable database

    Args:
        name: the container name.

    Returns:
        `{'name', 'removed', 'ok', 'network', 'networks_removed', 'networks_kept'}` —
        `network` is the first network removed (or empty), the other two lists
        name every network the container was attached to.

    Raises:
        RuntimeError: no container with this name, the container carries no
            `clacoto.mysql_temp` label, or a docker call failed. An unlabelled
            container is left exactly as it was.
    """
    info = _container_inspect(name)
    if info is None:
        raise RuntimeError(f'no container named {name!r}')
    labels = ((info.get('Config') or {}).get('Labels') or {})
    if labels.get(MYSQL_TEMP_LABEL) != MYSQL_TEMP_LABEL_VALUE:
        raise RuntimeError(f'container {name!r} is not a clacoto mysql_temp container '
                           f'(label {MYSQL_TEMP_LABEL}={MYSQL_TEMP_LABEL_VALUE} missing); '
                           f'nothing was removed')
    done = _run(['docker', 'rm', '-f', '-v', name])
    if done.returncode != 0:
        raise RuntimeError(f'docker rm {name}: {(done.stderr or done.stdout).strip()[:300]}')
    networks = ((info.get('NetworkSettings') or {}).get('Networks') or {})
    removed, kept = [], []
    for network in networks:
        net_info = _network_inspect(network)
        if net_info is None:
            continue  # the network is already gone; nothing to decide
        if (net_info.get('Labels') or {}).get(MYSQL_TEMP_LABEL) != MYSQL_TEMP_LABEL_VALUE:
            kept.append(network)
            continue
        if net_info.get('Containers'):
            kept.append(network)  # other containers still use it
            continue
        done = _run(['docker', 'network', 'rm', network])
        (removed if done.returncode == 0 else kept).append(network)
    return {'name': name, 'removed': True, 'ok': True,
            'network': removed[0] if removed else '',
            'networks_removed': removed, 'networks_kept': kept}


def mysql_temp_list() -> list:
    """The containers this tool started — only the ones carrying the label.

    Search: list throwaway mysql containers, show temporary test databases, which tmpfs mysql containers exist, disposable databases running

    Returns:
        A list of `{'name', 'id', 'image', 'status', 'ports'}` for every
        container (running or stopped) with label `clacoto.mysql_temp=1`;
        empty when docker is unavailable or there is none.
    """
    try:
        done = _run(['docker', 'ps', '-a',
                     '--filter', f'label={MYSQL_TEMP_LABEL}={MYSQL_TEMP_LABEL_VALUE}',
                     '--format', '{{.Names}}\t{{.ID}}\t{{.Image}}\t{{.Status}}\t'
                                 '{{.Ports}}\t{{.Label "clacoto.mysql_temp"}}'])
    except OSError:
        return []
    if done.returncode != 0:
        return []
    rows = []
    for line in done.stdout.splitlines():
        parts = line.split('\t')
        if len(parts) != 6 or parts[5] != MYSQL_TEMP_LABEL_VALUE:
            continue
        rows.append({'name': parts[0].lstrip('/'), 'id': parts[1],
                     'image': parts[2], 'status': parts[3], 'ports': parts[4]})
    return rows


# ── implementation details ──


def _run(argv, timeout=60):
    """One docker command as a list (never a shell); the caller checks the exit code."""
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


def _container_inspect(name):
    """The container's `docker inspect` JSON (the first entry), or None when there is none."""
    try:
        done = _run(['docker', 'inspect', name], timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    try:
        parsed = json.loads(done.stdout)
    except ValueError:
        return None
    if isinstance(parsed, list):
        return parsed[0] if parsed else None
    return parsed if isinstance(parsed, dict) else None


def _network_inspect(network):
    """The network's `docker network inspect` JSON (the first entry), or None when there is none."""
    try:
        done = _run(['docker', 'network', 'inspect', network], timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    try:
        parsed = json.loads(done.stdout)
    except ValueError:
        return None
    if isinstance(parsed, list):
        return parsed[0] if parsed else None
    return parsed if isinstance(parsed, dict) else None


def _ensure_network(network):
    """Create `network` with the tool label when it does not exist yet; True when it was created here."""
    if _network_inspect(network) is not None:
        return False
    done = _run(['docker', 'network', 'create',
                 '--label', f'{MYSQL_TEMP_LABEL}={MYSQL_TEMP_LABEL_VALUE}', network])
    if done.returncode != 0:
        raise RuntimeError(f'docker network create {network}: '
                           f'{(done.stderr or done.stdout).strip()[:300]}')
    return True


def _read_port(name):
    """The host port docker published for the container's 3306 (from `docker port`)."""
    done = _run(['docker', 'port', name, '3306'], timeout=30)
    match = re.search(r':(\d+)', done.stdout or '')
    if not match:
        raise RuntimeError(f'docker port {name}: no published port in '
                           f'{(done.stderr or done.stdout).strip()[:200]}')
    return int(match.group(1))


def _wait_ready(name, user, password, database, timeout):
    """Empty once `SELECT 1` over TCP as `user` into `database` answers inside the container, else what went wrong.

    A server that stopped (a wrong option) is told at once, not after the whole timeout.
    """
    deadline = time.monotonic() + timeout
    while True:
        try:
            done = _run(['docker', 'exec', name, 'mysql', '-h127.0.0.1',
                         f'-u{user}', f'-p{password}', '-N', '-e', 'SELECT 1', database],
                        timeout=10)
            if done.returncode == 0 and (done.stdout or '').strip() == '1':
                return ''
        except (OSError, subprocess.SubprocessError):
            pass
        state = (_container_inspect(name) or {}).get('State') or {}
        if state.get('Running') is False:
            return f'stopped with exit code {state.get("ExitCode")}'
        if time.monotonic() >= deadline:
            return f'did not become ready within {timeout:g} seconds'
        time.sleep(MYSQL_TEMP_POLL_SECONDS)


def _logs_tail(name):
    """The last 50 lines of the container log, or empty when the log is unreadable."""
    try:
        done = _run(['docker', 'logs', '--tail', '50', name], timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ''
    return ((done.stdout or '') + (done.stderr or '')).strip()    # the server writes to both


def _join_option_values(argv):
    """Glue `--option --sql-mode=…` into `--option=--sql-mode=…`: argparse would read the value as a flag."""
    joined = []
    index = 0
    while index < len(argv):
        if argv[index] == '--option' and index + 1 < len(argv):
            joined.append('--option=' + argv[index + 1])
            index += 2
        else:
            joined.append(argv[index])
            index += 1
    return joined


def _remove_container(name):
    """Best-effort removal of the container just started; a failure leaves the error to the caller."""
    try:
        _run(['docker', 'rm', '-f', '-v', name], timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass


def _main(argv) -> int:
    argv = _join_option_values(argv)
    parser = argparse.ArgumentParser(prog='mysql_temp',
                                     description='A throwaway MySQL container for tests on a tmpfs.')
    subparsers = parser.add_subparsers(dest='command', required=True)
    up = subparsers.add_parser('up', help='start a throwaway MySQL container and wait until it answers')
    up.add_argument('name', help='the container name')
    up.add_argument('--image', default=MYSQL_TEMP_IMAGE, help='the mysql image')
    up.add_argument('--database', default=MYSQL_TEMP_DATABASE, help='the database created inside')
    up.add_argument('--user', default=MYSQL_TEMP_USER, help='the application user created inside')
    up.add_argument('--password', default=MYSQL_TEMP_PASSWORD, help='the throwaway password')
    up.add_argument('--port', type=int, default=0, help='host port on 127.0.0.1; 0 lets docker pick one')
    up.add_argument('--network', default='', help='docker network to attach to; created when missing')
    up.add_argument('--alias', default='mysql', help='network alias for the container')
    up.add_argument('--option', action='append', default=[], metavar='X',
                    help='an argument passed to mysqld (repeatable)')
    up.add_argument('--timeout', type=float, default=MYSQL_TEMP_TIMEOUT,
                    help='seconds to wait for the first successful SELECT 1')
    down = subparsers.add_parser('down', help='remove a container started by up')
    down.add_argument('name', help='the container name')
    subparsers.add_parser('list', help='list containers started by up')
    args = parser.parse_args(argv)
    if args.command == 'up':
        try:
            result = mysql_temp_up(args.name, image=args.image, database=args.database,
                                   user=args.user, password=args.password, port=args.port,
                                   network=args.network, alias=args.alias,
                                   options=args.option, timeout=args.timeout)
        except (RuntimeError, ValueError) as err:
            print(f'error: {err}', file=sys.stderr)
            return 1
        print(result['url'])
        print(f'remove: python -m clacoto_tools.mysql_.mysql_temp down {args.name}')
        return 0
    if args.command == 'down':
        try:
            result = mysql_temp_down(args.name)
        except RuntimeError as err:
            print(f'error: {err}', file=sys.stderr)
            return 1
        print(f'removed {result["name"]}')
        return 0
    rows = mysql_temp_list()
    for row in rows:
        print(row['name'])
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
