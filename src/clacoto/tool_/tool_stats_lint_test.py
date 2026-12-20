"""Tests for the lint-debt collector: the latest-snapshot buckets, the rule|repo item keys,
multi-repo separation, the per-day total, and the Code lint section's table + trend wiring."""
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


def test_code_lint_section_carries_the_last_value_table(tmp_path, monkeypatch):
    """The model wires a `lint_debt` last-value table into the Code lint section, fed by the buckets."""
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_known_roots', lambda root='': [])
    model = _model_with([_debt(NOW - 3600, {'search_line': 642})], tmp_path)
    cl = next(s for s in model['sections'] if s['id'] == 'code_lint')
    assert cl['title'] == 'Code lint' and cl['group'] == 'Core'
    widget = next(w for w in cl['widgets'] if w['id'] == 'lint_debt')
    assert widget['type'] == 'table' and widget['last'] is True and widget['items'] == 'lint_debt'
    day = sorted(cl['data'])[-1]
    assert cl['data'][day]['clacoto']['lint_debt']['search_line|clacoto'][0] == 642
    assert cl['items']['lint_debt']['search_line|clacoto']['short'] == 'search_line'
    # the lint-debt table left the Clacoto (tests) section
    tests = next(s for s in model['sections'] if s['id'] == 'clacoto')
    assert not any(w['id'] == 'lint_debt' for w in tests['widgets'])


def test_code_lint_section_carries_the_total_trend(tmp_path, monkeypatch):
    """The Code lint section draws the total-debt trend: a per-day total metric and a timeseries."""
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_known_roots', lambda root='': [])
    model = _model_with([_debt(NOW - 3600, {'search_line': 642, 'test_docstring': 1955})], tmp_path)
    cl = next(s for s in model['sections'] if s['id'] == 'code_lint')
    trend = next(w for w in cl['widgets'] if w['type'] == 'timeseries')
    assert trend['series'][0]['metric'] == 'lint_debt_total'
    day = sorted(cl['data'])[-1]
    assert cl['data'][day]['clacoto']['lint_debt_total'] == 642 + 1955


def test_total_is_the_latest_snapshot_sum_not_a_sum_of_runs():
    """Two runs of one day: the total is the sum of the later snapshot, never both runs added."""
    data, items = {}, {}
    journal = [_debt(NOW - 7200, {'search_line': 600, 'test_docstring': 1900}),
               _debt(NOW - 3600, {'search_line': 642, 'test_docstring': 1955})]
    tsl.tool_stats_lint_collect(journal, data, items)
    day = sorted(data)[-1]
    assert data[day]['clacoto']['lint_debt_total'] == 642 + 1955


def test_quiet_days_carry_the_last_measurement():
    """Data bug 2: a repo the day did not lint still stands in the day's sum with its last
    snapshot (rows keep their measured timestamps); no repo is invented before its first run."""
    data, items = {}, {}
    journal = [_debt(NOW - 3 * 86400, {'search_line': 5000, 'test_docstring': 960}),
               _debt(NOW - 2 * 86400, {'unused_import': 40}, repo='claude-shell')]
    tsl.tool_stats_lint_collect(journal, data, items, now=NOW)
    day_lint = time.strftime('%Y-%m-%d', time.localtime(NOW - 3 * 86400))
    day_shell = time.strftime('%Y-%m-%d', time.localtime(NOW - 2 * 86400))
    assert 'claude-shell' not in data[day_lint]          # before its first run nothing is claimed
    carried = data[day_shell]['clacoto']['lint_debt']
    assert carried['search_line|clacoto'] == [5000, NOW - 3 * 86400]   # the ORIGINAL timestamp rides
    assert data[day_shell]['clacoto']['lint_debt_total'] == 5960
    assert data[day_shell]['claude-shell']['lint_debt_total'] == 40
    today = time.strftime('%Y-%m-%d', time.localtime(NOW))
    assert data[today]['clacoto']['lint_debt_total'] == 5960           # the quiet week keeps the debt
    assert data[today]['claude-shell']['lint_debt_total'] == 40
    # a newer event lands on its OWN day; the days before it keep riding the older snapshot
    journal2 = [_debt(NOW - 2 * 86400, {'search_line': 100}), _debt(NOW - 3600, {'search_line': 90})]
    data2, items2 = {}, {}
    tsl.tool_stats_lint_collect(journal2, data2, items2, now=NOW)
    day_older = time.strftime('%Y-%m-%d', time.localtime(NOW - 2 * 86400))
    day_mid = time.strftime('%Y-%m-%d', time.localtime(NOW - 86400))
    assert data2[day_older]['clacoto']['lint_debt']['search_line|clacoto'][0] == 100
    assert data2[day_mid]['clacoto']['lint_debt']['search_line|clacoto'][0] == 100
    assert data2[day_mid]['clacoto']['lint_debt']['search_line|clacoto'][1] == NOW - 2 * 86400
    today2 = time.strftime('%Y-%m-%d', time.localtime(NOW))
    assert data2[today2]['clacoto']['lint_debt']['search_line|clacoto'][0] == 90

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
