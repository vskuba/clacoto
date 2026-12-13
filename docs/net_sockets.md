# The machine's sockets: who holds and who reaches where

> Analyzing "something hangs on a connection" or "someone hammers one address" by hand —
> that is `ss -tn`, guessing pid's and walking `/proc/*/fd` or `docker`. `net_port`
> answers "is the port alive" and deliberately without owners; here the question is other —
> **whose** socket. One command gives the table of the host's and of every container's connections.

## 1. The snapshot

```python
from net_.net_sockets import net_sockets_list

net_sockets_list()                       # live TCP: ESTAB, SYN, FIN-WAIT, CLOSE-WAIT…
net_sockets_list(all_states=True)        # plus LISTEN and TIME-WAIT
net_sockets_list(grep='3306')            # a substring filter over any field
net_sockets_list(containers=False)       # the host only, without `docker exec`
```

Every line — `{'container', 'state', 'local', 'peer', 'pid', 'command'}`:
`container` is empty for the host's, `pid`/`command` are empty when the process is not visible
(a foreign owner, a container's internal socket).

## 2. Why a walk, not one `ss`

The host sees **only its own** network space: a container's socket with its own
netns is not visible outside at all. Therefore the tool walks two places — the host's
`ss -tanp` and `/proc/net/tcp*` of every raised container (`ss` is not found in working
images, but proc always is). The host pid collapses into the container's name:
the parent chain in `/proc` is climbed to the init process from
`docker inspect`.

```bash
PYTHONPATH=. python3 -m net_.net_sockets                    # a summary by states
PYTHONPATH=. python3 -m net_.net_sockets --grep CLOSE-WAIT  # stuck half-closes
PYTHONPATH=. python3 -m net_.net_sockets --all --format json
```

## Rakes

- **the host's `ss` is blind to a foreign netns**: "there is no connection in the host" does not mean
  "it is nowhere" — the database and the panel live in containers, they are visible only by a walk.
- **a pid without rights is empty**: `ss` shows your own owner's processes; the container's name
  is found anyway — by docker and the parent chain.
- **a snapshot, not a tracker**: the host and containers are polled one after another, the state
  changes between the polls; to watch one address call it anew.
- **TIME-WAIT is not a connection**: by default they are absent, `--all` shows them and
  LISTEN too; otherwise a hundred-line feed of junk nobody awaited.