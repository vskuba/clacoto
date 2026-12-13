# WireGuard for one process — `tools/web/net_/net_wireguard.py`

> A TCP bore through WireGuard without root and without a VPN on the whole machine: `wireproxy`
> (userspace, gVisor) opens `127.0.0.1:<port>` → the goal on the other side of the tunnel.
> The consumer — `mysql_query --profile` with the `MYSQL_<NAME>_WIREGUARD` key.

| Function | Contract |
|---|---|
| `net_wireguard_up(interface='wg0') -> bool` | whether the system WireGuard is up (by `/sys/class/net`, without sudo) |
| `net_wireguard_bin() -> str` | the path to `wireproxy` (`WIREPROXY_BIN` → `PATH` → `~/go/bin`) |
| `net_wireguard_tcp(conf, host, port)` | a context: `('127.0.0.1', port)` for the block's duration; the process and the temporary config are removed |

```bash
go install github.com/pufferffish/wireproxy/cmd/wireproxy@v1.0.9      # once
python3 -m net_.net_wireguard ~/.config/wireguard/agent.conf db.host:3306  # hold until Ctrl+C
```

## Rakes

- ⚠⚠ **One key — one tunnel at a moment.** A config copied from a person carries
  their key: `wireproxy` with a raised `wg0` on the same key — the server jumps between
  endpoints and tears both. Therefore first `net_wireguard_up()`. In parallel —
  only with a separate peer.
- ⚠ A config with `AllowedIPs = 0.0.0.0/0` through `wg-quick` leads **all** of the machine's traffic —
  one more reason not to raise a system VPN for one port.
- `/etc/wireguard` is closed to the user: a person makes the copy —
  `sudo install -m 600 -o $USER -g $USER /etc/wireguard/wg0.conf ~/.config/wireguard/agent.conf`.
- The port listens until the handshake: the first connection waits for the handshake (< 1 s).