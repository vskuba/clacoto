"""Tests for the Clacoto section collector: the suite-run records, the integrate backfill and its
dedupe against live runs, the per-day buckets and the KPI mirror (last-value, full-suite quantiles)."""
from clacoto.tool_ import tool_stats_tests as tst
from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now
from clacoto.tool_.tool_stats import tool_stats_kpi_value, tool_stats_model

NOW = tool_stable_test_clock_now()


def test_summary_parser_forms():
    """The pytest summary line: counts of every outcome and the duration in either notation."""
    p = tst._tests_parse_summary('8204 passed, 5 skipped in 112.34s (0:01:52)')
    assert p['passed'] == 8204 and p['skipped'] == 5 and p['seconds'] == 112.34
    p = tst._tests_parse_summary('1 failed, 2 passed, 3 errors in 1:05')
    assert p['failed'] == 1 and p['passed'] == 2 and p['errors'] == 3 and p['seconds'] == 65.0
    p = tst._tests_parse_summary('4 xfailed, 2 xpassed in 0:02:03')
    assert p['xfailed'] == 4 and p['xpassed'] == 2 and p['seconds'] == 123.0
    assert tst._tests_parse_summary('no tests ran')['passed'] == 0


def test_backfill_marks_old_integrate_steps():
    """With no live tests.run, every integrate test step becomes a backfill full run."""
    data, items = {}, {}
    journal = [_step(NOW - 86400 * 3, 'ok', 100.0, '8000 passed in 100s'),
               _step(NOW - 86400 * 2, 'fail', 90.0, '2 failed, 7998 passed in 90s')]
    tst.tool_stats_tests_collect(journal, data, items)
    days = sorted(data)
    assert len(days) == 2
    first = data[days[0]]['clacoto']
    assert first['runs'] == 1 and first['runs_full'] == 1 and first['runs_integrate'] == 1
    assert first['full_pass'] == 1 and first['tests_collected'] == 8000
    assert first['tool_durs']['full'] == [100.0]
    second = data[days[1]]['clacoto']
    assert second['full_fail'] == 1 and second['fail_runs'] == 1
    assert second['tests_collected'] == 8000      # 2 failed + 7998 passed
    assert len(items['faillog']) == 1            # only the failing run lands in the console log


def test_backfill_dedupes_against_live_runs():
    """An integrate test step newer than the first live tests.run is the same run — not backfilled."""
    data, items = {}, {}
    journal = [_step(NOW - 86400 * 3, 'ok', 100.0),       # old → backfill
               _run(NOW - 3600, seconds=112.0),            # first live run
               _step(NOW - 100, 'ok', 112.0)]              # newer than the live run → skipped
    tst.tool_stats_tests_collect(journal, data, items)
    total_runs = sum(b['clacoto']['runs'] for b in data.values())
    assert total_runs == 2                                # one backfill + one live, not three


def test_live_run_buckets_and_items():
    """A live full run and a partial run: additive run counts, the collected overwrite, slowest ids."""
    data, items = {}, {}
    journal = [_run(NOW - 7200, failed=3, passed=97, exitstatus=1, seconds=130.0, trigger='manual',
                    slowest=[{'id': 'a_/b_test.py::test_x', 'sec': 3.5}]),
               _run(NOW - 3600, seconds=112.0, trigger='integrate',
                    slowest=[{'id': 'a_/b_test.py::test_x', 'sec': 3.2},
                             {'id': 'c_/d_test.py::test_y', 'sec': 2.0}]),
               _run(NOW - 1800, suite='partial', collected=10, passed=10, seconds=2.0)]
    tst.tool_stats_tests_collect(journal, data, items)
    day = sorted(data)[-1]
    bucket = data[day]['clacoto']
    assert bucket['runs'] == 3 and bucket['runs_full'] == 2 and bucket['runs_partial'] == 1
    assert bucket['runs_manual'] == 2 and bucket['runs_integrate'] == 1
    assert bucket['full_pass'] == 1 and bucket['full_fail'] == 1 and bucket['fail_runs'] == 1
    assert bucket['tests_collected'] == 100              # the last FULL run, not the partial 10
    assert bucket['tool_durs']['full'] == [130.0, 112.0]
    assert bucket['tool_durs']['a_/b_test.py::test_x'] == [3.5, 3.2]
    assert bucket['slowest']['a_/b_test.py::test_x'][0] == 2   # seen in two runs (the row count)
    assert items['slowest']['a_/b_test.py::test_x']['short'] == 'a_/b_test.py::test_x'
    assert len(items['faillog']) == 1


