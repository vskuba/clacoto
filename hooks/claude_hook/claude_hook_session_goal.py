"""The `l ` and `g ` prefixes in the human's message — a session goal, not a task for one turn:
`l` is a Loop (endless), `g` is a Goal (with an end; achieved — the rounds are done).

A Claude Code hook on `UserPromptSubmit`. `g Find information about …` sets the goal
(`claude_session_goal_set`) — the sessions table shows "G", the hover hint is
its text, — and the message goes to the model with the instruction to start `/loop` with the round text
(`claude_session_goal_loop`). `g -` drops the goal and tells it to stop the rounds; `g +` —
restart the rounds on the saved goal (after a Claude Code restart they do not live); `g =` —
a pause: the goal stays, the rounds stand until `g +`, and the background work the session awaits is
detached (the hook extension point `pause`; in the subagent plugin — the detached tasks) —
otherwise the session stands while the background runs to waste.
The keys — `session_id` from the hook input and the `claude` process, the hook's ancestor, like the `t` prefix.
Any human message quiets the goal alarm (`claude_session_goal_seen`). An answer in the
`AskUserQuestion` window does not count as a message — `UserPromptSubmit` does not arrive, and the alarm would hang
after the answer. So the same file also stands on `PostToolUse` with matcher `AskUserQuestion`:
there is no `prompt` there, and the hook only quiets the alarm.

    echo '{"prompt":"g Find news about gr8","session_id":"x"}' | python3 hooks/claude_hook/claude_hook_session_goal.py
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself
clacoto_path.clacoto_path_demote(__file__)  # noqa: E402 — own directory below the floors: claude_hook.py does not shadow the package

from claude_plugin import claude_plugin_ext  # noqa: E402
from claude_hook.claude_hook import claude_hook_claude_pid  # noqa: E402
from clacoto.claude_.session.claude_session_goal import (  # noqa: E402
    claude_session_goal_get, claude_session_goal_hold, claude_session_goal_loop, claude_session_goal_loop_brief,
    claude_session_goal_seen, claude_session_goal_set)

# `l `/`g ` at the start, lower case: capitals — an ordinary start of a phrase. The goal — however many lines.
# The sign (`-`, `+`, `=`) — and glued: `l-` is typed as often as `l -`; without it `l-` would go
# to the model as an ordinary message, the rounds would stop, and the goal record would stay ("Loop" in the table).
CLAUDE_HOOK_SESSION_GOAL_RE = re.compile(
    r'^\s*(?P<letter>[lg])(?:\s+(?P<goal>\S.*?)|\s*(?P<sign>[-+=]))\s*$', re.DOTALL)
# Letter → goal kind.
CLAUDE_HOOK_SESSION_GOAL_KIND = {'l': 'loop', 'g': 'goal'}

# Drop the goal: `g -`, `g стоп`, `g stop` ("стоп" is a kept Russian trigger word — data, not prose).
CLAUDE_HOOK_SESSION_GOAL_OFF = ('-', 'стоп', 'stop')
# Restart the rounds on the saved goal: `g +`.
CLAUDE_HOOK_SESSION_GOAL_RESUME = '+'
# Pause: `g =` — the goal stays, the rounds and the session background work stand until `g +`.
CLAUDE_HOOK_SESSION_GOAL_HOLD = '='

# Longer — already not a goal, but a document: let it go as an ordinary message.
CLAUDE_HOOK_SESSION_GOAL_MAX = 2000


def claude_hook_session_goal_match(prompt: str):
    """The goal from a `l|g <goal>` message: `(text, kind)`; `- ` — empty text (drop); not that — None."""
    match = CLAUDE_HOOK_SESSION_GOAL_RE.match(prompt or '')
    if not match or len(match.group('goal') or '') > CLAUDE_HOOK_SESSION_GOAL_MAX:
        return None
    goal = match.group('goal') or match.group('sign')
    kind = CLAUDE_HOOK_SESSION_GOAL_KIND[match.group('letter')]
    return ('' if goal.lower() in CLAUDE_HOOK_SESSION_GOAL_OFF else goal), kind


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    session_id = data.get('session_id') or ''
    pid = claude_hook_claude_pid()
    try:
        # Any human message — the goal alarm is seen.
        claude_session_goal_seen(session_id, pid)
    except Exception as error:  # noqa: BLE001
        print(f'claude_hook_session_goal: {error}', file=sys.stderr)
    found = claude_hook_session_goal_match(data.get('prompt', ''))
    if found is None:
        return 0
    goal, kind = found
    if goal == CLAUDE_HOOK_SESSION_GOAL_HOLD:
        return _claude_hook_session_goal_hold(session_id, pid)
    try:
        if goal == CLAUDE_HOOK_SESSION_GOAL_RESUME:
            # Restart — the goal as it was: both text and kind (the `+` letter does not matter).
            stored = claude_session_goal_get(session_id, f'pid:{pid}' if pid else '')
            goal, kind = stored.get('goal') or '', stored.get('kind') or 'loop'
            if not goal:
                print(json.dumps({'decision': 'block', 'reason': 'The session has no goal — nothing to resume'},
                                 ensure_ascii=False))
                return 0
            # Do not rewrite the goal record: the last round, alarms and marks stay. A new
            # conversation id (after `/resume`) — only then is a record created under it.
            if not claude_session_goal_get(session_id):
                claude_session_goal_set(goal, session_id, pid, kind)
            claude_session_goal_hold(session_id, pid, held=False)
        else:
            claude_session_goal_set(goal, session_id, pid, kind)
    except Exception as error:  # the hook passes on its own breakage, it does not hold
        print(f'claude_hook_session_goal: {error}', file=sys.stderr)
        return 0
    if goal:
        context = (f'The message is the `{kind[0]}` command: the session {kind.upper()} is saved and shown in the '
                   'status table. Start working on it now: invoke the `loop` skill (dynamic mode, no interval) '
                   'with exactly this text as args:\n\n' + claude_session_goal_loop_brief(session_id, kind)
                   + '\n\nThen do the first round. The current rules (the same text `round` prints on GO):\n\n'
                   + claude_session_goal_loop(goal, session_id, kind))
    else:
        context = ('The message is `l -`/`g -`: the human removed the session loop/goal. If a /loop for it is '
                   'running, stop it now (ScheduleWakeup with stop: true). Reply in one short line.')
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'additionalContext': context}},
                     ensure_ascii=False))
    return 0



def _claude_hook_session_goal_hold(session_id: str, pid: int) -> int:
    # `g =`: mark the pause, detach the background work the session awaits an answer from, and tell
    # the model to stop the rounds and the background watchers.
    try:
        if not claude_session_goal_hold(session_id, pid):
            print(json.dumps({'decision': 'block', 'reason': 'The session has no goal — nothing to pause'},
                             ensure_ascii=False))
            return 0
        detached = _claude_hook_session_goal_detached(session_id)
    except Exception as error:  # noqa: BLE001 — the hook passes on its own breakage, it does not hold
        print(f'claude_hook_session_goal: {error}', file=sys.stderr)
        detached = []
    context = ('The message is `g =`/`l =`: the human PAUSED the session goal/loop (it stays saved; `g +` '
               'resumes). Background work this session was waiting for is already detached: '
               + (', '.join(detached) or 'none') + '. Now: stop the /loop (ScheduleWakeup with stop: true), '
               'stop your background waiters and subagent tasks (TaskStop), start nothing new. On `g +` the '
               'handed-over steps are re-run with the SAME handover ids. Reply in one short line in Russian.')
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'additionalContext': context}},
                     ensure_ascii=False))
    return 0


def _claude_hook_session_goal_detached(session_id: str) -> list:
    # What is detached from the session background — from the harness extension (`pause`, docs/claude_plugin_ext.md):
    # in the subagent plugin — the tasks detached from their execution places. No extensions —
    # nothing to detach.
    detached = []
    for names in claude_plugin_ext.claude_plugin_ext_call(claude_plugin_ext.CLAUDE_PLUGIN_EXT_HOOK, 'pause', session_id):
        detached += [str(name) for name in names or []]
    return detached


if __name__ == '__main__':
    sys.exit(main())
