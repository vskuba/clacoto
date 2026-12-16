"""The session Goal does not stop by itself: the turn is not closed until the goal is achieved.

A Claude Code hook on `Stop`. The session has a Goal set (`g …`, `claude_session_goal`, kind `goal`) —
the model may end the turn only if:

* the goal is achieved (`done`) or dropped;
* a question to the human is pending (`ask`) — the answer will come with the next message; or by plan
  (`claude_session_goal_plan_next` → `wait`) all open steps wait for answers at their nodes;
* the model **awaits background work** — the harness extension says "yes" on `awaiting`
  (for example, the session has "waiting for an answer" labels, and all of them are under live watchers — a watcher
  will wake it with the answers). ⚠ the command waiting for answers must be started in the background
  (`run_in_background`), not waited for in the turn: the turn is busy — the human's answer the model
  will read only after the background;
* the model **took a pause itself** — scheduled the next round (`ScheduleWakeup`, a time in
  the future; waiting for a build, an external event): a Goal is technically a Loop until full achievement;
* the subscription-spend fuse fired (`round` → `PAUSE`): `/loop` rounds will pick the work up
  after the window resets.

Otherwise — the model stopped without scheduling a round for itself — the turn is not released, and the model
gets the instruction to continue. A Loop (`l …`) the hook does not hold: it works in rounds with pauses. A hook breakage releases the turn (`claude_hook_stop_run`).

    echo '{"session_id":"s"}' | python3 hooks/claude_hook/claude_hook_session_goal_stop.py
Search: stop holds the unfinished goal, release the session goal turn
"""
import time

HOOK = {'event': 'Stop', 'matcher': '', 'kind': 'show', 'budget_ms': 800}

CLAUDE_HOOK_SESSION_GOAL_STOP_TEXT = (
    'The session GOAL is not achieved yet — do not end the turn, keep working on it: {goal}\n'
    'Take the next step of the plan: {plan} next {sid}\n'
    'End the turn only after one of:\n'
    '  achieved — {module} done {sid} "<what was achieved>"\n'
    '  every open step waits for the human — {plan} ask {sid} <step> "<question>" on each, then the '
    'AskUserQuestion tool (never plain text in the chat)\n'
    '  background work is running — the command waiting for its answers runs with '
    'run_in_background: true, never in the foreground\n'
    '  a pause makes sense (waiting for a build or an external event) — schedule the next round '
    'with ScheduleWakeup first')


def claude_hook_session_goal_stop(event: dict) -> dict:
    """The `Stop` answer: the Goal is not achieved — the turn is held with the instruction; else pass.

    Args:
        event: the hook input — `session_id`, `cwd`. An empty event — pass, as the old
            `claude_hook_stop_run` did: with no session there is nothing to hold.

    Returns:
        dict: `{'decision': 'block', 'reason': ...}` while the open Goal gives no release; `{}`
        when the turn is released — the check itself lives in `..._check` below.

    Search: stop hook goal not achieved continue, turn held until goal done
    """
    from claude_hook.claude_hook import claude_hook_claude_pid    # the plumbing: the ancestor pid

    if not event:
        return {}

    said = claude_hook_session_goal_stop_check(event, pid=claude_hook_claude_pid())

    return {'decision': 'block', 'reason': said} if said else {}


def claude_hook_session_goal_stop_check(data: dict, pid=None) -> str:
    """Remark for the `Stop` hook input: the Goal is not achieved — continue; empty — the turn is released.

        Search: goal still open check, hold the stop or release
        """
    from claude_plugin import claude_plugin_ext                                           # the layer: at call time
    from clacoto.claude_.session.claude_session_goal_plan import claude_session_goal_plan_next
    from clacoto.claude_.session.claude_session_tokens import claude_session_tokens
    from clacoto.claude_.session.claude_session_goal import (
        CLAUDE_SESSION_GOAL_PYPATH, claude_session_goal_get, claude_session_goal_round)

    if pid is None:
        from claude_hook.claude_hook import claude_hook_claude_pid

        pid = claude_hook_claude_pid()

    session_id = data.get('session_id') or ''
    goal = claude_session_goal_get(session_id, f'pid:{pid}' if pid else '')
    if not goal or (goal.get('kind') or 'loop') != 'goal':
        return ''
    sid = goal.get('sid') or session_id
    if claude_session_goal_round(sid)['state'] != 'go':
        return ''
    if claude_session_goal_plan_next(sid)['state'] == 'wait':
        return ''
    # Background is running and the watcher is in place — let it sleep until their answer (`awaiting`, docs/claude_plugin_ext.md).
    if claude_plugin_ext.claude_plugin_ext_any(claude_plugin_ext.CLAUDE_PLUGIN_EXT_HOOK, 'awaiting', session_id):
        return ''
    # The pause is the model's own call: the next round is already scheduled — let it sleep until then.
    wakeup = claude_session_tokens([{'sessionId': session_id, 'cwd': data.get('cwd') or ''}]).get(
        session_id, {}).get('wakeup') or {}
    if not wakeup.get('stop') and float(wakeup.get('at') or 0) > time.time():
        return ''
    module = f'PYTHONPATH={CLAUDE_SESSION_GOAL_PYPATH} python3 -m claude_.session.claude_session_goal'
    return CLAUDE_HOOK_SESSION_GOAL_STOP_TEXT.format(goal=goal['goal'], module=module, sid=sid,
                                                     plan=module + '_plan')


if __name__ == '__main__':
    import sys                                                      # noqa: E402 — stdlib, and only for the shim
    from pathlib import Path                                        # noqa: E402

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))    # the layer root, when no launcher laid it
    import clacoto_path                                             # noqa: F401,E402 — lays src/, scripts/, hooks/ out
    clacoto_path.clacoto_path_demote(__file__)                      # this directory below the floors: the plumbing is a package

    from claude_hook.claude_hook import claude_hook_cli             # noqa: E402 — the pipe in, the answer out, the code

    raise SystemExit(claude_hook_cli(claude_hook_session_goal_stop, HOOK))
