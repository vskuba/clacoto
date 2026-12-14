"""The Goal plan of a session: a tree of steps, an "already tried" registry, retrospectives, cycles.

A long Goal ("earn $5") without a plan walks in circles: the round notes are a ribbon from which,
after twenty rounds, you cannot read off what was already tried, and the context of a conversation compacts.
That is why the course of work is a structure in the file `<CLAUDE_SESSION_GOAL_NOTES>/<sessionId>.plan.json`:

* **Nodes** — directions and steps as a tree (`1`, `1.2`, `1.2.1`), each with a state:
  `todo` · `doing` · `done` · `dead` (a dead end, with a reason) · `ask` (a question to a human).
  A question holds **only its own node**: the work goes on along the other branches.
* **The `tried` registry** — what was already done, under a short key ("platform:method") with a
  result: before acting a round checks it, a repeat goes only with a note on what changed.
* **A cycle**: plan → steps (`next` chooses: first `doing`, then `todo` in order) → no open steps
  left — `RETRO`: the retrospective (`retro`) archives the plan and starts cycle N+1; a new plan
  is built from the retrospectives and the registry — the dead ends of past cycles do not repeat.
  `next` → `WAIT` — every open step waits for a human answer: only then may a Goal stand still.
* **A spinning step** — `STALE`: a round (`next --round`) hands out the same node while its state
  has not changed for `CLAUDE_SESSION_GOAL_PLAN_STALE` rounds. A step without an end ("observe",
  "wait for new tasks") is a Loop inside a Goal: that is how the goal "Earn $5" walked in circles
  for a day with a single node "passive observation" and looked for nothing new. `STALE` demands
  closing the node and going on with active steps.
* **The criterion and the progress** (`criterion`, `progress`) — what to measure the achievement
  by ("$ on the account") and where things stand now ("$0 / $5"): visible in the hint above the word "Goal".

```bash
M="python3 -m claude_.session.claude_session_goal_plan"
$M show <sid>                              # the plan, the registry, the past retrospectives
$M criterion <sid> "money on the account, $5"   ·  $M progress <sid> "$0 / $5"
$M add <sid> <parent|-> "the step"         # prints the number of the new node
$M set <sid> <node> doing|done|dead|todo ["why"]
$M ask <sid> <node> "the question"         # the node waits for an answer, the rest — to work
$M next <sid> [--round]                    # NODE <node> <step> | STALE <node> <step> | WAIT | RETRO | EMPTY
$M tried <sid> "key" ["result"]            # without a result — a check: NEW or the past result
$M retro <sid> "what worked, dead ends, conclusions"   # cycle N+1 with an empty plan
```
"""
import json
import os
import sys
import time

from clacoto.claude_.session.claude_session_goal import CLAUDE_SESSION_GOAL_NOTES, claude_session_goal_note

# The states of a node; the open ones are those you can still work along.
CLAUDE_SESSION_GOAL_PLAN_STATES = ('todo', 'doing', 'done', 'dead', 'ask')
CLAUDE_SESSION_GOAL_PLAN_OPEN = ('doing', 'todo')
# The state glyphs in the rendering of the plan.
CLAUDE_SESSION_GOAL_PLAN_MARK = {'todo': '○', 'doing': '▶', 'done': '✓', 'dead': '✗', 'ask': '?'}
# How many past retrospectives to show in full (the rest as one line).
CLAUDE_SESSION_GOAL_PLAN_RETROS = 3
# How many rounds in a row a node may be handed out without changing its state before it becomes `stale`.
CLAUDE_SESSION_GOAL_PLAN_STALE = 3


def claude_session_goal_plan_path(session_id: str) -> str:
    """The file of the Goal plan of a session."""
    return os.path.join(os.path.expanduser(CLAUDE_SESSION_GOAL_NOTES), f'{session_id}.plan.json')


def claude_session_goal_plan_get(session_id: str) -> dict:
    """The plan: `{cycle, criterion, progress, nodes: {number: {...}}, tried: {key: {...}}, retros: [...]}`."""
    try:
        with open(claude_session_goal_plan_path(session_id), encoding='utf-8') as handle:
            plan = json.load(handle)
        if isinstance(plan, dict):
            return _claude_session_goal_plan_norm(plan)
    except (OSError, ValueError):
        pass
    return _claude_session_goal_plan_norm({})


