"""The goal of a Claude Code session comes in two kinds — Loop and Goal; the session runs it in rounds itself.

* **Loop** (`l …`) — without an end: "watch the logs", "look for new things about …". The rounds
  keep going until a human removes it (`l -`).
* **Goal** (`g …`) — with an end: "make the tests pass". It works **without pauses**: the hook on
  stopping a turn (`claude_hook_session_goal_stop`) does not let the session finish its turn until
  the goal is reached (`done` — the word turns green) and there is no question to a human (`ask` —
  the word is yellow, the turn ends, an answer of a human lifts the question). Goal takes a pause
  by itself when waiting makes sense: it schedules a round (`ScheduleWakeup`) — technically this is
  a Loop until the goal is fully reached; with no scheduled round the hook will not let it stop.

The hook `claude_hook_session_goal` remembers the goal here (`kind`: `loop`/`goal`; an entry with
no kind is a Loop), the session table writes the kind as a word in the goal column, the hover hint
(the IDE plugin) — the text, the last round, the next round and the frequency.

The work on a goal is the built-in `/loop` without an interval: the hook tells the model to start
it with the text of the round (`claude_session_goal_loop`), the session schedules its next wakeup
itself. A round begins by checking that the goal still stands (`get`) and ends by writing its
result (`note`): the result and the time of the round are visible in the hint above "G", the
course of work accumulates in the entries file, not in the conversation — the context does not bloat.
Logs go through `Monitor` (it wakes on a mark line), `/loop` is insurance with rare wakeups.
A goal like "watch until it happens, then let me know" is an alert: the model records the event
(`note --alert`), sends a notification and **keeps the rounds going**. In the table "G" burns
orange and blinks, the hint carries the text of the event; it goes out when a human writes into
this session (`claude_session_goal_seen`, the hook calls it on every message).
A fuse on the spend: a round starts with `round` — it both checks the goal and looks at the share
of the subscription windows of the session account (the freshest `rate_limits` snapshot of the same
account: the session itself is silent between rounds, its snapshot ages). When the 5-hour window is
taken by `CLAUDE_SESSION_GOAL_PAUSE_5H`% or more (the week — `…_7D`%) the round does not work, it
sleeps until the window resets; "G" is gray, the hint says "pause until …". A goal with a pause is not removed.

```bash
PYTHONPATH=… python3 -m claude_.session.claude_session_goal round <sessionId>   # GO <goal> | PAUSE <sec> <why> | STOP
PYTHONPATH=… python3 -m claude_.session.claude_session_goal get  <sessionId>   # the goal; empty — it was removed
PYTHONPATH=… python3 -m claude_.session.claude_session_goal note <sessionId> "the result of the round"
PYTHONPATH=… python3 -m claude_.session.claude_session_goal note <sessionId> --alert "what happened"
PYTHONPATH=… python3 -m claude_.session.claude_session_goal done <sessionId> "how it ended"   # the Goal is reached
PYTHONPATH=… python3 -m claude_.session.claude_session_goal ask  <sessionId> "the question"   # a human answer is needed
```

It is stored under two keys at once, like the name (`claude_session_name`): the `sessionId` of the
conversation and the `claude` process. ⚠ A single `sessionId` is not enough: after `/resume` inside
a session Claude Code hands the hooks the id of a new conversation, while the table knows the process and the old id.
"""
import glob
import json
import os
import sys
import time

from clacoto.claude_.session.claude_session_rate import CLAUDE_SESSION_RATE_DIR, claude_session_rate_same

# The goals: {key: {goal, kind, at, sid, last, last_at, alert, alert_at, done_at, asking, asking_at,
#               paused_until, paused_why}}; the key is `sessionId` or `pid:<process number>`.
CLAUDE_SESSION_GOAL_FILE = '~/.cache/claude-session-goals.json'
# The round entries of a goal: `<directory>/<sessionId>.md` — the course of work outside the conversation.
CLAUDE_SESSION_GOAL_NOTES = '~/.cache/claude-goal'
# Where the model calls this module from: that Clacoto checkout the hooks come out of.
# ⚠ Not a path from a foreign machine: by default it is the checkout that holds this file
# (`<root>/tools/dev/claude_/session/claude_session_goal.py`); the environment overrides it.
CLAUDE_SESSION_GOAL_PYPATH = os.environ.get(
    'CLAUDE_SESSION_GOAL_PYPATH',
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))))
# The result of a round in the hint is no longer than this.
CLAUDE_SESSION_GOAL_LAST = 300
# The fuse: from this share of the subscription window the rounds of a goal sleep until its reset —
# a reserve stays for the ordinary work of a human.
CLAUDE_SESSION_GOAL_PAUSE_5H = 70
CLAUDE_SESSION_GOAL_PAUSE_7D = 90


