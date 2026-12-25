"""Tests for the lint-debt collector: the latest-snapshot buckets, the rule|repo item keys,
multi-repo separation, the per-day total, and the Code lint section's table + trend wiring."""
import json
import time

import pytest

from clacoto.tool_ import tool_stats_lint as tsl
from clacoto.tool_.tool_stats import tool_stats_kpi_value, tool_stats_model

# A fixed local noon: the fixtures sit at NOW - 3600 (11:00 the same day) and at whole-day
# offsets, so the day buckets never depend on the wall clock or the timezone of the run.
NOW = time.mktime((2026, 12, 21, 12, 0, 0, 0, 0, -1))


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


def test_stop_top_files_and_measured_land_from_a_new_event():
    """A run with STOP findings and top files ships them, and the day says it was measured."""
    data, items = {}, {}
    event = _debt(NOW - 3600, {'search_line': 5})
    event['payload']['stop'] = 3
    event['payload']['top_files'] = [{'file': 'a_/a.py', 'count': 4},
                                     {'file': 'b_/b.py', 'count': 1}]
    tsl.tool_stats_lint_collect([event], data, items)
    from clacoto.tool_.tool_stats_base import tool_stats_base_day_key
    bucket = data[tool_stats_base_day_key(NOW - 3600)]['clacoto']
    assert bucket['lint_stop'] == 3
    assert bucket['lint_top_files'] == {'a_/a.py': 4, 'b_/b.py': 1}
    assert bucket['lint_measured'] == 1
    assert bucket['lint_measured_repos'] == ['clacoto']


def test_old_event_without_stop_or_top_files_reads_as_not_recorded():
    """An old journal row carries no STOP or top-files field: no invented zero, no top files —
    the day still reads, the new facts stay absent."""
    data, items = {}, {}
    tsl.tool_stats_lint_collect([_debt(NOW - 3600, {'search_line': 5})], data, items)
    from clacoto.tool_.tool_stats_base import tool_stats_base_day_key
    bucket = data[tool_stats_base_day_key(NOW - 3600)]['clacoto']
    assert bucket['lint_debt']['search_line|clacoto'][0] == 5
    assert 'lint_stop' not in bucket and 'lint_top_files' not in bucket
    assert bucket['lint_measured'] == 1


def test_empty_journal_no_buckets():
    """No lint.debt events: nothing is written, no crash."""
    data, items = {}, {}
    tsl.tool_stats_lint_collect([], data, items)
    assert data == {} and items == {}


def test_code_lint_section_carries_the_last_value_table(tmp_path, monkeypatch):
    """The model wires a `lint_debt` last-snapshot bar into the Code lint section, fed by buckets."""
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_known_roots', lambda root='': [])
    model = _model_with([_debt(NOW - 3600, {'search_line': 642})], tmp_path)
    cl = next(s for s in model['sections'] if s['id'] == 'code_lint')
    assert cl['title'] == 'Code lint' and cl['group'] == 'Core'
    widget = next(w for w in cl['widgets'] if w['id'] == 'rule_bars')
    assert widget['type'] == 'bar' and widget['last'] is True and widget['items'] == 'lint_debt'
    day = sorted(cl['data'])[-1]
    assert cl['data'][day]['clacoto']['lint_debt']['search_line|clacoto'][0] == 642
    assert cl['items']['lint_debt']['search_line|clacoto']['short'] == 'search_line'
    # the lint-debt table left the Clacoto (tests) section
    tests = next(s for s in model['sections'] if s['id'] == 'clacoto')
    assert not any(w['id'] == 'lint_debt' for w in tests['widgets'])


def test_code_lint_section_carries_the_total_trend(tmp_path, monkeypatch):
    """The Code lint section draws the carried-debt trend: a per-day total and a stack split by repo."""
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_known_roots', lambda root='': [])
    model = _model_with([_debt(NOW - 3600, {'search_line': 642, 'test_docstring': 1955})], tmp_path)
    cl = next(s for s in model['sections'] if s['id'] == 'code_lint')
    trend = next(w for w in cl['widgets'] if w['id'] == 'debt_day')
    assert trend['style'] == 'stack' and trend['series_by']['metric'] == 'lint_debt_total'
    # the legend's window sums are an area, labelled as such; the CURRENT debt rides the totals
    # row (the last value per repo, `agg: 'last'`) and the Lint debt now tile
    assert 'summed over days' in trend['sum_note']
    assert trend['totals'] == [{'label': 'Debt now', 'metric': 'lint_debt_total',
                                'agg': 'last', 'delta': 'abs'}]
    day = sorted(cl['data'])[-1]
    assert cl['data'][day]['clacoto']['lint_debt_total'] == 642 + 1955


