"""The Tools section's `crashes` meta: exactly the failure runs, newest first, capped."""
import json
from pathlib import Path

from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now
from clacoto.tool_.tool_stats import tool_stats_model

NOW = tool_stable_test_clock_now()


def test_crashes_list_exactly_the_failure_runs_newest_first(tmp_path):
    """rc 70, a real signal and a declared crash land; outside stops and refusals do not."""
    cwd = str(tmp_path / 'proj')
    worktree = str(tmp_path / 'proj' / '.claude' / 'worktrees' / 'row-order')
    rows = [
        _run(NOW - 3600, rc=70, sec=1.2, cwd=worktree, args='--password hunter2',
             error={'type': 'ValueError', 'text': 'boom', 'where': 'demo_/demo_tool.py:3'}),
        _run(NOW - 3550, rc=1, sec=0.5, cwd=cwd),       # a refusal, not a crash
        _run(NOW - 3500, rc=-15, sec=0.5, cwd=cwd),     # stopped from outside, not a crash
        _run(NOW - 3450, rc=130, sec=0.2, cwd=cwd),     # SIGINT stop, not a crash
        _run(NOW - 3400, rc=137, sec=0.2, cwd=cwd),     # SIGKILL is a crash
        _run(NOW - 3350, rc=124, sec=0.2, cwd=cwd),     # timeout stop, not a crash
        _run(NOW - 3300, rc=3, sec=0.1, cwd=cwd),       # declared a crash code below
        _run(NOW - 3200, rc=2, sec=0.1, cwd=cwd),       # an ordinary refusal
        _run(NOW - 3100, rc=0, sec=0.1, cwd=cwd),       # success
    ]
    model = _model(tmp_path, rows, catalog=[
        {'kind': 'func', 'where': 'demo_/demo_tool.py', 'name': 'demo_tool',
         'summary': 'demo', 'exit': {'crash': (3,)}}])
    meta = _tools(model)['items']['tools']['demo_.demo_tool']
    assert [row['at'] for row in meta['crashes']] == [int(NOW - 3300), int(NOW - 3400),
                                                       int(NOW - 3600)]
    assert meta['crashes'][0] == {'at': int(NOW - 3300), 'sec': 0.1, 'rc': 3,
                                  'project': 'proj', 'error': None,
                                  'cause': 'Failed with exit code 3'}
    assert meta['crashes'][1]['cause'] == 'Killed (SIGKILL), maybe out of memory'
    assert 'args' not in meta['crashes'][1]
    assert meta['crashes'][-1]['error'] == {'type': 'ValueError', 'text': 'boom',
                                            'where': 'demo_/demo_tool.py:3'}
    assert meta['crashes'][-1]['cause'] == 'ValueError: boom'
    assert meta['crashes'][-1]['args'] == '--password ***'
    assert meta['crashes'][-1]['worktree'] == 'row-order'
    assert meta['crashes'][-1]['sec'] == 1.2
    assert all(row['project'] == 'proj' for row in meta['crashes'])


def test_a_tool_without_crashes_has_no_key(tmp_path):
    """A clean tool's meta carries no `crashes` key at all."""
    model = _model(tmp_path, [_run(NOW - 3600, name='clean_.clean_tool', rc=0, sec=0.1)])
    assert 'crashes' not in _tools(model)['items']['tools']['clean_.clean_tool']


def test_crashes_cap_is_fifty_newest_first(tmp_path):
    """More than fifty crashes keep the newest fifty, newest first."""
    rows = [_run(NOW - 3600 + i * 60, rc=70, sec=0.1) for i in range(60)]
    model = _model(tmp_path, rows)
    crashes = _tools(model)['items']['tools']['demo_.demo_tool']['crashes']
    assert len(crashes) == 50
    assert crashes[0]['at'] == int(NOW - 3600 + 59 * 60)
    assert crashes[-1]['at'] == int(NOW - 3600 + 10 * 60)
    assert all(crashes[i]['at'] > crashes[i + 1]['at'] for i in range(len(crashes) - 1))


