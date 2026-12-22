# Machine sockets: who holds them and where they lead

> Dissecting "something hangs on a connection" or "someone is hammering one
> address" by hand means `ss -tn`, guessing pids, and walking `/proc/*/fd` or
> `docker`. `net_port` answers "is the port alive" and deliberately without
> owners; here the question is different — **whose** socket. One command gives
> the connection table of the host and of every container.

## 1. Snapshot

```python
from net_.net_sockets import net_sockets_list

net_sockets_list()                       # live TCP: ESTAB, SYN, FIN-WAIT, CLOSE-WAIT…
net_sockets_list(all_states=True)        # plus LISTEN and TIME-WAIT
net_sockets_list(grep='3306')            # substring filter over any field
net_sockets_list(containers=False)       # host only, no `docker exec`
```

Each row is `{'container', 'state', 'local', 'peer', 'pid', 'command'}`:
`container` is empty for host sockets; `pid`/`command` are empty when the
process is not visible (foreign owner, container-internal socket).

## 2. Why a walk instead of a single `ss`

The host sees **only its own** network namespace: a container socket with its
own netns is invisible from outside at all. So the tool visits two places — the
host's `ss -tanp` and `/proc/net/tcp*` of every running container (`ss` is not
installed in work images, but proc always is). A host pid collapses to a
container name: the parent chain in `/proc` climbs up to the init process from
`docker inspect`.

```bash
PYTHONPATH=. python3 -m clacoto_tools.net_.net_sockets                    # summary by state
PYTHONPATH=. python3 -m clacoto_tools.net_.net_sockets --grep CLOSE-WAIT  # stuck half-closes
PYTHONPATH=. python3 -m clacoto_tools.net_.net_sockets --all --format json
```

## Pitfalls

- **The host's `ss` is blind to foreign netns**: "no connection on the host"
  does not mean "none anywhere" — databases and panels live in containers and
  are visible only through the walk.
- **pid is empty without privileges**: `ss` shows processes of its own owner;
  the container name is still found — via docker and the parent chain.
- **A snapshot, not a tracker**: the host and containers are polled in sequence;
  state changes between polls; to watch a single address, call again.
- **TIME-WAIT is not a connection**: by default they are absent; `--all` shows
  them and LISTEN too; otherwise the feed becomes a hundred lines of junk that
  nobody was waiting for.