def test_lint_tiles_are_the_biggest_rule_and_the_fresh_repos(tmp_path, monkeypatch):
    """The guard-rail tiles: the biggest rule's share of the carried debt (`top_share` folds the
    compound `rule|repo` keys onto the rule) and the repos whose rows still carry a stamp of the
    last day (`fresh_repos` reads the row's own measured time, not the day it rode into).

    Search: lint debt top share kpi, fresh repos within hours kpi, last value item walk.
    """
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_known_roots', lambda root='': [])
    model = _model_with([_debt(NOW - 3600, {'search_line': 642, 'test_docstring': 600,
                                           'any_rule': 18})], tmp_path)
    cl = next(s for s in model['sections'] if s['id'] == 'code_lint')
    kpis = {w['id']: w for w in cl['widgets'] if w['type'] == 'kpi'}
    share = tool_stats_kpi_value(model, 'code_lint', kpis['biggest_rule'], model['days'])
    assert share == pytest.approx(100 * 642 / (642 + 600 + 18))
    assert tool_stats_kpi_value(model, 'code_lint', kpis['debt_fresh'], model['days']) == 1
    # the same rule split over two repos still counts as ONE rule
    model2 = _model_with([_debt(NOW - 3600, {'search_line': 500}),
                          _debt(NOW - 3500, {'search_line': 200}, repo='shell-entry')], tmp_path)
    cl2 = next(s for s in model2['sections'] if s['id'] == 'code_lint')
    kpis2 = {w['id']: w for w in cl2['widgets'] if w['type'] == 'kpi'}
    assert tool_stats_kpi_value(model2, 'code_lint', kpis2['biggest_rule'], model2['days']) == 100.0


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
               _debt(NOW - 2 * 86400, {'unused_import': 40}, repo='shell-entry')]
    tsl.tool_stats_lint_collect(journal, data, items, now=NOW)
    day_lint = time.strftime('%Y-%m-%d', time.localtime(NOW - 3 * 86400))
    day_shell = time.strftime('%Y-%m-%d', time.localtime(NOW - 2 * 86400))
    assert 'shell-entry' not in data[day_lint]          # before its first run nothing is claimed
    carried = data[day_shell]['clacoto']['lint_debt']
    assert carried['search_line|clacoto'] == [5000, NOW - 3 * 86400]   # the ORIGINAL timestamp rides
    assert data[day_shell]['clacoto']['lint_debt_total'] == 5960
    assert data[day_shell]['shell-entry']['lint_debt_total'] == 40
    today = time.strftime('%Y-%m-%d', time.localtime(NOW))
    assert data[today]['clacoto']['lint_debt_total'] == 5960           # the quiet week keeps the debt
    assert data[today]['shell-entry']['lint_debt_total'] == 40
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


def test_retired_rule_is_zeroed_at_the_latest_snapshot_and_repos_have_rows():
    """B5: a rule the latest whole snapshot drops is zero at that snapshot's timestamp, so the
    rule bars and `biggest_rule` read the SAME latest snapshot as `debt_now`; the repos table
    gets one row per measured repo and documents its first measurement day."""
    data, items = {}, {}
    journal = [_debt(NOW - 2 * 86400, {'old_rule': 100, 'keep': 10}),
               _debt(NOW - 86400, {'keep': 12})]
    tsl.tool_stats_lint_collect(journal, data, items, now=NOW)
    latest = max(day for day in data if 'T' not in day)
    bucket = data[latest]['clacoto']
    assert bucket['lint_debt']['keep|clacoto'][0] == 12
    assert bucket['lint_debt']['old_rule|clacoto'][0] == 0
    assert bucket['lint_debt_total'] == 12
    row = items['projects']['clacoto']
    assert row['first_measured'] == time.strftime('%Y-%m-%d', time.localtime(NOW - 2 * 86400))
    assert row['last_measured'] == time.strftime('%Y-%m-%d', time.localtime(NOW - 86400))
    # the model's biggest rule is computed over the same last-per-key map the zeroing aligns


def test_lint_section_lists_repo_rows_and_documents_first_measurement(tmp_path, monkeypatch):
    """The section's table rows are the measured repos, not the tools/search project list."""
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_known_roots', lambda root='': [])
    model = _model_with([_debt(NOW - 2 * 86400, {'old_rule': 100, 'keep': 10}),
                         _debt(NOW - 86400, {'keep': 12})], tmp_path)
    cl = next(s for s in model['sections'] if s['id'] == 'code_lint')
    assert 'clacoto' in cl['items']['projects']
    assert cl['items']['projects']['clacoto']['first_measured'] == \
        time.strftime('%Y-%m-%d', time.localtime(NOW - 2 * 86400))
    assert cl['data_first']
    notes = next(w for w in cl['widgets'] if w['id'] == 'lint_notes')
    assert any('First lint measurement:' in line for line in notes['lines'])
    kpis = {w['id']: w for w in cl['widgets'] if w['type'] == 'kpi'}
    share = tool_stats_kpi_value(model, 'code_lint', kpis['biggest_rule'], model['days'])
    assert share == 100.0


def test_external_repos_sharing_a_bucket_sum_snapshots_not_overwrite(monkeypatch):
    """B1×B5: several real repos in one bucket add their latest snapshots and never retire each
    other's rules; one repo's run without a rule leaves the other repo's contribution intact."""
    monkeypatch.setattr(tsl, '_tool_stats_repo_name',
                        lambda cwd, repo: 'External / other')
    data, items = {}, {}
    journal = [_debt(NOW - 7200, {'old_rule': 100, 'shared': 5}, repo='ext-a'),
               _debt(NOW - 3600, {'shared': 7}, repo='ext-b')]
    tsl.tool_stats_lint_collect(journal, data, items, now=NOW)
    latest = max(day for day in data if 'T' not in day)
    bucket = data[latest]['External / other']
    assert bucket['lint_debt']['old_rule|External / other'][0] == 100
    assert bucket['lint_debt']['shared|External / other'][0] == 12
    assert bucket['lint_debt_total'] == 112
    # the bucket is one repos-table row with its first measurement day
    row = items['projects']['External / other']
    assert row['first_measured'] == time.strftime('%Y-%m-%d', time.localtime(NOW - 7200))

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