def claude_session_goal_plan_add(session_id: str, parent: str, title: str) -> str:
    """Add a step under `parent` (`-` or empty — a top-level direction); return its number."""
    plan = claude_session_goal_plan_get(session_id)
    parent = '' if parent in ('', '-') else parent
    if parent and parent not in plan['nodes']:
        raise ValueError(f"there is no node {parent}")
    siblings = [key for key, node in plan['nodes'].items() if node['parent'] == parent]
    number = f"{parent}.{len(siblings) + 1}" if parent else str(len(siblings) + 1)
    plan['nodes'][number] = {'parent': parent, 'title': title, 'state': 'todo', 'why': '', 'at': time.time()}
    _claude_session_goal_plan_write(session_id, plan)
    return number


def claude_session_goal_plan_set(session_id: str, number: str, state: str, why: str = '') -> None:
    """The state of a node; `dead` comes with a reason (by it a new plan will not repeat the dead end)."""
    if state not in CLAUDE_SESSION_GOAL_PLAN_STATES:
        raise ValueError(f'state {state}: one of {", ".join(CLAUDE_SESSION_GOAL_PLAN_STATES)}')
    plan = claude_session_goal_plan_get(session_id)
    if number not in plan['nodes']:
        raise ValueError(f"there is no node {number}")
    node = plan['nodes'][number]
    if node.get('state') != state:
        # The state changed — the step moves: its round counter starts over.
        node.pop('rounds', None)
    node.update({'state': state, 'at': time.time()})
    if why:
        node['why'] = why
    if state != 'ask':
        node.pop('ask', None)
    _claude_session_goal_plan_write(session_id, plan)


def claude_session_goal_plan_ask(session_id: str, number: str, question: str) -> None:
    """A question to a human on a node: it holds only this node, the other branches go to work.

    The question is at the same time an alert of the goal (`note --alert`): the word in the table
    blinks until a human writes into the session. ⚠ A question that sits only in the plan was not
    seen by a human: the model recorded it and did not ask it, and a yellow word without blinking is
    easy to miss. The question itself goes only through the `AskUserQuestion` tool: text in the chat
    does not count as a question, the session looks idle.
    """
    plan = claude_session_goal_plan_get(session_id)
    if number not in plan['nodes']:
        raise ValueError(f"there is no node {number}")
    plan['nodes'][number].update({'state': 'ask', 'ask': question, 'at': time.time()})
    _claude_session_goal_plan_write(session_id, plan)
    claude_session_goal_note(session_id, f'Question to step {number}: {question}', alert=True)


def claude_session_goal_plan_next(session_id: str, count: bool = False) -> dict:
    """The next step: `{state: node|stale|wait|retro|empty, node, title, asks}`.

    `node` — first the `doing` ones, then `todo` by the order of numbers; for a step with substeps a
    substep (a leaf) is taken. A node under a closed ancestor (`done`/`dead`/`ask`) is not taken.
    `wait` — there are no open ones but there are questions. `retro` — the plan is spent: time for a
    retrospective. `empty` — there is no plan (the first round of a cycle): compose one. `count` —
    this is a round: the node handed out gets another round; more than CLAUDE_SESSION_GOAL_PLAN_STALE
    without a state change — `stale`. ⚠ Only a round counts (`next --round`); the Stop hook and the hint call without `count`.
    """
    plan = claude_session_goal_plan_get(session_id)
    nodes = plan['nodes']
    if not nodes:
        return {'state': 'empty', 'node': '', 'title': '', 'asks': []}
    asks = [f"{key}: {node.get('ask', '')}" for key, node in _claude_session_goal_plan_sorted(nodes)
            if node['state'] == 'ask']
    for wanted in CLAUDE_SESSION_GOAL_PLAN_OPEN:
        for key, node in _claude_session_goal_plan_sorted(nodes):
            if (node['state'] == wanted and _claude_session_goal_plan_reachable(nodes, key)
                    and not _claude_session_goal_plan_open_children(nodes, key)):
                state = 'node'
                if count:
                    node['rounds'] = node.get('rounds', 0) + 1
                    _claude_session_goal_plan_write(session_id, plan)
                    if node['rounds'] > CLAUDE_SESSION_GOAL_PLAN_STALE:
                        state = 'stale'
                return {'state': state, 'node': key, 'title': node['title'], 'asks': asks,
                        'rounds': node.get('rounds', 0)}
    if asks:
        return {'state': 'wait', 'node': '', 'title': '', 'asks': asks}
    return {'state': 'retro', 'node': '', 'title': '', 'asks': []}


