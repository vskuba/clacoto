"""
Who holds the machine's sockets: live TCP connections — the host and every container, by name.

Search: live tcp connections of the machine, what listens where including containers, socket map of the host
Documentation: net_sockets

Sorting out "something hangs on a connection / someone is pounding an address" by hand
costs four steps: `ss -tn`, then guessing at pid's, then walking `/proc/*/fd` or docker,
and only then the answer "is it ours or a neighbor's". `net_port` answers "is the port
alive" and is deliberately without owners; here the question is different — **whose**
socket and **where** it reaches. One command: a connection table with a container column.

The host sees only its own network namespace: a container's sockets with their own netns
are not visible outside at all. That is why the tool walks both the host (`ss`) and each
raised container (its `/proc/net/tcp*`: `ss` is not found in working images).

## What is here

* `net_sockets_list` — connection rows: state, addresses, process and container.

⚠ Without privileges the process column of foreign sockets is empty: `ss` shows the
processes of its own owner. The container is still identified — `docker` answers, and
the parent chain in `/proc` is readable for any pid.
"""
import argparse
import json
import re
import subprocess

# TCP states: the code from /proc/net/tcp to the name ss prints. We count everything
# except LISTEN as a live connection; TIME_WAIT is no longer a connection, it is
# visible with `all_states`.
NET_SOCKETS_STATE = {'01': 'ESTAB', '02': 'SYN-SENT', '03': 'SYN-RECV', '04': 'FIN-WAIT-1',
                     '05': 'FIN-WAIT-2', '06': 'TIME-WAIT', '08': 'CLOSE-WAIT',
                     '09': 'LAST-ACK', '0A': 'LISTEN', '0B': 'CLOSING'}
NET_SOCKETS_ALIVE = tuple(name for code, name in NET_SOCKETS_STATE.items()
                          if code not in ('0A', '06'))  # not LISTEN and not TIME-WAIT

# A `ss -tanp` line with and without a process: state, queues, own address, peer,
# optionally `users:(("cmd",pid=N,fd=M))`.
NET_SOCKETS_ROW = re.compile(r'^(\S+)\s+\d+\s+\d+\s+(\S+)\s+(\S+)(?:\s+users:.*?pid=(\d+).*)?$')


def net_sockets_list(all_states: bool = False, grep: str = '',
                     containers: bool = True) -> list:
    """
    The machine's live TCP connections: the host and every raised container.

    Search: list tcp connections of the machine, what listens on which port, live sockets across containers

    Args:
        all_states: include LISTEN and TIME_WAIT — everything `ss -a` counts.
        grep: keep only the rows with this substring in any field.
        containers: walk the containers (`docker exec`); False — the host only.

    Returns:
        A list of `{'container', 'state', 'local', 'peer', 'pid', 'command'}` —
        `container` is empty for host rows, `pid` and `command` are empty when the
        process is not visible (a foreign owner, an inner socket of a container).

    ⚠ The row order is not guaranteed: the host and the containers are polled in
    sequence, and a connection's state changes between polls. This is a snapshot,
    not a tracker.
    """
    inits = _container_inits()
    rows = []
    for state, local, peer, pid in _ss_host():
        rows.append({'container': _pid_container(pid, inits), 'state': state,
                     'local': local, 'peer': peer, 'pid': pid,
                     'command': _command(pid)})
    if containers:
        for name in _running():
            for state, local, peer in _proc_net(name):
                rows.append({'container': name, 'state': state, 'local': local,
                             'peer': peer, 'pid': 0, 'command': ''})

    rows = [r for r in rows if all_states or r['state'] in NET_SOCKETS_ALIVE]
    if grep:
        rows = [r for r in rows if grep in ' '.join(str(v) for v in r.values())]
    return sorted(rows, key=lambda r: (r['container'], r['state'], r['peer']))


# ── implementation details ──