def test_crashes_per_day_equal_the_failure_counter(tmp_path):
    """With up to 50 crashes, the per-day count of the list equals the bucket counter.

    The equality is over the model's day buckets: for each day, the crashes of that
    tool dated that day (by their `at`) number exactly the `failures` slot of the
    day×project bucket the event landed in.
    """
    from datetime import datetime

    cwd = str(tmp_path / 'proj')
    # Two crash days, kept inside the 7-day window and on different calendar days.
    earlier = NOW - 86400 * 2 - 3600
    rows = [
        _run(earlier, rc=70, sec=1.0, cwd=cwd,
             error={'type': 'KeyError', 'text': 'missing', 'where': 'demo_/demo_tool.py:9'}),
        _run(earlier + 60, rc=-11, sec=0.5, cwd=cwd),
        _run(earlier + 120, rc=-2, sec=0.5, cwd=cwd),   # stopped from outside: no failure
        _run(earlier + 180, rc=124, sec=0.5, cwd=cwd),  # time limit: no failure
        _run(NOW - 3600, rc=70, sec=1.0, cwd=cwd),
        _run(NOW - 3500, rc=1, sec=0.1, cwd=cwd),
    ]
    model = _model(tmp_path, rows)
    tools = _tools(model)
    meta = tools['items']['tools']['demo_.demo_tool']
    assert len(meta['crashes']) == 3
    # Day key as the buckets use it: local calendar day of the epoch.
    def day_key(epoch):
        return datetime.fromtimestamp(epoch).strftime('%Y-%m-%d')
    for day, buckets in tools['data'].items():
        if 'T' in day:  # the rolling-hour family is a sibling grid, not a second day
            continue
        for project, bucket in buckets.items():
            row = (bucket.get('tools') or {}).get('demo_.demo_tool')
            if not row:
                continue
            listed = sum(1 for crash in meta['crashes']
                         if crash['project'] == project and day_key(crash['at']) == day)
            assert listed == row[1], (day, project, listed, row)


def test_a_day_with_two_projects_is_one_day_of_use():
    """A tool that ran in two projects on one day was used on one day."""
    from clacoto.tool_.section_.tool_stats_tools_section import _tool_stats_use_meta
    data = {'2026-01-01': {'one': {'tools': {'a_.a_b': [2, 0, 0]}}, 'two': {'tools': {'a_.a_b': [1, 0, 0]}}},
            '2026-01-02': {'one': {'tools': {'a_.a_b': [1, 0, 0]}}}}
    items = {'tools': {'a_.a_b': {}}}
    _tool_stats_use_meta(data, items, ['2026-01-01', '2026-01-02'])
    meta = items['tools']['a_.a_b']
    assert meta['use_days'] == 2 and meta['use_day_keys'] == ['2026-01-01', '2026-01-02']


def _model(tmp_path, rows, catalog=None):
    cwd = str(tmp_path / 'proj')
    Path(cwd).mkdir(parents=True, exist_ok=True)
    usage = str(tmp_path / 'usage.jsonl')
    Path(usage).write_text('\n'.join(json.dumps(row) for row in rows) + '\n')
    for name in ('recipes', 'missing', 'journal'):
        Path(f'{tmp_path}/{name}.jsonl').write_text('')
    return tool_stats_model(
        days=7, root=cwd, now=NOW, usage_path=usage,
        recipes_path=str(tmp_path / 'recipes.jsonl'),
        missing_path=str(tmp_path / 'missing.jsonl'),
        journal_path=str(tmp_path / 'journal.jsonl'),
        tokens_cache_path=str(tmp_path / 'tokens.json'),
        catalog=catalog if catalog is not None else [])


def _run(t, name='demo_.demo_tool', rc=70, sec=None, error=None, project='proj', cwd=None,
         args=None):
    row = {'t': t, 'kind': 'run', 'project': project,
           'cwd': cwd if cwd is not None else '', 'name': name, 'rc': rc}
    if args is not None:
        row['args'] = args
    if sec is not None:
        row['sec'] = sec
    if error is not None:
        row['error'] = error
    return row


def _tools(model):
    return next(s for s in model['sections'] if s['id'] == 'tools')
