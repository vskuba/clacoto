"""Editing a scenario from the shell: a pinpoint operation instead of rewriting the whole list.

Search: edit a scenario from the shell pinpoint, edit steps without rewriting the list, scenario editing operations
Documentation: browser_scenario

Every edit of steps by hand is a `docker compose exec … python - <<'PY'` in
which a list of dict's is read, an item is sewn in by a positional insert and written
back through `browser_scenario_save` with all the fields. The harness is longer than the meaning,
and a typo in a step number rewrites the wrong one: a scenario lives as a list, and
"change the third selector" is expressed nowhere outward.

Here are three operations upon a step list — `set` (edit the fields of N-th), `insert`
(insert before N-th), `rm` (remove N-th) and `move` — and all of it with saving through
`browser_scenario_save`, which checks the steps against the container's schema. Step numbers
— from one, as the film and the panel show them.

The reading and writing themselves — `browser_scenario_get`/`browser_scenario_save`; this
module is not a store but an editor: it only knows the step's shape
(`BrowserScenarioStep`).
"""
import argparse
import asyncio
import json
import sys

from clacoto_tools.browser.scenario.browser_scenario import BROWSER_SCENARIO_ACTIONS
from clacoto_tools.browser.scenario.browser_scenario_store import browser_scenario_get, browser_scenario_save

# The fields a step can have at all (`BrowserScenarioStep`). Necessity
# per a concrete action is checked by the schema on saving, not here: the same
# `click` with `value` "x,y" is outside the registry's fields of the action, but is legal — the registry
# describes what is required, not what is solely possible.
_STEP_FIELDS = {'action', 'selector', 'url', 'value', 'key', 'name', 'fields',
                'timeout_ms', 'optional', 'submit', 'shot', 'shot_selector'}


async def browser_scenario_edit(scenario_id: int, ops: list) -> dict:
    """Apply the operations to a scenario's steps and save it.

    Search: apply operations to scenario steps and save, edit scenario steps, modify a saved scenario

    Args:
        scenario_id: which scenario.
        ops: operations, each one a dict:
            {'op': 'set',    'no': 3, 'step': {'selector': '…'}} — edit the fields;
            {'op': 'insert', 'no': 4, 'step': {'action': 'hover', …}} — insert
                before step 4 (no = steps+1 — to the end);
            {'op': 'rm',     'no': 7} — remove the step;
            {'op': 'move',   'no': 5, 'to': 2} — rearrange.

    Returns:
        {'steps': the updated list — by it itself, without rereading, you see what came out}.

    Raises:
        KeyError: no such scenario; ValueError: an operation out of the list, an action not from
            the registry, a `set` dragging in a foreign field — all this before the write, the list in
            the database stays untouched.

    ⚠ The executing service caches the scenarios it read (in MyApp — 600 s,
    `cyber_worker`). The edit goes into the database at once, but the nearest run may go
    with the old list: after an edit restart the executor (`docker_compose_ops`)
    or wait out the cache.
    """
    scenario = await browser_scenario_get(int(scenario_id))
    steps = [dict(step) for step in scenario['steps']]
    for one in ops or []:
        steps = _step_op(steps, one)
    await browser_scenario_save(
        scenario['name'], steps, site_id=scenario.get('site_id', 0),
        goal=scenario.get('goal', ''), start_url=scenario.get('start_url', ''),
        variables=scenario.get('variables') or {},
        status=scenario.get('status', 'active'), scenario_id=int(scenario_id),
        device=scenario.get('device', 'any'))
    return {'steps': steps}


def browser_scenario_steps_table(steps: list) -> list:
    """The steps into human-readable lines: №, action, target, value, flags.

    Search: steps into human readable lines, render scenario steps as a table, show the step list

    The panel and the run's film show them in that same order; the lines are what you
    put into `--show` without reassembling dict's by hand.
    """
    rows = []
    for no, step in enumerate(steps, start=1):
        fields = [str(step.get('action', ''))]
        target = step.get('selector') or step.get('url') or step.get('key') or ''
        if target:
            fields.append(str(target))
        if step.get('value'):
            fields.append(f'= {step["value"]}')
        flags = [word for word in ('submit', 'optional') if step.get(word)]
        if step.get('shot'):
            flags.append(f'shot={step["shot"]}')
        if flags:
            fields.append('+' + ','.join(flags))
        rows.append(f'{no:>3}  ' + '  '.join(fields))
    return rows


