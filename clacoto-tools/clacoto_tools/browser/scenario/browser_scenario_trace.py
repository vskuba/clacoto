"""A run whole in one glance: the steps' trace and what really left to the site.

Search: a run whole in one glance, steps trace and what left to the site, inspect a scenario run
Documentation: browser_scenario

The question "what happened on the run" was assembled by hand until now: a SELECT of the trace,
a JSON parse, then another one — over the `extract` column, because the POST payloads
live there, and their `phone=%2B38%28097%29+337…` must be decoded to see the
phone, not the percent mush. Two queries and a heredoc with urldecode per each
"did the form really fill".

The trace is what the executor writes into the journal (`browser_scenario_run`): one
record per step, with the outcome, the duration, and masked secrets. Here it
simply unfolds into a human-readable form, and the collected values print
so that the POST reads by eye.

The run numbers grow; the scenario's last run — `--scenario N` without a number.
"""
import argparse
import asyncio
import json
import urllib.parse

from clacoto_tools.browser.scenario.browser_scenario_store import browser_scenario_runs


async def browser_scenario_trace(run_id: int = 0, scenario_id: int = 0) -> dict:
    """The run's records: the steps' trace and the collected, parsed from the database columns.

    Search: run records steps trace and collected parsed, read the run trace, parse a scenario run

    Args:
        run_id: the run's number; zero — take the last run of `scenario_id`.
        scenario_id: whose last run, when there is no number of one's own.

    Returns:
        {'run': the journal row, 'trace': a list of the step records, 'extract': dict
        of the collected}.

    Raises:
        KeyError: there is no run.
    """
    if run_id:
        # The row is taken by number, not by combing the journal: the runs of old
        # cards must not vanish because they did not fit into the limit.
        from clacoto_tools.mysql_.mysql_ import mysql_get_db_async
        async with mysql_get_db_async() as db:
            await db.execute(
                'SELECT r.*, s.name AS scenario_name FROM browser_scenario_run r'
                '  JOIN browser_scenario s ON s.id = r.scenario_id WHERE r.id = %s',
                (int(run_id),))
            row = await db.fetchone()
    else:
        rows = await browser_scenario_runs(scenario_id=int(scenario_id), limit=1)
        row = rows[0] if rows else None
    if not row:
        raise KeyError(f'no run {run_id or f"of scenario {scenario_id}"}')
    return {
        'run': row,
        'trace': _json_load(row.get('trace'), []),
        'extract': _json_load(row.get('extract'), {}),
    }


def browser_scenario_trace_text(got: dict) -> list:
    """A parsed run — as lines: the heading, the steps, the collected, the sending.

    Search: parsed run as lines heading steps collected sending, render the run trace, run trace as text
    """
    run = got['run']
    lines = [f'run {run["id"]}  "{run.get("scenario_name", "?")}"  '
             f'{run["status"]}  step {run["step_no"]}  {run["duration_ms"]} ms  '
             f'{run.get("created_at", "")}']
    if run.get('error'):
        lines.append(f'ERROR: {_oneline(run["error"])}')
    for record in got['trace']:
        mark = 'ok ' if record.get('ok') else '!! '
        tail = f' — {_oneline(record["error"])}' if record.get('error') else ''
        shown = record.get('value')
        shown = f'  → {shown}' if shown not in (None, '') else ''
        lines.append(f'{mark}{record.get("index", "?"):>3}  {record.get("action", "")} '
                     f'{record.get("target", "")}{shown}  '
                     f'[{record.get("ms", 0)} ms]{tail}')
    for name, value in (got['extract'] or {}).items():
        if isinstance(value, list) and value and isinstance(value[0], dict) \
                and 'url' in value[0]:
            lines.append(f'NET "{name}":')
            for one in value:
                lines.append(f'  {one.get("status", "?")}  {one.get("method", "")} '
                             f'{_short(str(one.get("url", "")), 90)}')
                for key, item in _body_fields(one.get('body', '')).items():
                    lines.append(f'      {key} = {_short(item, 120)}')
        else:
            lines.append(f'COLLECTED "{name}": {_short(str(value), 160)}')
    return lines


def _body_fields(body):
    """The request's body — as pairs: urlencoded decoded, JSON parsed, the rest as is."""
    text = str(body or '')
    if not text:
        return {}
    if text.startswith('{'):
        try:
            data = json.loads(text)
            return {key: str(value) for key, value in data.items()} \
                if isinstance(data, dict) else {'<json>': text}
        except ValueError:
            return {'<json>': text}
    pairs = urllib.parse.parse_qsl(text, keep_blank_values=True)
    return dict(pairs) if pairs else {'<body>': text}


def _oneline(text: str) -> str:
    """A multiline error text — by its first line: the step's "Call log" does not decorate it."""
    first = str(text).strip().splitlines()[0] if str(text).strip() else ''
    return _short(first, 200)


def _short(text: str, cap: int) -> str:
    return text if len(text) <= cap else text[:cap] + '…'


def _json_load(value, default):
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value) if value else default
    except (TypeError, ValueError):
        return default


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Parsing a scenario run: steps with outcomes and the sent bodies.')
    ap.add_argument('run_id', nargs='?', type=int, default=0,
                    help='the run number; or take the last one of --scenario')
    ap.add_argument('--scenario', type=int, default=0, help='whose last run')
    ap.add_argument('--json', action='store_true', help='raw, not lines')
    ns = ap.parse_args()

    async def _main():
        # The CLI may run from the host: the container's name from `.env` is not visible from here, and the pool
        # starts once per process — we start it with a working address before the first
        # request, further the common layer takes exactly that one.
        from clacoto_tools.mysql_.mysql_ import mysql_pool_get
        from clacoto_tools.mysql_.mysql_host import mysql_host_address
        await mysql_pool_get(*mysql_host_address())


        got = await browser_scenario_trace(ns.run_id, scenario_id=ns.scenario)
        if ns.json:
            print(json.dumps(got, ensure_ascii=False, default=str))
        else:
            for line in browser_scenario_trace_text(got):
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