def claude_session_goal_plan_tried(session_id: str, key: str, outcome: str = '') -> str:
    """The "already tried" registry: with a result — record it; without — check it (`NEW` or the past result)."""
    plan = claude_session_goal_plan_get(session_id)
    key = ' '.join(key.lower().split())
    if not outcome:
        seen = plan['tried'].get(key)
        return f"cycle {seen['cycle']}: {seen['outcome']}" if seen else 'NEW'
    plan['tried'][key] = {'outcome': outcome, 'cycle': plan['cycle'], 'at': time.time()}
    _claude_session_goal_plan_write(session_id, plan)
    return outcome


def claude_session_goal_plan_retro(session_id: str, text: str) -> int:
    """The retrospective of a cycle: the plan goes to the archive, cycle N+1 starts with an empty plan. Return N+1."""
    plan = claude_session_goal_plan_get(session_id)
    counts = _claude_session_goal_plan_counts(plan['nodes'])
    plan['retros'].append({'cycle': plan['cycle'], 'text': text, 'at': time.time(), 'counts': counts,
                           'dead': [f"{node['title']} — {node.get('why', '')}"
                                    for _, node in _claude_session_goal_plan_sorted(plan['nodes'])
                                    if node['state'] == 'dead']})
    plan.update({'cycle': plan['cycle'] + 1, 'nodes': {}})
    _claude_session_goal_plan_write(session_id, plan)
    return plan['cycle']


def claude_session_goal_plan_field(session_id: str, field: str, text: str) -> None:
    """The criterion of achievement (`criterion`) or the progress along it (`progress`)."""
    if field not in ('criterion', 'progress'):
        raise ValueError(f"field {field}: criterion or progress")
    plan = claude_session_goal_plan_get(session_id)
    plan[field] = text
    _claude_session_goal_plan_write(session_id, plan)


def claude_session_goal_plan_summary(session_id: str) -> dict:
    """The summary for the hint: `{cycle, criterion, progress, doing, counts, asks}`; no plan — `{}`."""
    plan = claude_session_goal_plan_get(session_id)
    if not plan['nodes'] and not plan['retros'] and not plan['criterion']:
        return {}
    doing = [f"{key} {node['title']}" for key, node in _claude_session_goal_plan_sorted(plan['nodes'])
             if node['state'] == 'doing']
    asks = [f"{key}: {node.get('ask', '')}" for key, node in _claude_session_goal_plan_sorted(plan['nodes'])
            if node['state'] == 'ask']
    return {'cycle': plan['cycle'], 'criterion': plan['criterion'], 'progress': plan['progress'],
            'doing': doing, 'counts': _claude_session_goal_plan_counts(plan['nodes']), 'asks': asks}


def claude_session_goal_plan_show(session_id: str) -> str:
    """The plan as text: the criterion, the tree, the registry, the retrospectives of past cycles."""
    plan = claude_session_goal_plan_get(session_id)
    lines = [f"Cycle {plan['cycle']} · criterion: {plan['criterion'] or '—'} · progress: {plan['progress'] or '—'}"]
    for key, node in _claude_session_goal_plan_sorted(plan['nodes']):
        depth = key.count('.')
        tail = f" — {node['why']}" if node.get('why') else ''
        tail += f" — question: {node['ask']}" if node['state'] == 'ask' else ''
        lines.append(f"{'  ' * depth}{CLAUDE_SESSION_GOAL_PLAN_MARK[node['state']]} {key} {node['title']}{tail}")
    if not plan['nodes']:
        lines.append('(there is no plan — compose one)')
    if plan['tried']:
        lines.append('Already tried:')
        lines += [f"  {key} — cycle {item['cycle']}: {item['outcome']}" for key, item in plan['tried'].items()]
    retros = plan['retros']
    if retros:
        lines.append('Past cycles:')
        for retro in retros[:-CLAUDE_SESSION_GOAL_PLAN_RETROS]:
            lines.append(f"  cycle {retro['cycle']}: {retro['text'][:120]}")
        for retro in retros[-CLAUDE_SESSION_GOAL_PLAN_RETROS:]:
            lines.append(f"  cycle {retro['cycle']}: {retro['text']}")
            lines += [f"    ✗ {dead}" for dead in retro.get('dead') or []]
    return '\n'.join(lines)