def claude_session_goal_set(goal: str, session_id: str = '', pid: int = 0, kind: str = 'loop') -> None:
    """Set the goal of a session — by its `sessionId` and by the `claude` process. An empty one removes it.

    `kind` is `loop` (without an end) or `goal` (with an end).
    """
    goals = _claude_session_goal_read()
    for key in (session_id, f'pid:{pid}' if pid else ''):
        if not key:
            continue
        if goal:
            goals[key] = {'goal': goal, 'kind': kind, 'at': time.time(), 'sid': session_id}
        else:
            goals.pop(key, None)
    _claude_session_goal_write(goals)


def claude_session_goal_hold(session_id: str = '', pid: int = 0, held: bool = True) -> bool:
    """The pause of a human (`g =`/`l =`): the rounds stand until `g +` raises them; `held=False` lifts the pause.

    The `held_at` mark sits on all entries of the session; `round` answers `STOP` on it, a raise
    after a reload does not wake a session that is on a pause. No goal — False.
    """
    goals = _claude_session_goal_read()
    keys = [key for key, item in goals.items() if isinstance(item, dict)
            and (key in (session_id, f'pid:{pid}') or (session_id and item.get('sid') == session_id))]
    for key in keys:
        if held:
            goals[key]['held_at'] = time.time()
        else:
            goals[key].pop('held_at', None)
    if keys:
        _claude_session_goal_write(goals)
    return bool(keys)


def claude_session_goal_get(*keys) -> dict:
    """The goal of a session by the first key found (`sessionId`, `pid:<number>`): `{goal, at}`; none — `{}`."""
    goals = _claude_session_goal_read()
    for key in keys:
        if key and isinstance(goals.get(key), dict) and goals[key].get('goal'):
            return goals[key]
    return {}


def claude_session_goal_note(session_id: str, text: str, alert: bool = False) -> bool:
    """The result of a round: into the hint above "G" (`last`, `last_at`) and as a line into the entries file. No goal — False.

    `alert` — the event the goal stands for has happened: "G" burns until a human sees it.
    """
    goals = _claude_session_goal_read()
    keys = [key for key, item in goals.items()
            if isinstance(item, dict) and (key == session_id or item.get('sid') == session_id)]
    if not keys:
        return False
    now = time.time()
    for key in keys:
        goals[key].update({'last': text[:CLAUDE_SESSION_GOAL_LAST], 'last_at': now})
        if alert:
            goals[key].update({'alert': text[:CLAUDE_SESSION_GOAL_LAST], 'alert_at': now})
    _claude_session_goal_write(goals)
    path = claude_session_goal_notes_path(session_id)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'a', encoding='utf-8') as handle:
            handle.write(f"- {time.strftime('%d.%m %H:%M', time.localtime(now))} {'⚠ ' if alert else ''}{text}\n")
    except OSError:
        pass
    return True


