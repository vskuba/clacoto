"""
Serving a directory over HTTP with an exact stop: raising, raising again, putting out.

Search: serve a directory over http on localhost, raise and stop a quick file server, http server for headless browser tests
Documentation: net_serve

A browser (headless acceptance, an MCP session) is often closed to `file://`, and
relative links come alive only over HTTP. A manual `python -m http.server &` is a
lottery in three directions: the process orphans itself when the shell dies, the port
stays taken until the next session, and `pkill -f http.server` also takes out the
caller itself — the template lives in its own cmdline (verified twice: the bash wrapper
died of SIGTERM before the server). Here the raising goes through detachment with a
state file in `/tmp`, and the putting out — by the port holder through `proc_ps`, with
a check that **our** server is on the port, not a foreign service that happened to get it.

## What is here

* `net_serve_up` — raise (or take over the live) server of a directory, return the URL and pid;
* `net_serve_down` — put out exactly the server you raised;
* `net_serve_status` — whether it is alive and at what address.

⚠ The server is on the loop address only (127.0.0.1): the directory does not open outward.
⚠ For a single feeding process there is `web_shot_serve` (a context manager in a thread);
it lives as long as the caller — unusable for a browser in **another** process.
"""
import argparse
import hashlib
import http.server
import json
import os
import socketserver
import subprocess
import sys
import time

from clacoto_tools.net_.net_port import net_port_free, net_port_wait
from clacoto_tools.proc_.proc_ps import proc_ps_kill

# The servers' state files: "directory key → {pid, port}" and the child's log.
NET_SERVE_STATE = '/tmp/net_serve-%s.json'
NET_SERVE_LOG = '/tmp/net_serve-%s.log'

# How long we wait for the child after the start: the bind is nearly instant,
# minutes are not needed.
NET_SERVE_BOOT = 10.0

# The mark in the child's cmdline — by it the shutdown tells our server apart from
# a foreign service that got the same port.
NET_SERVE_MARK = 'clacoto_tools.net_.net_serve'


def net_serve_up(directory: str, port: int = 0) -> dict:
    """Raise an HTTP server of the directory on 127.0.0.1; a repeat call returns the live one.

    Search: raise an http server of a directory, serve the folder on localhost, start a local static server repeat safe, start a local dev server on a port, restart a local dev server on a port, check the server already running on a port, serve a dev folder on localhost

    The child lives as a separate process (`start_new_session`), survives the shell's
    death and does not orphan itself without a trace: the pid and port are written to
    the state file, and `net_serve_down` puts it out. The same directory a second time
    — the same server, without a second process.

    Args:
        directory: what to serve.
        port: a fixed port; 0 — the kernel hands out a free one (competitors do not
            fight over one port).

    Returns:
        {'ok': bool, 'url': 'http://127.0.0.1:port', 'port': int, 'pid': int,
         'reused': whether it was raised before (bool) or 'the error, in words'}
    """
    if not os.path.isdir(directory):
        return {'ok': False, 'error': f'no directory: {directory}'}
    key = _net_serve_key(directory)
    state = _net_serve_state_read(directory)
    if state.get('port') and _net_serve_alive(state.get('pid', -1)) \
            and not net_port_free(state['port']):
        if port and port != state['port']:
            return {'ok': False,
                    'error': f'the directory is already served on :{state["port"]}, '
                             f':{port} is asked for; run net_serve_down first'}
        return {'ok': True, 'url': f'http://127.0.0.1:{state["port"]}',
                'port': state['port'], 'pid': state['pid'], 'reused': True}
    if state.get('port') and not net_port_free(state['port']):
        return {'ok': False, 'error': f'port :{state["port"]} is held by someone else — '
                                      'sort it out, dropping the state',
                'state': state}
    if port and not net_port_free(port):
        return {'ok': False, 'error': f'port :{port} already taken'}
    if state:
        try:
            os.unlink(NET_SERVE_STATE % key)
        except OSError:
            pass
    args = [sys.executable, '-m', NET_SERVE_MARK, 'serve', directory,
            '--port', str(port), '--state', NET_SERVE_STATE % key]
    with open(NET_SERVE_LOG % key, 'wb') as log:
        proc = subprocess.Popen(args, stdout=log, stderr=log,
                                start_new_session=True)
    deadline = time.monotonic() + NET_SERVE_BOOT
    while time.monotonic() < deadline:
        state = _net_serve_state_read(directory)
        if state.get('port'):
            if net_port_wait(state['port'], timeout=2):
                return {'ok': True, 'url': f'http://127.0.0.1:{state["port"]}',
                        'port': state['port'], 'pid': state['pid'], 'reused': False}
            break
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    tail = ''
    try:
        tail = open(NET_SERVE_LOG % key, 'rb').read()[-300:].decode('utf-8', 'replace')
    except OSError:
        pass
    return {'ok': False, 'error': f'the server did not come up: {tail.strip() or "silence"}'}


def net_serve_down(directory: str = '', port: int = 0) -> dict:
    """Put out the server — by directory or port; a foreign port is not touched.

    Search: stop the local http server, put out the server by directory or port, shut the file server down

    The targets are the port's holders (`proc_ps_port_owners`), of which only those
    whose cmdline carries the `net_.net_serve` mark are killed: if a foreign service
    stands on the port, that is an error, not a target. The state file is removed
    when `directory` is given; a port-only call leaves it.

    Args:
        directory: the directory whose server we put out (its state is what we look for).
        port: the port number; without it — the port from the directory's state.

    Returns:
        {'ok': bool, 'killed': [pid], 'error': in words (empty on success)}
    """
    if directory and not port:
        port = _net_serve_state_read(directory).get('port', 0)
    if not port:
        return {'ok': False, 'killed': [], 'error': 'unknown which port to put out: '
                                                    'give directory or port'}
    res = proc_ps_kill(port=port)  # a dry run: first the target reconnaissance
    # the tail `net_.net_serve` matches both the canonical launch and the short name that
    # servers started before the move still carry in their cmdline
    mark_tail = '.'.join(NET_SERVE_MARK.split('.')[-2:])
    ours = [t for t in res['targets'] if mark_tail in t['cmdline']]
    if not ours:
        return {'ok': False, 'killed': [],
                'error': f'no server of ours on :{port} '
                         f'(I do not touch foreign processes)'}
    killed = []
    for target in ours:
        try:
            os.kill(target['pid'], 15)
            killed.append(target['pid'])
        except OSError:
            continue  # it could die between the recon and the signal
    net_port_wait(port, up=False, timeout=5)
    if directory:
        try:
            os.unlink(NET_SERVE_STATE % _net_serve_key(directory))
        except OSError:
            pass
    return {'ok': bool(killed), 'killed': killed,
            'error': '' if killed else 'the process did not die'}


def net_serve_status(directory: str = '', port: int = 0) -> dict:
    """Whether the server is alive and at what address; only asks, changes nothing.

    Search: is the local server alive, address of the running server, check the served directory url, check a local dev server on a port, is a dev server running on this port

    Args:
        directory: the directory — its state is what we look for.
        port: the port number instead of the directory's state.

    Returns:
        {'ok': bool, 'url': …, 'port': …, 'alive': bool}
    """
    if directory and not port:
        port = _net_serve_state_read(directory).get('port', 0)
    if not port:
        return {'ok': False, 'url': '', 'port': 0, 'alive': False}
    return {'ok': True, 'url': f'http://127.0.0.1:{port}', 'port': port,
            'alive': not net_port_free(port)}


def _net_serve_key(directory: str) -> str:
    """The state key from the directory's absolute path."""
    return hashlib.sha1(os.path.abspath(directory).encode()).hexdigest()[:12]


def _net_serve_state_read(directory: str) -> dict:
    """The state of the directory's server; {} if the file is absent or broken."""
    try:
        with open(NET_SERVE_STATE % _net_serve_key(directory), encoding='utf-8') as fh:
            state = json.load(fh)
        return state if isinstance(state, dict) and 'port' in state else {}
    except (OSError, ValueError):
        return {}


def _net_serve_alive(pid: int) -> bool:
    """Whether the pid is alive (signal 0 sends nothing, but asks)."""
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _net_serve_child(directory: str, port: int, state_path: str) -> None:
    """The serving child's body: bind, write the state, serve_forever until SIGTERM."""
    class _Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    handler = lambda *a, **kw: _Quiet(*a, directory=directory, **kw)  # noqa: E731
    with socketserver.ThreadingTCPServer(('127.0.0.1', port), handler) as srv:
        srv.daemon_threads = True
        tmp = state_path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump({'pid': os.getpid(), 'port': srv.server_address[1],
                       'directory': os.path.abspath(directory)}, fh)
        os.replace(tmp, state_path)
        srv.serve_forever()


if __name__ == '__main__':
    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('cmd', choices=('up', 'down', 'status', 'serve'))
    _P.add_argument('directory', nargs='?', default='', help='what to serve')
    _P.add_argument('--port', type=int, default=0, help='the port; 0 — a free one')
    _P.add_argument('--state', default='', help='for serve: the state file')
    _C = _P.parse_args()
    if _C.cmd == 'up':
        if not _C.directory:
            raise SystemExit('error: up needs a directory')
        _r = net_serve_up(_C.directory, _C.port)
    elif _C.cmd == 'down':
        _r = net_serve_down(_C.directory, _C.port)
    elif _C.cmd == 'status':
        _r = net_serve_status(_C.directory, _C.port)
    else:
        if not _C.directory or not _C.state:
            raise SystemExit('error: serve needs a directory and --state')
        try:
            _net_serve_child(_C.directory, _C.port, _C.state)
        except KeyboardInterrupt:
            pass
        raise SystemExit(0)
    print(json.dumps(_r, ensure_ascii=False))
    raise SystemExit(0 if _r.get('ok') else 1)
