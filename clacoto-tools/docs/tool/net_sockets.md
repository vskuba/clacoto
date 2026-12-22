# Machine sockets: who holds them and where they lead — snapshot TCP connections and their processes across the host and containers

> Snapshot the TCP connections of the host and every container, with the process and command when visible.

Search: who holds this tcp socket, container socket connection table, find stuck close-wait, process on port and peer, socket snapshot host and containers

## 1. What it is for

Dissecting "something hangs on a connection" or "someone is hammering one address" by hand means
`ss -tn`, guessing pids, and walking `/proc/*/fd` or `docker`. `net_port` answers whether a port
is alive and deliberately omits owners; this module answers whose socket. One command returns
the connection table of the host and every container.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_sockets
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_sockets --grep CLOSE-WAIT
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_sockets --all --format json
```

`--all` includes LISTEN and TIME-WAIT. `--grep` filters by a substring over any field. `--host`
skips the container walk. `--format json` prints rows instead of a table.

## 3. Snapshot

```python
from clacoto_tools.net_.net_sockets import net_sockets_list

net_sockets_list()                    # live TCP: ESTAB, SYN, FIN-WAIT, CLOSE-WAIT...
net_sockets_list(all_states=True)     # plus LISTEN and TIME-WAIT
net_sockets_list(grep='3306')         # substring filter over any field
net_sockets_list(containers=False)    # host only, no docker exec
```

Each row has `container`, `state`, `local`, `peer`, `pid`, and `command`. `container` is empty
for host sockets. `pid` and `command` are empty when the process is not visible.

## 4. Why a walk instead of a single ss

The host sees only its own network namespace. A container socket with its own netns is invisible
from outside. The tool visits the host's `ss -tanp` and `/proc/net/tcp*` of every running
container; `ss` is not installed in work images, but proc is. A host pid collapses to a container
name by climbing the parent chain in `/proc` to the init process from `docker inspect`.

## 5. Worked example

Find connections stuck in a half-closed state:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_sockets --grep CLOSE-WAIT
```

Then look at one address without a filter and with JSON output to correlate local, peer, pid,
and command. To watch a single address, call again; the snapshot is not a tracker.

## 6. Pitfalls

- The host's `ss` is blind to foreign netns. "No connection on the host" does not mean none
  anywhere; databases and panels live in containers.
- `pid` is empty without privileges. `ss` shows processes of its own owner; container rows still
  carry the container name from the docker walk, but a host-netns socket whose pid is hidden
  cannot be attributed to a container.
- This is a snapshot, not a tracker. State changes between polls.
- TIME-WAIT is not a connection. It is absent by default; `--all` shows it and LISTEN.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e2eeef19
net_sockets   0dff1c41
-->