def _step_op(steps: list, one: dict) -> list:
    """One operation upon the step list; an error — ValueError, the list untouched."""
    op, no = one.get('op', ''), int(one.get('no', 0))
    if op not in ('set', 'insert', 'rm', 'move'):
        raise ValueError(f'unknown operation {op!r}: set, insert, rm, move')
    if not 1 <= no <= len(steps) + (1 if op == 'insert' else 0):
        raise ValueError(f'step {no} is out of the list ({len(steps)} steps)')
    step = dict(one.get('step') or {})
    if op in ('set', 'insert'):
        if op == 'insert':
            if step.get('action') not in BROWSER_SCENARIO_ACTIONS:
                raise ValueError(f'action {step.get("action")!r} not in the registry: '
                                 f'{", ".join(sorted(BROWSER_SCENARIO_ACTIONS))}')
            if not set(step) <= _STEP_FIELDS:
                raise ValueError(f'the step has foreign fields: '
                                 f'{", ".join(sorted(set(step) - _STEP_FIELDS))}')
        else:
            if not set(step) <= _STEP_FIELDS:
                raise ValueError(f'the edit brings foreign fields: '
                                 f'{", ".join(sorted(set(step) - _STEP_FIELDS))}')
            steps[no - 1] = {**steps[no - 1], **step}
            return steps
        steps.insert(no - 1, step)
        return steps
    if op == 'rm':
        return steps[:no - 1] + steps[no:]
    to = int(one.get('to', 0))
    if not 1 <= to <= len(steps):
        raise ValueError(f'where to ({to}) is out of the list')
    moved = steps[no - 1]
    rest = steps[:no - 1] + steps[no:]
    rest.insert(to - 1, moved)
    return rest


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Pinpoint editing of scenario steps: set, insert, rm, move.')
    ap.add_argument('scenario_id', type=int)
    ap.add_argument('--show', action='store_true',
                    help='only show the steps as a table')
    ap.add_argument('--set', nargs=2, metavar=('N', 'JSON'), action='append',
                    help='edit step N: JSON of fields, e.g. \'{"selector":"a.b"}\'')
    ap.add_argument('--insert', nargs=2, metavar=('N', 'JSON'), action='append',
                    help='insert a step before N-th: the whole step JSON')
    ap.add_argument('--rm', type=int, action='append', metavar='N')
    ap.add_argument('--move', nargs=2, type=int, metavar=('N', 'TO'),
                    action='append')
    ns = ap.parse_args()

    async def _main():
        # The CLI may run from the host: the container's name from `.env` is not visible from here, and the
        # pool is started once per process — we start it with a working address before the first
        # request, further the common layer takes exactly that one.
        from clacoto_tools.mysql_.mysql_ import mysql_pool_get
        from clacoto_tools.mysql_.mysql_host import mysql_host_address
        await mysql_pool_get(*mysql_host_address())


        if ns.show:
            scenario = await browser_scenario_get(ns.scenario_id)
            print(f'«{scenario["name"]}» ({scenario.get("status", "?")})')
            for line in browser_scenario_steps_table(scenario['steps']):
                print(line)
            return 0
        ops = ([{'op': 'set', 'no': int(n), 'step': json.loads(body)}
                for n, body in ns.set or []]
               + [{'op': 'insert', 'no': int(n), 'step': json.loads(body)}
                  for n, body in ns.insert or []]
               + [{'op': 'rm', 'no': n} for n in ns.rm or []]
               + [{'op': 'move', 'no': n, 'to': to} for n, to in ns.move or []])
        if not ops:
            print('not a single operation; --show will show the current steps', file=sys.stderr)
            return 2
        got = await browser_scenario_edit(ns.scenario_id, ops)
        for line in browser_scenario_steps_table(got['steps']):
            print(line)
        return 0

    async def _cli():
        try:
            return await _main()
        finally:
            # the pool lives longer than this run: not closing — the connections reach the
            # garbage collector after the loop's end and shout "Event loop is closed"
            from clacoto_tools.mysql_.mysql_ import mysql_pool_close
            await mysql_pool_close()


    raise SystemExit(asyncio.run(_cli()))
