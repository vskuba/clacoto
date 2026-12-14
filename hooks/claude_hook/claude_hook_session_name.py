"""The `t ` prefix in the human's message — a session name, not a task for the model.

A Claude Code hook on `UserPromptSubmit`. `t Links in the status line` remembers the name
(`claude_session_name_set`) — it is shown by the sessions table in the status line — and
**does not let the message reach the model** (`decision: block`): the human sees a confirmation, and
tokens are not spent. The keys — `session_id` from the hook input and the `claude` process, the hook's ancestor
(after `/resume` inside a session the conversation id and the session file diverge).

At the same time any other human prompt — a sign that the session is watched: "Ready" is lifted
(`claude_session_ready_seen`).

    echo '{"prompt":"t My project","session_id":"x"}' | python3 hooks/claude_hook/claude_hook_session_name.py
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself
clacoto_path.clacoto_path_demote(__file__)  # noqa: E402 — own directory below the floors: claude_hook.py does not shadow the package

from claude_hook.claude_hook import claude_hook_claude_pid  # noqa: E402
from clacoto.claude_.session.claude_session_name import claude_session_name_set  # noqa: E402
from clacoto.claude_.session.claude_session_ready import claude_session_ready_seen  # noqa: E402

# `t ` at the start, lower case: a capital "T" — an ordinary start of a phrase. The name — one line.
CLAUDE_HOOK_SESSION_NAME_RE = re.compile(r'^\s*t\s+(?P<name>[^\n]+?)\s*$')

# Longer — already not a name, but text.
CLAUDE_HOOK_SESSION_NAME_MAX = 120


def claude_hook_session_name_match(prompt: str) -> str:
    """The name from a `t <name>` message; not that — empty."""
    match = CLAUDE_HOOK_SESSION_NAME_RE.match(prompt or '')
    if not match or len(match.group('name')) > CLAUDE_HOOK_SESSION_NAME_MAX:
        return ''
    return match.group('name')


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    pid = claude_hook_claude_pid()
    session_id = data.get('session_id') or ''
    name = claude_hook_session_name_match(data.get('prompt', ''))
    try:
        claude_session_ready_seen(session_id, pid)
        if name:
            claude_session_name_set(name, session_id, pid)
    except Exception as error:  # the hook passes on its own breakage, it does not hold
        print(f'claude_hook_session_name: {error}', file=sys.stderr)
        return 0
    if name:
        print(json.dumps({'decision': 'block', 'reason': f'Session name: "{name}"'}, ensure_ascii=False))
    return 0



if __name__ == '__main__':
    sys.exit(main())
