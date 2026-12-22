"""
Turn the WhatsApp listener on and off: without it inbound messages go unread.

Search: whatsapp listener on and off, inbound messages unread without the listener, background listener of the bridge
Documentation: whatsapp_send

WhatsApp does not hand out correspondence on request — messages arrive as events
while the number is connected. The listener (`bridge/listen.mjs`) hangs in the
background, writes inbound messages to the journal (`whatsapp_inbox`) and keeps
the number single: while it lives, the bridge's `status` and `send` go through
its socket. A second connection with the same keys would kick the first out.

⚠ Whatever arrived while the listener was off is lost — there is no catch-up history.
⚠ The listener lives until the machine reboots; after that it is started again.
"""
import os
import signal
import subprocess
import time
from pathlib import Path

WHATSAPP_LISTEN_HOME = Path(os.environ.get('WHATSAPP_HOME', os.path.expanduser('~/.local/share/clacoto')))
WHATSAPP_LISTEN_BRIDGE = Path(__file__).parent / 'bridge'
WHATSAPP_LISTEN_WAIT = 25   # seconds to wait for the listener to connect and open the socket


def whatsapp_listen_start() -> dict:
    """Start the listener in the background; return {'ok', 'pid'} or {'ok': False, 'error'}. Already alive — no duplicate.

    Search: start the whatsapp listener in background, no duplicate listener, bring the message listener up
    """
    pid = _pid()
    if pid:
        return {'ok': True, 'pid': pid, 'already': True}
    WHATSAPP_LISTEN_HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    log = open(WHATSAPP_LISTEN_HOME / 'whatsapp_listener.log', 'ab')
    proc = subprocess.Popen(['node', 'listen.mjs'], cwd=WHATSAPP_LISTEN_BRIDGE, stdout=log, stderr=log,
                            start_new_session=True)
    sock = WHATSAPP_LISTEN_HOME / 'whatsapp.sock'
    deadline = time.time() + WHATSAPP_LISTEN_WAIT
    while time.time() < deadline:
        if proc.poll() is not None:
            return {'ok': False, 'error': f'the listener exited (code {proc.returncode}): see whatsapp_listener.log'}
        if sock.exists():
            return {'ok': True, 'pid': proc.pid}
        time.sleep(0.5)
    return {'ok': False, 'error': f'the listener did not open the socket within {WHATSAPP_LISTEN_WAIT} s'}


def whatsapp_listen_stop() -> dict:
    """Stop the listener; return {'ok', 'stopped': pid|None}. Not running — ok without an error.

    Search: stop the whatsapp listener, listener not running is ok, shut the message listener down
    """
    pid = _pid()
    if pid:
        os.kill(pid, signal.SIGTERM)
    return {'ok': True, 'stopped': pid}


def whatsapp_listen_alive() -> bool:
    """Whether the listener is alive right now.

    Search: is the whatsapp listener alive now, check the listener process, listener health before reading the journal
    """
    return _pid() is not None


# ── private ──


def _pid():
    try:
        pid = int((WHATSAPP_LISTEN_HOME / 'whatsapp_listener.pid').read_text())
        os.kill(pid, 0)
        return pid
    except (OSError, ValueError):
        return None
