"""Close a Claude Code session from the status-line table — in two clicks, without losing its history.

The first click on "✕" **arms** the closing (the cross turns red), a second one within
`CLAUDE_SESSION_CLOSE_WINDOW` seconds closes it; with no second click the arming goes out on its own.
The cross sits right next to the radio button: one miss past it must not be enough.

Closing means ending the process, not erasing anything: the transcript stays, the session comes back with
`claude --resume`. A session in tmux — its pane closes (`tmux_pane_kill`); in an IDE tab — `claude` gets a
SIGTERM, claude-shell exits right after it, the tab stays with the shell.
"""
import json
import os
import signal
import time

from clacoto.claude_.session.claude_session_live import claude_session_live_find, claude_session_live_list
from clacoto.tmux_.tmux_ import tmux_pane_kill

# How many seconds the arming waits for the second click.
CLAUDE_SESSION_CLOSE_WINDOW = 10

# The armed closings: {sessionId: when they were armed}.
CLAUDE_SESSION_CLOSE_ARMED = '~/.cache/claude-session-close.json'


def claude_session_close_click(session_id: str, hidden: bool = False) -> str:
    """A click on "✕": the first arms, the second within the window closes the session.

    Args:
        hidden: the "✕" of a hidden row (alive in tmux without a tab) — **all the hidden** copies of the
            conversation close (`session_id` is its id or the id of the background one the windows look
            into), and the visible copy of the same conversation is not touched. ⚠ Without this the id of
            the twin equals the visible one, and it would be the one to close. A hidden row has its own
            arming — the key `hidden:<id>`.

    Returns:
        "armed" is raised, waiting for the second click; "closed" means it closed; otherwise the reason for the refusal.
    """
    if hidden:
        rows = [row for row in claude_session_live_list()
                if row.get('hidden') and session_id in (row['sessionId'], row['job'])]
        key = f'hidden:{session_id}'
    else:
        row = claude_session_live_find(session_id)
        rows = [row] if row else []
        key = row['sessionId'] if row else ''
    if not rows:
        return f'there is no session {session_id} among the living'
    armed = claude_session_close_armed()
    if key not in armed:
        armed[key] = time.time()
        _claude_session_close_save(armed)
        return 'armed'
    armed.pop(key, None)
    _claude_session_close_save(armed)
    if hidden:
        failed = [row['pane'] for row in rows if not tmux_pane_kill(row['pane'])]
        return f"tmux did not close the panes {', '.join(failed)}" if failed else 'closed'
    reason = claude_session_close_stop(rows[0])
    return 'closed' if not reason else reason


def claude_session_close_stop(row: dict) -> str:
    """End the process of a living session: a tmux pane or a SIGTERM to the `claude` process.

    Empty means the process ended (for a pane — killed), otherwise the reason in words. The IDE tab does not
    close: claude-shell exits after `claude`, the shell stays in the tab. The common order of stopping — both
    the ✖ button and the move of a session (`claude_session_pin`) look here.
    """
    if row.get('pane'):
        return '' if tmux_pane_kill(row['pane']) else f"tmux did not close the pane {row['pane']}"
    try:
        os.kill(row['pid'], signal.SIGTERM)
    except OSError as error:
        return f"the process {row['pid']} was not stopped: {error}"
    return ''


def claude_session_close_armed() -> dict:
    """The armed closings that have not gone out yet: `{sessionId: when they were armed}`."""
    try:
        with open(os.path.expanduser(CLAUDE_SESSION_CLOSE_ARMED), encoding='utf-8') as handle:
            armed = json.load(handle)
    except (OSError, ValueError):
        return {}
    now = time.time()
    return {sid: at for sid, at in armed.items() if now - float(at) < CLAUDE_SESSION_CLOSE_WINDOW}


def _claude_session_close_save(armed: dict) -> None:
    path = os.path.expanduser(CLAUDE_SESSION_CLOSE_ARMED)
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump(armed, handle)
        os.replace(tmp, path)
    except OSError:
        pass