def _claude_session_goal_plan_norm(plan: dict) -> dict:
    plan.setdefault('cycle', 1)
    for field, empty in (('criterion', ''), ('progress', ''), ('nodes', {}), ('tried', {}), ('retros', [])):
        if not isinstance(plan.get(field), type(empty)):
            plan[field] = empty
    return plan


def _claude_session_goal_plan_sorted(nodes: dict) -> list:
    # By number as by numbers: 1.10 after 1.9.
    return sorted(nodes.items(), key=lambda item: [int(part) for part in item[0].split('.') if part.isdigit()])


def _claude_session_goal_plan_reachable(nodes: dict, key: str) -> bool:
    # Every ancestor is open: under a done, dead-end or waiting node we do not work.
    parent = nodes[key]['parent']
    while parent:
        if nodes.get(parent, {}).get('state') not in CLAUDE_SESSION_GOAL_PLAN_OPEN:
            return False
        parent = nodes[parent]['parent']
    return True


def _claude_session_goal_plan_open_children(nodes: dict, key: str) -> bool:
    return any(node['parent'] == key and node['state'] in CLAUDE_SESSION_GOAL_PLAN_OPEN + ('ask',)
               for node in nodes.values())


def _claude_session_goal_plan_counts(nodes: dict) -> dict:
    counts = {state: 0 for state in CLAUDE_SESSION_GOAL_PLAN_STATES}
    for node in nodes.values():
        counts[node['state']] = counts.get(node['state'], 0) + 1
    return counts


def _claude_session_goal_plan_write(session_id: str, plan: dict) -> None:
    path = claude_session_goal_plan_path(session_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f'{path}.{os.getpid()}.tmp'
    with open(tmp, 'w', encoding='utf-8') as handle:
        json.dump(plan, handle, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


if __name__ == '__main__':
    args = sys.argv[1:]
    command, session = (args + ['', ''])[:2]
    rest = args[2:]
    try:
        if command == 'show':
            print(claude_session_goal_plan_show(session))
        elif command == 'add' and len(rest) >= 2:
            print(claude_session_goal_plan_add(session, rest[0], ' '.join(rest[1:])))
        elif command == 'set' and len(rest) >= 2:
            claude_session_goal_plan_set(session, rest[0], rest[1], ' '.join(rest[2:]))
        elif command == 'ask' and len(rest) >= 2:
            claude_session_goal_plan_ask(session, rest[0], ' '.join(rest[1:]))
            print('recorded; NOW ask the question with the AskUserQuestion tool (not as text in the chat) — otherwise a human will not see it')
        elif command == 'next':
            step = claude_session_goal_plan_next(session, count='--round' in rest)
            print({'node': f"NODE {step['node']} {step['title']}",
                   'stale': f"STALE {step['node']} {step['title']} — {step.get('rounds')} rounds without a result",
                   'wait': 'WAIT ' + ' | '.join(step['asks']),
                   'retro': 'RETRO', 'empty': 'EMPTY'}[step['state']])
        elif command == 'tried' and rest:
            print(claude_session_goal_plan_tried(session, rest[0], ' '.join(rest[1:])))
        elif command == 'retro' and rest:
            print(f"cycle {claude_session_goal_plan_retro(session, ' '.join(rest))}")
        elif command in ('criterion', 'progress') and rest:
            claude_session_goal_plan_field(session, command, ' '.join(rest))
        else:
            print(__doc__)
            sys.exit(2)
    except ValueError as error:
        print(f'error: {error}', file=sys.stderr)
        sys.exit(1)