def claude_session_goal_round(session_id: str) -> dict:
    """The start of a round: whether work is allowed. `{state: go|pause|stop, goal, sleep, reason}`.

    `stop` — there is no goal (it was removed) or the Goal is reached: stop the rounds. `wait` — a
    question to a human hangs: do not work, wait. `pause` — the subscription window is taken beyond
    the threshold: do not work, wake up in `sleep` seconds (toward the window reset); the pause mark
    goes into the hint above "G". `go` — work, the pause mark is lifted.
    """
    goal = claude_session_goal_get(session_id)
    if not goal:
        return {'state': 'stop', 'goal': '', 'sleep': 0, 'reason': 'the goal was removed'}
    if goal.get('done_at'):
        return {'state': 'stop', 'goal': goal['goal'], 'sleep': 0, 'reason': 'the goal is reached'}
    if goal.get('held_at'):
        return {'state': 'stop', 'goal': goal['goal'], 'sleep': 0, 'reason': 'the pause of a human (g =), to raise: g +'}
    if goal.get('asking'):
        return {'state': 'wait', 'goal': goal['goal'], 'sleep': 3600, 'reason': 'waits for a human answer'}
    pause = claude_session_goal_budget(session_id)
    goals = _claude_session_goal_read()
    for key, item in goals.items():
        if isinstance(item, dict) and (key == session_id or item.get('sid') == session_id):
            if pause:
                item.update({'paused_until': time.time() + pause['sleep'], 'paused_why': pause['reason']})
            else:
                item.pop('paused_until', None)
                item.pop('paused_why', None)
    _claude_session_goal_write(goals)
    if pause:
        return {'state': 'pause', 'goal': goal['goal'], **pause}
    return {'state': 'go', 'goal': goal['goal'], 'sleep': 0, 'reason': ''}


def claude_session_goal_budget(session_id: str) -> dict:
    """The fuse: the subscription window of the session account beyond the threshold — `{sleep, reason}`, else `{}`.

    The snapshot is the freshest among the sessions of the same account (by the weekly window reset).
    With no snapshot, or when the window has already reset — working is allowed.
    """
    limits = _claude_session_goal_limits(session_id)
    now = time.time()
    for window, edge, label in (('seven_day', CLAUDE_SESSION_GOAL_PAUSE_7D, 'week'),
                                ('five_hour', CLAUDE_SESSION_GOAL_PAUSE_5H, '5 h')):
        item = limits.get(window) or {}
        resets = float(item.get('resets_at') or 0)
        used = float(item.get('used_percentage') or 0)
        if resets > now and used >= edge:
            return {'sleep': int(resets - now) + 60,
                    'reason': f"the {label} window is taken by {used:.0f}% (threshold {edge}%), reset "
                              f"{time.strftime('%d.%m %H:%M', time.localtime(resets))}"}
    return {}


def claude_session_goal_done(session_id: str, text: str) -> bool:
    """The Goal is reached: the `done_at` mark, the result goes as the last round. The rounds after this — `STOP`."""
    if not claude_session_goal_note(session_id, f'Reached: {text}'):
        return False
    goals = _claude_session_goal_read()
    for key, item in goals.items():
        if isinstance(item, dict) and (key == session_id or item.get('sid') == session_id):
            item['done_at'] = time.time()
    _claude_session_goal_write(goals)
    return True


def claude_session_goal_ask(session_id: str, question: str) -> bool:
    """A human answer is needed: Goal does not hold the turn, the rounds wait. An answer lifts it (`claude_session_goal_seen`)."""
    if not claude_session_goal_note(session_id, f'❓ {question}'):
        return False
    goals = _claude_session_goal_read()
    for key, item in goals.items():
        if isinstance(item, dict) and (key == session_id or item.get('sid') == session_id):
            item.update({'asking': question[:CLAUDE_SESSION_GOAL_LAST], 'asking_at': time.time()})
    _claude_session_goal_write(goals)
    return True


def claude_session_goal_seen(session_id: str = '', pid: int = 0) -> None:
    """A human wrote into the session — the alert is seen, the question answered. Nothing to lift — the file is untouched."""
    goals = _claude_session_goal_read()
    keys = [key for key, item in goals.items() if isinstance(item, dict)
            and (item.get('alert') or item.get('asking'))
            and (key in (session_id, f'pid:{pid}') or (session_id and item.get('sid') == session_id))]
    for key in keys:
        for field in ('alert', 'alert_at', 'asking', 'asking_at'):
            goals[key].pop(field, None)
    if keys:
        _claude_session_goal_write(goals)


def claude_session_goal_notes_path(session_id: str) -> str:
    """The file of the round entries of the goal of a session."""
    return os.path.join(os.path.expanduser(CLAUDE_SESSION_GOAL_NOTES), f'{session_id}.md')