def test_clacoto_kpi_mirror(tmp_path, monkeypatch):
    """The Clacoto KPIs mirror the page: last collected, run count, full pass rate, full quantiles."""
    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_development_roots', lambda root='': [])
    journal = [_step(NOW - 86400 * 5, 'ok', 100.0, '8000 passed in 100s'),
               _step(NOW - 86400 * 4, 'fail', 90.0, '2 failed, 7998 passed in 90s'),
               _run(NOW - 7200, failed=3, passed=8190, collected=8204, exitstatus=1, seconds=130.0),
               _run(NOW - 3600, passed=8200, collected=8204, seconds=112.0, trigger='integrate')]
    model = _model_with(journal, tmp_path)
    cl = next(s for s in model['sections'] if s['id'] == 'clacoto')
    kpis = {w['id']: w for w in cl['widgets'] if w['type'] == 'kpi'}
    val = lambda kid: tool_stats_kpi_value(model, 'clacoto', kpis[kid], model['days'])
    assert val('tests_now') == 8204          # the latest full run's collected count
    assert val('suite_runs') == 4            # two backfill + two live
    assert val('full_pass_rate') == 50.0     # 2 ok of 4 full runs
    assert val('median_sec') == 100.0        # full durations [90,100,112,130] → median 100
    assert val('p95_sec') == 130.0
    assert val('fail_runs') == 2
    # the Overview carries the Clacoto suite-run KPI, mirrored from the same buckets
    ov = next(s for s in model['sections'] if s['id'] == 'overview')
    ovw = next(w for w in ov['widgets'] if w.get('id') == 'clacoto_runs')
    assert tool_stats_kpi_value(model, 'overview', ovw, model['days']) == 4


def test_clacoto_empty_when_no_runs(tmp_path, monkeypatch):
    """No suite runs at all: the KPIs read zero / n/a, never a crash, and the lists are empty."""
    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_development_roots', lambda root='': [])
    model = _model_with([], tmp_path)
    cl = next(s for s in model['sections'] if s['id'] == 'clacoto')
    kpis = {w['id']: w for w in cl['widgets'] if w['type'] == 'kpi'}
    val = lambda kid: tool_stats_kpi_value(model, 'clacoto', kpis[kid], model['days'])
    assert val('tests_now') == 0 and val('suite_runs') == 0 and val('fail_runs') == 0
    assert val('median_sec') is None and val('p95_sec') is None
    assert cl['items'].get('faillog', {}) == {} and cl['items'].get('slowest', {}) == {}


def test_memory_peak_folds_into_days():
    """`tests.memory` events set the day's peak to the highest full-suite total: partial runs
    skip out, the legacy single-worker `peak` still counts, a foreign repo keeps its own bucket.

    Search: suite memory peak fold per day, partial run skipped, legacy peak fallback stats.
    """
    data, items = {}, {}
    journal = [_run(NOW - 7200),
               _ev('tests.memory', {'repo': 'clacoto', 'suite': 'full', 'total_mib': 2400.0},
                   NOW - 7100),
               _ev('tests.memory', {'repo': 'clacoto', 'suite': 'full', 'total_mib': 2600.0},
                   NOW - 3500),
               _ev('tests.memory', {'repo': 'clacoto', 'suite': 'partial', 'total_mib': 900.0},
                   NOW - 3400),
               _ev('tests.memory', {'repo': 'other', 'peak': 700.0}, NOW - 3300)]
    tst.tool_stats_tests_collect(journal, data, items)
    day = sorted(data)[-1]
    assert data[day]['clacoto']['mem_peak_mib'] == 2600.0     # the higher full, partial never lowered it
    assert data[day]['other']['mem_peak_mib'] == 700.0        # a legacy event: one worker's peak


# ── implementation details ──────────────────────────────────────────────────
def _ev(kind, payload, t, repo='clacoto'):
    return {'v': 1, 't': t, 'kind': kind, 'session': 's1', 'project': repo,
            'cwd': f'/home/x/{repo}', 'payload': payload}


def _run(t, **over):
    payload = {'repo': 'clacoto', 'suite': 'full', 'collected': 100, 'passed': 100, 'failed': 0,
               'skipped': 0, 'errors': 0, 'seconds': 50.0, 'workers': 8, 'exitstatus': 0,
               'trigger': 'manual', 'slowest': []}
    payload.update(over)
    return _ev('tests.run', payload, t)


def _step(t, result='ok', seconds=40.0, summary=''):
    payload = {'repo': 'clacoto', 'step': 'test', 'result': result, 'seconds': seconds,
               'ok': result == 'ok', 'log': '/tmp/x.log'}
    if summary:
        payload['summary'] = summary
    return _ev('deploy.integrate', payload, t)


def _model_with(journal_rows, tmp_path):
    import json
    jp = tmp_path / 'j.jsonl'
    jp.write_text('\n'.join(json.dumps(r) for r in journal_rows), encoding='utf-8')
    for name in ('u.jsonl', 'r.jsonl', 'm.jsonl'):
        (tmp_path / name).write_text('', encoding='utf-8')
    return tool_stats_model(days=30, root='/home/x/clacoto', now=NOW, catalog=[],
                            usage_path=str(tmp_path / 'u.jsonl'),
                            recipes_path=str(tmp_path / 'r.jsonl'),
                            missing_path=str(tmp_path / 'm.jsonl'),
                            journal_path=str(jp), tokens_cache_path=str(tmp_path / 't.json'))