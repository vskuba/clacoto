"""
WireGuard for one process: a TCP forward through the tunnel without root and without a VPN on the whole machine.

Search: wireguard for one process without root, tcp forward through the vpn tunnel, reach a database behind a vpn
Documentation: net_wireguard

Born on the Acme dev/stage databases that only let you in from a VPN. The VPN
config there is `AllowedIPs = 0.0.0.0/0`: `wg-quick up` diverts **all** of the
machine's traffic into the tunnel, needs sudo and gets in the way of the person
at that same machine. An agent needs not a VPN but one database port for the
duration of a request.

`wireproxy` (userspace WireGuard on gVisor, https://github.com/pufferffish/wireproxy)
reads an ordinary WireGuard config and opens a local port leading through the
tunnel to the target. No interface, no routes, no root: the tunnel is visible
only to whoever connects to this port, and it lives as long as the process.

## Rakes

* ⚠⚠ **One key — one tunnel at a time.** A config copied from the person carries
  their private key. Raise `wireproxy` with an enabled `wg0` under the same key —
  the server will hop between the two endpoints and tear up both. That is why
  `net_wireguard_up()` checks first: the system VPN is up — we go through it, our
  own tunnel is not needed. Working in parallel — only with a separate peer (its
  own key) from the VPN owners.
* The config is a secret: rights 600, the copy for `wireproxy` is written to a
  temp file 600 and deleted on exit. `/etc/wireguard` is closed to an ordinary
  user — the person copies the config themselves (`sudo install -m 600 -o $USER …`).
* The port starts listening **before** the handshake: the first connection waits
  for the handshake (usually < 1 s) — that is not a hang.
* The target's DNS resolves inside the tunnel by the servers from the config's `DNS =`.
* The binary: `WIREPROXY_BIN`, else `PATH`, else `~/go/bin/wireproxy`;
  building — `go install github.com/pufferffish/wireproxy/cmd/wireproxy@v1.0.9`.

## What is here

* `net_wireguard_up` — whether the system WireGuard interface (`wg0`) is up, without sudo.
* `net_wireguard_bin` — the path to `wireproxy`.
* `net_wireguard_tcp` — a context: a local `(host, port)` leading to the target through the tunnel.

CLI (holds the forward until Ctrl+C):

    python -m net_.net_wireguard ~/.config/wireguard/agent.conf db.dev-example.com:3306
"""
import contextlib
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

from clacoto_tools.net_.net_port import net_port_wait

NET_WIREGUARD_START = 10.0


def net_wireguard_up(interface: str = 'wg0') -> bool:
    """Whether the system WireGuard interface is up — via `/sys/class/net`, without sudo.

    Search: is wireguard interface up, wg interface state without sudo, does the machine have a tunnel
    """
    return Path('/sys/class/net', interface).exists()


def net_wireguard_bin() -> str:
    """The path to `wireproxy`.

    Search: where is the wireproxy binary, path to the userspace wireguard tool, is wireproxy installed

    Raises:
        RuntimeError: there is no binary — with the build command.
    """
    found = os.environ.get('WIREPROXY_BIN') or shutil.which('wireproxy') \
        or str(Path.home() / 'go/bin/wireproxy')
    if not Path(found).is_file():
        raise RuntimeError('no wireproxy: go install '
                           'github.com/pufferffish/wireproxy/cmd/wireproxy@v1.0.9')
    return found


@contextlib.contextmanager
def net_wireguard_tcp(conf: str, host: str, port: int, timeout: float = NET_WIREGUARD_START):
    """A forward `127.0.0.1:<free>` → `host:port` through the tunnel for the block's duration.

    Search: tcp forward through wireguard tunnel, reach host port via a local forward, proxy one process through the vpn

    Args:
        conf: the WireGuard config (`[Interface]` + `[Peer]`), rights 600.
        host, port: the target on the other side of the tunnel.
        timeout: how long to wait for `wireproxy` to take the local port.

    Yields:
        `('127.0.0.1', local_port)`.

    Raises:
        RuntimeError: no config, `wireproxy` fell over, or it did not bring the port up.
    """
    conf_path = Path(conf).expanduser()
    if not conf_path.is_file():
        raise RuntimeError(f'no WireGuard config: {conf_path}')
    local_port = _free_port()
    proxy_bin = net_wireguard_bin()
    fd, proxy_conf = tempfile.mkstemp(prefix='wireproxy-', suffix='.conf')
    proc = None
    try:
        with os.fdopen(fd, 'w') as fh:
            fh.write(f'WGConfig = {conf_path}\n\n[TCPClientTunnel]\n'
                     f'BindAddress = 127.0.0.1:{local_port}\nTarget = {host}:{port}\n')
        proc = subprocess.Popen([proxy_bin, '-s', '-c', proxy_conf],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if not net_port_wait(local_port, up=True, timeout=timeout, step=0.1):
            proc.kill()
            err = (proc.communicate(timeout=2)[1] or '').strip()[-300:]
            raise RuntimeError(f'wireproxy did not bring up 127.0.0.1:{local_port}: {err or "no output"}')
        yield '127.0.0.1', local_port
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        os.unlink(proxy_conf)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


if __name__ == '__main__':
    if len(sys.argv) != 3 or ':' not in sys.argv[2]:
        sys.exit('usage: python -m net_.net_wireguard <conf> <host>:<port>')
    target_host, target_port = sys.argv[2].rsplit(':', 1)
    with net_wireguard_tcp(sys.argv[1], target_host, int(target_port)) as (lhost, lport):
        print(f'{lhost}:{lport} → {sys.argv[2]} (Ctrl+C — close)', flush=True)
        try:
            signal.pause()
        except KeyboardInterrupt:
            pass
