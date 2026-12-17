"""Tests for the lint-debt collector: the latest-snapshot buckets, the rule|repo item keys,
multi-repo separation, and the Clacoto section's last-value table wiring."""
import json
import time

from clacoto.tool_ import tool_stats_lint as tsl
from clacoto.tool_.tool_stats import tool_stats_model

NOW = time.time()


def test_latest_run_wins_within_a_day():
    """Two runs of one day: the bucket keeps the later count, never the sum of snapshots."""
    data, items = {}, {}
    journal = [_debt(NOW - 7200, {'search_line': 600, 'test_docstring': 1900}),
               _debt(NOW - 3600, {'search_line': 642, 'test_docstring': 1955})]
    tsl.tool_stats_lint_collect(journal, data, items)
    day = sorted(data)[-1]
    bucket = data[day]['clacoto']
    assert bucket['lint_debt']['search_line|clacoto'][0] == 642      # latest, not 600 + 642
    assert bucket['lint_debt']['test_docstring|clacoto'][0] == 1955
    assert items['lint_debt']['search_line|clacoto'] == {'short': 'search_line', 'project': 'clacoto'}


def test_events_are_sorted_by_time():
    """Out-of-order journal rows: the collector sorts by time, so the latest count still wins."""
    data, items = {}, {}
    journal = [_debt(NOW - 3600, {'search_line': 642}),
               _debt(NOW - 7200, {'search_line': 600})]
    tsl.tool_stats_lint_collect(journal, data, items)
    day = sorted(data)[-1]
    assert data[day]['clacoto']['lint_debt']['search_line|clacoto'][0] == 642


def test_repos_do_not_collide():
    """The same rule in two repos stays two rows: the key carries the repo, the meta the label."""
    data, items = {}, {}
    journal = [_debt(NOW - 3600, {'search_line': 642}, repo='clacoto'),
               _debt(NOW - 3600, {'search_line': 12}, repo='other')]
    tsl.tool_stats_lint_collect(journal, data, items)
    day = sorted(data)[-1]
    assert data[day]['clacoto']['lint_debt']['search_line|clacoto'][0] == 642
    assert data[day]['other']['lint_debt']['search_line|other'][0] == 12
    assert items['lint_debt']['search_line|other'] == {'short': 'search_line', 'project': 'other'}


def test_empty_journal_no_buckets():
    """No lint.debt events: nothing is written, no crash."""
    data, items = {}, {}
    tsl.tool_stats_lint_collect([], data, items)
    assert data == {} and items == {}


def test_clacoto_section_carries_the_last_value_table(tmp_path, monkeypatch):
    """The model wires a `lint_debt` last-value table into the Clacoto section, fed by the buckets."""
    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_development_roots', lambda root='': [])
    model = _model_with([_debt(NOW - 3600, {'search_line': 642})], tmp_path)
    cl = next(s for s in model['sections'] if s['id'] == 'clacoto')
    widget = next(w for w in cl['widgets'] if w['id'] == 'lint_debt')
    assert widget['type'] == 'table' and widget['last'] is True and widget['items'] == 'lint_debt'
    day = sorted(cl['data'])[-1]
    assert cl['data'][day]['clacoto']['lint_debt']['search_line|clacoto'][0] == 642
    assert cl['items']['lint_debt']['search_line|clacoto']['short'] == 'search_line'


# ── implementation details ──────────────────────────────────────────────────
def _debt(t, counts, repo='clacoto'):
    return {'v': 1, 't': t, 'kind': 'lint.debt', 'session': 's1', 'project': repo,
            'cwd': f'/home/x/{repo}', 'payload': {'repo': repo, 'counts': counts}}


def _model_with(journal_rows, tmp_path):
    jp = tmp_path / 'j.jsonl'
    jp.write_text('\n'.join(json.dumps(r) for r in journal_rows), encoding='utf-8')
    for name in ('u.jsonl', 'r.jsonl', 'm.jsonl'):
        (tmp_path / name).write_text('', encoding='utf-8')
    return tool_stats_model(days=30, root='/home/x/clacoto', now=NOW, catalog=[],
                            usage_path=str(tmp_path / 'u.jsonl'),
                            recipes_path=str(tmp_path / 'r.jsonl'),
                            missing_path=str(tmp_path / 'm.jsonl'),
                            journal_path=str(jp), tokens_cache_path=str(tmp_path / 't.json'))
