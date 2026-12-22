# WireGuard for a single process — forward one local port through a userspace client without root or a machine-wide VPN

> Forward one local port through a userspace WireGuard client without root and without a whole-machine VPN.

Search: wireguard single port forwarding, userspace wireproxy tunnel, mysql through wireguard, local tcp over wireguard, wireguard key one tunnel

## 1. What it is for

TCP forwarding over WireGuard without root and without a whole-machine VPN: `wireproxy` (userspace,
gVisor) opens `127.0.0.1:<port>` to a target on the other side of the tunnel. The consumer is
`mysql_query --profile` with the key `MYSQL_<NAME>_WIREGUARD`.

## 2. Commands

```bash
go install github.com/pufferffish/wireproxy/cmd/wireproxy@v1.0.9
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_wireguard ~/.config/wireguard/agent.conf db.host:3306
```

The first command installs the userspace client once. The second holds a local forwarded port
until interrupted. In code, use the context manager `net_wireguard_tcp`.

## 3. Functions and contract

| Function | Contract |
|----------|----------|
| `net_wireguard_up(interface='wg0') -> bool` | whether the system WireGuard is up, read from `/sys/class/net`, no sudo |
| `net_wireguard_bin() -> str` | path to `wireproxy`: `WIREPROXY_BIN`, then `PATH`, then `~/go/bin` |
| `net_wireguard_tcp(conf, host, port)` | context yielding `('127.0.0.1', port)` for the block; process and temporary config are cleaned up |

## 4. Worked example

Forward a database port only for the duration of a query:

```python
from clacoto_tools.net_.net_wireguard import net_wireguard_tcp

with net_wireguard_tcp('~/.config/wireguard/agent.conf', 'db.example', 3306) as (host, port):
    # connect to host:port for the duration of this block
    ...
```

The temporary config is removed and the process is stopped when the block exits, including on
an exception.

## 5. Pitfalls

- One key means one tunnel at a time. A config copied from a person carries their key; with
  `wg0` up under the same key, `wireproxy` makes the server hop between endpoints and drops both.
  Call `net_wireguard_up()` first. In parallel, use a separate peer.
- A config with `AllowedIPs = 0.0.0.0/0` through `wg-quick` routes the machine's entire traffic.
  That is one more reason not to raise a system VPN for a single port.
- `/etc/wireguard` is closed to the user. A human copies the config with mode 600, for example
  `sudo install -m 600 -o $USER -g $USER /etc/wireguard/wg0.conf ~/.config/wireguard/agent.conf`.
- The port listens before the handshake. The first connection waits for the handshake, usually
  under a second.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          99624863
net_wireguard 8f3ad14c  unverified
-->
