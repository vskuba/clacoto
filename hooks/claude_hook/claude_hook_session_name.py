"""The `t ` prefix in the human's message — a session name, not a task for the model.

A Claude Code hook on `UserPromptSubmit`. `t Links in the status line` remembers the name
(`claude_session_name_set`) — it is shown by the sessions table in the status line — and
**does not let the message reach the model** (the answer says `decision: block`): the human sees a
confirmation, and tokens are not spent. The keys — `session_id` from the hook input and the
`claude` process, the hook's ancestor (after `/resume` inside a session the conversation id and
the session file diverge).

At the same time any other human prompt — a sign that the session is watched: "Ready" is lifted
(`claude_session_ready_seen`).

    echo '{"prompt":"t My project","session_id":"x"}' | python3 hooks/claude_hook/claude_hook_session_name.py

Search: rename the session from the prompt, t prefix one line name, session ready mark by prompt
"""
import re

HOOK = {'event': 'UserPromptSubmit', 'matcher': '', 'kind': 'show', 'budget_ms': 150}

# `t ` at the start, lower case: a capital "T" — an ordinary start of a phrase. The name — one line.
CLAUDE_HOOK_SESSION_NAME_RE = re.compile(r'^\s*t\s+(?P<name>[^\n]+?)\s*$')

# Longer — already not a name, but text.
CLAUDE_HOOK_SESSION_NAME_MAX = 120


def claude_hook_session_name(event: dict) -> dict:
    """Mark the session watched; a `t <name>` prompt sets the name and stops reaching the model.

    Args:
        event: the hook input — `prompt`, `session_id`.

    Returns:
        dict: `{'decision': 'block', 'reason': ...}` on a name command — the confirmation goes
        to the human, the prompt does not reach the model; `{}` on any other prompt.

    Search: set session name hook answer, block the prompt name confirmation, ready mark prompt
    """
    from claude_hook.claude_hook import claude_hook_claude_pid           # the plumbing: the ancestor pid
    from clacoto.claude_.session.claude_session_name import claude_session_name_set    # the layer: at call time
    from clacoto.claude_.session.claude_session_ready import claude_session_ready_seen

    name = claude_hook_session_name_match(event.get('prompt', ''))
    pid = claude_hook_claude_pid()
    claude_session_ready_seen(str(event.get('session_id') or ''), pid)

    if name:
        claude_session_name_set(name, str(event.get('session_id') or ''), pid)

        return {'decision': 'block', 'reason': f'Session name: "{name}"'}

    return {}


def claude_hook_session_name_match(prompt: str) -> str:
    """The name from a `t <name>` message; not that — empty.

        Search: session name prompt prefix, the name command match
        """
    match = CLAUDE_HOOK_SESSION_NAME_RE.match(prompt or '')
    if not match or len(match.group('name')) > CLAUDE_HOOK_SESSION_NAME_MAX:
        return ''
    return match.group('name')


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))    # the layer root, when no launcher laid it
    import clacoto_path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_session_name, HOOK))
