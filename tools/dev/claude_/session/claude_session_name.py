"""The own name of a Claude Code session — set by a human, stronger than the Claude Code title.

A human writes `t Links in the status line` in the session — the hook `claude_hook_session_name` keeps
the name here, and the session table shows it instead of the title that Claude Code invented.

It is stored under two keys at once: the `sessionId` of the conversation and the `claude` process. ⚠ One
`sessionId` is not enough: after `/resume` inside a session Claude Code hands the hooks the id of a new
conversation, while the table knows the process and the former id from the session file.
"""
import json
import os
import time

# The names: {key: {name, at}}; the key is a `sessionId` or `pid:<process number>`.
CLAUDE_SESSION_NAME_FILE = '~/.cache/claude-session-names.json'


def claude_session_name_set(name: str, session_id: str = '', pid: int = 0) -> None:
    """Remember the name of a session — by its `sessionId` and by its `claude` process."""
    names = _claude_session_name_read()
    for key in (session_id, f'pid:{pid}' if pid else ''):
        if key:
            names[key] = {'name': name, 'at': time.time()}
    _claude_session_name_write(names)


def claude_session_name_get(*keys) -> str:
    """The name of a session by the first key found (`sessionId`, `pid:<number>`); if there is none — empty."""
    names = _claude_session_name_read()
    for key in keys:
        if key and isinstance(names.get(key), dict):
            return str(names[key].get('name') or '')
    return ''


def _claude_session_name_read() -> dict:
    try:
        with open(os.path.expanduser(CLAUDE_SESSION_NAME_FILE), encoding='utf-8') as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _claude_session_name_write(names: dict) -> None:
    path = os.path.expanduser(CLAUDE_SESSION_NAME_FILE)
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump(names, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass
