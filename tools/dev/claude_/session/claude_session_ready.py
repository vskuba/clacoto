"""Ready: a session finished its work while nobody was looking at it — the result waits for a human.

The session was "working" (with a background command, or waiting for an answer), finished and became
"waiting", and a human has not switched to it since — the table writes "Ready" in green until somebody looks.
Looking means:
- a click on the session in the table (`claude_session_switch_to`);
- a prompt of a human in it (the hook `claude_hook_session_name`);
- its tmux pane on the screen: the active pane of the active window in a tmux session that has a client.

⚠ An IDE tab outside tmux cannot be recognized as "on the screen": such a session stays "Ready" until
somebody clicks it or writes into it. The status line does not write "Ready" into its own window.

The key is a `sessionId`, for a window looking into a background session also a `job`; plus `pid:<number>`:
after `/resume` the hooks get the id of a new conversation, the table keeps the former one.
"""
import json
import os
import time

# The state: {key: {worked: when it last worked, seen: when they looked}}.
CLAUDE_SESSION_READY_FILE = '~/.cache/claude-session-ready.json'

# The "working" statuses: after them a "waiting" without a look of a human is "Ready".
CLAUDE_SESSION_READY_WORK = ('busy', 'shell', 'waiting')


def claude_session_ready_mark(rows: list, shown: set) -> None:
    """Mark the work and the looks by the rows of the table and set `ready` on them.

    Args:
        rows: the rows of `claude_session_live_list` (`sessionId`, `pid`, `status`, `pane` are needed).
        shown: the tmux targets (`session:window.pane`) that are on the screen right now.
    """
    state = _claude_session_ready_read()
    now = time.time()
    for row in rows:
        keys = _claude_session_ready_keys(row.get('sessionId'), row.get('pid'), row.get('job'))
        for key in keys:
            item = state.setdefault(key, {})
            if row.get('status') in CLAUDE_SESSION_READY_WORK:
                item['worked'] = now
            if row.get('pane') and row['pane'] in shown:
                item['seen'] = now
        worked = max(state[key].get('worked', 0) for key in keys)
        seen = max(state[key].get('seen', 0) for key in keys)
        row['ready'] = row.get('status') == 'idle' and worked > seen
    _claude_session_ready_write(state)


def claude_session_ready_seen(session_id: str = '', pid: int = 0) -> None:
    """A human looked at the session (clicked, wrote) — the "Ready" mark comes off."""
    state = _claude_session_ready_read()
    for key in _claude_session_ready_keys(session_id, pid):
        state.setdefault(key, {})['seen'] = time.time()
    _claude_session_ready_write(state)


def _claude_session_ready_keys(session_id, pid, job='') -> list:
    return [key for key in (session_id or '', f'pid:{pid}' if pid else '', job or '') if key]


def _claude_session_ready_read() -> dict:
    try:
        with open(os.path.expanduser(CLAUDE_SESSION_READY_FILE), encoding='utf-8') as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _claude_session_ready_write(state: dict) -> None:
    path = os.path.expanduser(CLAUDE_SESSION_READY_FILE)
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump(state, handle)
        os.replace(tmp, path)
    except OSError:
        pass
