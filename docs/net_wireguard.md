# WireGuard for a single process — `clacoto_tools/net_/net_wireguard.py`

> TCP forwarding over WireGuard without root and without a whole-machine VPN:
> `wireproxy` (userspace, gVisor) opens `127.0.0.1:<port>` → the target on the
> other side of the tunnel. The consumer is `mysql_query --profile` with the
> key `MYSQL_<NAME>_WIREGUARD`.

| Function | Contract |
|---|---|
| `net_wireguard_up(interface='wg0') -> bool` | whether the system WireGuard is up (via `/sys/class/net`, no sudo) |
| `net_wireguard_bin() -> str` | path to `wireproxy` (`WIREPROXY_BIN` → `PATH` → `~/go/bin`) |
| `net_wireguard_tcp(conf, host, port)` | context: `('127.0.0.1', port)` for the duration of the block; the process and the temporary config are cleaned up |

```bash
go install github.com/pufferffish/wireproxy/cmd/wireproxy@v1.0.9      # once
python3 -m clacoto_tools.net_.net_wireguard ~/.config/wireguard/agent.conf db.host:3306  # hold until Ctrl+C
```

## Pitfalls

- ⚠⚠ **One key — one tunnel at a time.** A config copied from a human carries
  their key: with `wg0` up under the same key, `wireproxy` makes the server hop
  between endpoints and drops both. So call `net_wireguard_up()` first. In
  parallel — only with a separate peer.
- ⚠ A config with `AllowedIPs = 0.0.0.0/0` through `wg-quick` routes the
  machine's **entire** traffic — one more reason not to raise a system VPN for
  a single port.
- `/etc/wireguard` is closed to the user: the copy is made by a human —
  `sudo install -m 600 -o $USER -g $USER /etc/wireguard/wg0.conf ~/.config/wireguard/agent.conf`.
- The port listens before the handshake: the first connection waits for the
  handshake (< 1 s).