def claude_session_goal_loop_brief(session_id: str, kind: str = 'loop') -> str:
    """The text for `/loop`: short — the rules of a round arrive fresh from `round` at every round.

    ⚠ The full text in `/loop` froze: an edit of the rules (memory, plan) did not reach a goal already
    running until a human said `g +`. `round` on GO prints the current rules.
    """
    module = f"PYTHONPATH={CLAUDE_SESSION_GOAL_PYPATH} python3 -m claude_.session.claude_session_goal"
    return (f"Session {kind.upper()} round. Run `{module} round {session_id}` and act on its output: "
            f"STOP / WAIT / PAUSE as it says; on GO it prints the current rules of the round — follow them.")


def claude_session_goal_loop(goal: str, session_id: str, kind: str = 'loop') -> str:
    """The round text for `/loop`: what to do at every wakeup. In English it is cheaper in tokens."""
    module = (f"PYTHONPATH={CLAUDE_SESSION_GOAL_PYPATH} python3 -m claude_.session.claude_session_goal")
    if kind == 'goal':
        return claude_session_goal_loop_goal(goal, session_id, module)
    head = f"Standing session LOOP, it never ends (set by the human with `l`): {goal}\n"
    return (head +
            f"One round:\n"
            f"1. Start with `{module} round {session_id}`. `STOP` — removed or achieved: stop the loop "
            f"(ScheduleWakeup stop) and do nothing else. `WAIT` — a question to the human is pending: do no work, "
            f"schedule the next wakeup at 3600 s, say nothing. `PAUSE <seconds> <why>` — the subscription window "
            f"is nearly used up: do NO work this round, just schedule the next wakeup (the runtime caps the "
            f"delay at 3600 s — use min(<seconds>, 3600)) and say nothing. `GO` — continue.\n"
            f"2. Read notes of previous rounds: {claude_session_goal_notes_path(session_id)} (may be absent).\n"
            f"3. Do the next useful step toward the goal. Bulky work (reading logs, searching, research) — "
            f"to background subagents (subagent tools or background Bash tasks), not into your own turn. "
            f"To watch logs, arm the Monitor tool on the log with a filter for "
            f"the lines that matter, instead of polling.\n"
            f"4. Nothing irreversible on your own (commits, push, prod, deleting, restarting services): "
            f"ask the human instead.\n"
            f"5. Record the result of the round in 1-3 lines, in Russian: `{module} note {session_id} \"<result>\"`.\n"
            f"   If the event the goal is waiting for has happened (a trigger: an error in the log, the awaited "
            f"change, a threshold): record it with `{module} note {session_id} --alert \"<what happened>\"`, "
            f"notify the human (PushNotification tool if available, plus a clear line in the chat), then KEEP "
            f"the loop going — it stays until the human removes it (or, for a GOAL, until it is achieved).\n"
            f"6. Schedule the next round yourself: nothing new — a long delay (1200-3600 s); something in "
            f"progress — shorter. Tell the human only what is new.")


