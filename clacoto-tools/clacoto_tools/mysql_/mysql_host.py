"""
Where to connect to the database: inside the docker network and outside, the address differs.

Search: database address from host, docker published port, mysql host reachable, connect to mysql from machine, db host and port.
Documentation: mysql_query

`.env` describes the database as the application sees it: `MYSQL_HOST` is the compose
service name, `MYSQL_PORT` the port inside the network. From a developer machine that name
does not resolve, and outward the same port is published under a different number. Hence the
habit of going to the database through `docker exec … mysql -u… -p…`: the password in the command
line (visible in `ps`, settles into shell history), the result — an ASCII-art picture
that no machine can parse.

The module answers one question — "which address works from here": first it tries
the address from `.env` as is (that is how the application in the container sees the database), then
it asks docker which port outward the same container has published.

The container is found **by the project directory**, not by name: compose keeps it in the
label `com.docker.compose.project.working_dir`. Projects have their own names, and there are several databases on the
machine — guessing by name leads into someone else's. The directory is taken from the
main deploy (`config_root_main_root`): compose was raised there and the label stores
its path, so from a `worktree` the search still finds the container, while `docker compose`
in the same directory no longer does ("service is not running").

The `root` argument of the same functions aims them at a **neighbouring checkout**: the address, port
and credentials are taken from its `.env`, the container is found by its directory. Without it,
the habit of "peeking into the neighbour's database" stays the habit of `docker exec <neighbour>
mysql -u… -p…` with the same password in `ps`.
"""
import re
import subprocess

from clacoto_tools.config_.config_ import config_setting
from clacoto_tools.net_.net_port import net_port_free
from clacoto_tools.config_.config_root import config_root_main_root

# The compose label with the directory the project was raised from. That is how the container is found.
MYSQL_HOST_LABEL_DIR = 'com.docker.compose.project.working_dir'
MYSQL_HOST_LABEL_SERVICE = 'com.docker.compose.service'


def mysql_host_address(timeout: float = 2.0, root: str = '') -> tuple:
    """
    The working database address for the process running right now.

    Search: working db address, mysql host and port now, reachable database address, db address for this process.

    Args:
        timeout: seconds for the connectivity check at the address from `.env`.
        root: path to a **neighbouring** checkout: the address and port come from its `.env`,
            the container is found by its directory. Empty — this project.

    Returns:
        A `(host, port)` pair: either from `.env` as is, or the loopback and the port
        published outward by the container.

    Raises:
        RuntimeError: the address from `.env` does not answer and the container was not found.
    """
    host = str(config_setting('MYSQL_HOST', 'mysql', root))
    port = int(config_setting('MYSQL_PORT', '3306', root) or 3306)

    if mysql_host_reachable(host, port, timeout):
        return host, port

    published = _published_port(host, port, root)
    if published:
        return '127.0.0.1', published

    where = f"deploy '{root}'" if root else f'the project ({config_root_main_root()})'
    raise RuntimeError(
        f"Database unavailable: '{host}:{port}' from .env does not answer, and container {where} "
        f"was not found. Is compose up?")


def mysql_host_container(root: str = '') -> str:
    """
    The name of the container holding the database — for what only works inside it (a dump, a console).

    Search: which container holds the database, name of the mysql container, enter the db container name

    Args:
        root: path to a neighbouring checkout; empty — this project.

    Returns:
        The container name; empty — the container was not found or docker is unavailable.
    """
    found = _container_find(str(config_setting('MYSQL_HOST', 'mysql', root)),
                            int(config_setting('MYSQL_PORT', '3306', root) or 3306), root)
    return found[0] if found else ''


def mysql_host_reachable(host: str, port: int, timeout: float = 2.0) -> bool:
    """Whether a TCP port answers: the database is alive and the network (VPN, compose) reaches it.

    Search: is the database port answering, db alive and reachable through the vpn, tcp check of the database host
    """
    return not net_port_free(port, host=host, timeout=timeout)


# ── implementation details ──


def _published_port(service: str, container_port: int, root: str = '') -> int:
    found = _container_find(service, container_port, root)
    return found[1] if found else 0


def _container_find(service: str, container_port: int, root: str = '') -> tuple:
    """
    The project container publishing the wanted port: `(name, outward port)` or empty.

    First the service with the same name as `MYSQL_HOST` is looked for (the usual case), then —
    any project container publishing this port: the service may be named differently.
    """
    rows = _docker_ps(root)
    named = [row for row in rows if row[1] == service]

    for row in (*named, *rows):
        published = _port_parse(row[2], container_port)
        if published:
            return row[0], published
    return ()


def _docker_ps(root: str = '') -> list:
    """The project containers: a list of `(name, service, ports)`; docker unavailable — empty."""
    where = str(config_root_main_root(root))
    command = ['docker', 'ps',
               '--filter', f'label={MYSQL_HOST_LABEL_DIR}={where}',
               '--format', '{{.Names}}\t{{.Label "' + MYSQL_HOST_LABEL_SERVICE + '"}}\t{{.Ports}}']
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return []
    if done.returncode != 0:
        return []

    rows = []
    for line in done.stdout.splitlines():
        parts = line.split('\t')
        if len(parts) == 3:
            rows.append((parts[0], parts[1], parts[2]))
    return rows


def _port_parse(ports: str, container_port: int) -> int:
    """The outward port from a line like `33060/tcp, 0.0.0.0:3302->3306/tcp`; not published — 0."""
    for published, inside in re.findall(r'[^,]*?:(\d+)->(\d+)/tcp', ports):
        if int(inside) == container_port:
            return int(published)
    return 0