def _ss_host() -> list:
    """Host sockets: `(state, own address, peer, pid)`; without a process — pid 0."""
    try:
        done = subprocess.run(['ss', '-tanp'], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as err:
        raise RuntimeError(f'`ss` did not start: {err}')
    rows = []
    for line in done.stdout.splitlines():
        match = NET_SOCKETS_ROW.match(line)
        if not match:                             # the header and unparsed leftovers
            continue
        state, local, peer, pid = match.groups()
        rows.append((state, local, peer, int(pid) if pid else 0))
    return rows


def _running() -> list:
    """Names of the raised containers of all stacks; docker unavailable — empty."""
    try:
        done = subprocess.run(['docker', 'ps', '--format', '{{.Names}}'],
                              capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return []
    return done.stdout.split() if done.returncode == 0 else []


def _proc_net(name: str) -> list:
    """A container's sockets from its `/proc/net/tcp*`: `(state, own address, peer)`.

    Read with `cat`, not `ss`: iproute2 is not found in working images, while proc
    is always there. A container's refusal (it fell over, exec unavailable) — an
    empty answer: the machine's live answer matters more than one dead stack.
    """
    try:
        done = subprocess.run(['docker', 'exec', name, 'cat',
                               '/proc/net/tcp', '/proc/net/tcp6'],
                              capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return []
    rows = []
    for line in done.stdout.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        if parts[3] not in NET_SOCKETS_STATE:     # the table header is not a state
            continue
        rows.append((NET_SOCKETS_STATE[parts[3]], _hex_addr(parts[1]), _hex_addr(parts[2])))
    return rows


def _hex_addr(token: str) -> str:
    """An address from /proc: v4 — four bytes backward; v6 — four words backward.

    A v4-mapped v6 (`::ffff:...`, the docker bridge writes exactly this) folds into a
    plain IPv4 — otherwise half the table is 33-character markup, and the bridge
    address is indistinguishable from a real v6. A bare v6 goes into brackets: it has
    eight groups joined by `:`, and without brackets the address's tail and the port
    cannot be told apart by eye.
    """
    hexa, _, port = token.rpartition(':')
    port = int(port, 16)
    if len(hexa) == 8:
        return f'{_v4(hexa)}:{port}'
    if len(hexa) == 32:
        groups = []
        for word in (hexa[i:i + 8] for i in range(0, 32, 8)):
            flipped = bytes.fromhex(word)[::-1]
            groups += [flipped[:2].hex(), flipped[2:].hex()]
        if groups[:5] == ['0000'] * 5 and groups[5] == 'ffff':
            return f'{_v4_net(groups[6] + groups[7])}:{port}'   # a v4-in-v6 wrapper is v4
        return f"[{':'.join(groups)}]:{port}"
    return f'{hexa}:{port}'


def _v4(hexa: str) -> str:
    """v4 from /proc/net/tcp: four bytes lie in machine order — we flip them."""
    return '.'.join(str(byte) for byte in bytes.fromhex(hexa)[::-1])


def _v4_net(hexa: str) -> str:
    """v4 written into v6 (`::ffff:...`): the same bytes, but network order, not reversed."""
    return '.'.join(str(byte) for byte in bytes.fromhex(hexa))


def _pid_container(pid: int, inits: dict) -> str:
    """The name of the container a process belongs to: up the parents to init."""
    for _ in range(64):                           # chain depth with a margin
        if not pid:
            return ''
        if pid in inits:
            return inits[pid]
        pid = _ppid(pid)
    return ''


def _container_inits() -> dict:
    """pids of the raised containers' first processes → names (the pids are host-side)."""
    names = _running()
    if not names:
        return {}
    try:
        done = subprocess.run(['docker', 'inspect', '--format', '{{.State.Pid}} {{.Name}}',
                               *names], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return {}
    found = {}
    for line in done.stdout.splitlines():
        pid, _, name = line.partition(' ')
        if pid.isdigit():
            found[int(pid)] = name.lstrip('/')
    return found


def _ppid(pid: int) -> int:
    """The pid's parent from /proc; the parent is not visible — 0."""
    try:
        with open(f'/proc/{pid}/stat', 'rb') as handle:
            # The parent is the 4th field; the first two cannot be counted by position:
            # comm can hold a space and brackets — we split after the last `)`.
            return int(handle.read().rsplit(b')', 1)[1].split()[1])
    except (OSError, IndexError, ValueError):
        return 0


def _command(pid: int) -> str:
    try:
        with open(f'/proc/{pid}/comm', 'r') as handle:
            return handle.read().strip()
    except OSError:
        return ''


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Who holds the sockets of the machine: the TCP connections of the host and the containers.')
    ap.add_argument('--all', action='store_true', help='including LISTEN and TIME-WAIT')
    ap.add_argument('--grep', default='', help='a substring filter over any field')
    ap.add_argument('--host', action='store_true', help='do not walk the containers')
    ap.add_argument('--format', default='table', choices=['table', 'json'])
    ns = ap.parse_args()
    try:
        rows = net_sockets_list(all_states=ns.all, grep=ns.grep, containers=not ns.host)
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')

    if ns.format == 'json':
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        print(f"{'CONTAINER':<18} {'STATE':<12} {'LOCAL':<26} "
              f"{'PEER':<26} PROCESS")
        for r in rows:
            process = f'{r["command"]}({r["pid"]})' if r['pid'] else ''
            print(f"{r['container'] or 'host':<18} {r['state']:<12} {r['local']:<26} "
                  f"{r['peer']:<26} {process}")
        tally = {}
        for r in rows:
            tally[r['state']] = tally.get(r['state'], 0) + 1
        summary = ', '.join(f'{state} — {n}' for state, n in sorted(tally.items()))
        print(f"(connections: {len(rows)}; {summary})")