def claude_session_goal_loop_goal(goal: str, session_id: str, module: str) -> str:
    """The work text of a Goal: the plan as a tree, step by step, a retrospective and a new cycle; the bulky part — to subagents."""
    plan = module + '_plan'
    memory = module + '_memory'
    return (f"Session GOAL with an end (set by the human with `g`): {goal}\n"
            f"Work CONTINUOUSLY until it is achieved — a stop hook sends you back if you end the turn "
            f"without a reason. The work is driven by a PLAN kept in a file, not in this chat (the chat gets "
            f"compacted): `{plan} show {session_id}`.\n\n"
            f"Each step:\n"
            f"1. `{module} round {session_id}`: STOP — removed or achieved: stop the loop (ScheduleWakeup stop). "
            f"PAUSE <s> — subscription window nearly used up: no work, ScheduleWakeup min(<s>, 3600), end the "
            f"turn. GO — continue.\n"
            f"2. `{plan} next {session_id} --round`:\n"
            f"   EMPTY — no plan for this cycle. Read `{plan} show` (past cycles' retrospectives, dead ends, "
            f"the tried registry). First cycle: set `{plan} criterion {session_id} \"<how success is measured>\"` "
            f"and `progress`. Build the plan: 3-6 directions (`{plan} add {session_id} - \"<direction>\"`) "
            f"with concrete steps under them (`add {session_id} <parent> \"<step>\"`). Every step is ACTIVE work "
            f"with an end (find, check, make, ask) — never «watch», «wait for new tasks» or «monitor» as a step: "
            f"that is a Loop, and a Goal does not idle. Known directions exhausted — the first steps of the "
            f"new plan are subagent web research for NEW directions (not in the tried registry, not past dead "
            f"ends). Never re-add a direction "
            f"that is a dead end in a past cycle for the same reason. Boundaries you are unsure about (money, "
            f"accounts, acting on the human's behalf) — a step with a question on it.\n"
            f"   NODE <n> <step> — do it: `{plan} set {session_id} <n> doing`, then the work. Before any action "
            f"check the registry: `{plan} tried {session_id} \"<site:method>\"` — not NEW means it was done: "
            f"repeat only if something changed, and say what. After: record `tried` with the outcome, and set "
            f"the node `done` (with the result) or `dead` (with the reason — the next plan relies on it); split "
            f"it into substeps with `add` if it turned out bigger. Update `progress` when it moves.\n"
            f"   STALE <n> <step> — the step has spun several rounds without changing: close it NOW "
            f"(`set {session_id} <n> done|dead \"<why>\"`), then `next` again; nothing open — RETRO and a new "
            f"plan of active steps.\n"
            f"   WAIT <questions> — every open step waits for the human: end the turn, the answers come as "
            f"messages.\n"
            f"   RETRO — the plan is exhausted: write a retrospective (what worked, dead ends and why, what "
            f"was learned, progress vs the criterion) — `{plan} retro {session_id} \"<text>\"` — it starts the "
            f"next cycle with an empty plan; build the new plan from it.\n"
            f"3. Questions to the human ONLY through the AskUserQuestion tool — never as plain text in the "
            f"chat (plain text is not a question: the session shows as idle and nobody notices). Per step: "
            f"record it with `{plan} ask {session_id} <n> \"<question>\"`; if other branches can move, hand "
            f"them to subagents in the background FIRST (the question holds the turn until answered); then "
            f"call AskUserQuestion. Put the answer into that node (`set <n> doing \"answer: …\"`) and into "
            f"memory as `answer`. Options you offer are directions of ACTIVE work — never «watch passively», "
            f"«wait» or «close the goal»: only the human stops a goal (`g -`).\n"
            f"4. SUBAGENTS FIRST: every bulky step — search, research, reading, comparing, drafting, checking "
            f"— goes to background subagents (subagent tools or background Bash tasks), never into your own "
            f"turn. You only decide, keep the plan, and accept results. NEVER block the turn waiting for "
            f"them: every command that waits for background work runs with run_in_background: true in the "
            f"Bash tool — never in the foreground. Then do other independent steps or end the turn: the "
            f"background task wakes you when the answers are in (the session shows as bg), and the "
            f"human's messages are read at once meanwhile. A step handed to subagents keeps its handover on "
            f"the node: `{plan} set {session_id} <n> doing \"subagents: <task ids>\"`, one stable handover "
            f"per step. Before launching anything for a step, read its node: already handed over — do not "
            f"start the same work again, wait it out or collect it by the SAME ids; never a fresh copy for "
            f"the same work.\n"
            f"5. Nothing irreversible on your own (payments, registrations, messages to people, commits, prod): "
            f"a question on the step instead. Code belongs to the session's own project repository; the "
            f"`{CLAUDE_SESSION_GOAL_PYPATH}` checkout is only for running these commands.\n"
            f"6. After each step: `{module} note {session_id} \"<1-3 lines in Russian>\"`; an event worth "
            f"telling the human — `note --alert` and a clear line in the chat.\n"
            f"7. A pause is your call when waiting makes sense (a build, a reply, an external event): "
            f"ScheduleWakeup, then end the turn.\n"
            f"8. Achieved by the criterion: `{module} done {session_id} \"<what was achieved>\"`, tell the "
            f"human, ScheduleWakeup stop.\n\n"
            f"MEMORY shared by all goals, projects and subagents of this machine — use it so that no agent "
            f"steps on the same rake twice (`{memory}`):\n"
            f"- READ when building a plan: `search \"<the goal>\"` and per direction — known dead ends and "
            f"lessons shape the plan. Before a step about a site, platform or service: `check <domain>` (exact, "
            f"`bounty.example`); otherwise `search \"<the step>\"`. Before asking the human: `search "
            f"\"<question>\" --kind answer` — maybe already answered. Memory is ENGLISH ONLY, lowercase (texts, tags, "
            f"queries; Cyrillic is rejected) — translate before writing or searching. The score is shown, judge "
            f"relevance yourself.\n"
            f"- WRITE what the next agent must know, generalized and short: a fact about an entity (`add "
            f"<domain> fact \"fake bounty site, no payouts\"`), a dead end with the reason (`dead_end`), what "
            f"worked (`works`), a resource, every human answer (`answer`), 1-5 lessons at each retrospective "
            f"(`lesson`). Always `--tags` in English, lowercase (kyc, scam, bounty, payout) and `--goal \"<the goal in English>\"`.\n"
            f"- SUBAGENTS: put into every background task touching sites/services: \"Before working with a site run "
            f"`{memory} check <domain>`; record what you learn with `{memory} add <domain> fact|dead_end|works "
            f"\\\"...\\\" --tags ...`\".")


