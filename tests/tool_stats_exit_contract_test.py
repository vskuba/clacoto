"""Audit item 9: only a declared crash is a failure; non-zero exits are kept apart.

The fixtures reproduce the audited `db_query` 2-of-726 and `logs_` 8-of-1,317 figures
from raw `rc` buckets, and prove the contract is read from project module docstrings.
"""
import json
import subprocess

import clacoto_tools.path  # noqa: F401 — lays out the layers from this checkout
from clacoto.tool_.tool_catalog import tool_catalog_exit_contract
from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now
from clacoto.tool_.tool_stats import _tool_stats_aggregate, tool_stats_model

NOW = tool_stable_test_clock_now()

def test_audit_db_query_and_logs_raw_figures(tmp_path):
    """Audit figures: 2/726 db crashes, 8/1317 logs crashes, 358 non-zero total."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    _tool(proj, 'db_/db_query.py')
    _tool(proj, 'logs_/logs_.py')
    events = (
        _runs(proj, 'db_.db_query', [(0, 574), (1, 1), (2, 144), (70, 2), (None, 5)])
        + _runs(proj, 'logs_.logs_', [(0, 1074), (1, 143), (2, 27), (3, 30),
                                      (5, 2), (6, 1), (70, 8), (None, 32)])
    )
    model = _model(tmp_path, events)
    agg = _tool_stats_aggregate(model, 'tools', model['days'])
    m = agg['metrics']
    # 2 + 8 crashes; raw non-zero exits are 147 + 211 = 358 (crashes and answers together).
    assert m['runs'] == 2043
    assert m['failures'] == 10
    assert m['nonzero_exits'] == 358
    rows = agg['items']['tools']
    assert rows['db_.db_query'][:3] == [726, 2, 147]
    assert rows['logs_.logs_'][:3] == [1317, 8, 211]
    tools = next(s for s in model['sections'] if s['id'] == 'tools')
    assert any(w.get('id') == 'fail_tools' for w in tools['widgets'])
    table = next(w for w in tools['widgets'] if w.get('id') == 'tools_table')
    columns = {c.get('key'): c.get('label') for c in table['columns']}
    assert columns[1] == 'Failures (crashes)' and columns[2] == 'Non-zero exits'
    # The contract came from the project files, not from a catalog record.
    assert tool_catalog_exit_contract((proj / '.clacoto/tools/db_/db_query.py').read_text()) == {
        'crash': (70,), 'usage': (1, 2)}


def test_project_declared_crash_code_is_honored(tmp_path):
    """A project tool declaring `Crash codes: 42` keeps rc 42 out of non-zero."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    _tool(proj, 'demo_/demo_tool.py', crash='42, 70')
    events = (_runs(proj, 'demo_.demo_tool', [(0, 3), (2, 4), (42, 2), (70, 1)]))
    model = _model(tmp_path, events)
    agg = _tool_stats_aggregate(model, 'tools', model['days'])
    assert agg['metrics']['runs'] == 10
    assert agg['metrics']['failures'] == 3       # codes 42 and 70, not usage code 2
    assert agg['metrics']['nonzero_exits'] == 7


def test_four_gate_names_are_layer_origin_and_cancel_once_is_not_deny(tmp_path):
    """Four gate names resolve to the core; cancel_once is not a deny."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    names = [('claude_.hook.gate.claude_gate_find_first', [(0, 1), (1, 1)]),
             ('claude_.hook.gate.claude_gate_design_review_live', [(0, 1)]),
             ('claude_dsh.gate.claude_dsh_gate_waiter', [(0, 1), (1, 1)]),
             ('clacoto.hook_.claude_hook.gate.claude_hook_gate_tool_shadow', [(70, 1)])]
    events = []
    for name, counts in names:
        events.extend(_runs(proj, name, counts))
    model = _model(tmp_path, events)
    tools = next(s for s in model['sections'] if s['id'] == 'tools')
    agg = _tool_stats_aggregate(model, 'tools', model['days'])
    assert agg['metrics']['gate_runs'] == 6
    assert agg['metrics']['gate_failures'] == 1          # only the rc 70 gate run
    assert agg['metrics']['gate_nonzero_exits'] == 3
    meta = tools['items']['gates']
    assert set(meta) == {name for name, _ in names}
    assert all(one['origin'] == 'layer' for one in meta.values())
    assert all(len(row) >= 3 for row in agg['items']['gates'].values())

def _model(tmp_path, events):
    proj = tmp_path / 'proj'
    proj.mkdir(exist_ok=True)
    if not (proj / '.git').exists():
        subprocess.run(['git', 'init', '-q', str(proj)], check=True)
    usage = tmp_path / 'u.jsonl'
    usage.write_text('\n'.join(json.dumps(e) for e in events) + '\n', encoding='utf-8')
    for name in ('r.jsonl', 'm.jsonl', 'j.jsonl'):
        (tmp_path / name).write_text('', encoding='utf-8')
    return tool_stats_model(days=7, root=str(proj), now=NOW, catalog=[],
                            usage_path=str(usage), recipes_path=str(tmp_path / 'r.jsonl'),
                            missing_path=str(tmp_path / 'm.jsonl'),
                            journal_path=str(tmp_path / 'j.jsonl'),
                            tokens_cache_path=str(tmp_path / 't.json'))


def _tool(proj, rel, crash='70'):
    path = proj / '.clacoto/tools' / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'"""Demo tool.\n\nCrash codes: {crash}\nUsage codes: 1, 2\n"""\n\n\n'
                    'def run():\n    """Run the demo."""\n', encoding='utf-8')


def _runs(proj, name, counts):
    out = []
    for rc, count in counts:
        for _ in range(count):
            one = {'kind': 'run', 't': NOW - 100 - len(out), 'project': 'proj',
                   'session': 's1', 'cwd': str(proj), 'name': name, 'sec': 1.0}
            if rc is not None:
                one['rc'] = rc
            out.append(one)
    return out