def _claude_session_goal_limits(session_id: str) -> dict:
    # `rate_limits` of the freshest snapshot of the account of this session; with no snapshot of its own — the freshest one at all.
    snapshots = []
    for path in glob.glob(os.path.join(os.path.expanduser(CLAUDE_SESSION_RATE_DIR), '*.json')):
        try:
            with open(path, encoding='utf-8') as handle:
                snapshots.append(json.load(handle))
        except (OSError, ValueError):
            continue
    snapshots = [row for row in snapshots if isinstance(row, dict) and isinstance(row.get('rate_limits'), dict)]
    mine = next((row for row in snapshots if row.get('session_id') == session_id), None)
    if mine:
        account = str((mine['rate_limits'].get('seven_day') or {}).get('resets_at') or '')
        snapshots = [row for row in snapshots if claude_session_rate_same(
            str((row['rate_limits'].get('seven_day') or {}).get('resets_at') or ''), account)]
    if not snapshots:
        return {}
    return max(snapshots, key=lambda row: float(row.get('at') or 0))['rate_limits']


def _claude_session_goal_read() -> dict:
    try:
        with open(os.path.expanduser(CLAUDE_SESSION_GOAL_FILE), encoding='utf-8') as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _claude_session_goal_write(goals: dict) -> None:
    path = os.path.expanduser(CLAUDE_SESSION_GOAL_FILE)
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, 'w', encoding='utf-8') as handle:
            json.dump(goals, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


if __name__ == '__main__':
    command, session = (sys.argv[1:3] + ['', ''])[:2]
    if command == 'round':
        verdict = claude_session_goal_round(session)
        print({'go': 'GO', 'pause': f"PAUSE {verdict['sleep']} {verdict['reason']}", 'stop': 'STOP',
               'wait': 'WAIT'}[verdict['state']])
        if verdict['state'] == 'go':
            # The rules of a round are fresh at every round (`claude_session_goal_loop_brief`).
            print('\n' + claude_session_goal_loop(verdict['goal'], session,
                                                  claude_session_goal_get(session).get('kind') or 'loop'))
    elif command == 'done' and len(sys.argv) > 3:
        sys.exit(0 if claude_session_goal_done(session, ' '.join(sys.argv[3:])) else 1)
    elif command == 'ask' and len(sys.argv) > 3:
        sys.exit(0 if claude_session_goal_ask(session, ' '.join(sys.argv[3:])) else 1)
    elif command == 'get':
        print(claude_session_goal_get(session).get('goal') or '')
    elif command == 'note' and len(sys.argv) > 3:
        words = sys.argv[3:]
        loud = '--alert' in words
        words = [word for word in words if word != '--alert']
        sys.exit(0 if words and claude_session_goal_note(session, ' '.join(words), loud) else 1)
    else:
        print(__doc__)
        sys.exit(2)
