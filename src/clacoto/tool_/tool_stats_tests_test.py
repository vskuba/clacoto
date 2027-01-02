"""Tests for the Tests section collector: the suite-run records (with the `fast` subset), the
integrate backfill and its dedupe against live runs, the per-day buckets, the memory fold (peaks,
worker peak, cap lines, per-run rows), the module coverage snapshot, the slot-wait trail and the
live `slots` widget state, and the KPI mirror."""
import json
import os
import time

import pytest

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


def test_every_run_is_counted_for_the_one_who_started_it():
    """A card, a session and the landing stand apart; time, memory and failures are their own."""
    card, session = 'continuous-0a1b', '7f7f-01'
    journal = []
    for one, who, over, mib, workers in (
            (100, card, {'seconds': 10.0, 'suite': 'partial'}, 900.0, {'main': 1.0}),
            (60, card, {'seconds': 5.0, 'failed': 2, 'errors': 1, 'passed': 7, 'exitstatus': 1}, 400.0, {'main': 1.0, 'gw0': 1.0, 'gw1': 1.0}),
            (40, session, {'seconds': 20.0}, 2000.0, {'main': 1.0, 'gw0': 1.0, 'gw1': 1.0}),
            (20, session, {'seconds': 30.0, 'trigger': 'integrate'}, 3000.0, {'main': 1.0, 'gw0': 1.0}),
            (10, '', {'seconds': 1.0}, 50.0, {})):
        run = {**_run(NOW - one, **over), 'session': who}
        journal += [run, {**_ev('tests.memory', {'repo': 'clacoto', 'suite': 'full', 'total_mib': mib,
                                                 'workers': workers}, NOW - one + 0.01), 'session': who}]
    data, items = {}, {}
    tst.tool_stats_tests_callers_collect(journal, data, items, bucket_key=lambda t: 'day')
    assert data['day']['clacoto']['by_caller'] == {
        card: [2, 1, 15.0, 900.0, 107, 2, 1, 1], session: [1, 0, 20.0, 2000.0, 100, 0, 0, 2],
        'landing': [1, 0, 30.0, 3000.0, 100, 0, 0, 1], 'unknown': [1, 0, 1.0, 50.0, 100, 0, 0, 1]}
    assert {name: one['kind'] for name, one in items['by_caller'].items()} == {
        card: 'card', session: 'session', 'landing': 'landing', 'unknown': 'unknown'}


def test_the_remarkable_runs_name_what_failed_and_how_large_it_was(monkeypatch):
    """Every failed run stands with its names; of the passed ones only the largest do."""
    monkeypatch.setattr(tst, 'TESTS_REMARKABLE_LARGE', 1)
    journal = []
    for ago, over, mib in ((30, {'failed': 1, 'exitstatus': 1, 'failing': [{'id': 'a_test.py::test_x'}]}, 100.0),
                           (20, {}, 900.0), (10, {}, 200.0)):
        journal += [{**_run(NOW - ago, **over), 'session': 'continuous-0a1b'},
                    {**_ev('tests.memory', {'repo': 'clacoto', 'total_mib': mib, 'workers': {'main': 1.0, 'gw0': 1.0}},
                           NOW - ago + 0.01), 'session': 'continuous-0a1b'}]
    items = {}
    tst.tool_stats_tests_remarkable_collect(journal, items)
    rows = list(items['remarkable'].values())
    assert [(row['ok'], row['mib'], row['workers'], row['failing']) for row in rows] == [
        (False, 100.0, 1, ['a_test.py::test_x']), (True, 900.0, 1, [])]
    assert rows[0]['at'] == time.strftime('%Y-%m-%dT%H:%M', time.localtime(NOW - 30))
    assert rows[0]['caller'] == 'continuous-0a1b' and rows[0]['repo'] == 'clacoto'
    assert rows[0]['fixed_t'] == NOW - 20 and rows[1]['fixed_t'] is None


def test_heavy_collect_keeps_heavy_and_below_and_old_slowest(monkeypatch):
    """Heavy rows carry heavy and heavy_below entries; old rows take slowest over the slow limit only."""
    monkeypatch.setattr(tst, '_tests_heavy_limits', lambda: (10.0, 200.0))
    journal = [
        _run(NOW - 300, heavy=[{'id': 'a::slow', 'sec': 12.0, 'peak_mib': 50.0},
                               {'id': 'a::big', 'sec': 2.0, 'peak_mib': 300.0}],
             heavy_below=[{'id': 'a::left', 'sec': 1.0, 'peak_mib': 20.0}]),
        _run(NOW - 200, slowest=[{'id': 'a::old', 'sec': 15.0}, {'id': 'a::fast', 'sec': 3.0}]),
    ]
    items = {}
    tst.tool_stats_tests_heavy_collect(journal, items)
    rows = sorted(items['heavy'].values(), key=lambda row: row['t'])
    assert [(row['id'], row['sec'], row['peak_mib']) for row in rows] == [
        ('a::slow', 12.0, 50.0), ('a::big', 2.0, 300.0), ('a::left', 1.0, 20.0),
        ('a::old', 15.0, None)]
    assert all(row['repo'] == 'clacoto' and row['trigger'] == 'manual' for row in rows)
    assert items['heavy_limits'] == {'slow_seconds': 10.0, 'memory_mib': 200.0}


def test_a_failed_run_is_fixed_by_the_first_later_green_whole_suite():
    """The first later green run fixes, not the newest one; a run with no later green stays open."""
    journal = [_run(NOW - 500, failed=1, exitstatus=1),
               _run(NOW - 4000, failed=1, exitstatus=1),
               _run(NOW - 3000), _run(NOW - 2000, failed=1, exitstatus=1), _run(NOW - 1000)]
    rows = _remarkable_by_time(journal)
    assert [(row['t'], row['fixed_t']) for row in rows] == [
        (NOW - 4000, NOW - 3000), (NOW - 3000, None), (NOW - 2000, NOW - 1000),
        (NOW - 1000, None), (NOW - 500, None)]


def test_only_a_full_green_run_fixes_a_failed_run():
    """A partial green run, a run with errors, a run with a bad exit, another project: none fix."""
    journal = [_run(NOW - 4000, failed=1, exitstatus=1),
               _run(NOW - 3000, suite='partial'),
               _run(NOW - 2000, errors=1, exitstatus=1),
               _run(NOW - 1500, exitstatus=1),
               _run(NOW - 1000, repo='shop')]
    rows = _remarkable_by_time(journal)
    assert rows[0]['fixed_t'] is None and rows[0]['repo'] == 'clacoto'


def test_a_green_run_before_a_failed_run_does_not_fix_it():
    """Fixing looks only forward: a green run already over when the suite fails fixes nothing."""
    rows = _remarkable_by_time([_run(NOW - 4000), _run(NOW - 3000, failed=1, exitstatus=1),
                                _run(NOW - 2000, failed=1, exitstatus=1)])
    assert [row['fixed_t'] for row in rows if not row['ok']] == [None, None]


def test_a_monorepo_run_is_fixed_by_the_green_run_of_its_plugin():
    """A failing id in one plugin folder names the plugin; its own green run then fixes the run."""
    failed = {**_run(NOW - 3000, repo='clacoto-plugins', failed=1, exitstatus=1,
                     failing=[{'id': 'src/clacoto_alpha/x_test.py::test_x'}]),
              'cwd': '/home/x/clacoto-plugins'}
    rows = _remarkable_by_time([failed, _run(NOW - 2000, repo='clacoto-alpha')])
    assert rows[0]['repo'] == 'clacoto-alpha' and rows[0]['fixed_t'] == NOW - 2000


def test_a_monorepo_run_naming_two_plugins_or_none_stays_under_the_root():
    """Two plugins named, or only a bare `tests/...` id: the run keeps the root name, unfixed."""
    ambiguous = {**_run(NOW - 3000, repo='clacoto-plugins', failed=1, exitstatus=1,
                        failing=[{'id': 'src/clacoto_alpha/x_test.py::test_x'},
                                 {'id': 'src/clacoto_beta/y_test.py::test_y'}]),
                 'cwd': '/home/x/clacoto-plugins'}
    unnamed = {**_run(NOW - 2500, repo='clacoto-plugins', failed=1, exitstatus=1,
                      failing=[{'id': 'tests/test_x.py::test_x'}]),
               'cwd': '/home/x/clacoto-plugins'}
    rows = _remarkable_by_time([ambiguous, unnamed, _run(NOW - 2000, repo='clacoto-alpha'),
                                _run(NOW - 1500, repo='clacoto-beta')])
    failed = [row for row in rows if not row['ok']]
    assert len(failed) == 2 and all(row['fixed_t'] is None for row in failed)
    assert len({row['repo'] for row in failed}) == 1  # one root name, neither plugin's
    assert failed[0]['repo'] not in ('clacoto-alpha', 'clacoto-beta')


def test_a_monorepo_run_in_a_plugin_folder_is_that_plugin():
    """The cwd in one plugin folder names the plugin even when no failing id does."""
    failed = {**_run(NOW - 3000, repo='clacoto-plugins', failed=1, exitstatus=1,
                     failing=[{'id': 'pyproject.toml::docs'}]),
              'cwd': '/home/x/clacoto-plugins/clacoto-gamma/x'}
    rows = _remarkable_by_time([failed, _run(NOW - 2000, repo='clacoto-gamma')])
    assert rows[0]['repo'] == 'clacoto-gamma' and rows[0]['fixed_t'] == NOW - 2000


def test_a_member_green_run_fixes_a_failed_run_recorded_from_the_root(tmp_path, monkeypatch):
    """A green run inside a member folder closes the member's failure recorded from the root."""
    monkeypatch.setattr(tst, '_tool_stats_project_index', lambda root='': {'alpha': 'alpha'})
    """A full green run inside a member folder fixes a partial failed run from the root."""
    root = _git_repo(tmp_path, 'alpha-repo')
    failed = {**_run(NOW - 3000, repo='alpha', failed=1, exitstatus=1, suite='partial',
                     failing=[{'id': 'pkg/pkg_tests/x_test.py::test_x'}]),
              'cwd': str(root)}
    green = {**_run(NOW - 2000, repo='alpha'), 'cwd': str(root / 'pkg')}
    rows = _remarkable_by_time([failed, green])
    assert rows[0]['repo'] == 'alpha' and rows[0]['fixed_t'] == NOW - 2000


def test_a_root_green_run_fixes_a_failed_run_inside_a_member_folder(tmp_path, monkeypatch):
    """A green run at the root closes a failure recorded inside a member folder."""
    monkeypatch.setattr(tst, '_tool_stats_project_index', lambda root='': {'beta': 'beta'})
    """A full green run at the repository root fixes a failed run inside a member folder."""
    root = _git_repo(tmp_path, 'beta-repo')
    failed = {**_run(NOW - 3000, repo='beta', failed=1, exitstatus=1),
              'cwd': str(root / 'pkg')}
    green = {**_run(NOW - 2000, repo='beta'), 'cwd': str(root)}
    rows = _remarkable_by_time([failed, green])
    assert rows[0]['fixed_t'] == NOW - 2000


def test_a_green_run_of_another_repository_never_fixes_a_failed_run(tmp_path, monkeypatch):
    """A green run of another repository leaves the failure open."""
    monkeypatch.setattr(tst, '_tool_stats_project_index', lambda root='': {'gamma': 'gamma', 'delta': 'delta'})
    """Same root is the relation: a green run of another repository fixes nothing."""
    first = _git_repo(tmp_path, 'gamma-repo')
    second = _git_repo(tmp_path, 'delta-repo')
    failed = {**_run(NOW - 3000, repo='gamma', failed=1, exitstatus=1),
              'cwd': str(first)}
    green = {**_run(NOW - 2000, repo='delta'), 'cwd': str(second)}
    rows = _remarkable_by_time([failed, green])
    assert rows[0]['fixed_t'] is None


def test_many_alternating_runs_keep_their_own_fixing_run():
    """Hundreds of failed and green runs: every failed run takes the green right after it."""
    journal = []
    for at in range(200):
        journal.append(_run(NOW - 10000 - at * 10, failed=1, exitstatus=1))
        journal.append(_run(NOW - 9995 - at * 10))
    rows = _remarkable_by_time(journal)
    failed = [row for row in rows if not row['ok']]
    assert len(failed) == 200
    assert all(row['fixed_t'] == row['t'] + 5 for row in failed)


def test_the_memory_of_another_run_is_not_taken():
    """A memory event long after the run, or of another repository, belongs to nobody."""
    late = _ev('tests.memory', {'repo': 'clacoto', 'total_mib': 9.0}, NOW - 50)
    other = _ev('tests.memory', {'repo': 'shop', 'total_mib': 9.0}, NOW - 99.9)
    data = {}
    tst.tool_stats_tests_callers_collect([_run(NOW - 100), other, late], data, {}, lambda t: 'day')
    assert [row[3] for row in data['day']['clacoto']['by_caller'].values()] == [0.0]


def test_an_experiment_in_a_temporary_folder_is_no_repository():
    """The copy `worker-5` of an experiment does not stand among the repositories."""
    data = {}
    run = {**_run(NOW, repo='worker-5'), 'cwd': '/tmp/guards/copies/worker-5'}
    tst.tool_stats_tests_callers_collect([run], data, {}, lambda t: 'day')
    assert list(data['day']) == [tst.TOOL_STATS_OTHER_BUCKET]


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
    """The guard-rail Tests tiles mirror the page: the full-run pass rate, the full-suite p95,
    the memory cap share and the coverage ratio — silence (None), never a bare 0, where nothing
    was measured."""
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_known_roots', lambda root='': [])
    journal = [_step(NOW - 86400 * 5, 'ok', 100.0, '8000 passed in 100s'),
               _step(NOW - 86400 * 4, 'fail', 90.0, '2 failed, 7998 passed in 90s'),
               _run(NOW - 7200, failed=3, passed=8190, collected=8204, exitstatus=1, seconds=130.0),
               _run(NOW - 3600, passed=8200, collected=8204, seconds=112.0, trigger='integrate')]
    model = _model_with(journal, tmp_path)
    cl = next(s for s in model['sections'] if s['id'] == 'clacoto')
    kpis = {w['id']: w for w in cl['widgets'] if w['type'] == 'kpi'}
    val = lambda kid: tool_stats_kpi_value(model, 'clacoto', kpis[kid], model['days'])
    assert val('tests_full_ok') == 50.0      # 2 ok of the 4 full runs
    assert val('suite_p95') == 130.0         # full durations [90,100,112,130] → p95 130
    assert val('mem_vs_cap') is None         # no memory event in this fixture: silence, not 0
    assert val('coverage') is None           # no coverage snapshot: silence, not 0
    # the Overview answers for this page through the health tile: the full-run pass rate mirrors
    # the same buckets (the redesign replaced the old suite-run KPI with `tests_full_ok`)
    ov = next(s for s in model['sections'] if s['id'] == 'overview')
    ovw = next(w for w in ov['widgets'] if w.get('id') == 'tests_full_ok')
    assert ovw['source'] == 'clacoto' and 'goal' not in ovw
    assert tool_stats_kpi_value(model, 'overview', ovw, model['days']) == 50.0   # 2 ok of 4


def test_clacoto_empty_when_no_runs(tmp_path, monkeypatch):
    """No suite runs at all: every tile reads n/a, never a crash, and the lists are empty."""
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_known_roots', lambda root='': [])
    model = _model_with([], tmp_path)
    cl = next(s for s in model['sections'] if s['id'] == 'clacoto')
    kpis = {w['id']: w for w in cl['widgets'] if w['type'] == 'kpi'}
    val = lambda kid: tool_stats_kpi_value(model, 'clacoto', kpis[kid], model['days'])
    assert val('tests_full_ok') is None and val('coverage') is None   # zero denominators
    assert val('suite_p95') is None and val('mem_vs_cap') is None     # nothing measured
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


def test_fast_runs_count_as_a_subset():
    """`fast` rides both event sources and counts into `runs_fast` — a subset of the day's runs,
    never a fourth trigger; a failing fast run shows the mark in its faillog line.

    Search: fast runs bucket subset, tests run fast flag, faillog fast mark, backfill fast.
    """
    data, items = {}, {}
    journal = [_run(NOW - 7200, suite='partial', trigger='integrate', fast=True, failed=2,
                    exitstatus=1),
               _run(NOW - 3600, trigger='integrate'),
               _step(NOW - 86400 * 5, 'ok', 90.0, '7900 passed in 90s')]
    step_fast = _ev('deploy.integrate', {'repo': 'other', 'step': 'test', 'result': 'ok',
                                         'seconds': 30.0, 'fast': True}, NOW - 86400 * 4)
    step_fast['payload']['repo'] = 'other'
    journal.append(step_fast)
    tst.tool_stats_tests_collect(journal, data, items)
    day = sorted(data)[-1]
    bucket = data[day]['clacoto']
    assert bucket['runs'] == 2 and bucket['runs_fast'] == 1
    assert bucket['runs_integrate'] == 2          # fast is NOT a trigger: both count as integrate
    assert bucket['fail_runs'] == 1
    key = next(iter(data[day]['clacoto']['faillog']))
    parts = items['faillog'][key]['parts']
    assert any(one['t'] == '· fast' for one in parts)
    other = next(b for d in data.values() for repo, b in d.items() if repo == 'other')
    assert other['runs'] == 1 and other['runs_fast'] == 1   # backfilled step carries the mark too


def test_memory_bucket_worker_peak_and_cap_line():
    """Full-suite memory events also fold the highest single worker, the day's cap line and its
    85 % look share, and one row per run into the `mem_runs` item map (the table AND the per-run
    bar chart), the event time `t` in the meta ordering the bars; a legacy event without
    `cap_mib` draws no line.

    Search: worker peak bucket, cap look reference lines stats, heaviest runs item map, bar time.
    """
    data, items = {}, {}
    journal = [_ev('tests.memory', {'repo': 'clacoto', 'suite': 'full', 'run': '11-1',
                                    'workers': {'gw0': 900.0, 'gw1': 1500.0}, 'peak': 1500.0,
                                    'total_mib': 2400.0, 'cap_mib': 3072.0}, NOW - 7000),
               _ev('tests.memory', {'repo': 'clacoto', 'suite': 'full', 'run': '22-2',
                                    'workers': {'gw0': 2600.0}, 'peak': 2600.0,
                                    'total_mib': 2600.0, 'cap_mib': 4096.0}, NOW - 3000),
               _ev('tests.memory', {'repo': 'other', 'suite': 'full', 'total_mib': 800.0},
                   NOW - 2000)]
    tst.tool_stats_tests_collect(journal, data, items)
    day = sorted(data)[-1]
    bucket = data[day]['clacoto']
    assert bucket['mem_peak_mib'] == 2600.0
    assert bucket['mem_worker_peak_mib'] == 2600.0     # the highest single worker of the day
    assert bucket['mem_cap_mib'] == 4096.0             # the latest full-suite event's own cap
    assert bucket['mem_look_mib'] == round(4096.0 * 0.85, 1)
    assert bucket['mem_runs']['clacoto|11-1'] == [2400.0, 1500.0]
    assert bucket['mem_runs']['clacoto|22-2'] == [2600.0, 2600.0]
    assert items['mem_runs']['clacoto|11-1'] == {'short': '11-1', 'project': 'clacoto',
                                                 'suite': 'full', 't': NOW - 7000}
    assert items['mem_runs']['clacoto|22-2']['t'] == NOW - 3000   # the bar's place on the axis
    assert 'mem_cap_mib' not in data[day]['other']     # no cap known — no line, never a guess


def test_memory_kpis_are_the_window_max(tmp_path, monkeypatch):
    """The memory tile reads the WORST run against its cap over the WHOLE window — an earlier,
    heavier day wins over a lighter last day (the old 'last day' aggregate understated).

    Search: memory kpi window worst cap share, run peak rss max in window, cap share worst day.
    """
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_known_roots', lambda root='': [])
    journal = [_ev('tests.memory', {'repo': 'clacoto', 'suite': 'full', 'run': 'a-1',
                                    'workers': {'gw0': 2800.0}, 'total_mib': 2900.0,
                                    'cap_mib': 3072.0}, NOW - 86400 * 2),
               _ev('tests.memory', {'repo': 'clacoto', 'suite': 'full', 'run': 'b-2',
                                    'workers': {'gw0': 900.0}, 'total_mib': 1200.0,
                                    'cap_mib': 3072.0}, NOW - 3600)]
    model = _model_with(journal, tmp_path)
    cl = next(s for s in model['sections'] if s['id'] == 'clacoto')
    kpis = {w['id']: w for w in cl['widgets'] if w['type'] == 'kpi'}
    value = tool_stats_kpi_value(model, 'clacoto', kpis['mem_vs_cap'], model['days'])
    assert value == pytest.approx(100 * 2900.0 / 3072.0)   # the heavier earlier day wins


def test_coverage_snapshot_counts_co_located_tests(tmp_path):
    """Coverage = tool modules with a sibling `<module>_test.py` over all tool modules; tests,
    glue and nested checkouts stay out; the collector returns today's snapshots and fills buckets.

    Search: coverage co-located test counts, tool module walk, coverage bucket snapshot.
    """
    repo = tmp_path / 'demo'
    pkg = repo / 'ns_'
    pkg.mkdir(parents=True)
    (repo / '.git').mkdir()                            # a repo; nested checkouts get pruned below
    (pkg / 'a.py').write_text('def a():\n    return 1\n', encoding='utf-8')
    (pkg / 'a_test.py').write_text('def test_a():\n    pass\n', encoding='utf-8')
    (pkg / 'b.py').write_text('def b():\n    return 2\n', encoding='utf-8')
    (pkg / '__init__.py').write_text('', encoding='utf-8')
    (repo / 'conftest.py').write_text('', encoding='utf-8')
    nested = repo / 'vendor' / 'lib' / 'pkg_'          # a second checkout under the root
    nested.mkdir(parents=True)
    (nested / 'mod.py').write_text('', encoding='utf-8')
    (repo / 'vendor' / '.git').write_text('', encoding='utf-8')
    data, items = {}, {}
    pending = tst.tool_stats_tests_coverage_collect([repo], [], data, now=NOW, root=str(repo))
    assert pending == [('demo', 1, 2)]                 # a.py tested, b.py not; glue/tests out
    day = sorted(data)[-1]
    assert data[day]['demo'] == {'cov_tested': 1, 'cov_total': 2}
    assert items == {}


def test_coverage_records_once_per_day(tmp_path):
    """Past days read the `tests.coverage` events; a repo whose TODAY already has an event is
    neither re-walked nor re-recorded; `tool_stats_tests_coverage_record` appends the pending snapshots
    to the journal, failure-soft.

    Search: coverage trend events, once per day dedupe, coverage record journal.
    """
    import json
    repo = tmp_path / 'demo'
    pkg = repo / 'ns_'
    pkg.mkdir(parents=True)
    (repo / '.git').mkdir()                            # a checkout: the keeper reads it as a repo
    (pkg / 'a.py').write_text('def a():\n    return 1\n', encoding='utf-8')
    (pkg / 'a_test.py').write_text('def test_a():\n    pass\n', encoding='utf-8')
    (pkg / 'b.py').write_text('def b():\n    return 2\n', encoding='utf-8')
    yesterday = _ev('tests.coverage', {'repo': 'demo', 'tested': 1, 'total': 2, 'pct': 50.0},
                    NOW - 86400, repo='demo')        # written from the demo checkout
    journal_file = tmp_path / 'cov.jsonl'
    data, items = {}, {}
    pending = tst.tool_stats_tests_coverage_collect([repo], [yesterday], data, now=NOW,
                                                    root=str(repo))
    assert pending == [('demo', 1, 2)]                 # yesterday had one, today has none yet
    day = sorted(data)[0]
    assert data[day]['demo'] == {'cov_tested': 1, 'cov_total': 2}
    tst.tool_stats_tests_coverage_record(pending, journal_path=str(journal_file))
    events = [json.loads(one) for one in journal_file.read_text(encoding='utf-8').splitlines()]
    assert len(events) == 1 and events[0]['kind'] == 'tests.coverage'
    events[0]['t'] = NOW                               # the journal stamps the machine's clock
    assert events[0]['payload'] == {'repo': 'demo', 'tested': 1, 'total': 2, 'pct': 50.0}
    # today now stands in the journal: a second collection neither re-walks nor re-records
    data2, _ = {}, {}
    pending2 = tst.tool_stats_tests_coverage_collect([repo], events, data2, now=NOW,
                                                     root=str(repo))
    assert pending2 == []
    assert data2[sorted(data2)[-1]]['demo']['cov_total'] == 2


def test_slot_waits_bucket_from_the_run_events():
    """The slot-wait trail of the `slots` card: waited runs count, seconds sum, the list carries
    the spread; a run without the field (the marker is younger than the journal) is no wait.

    Search: slot wait bucket sum, waited runs count, slot_wait duration list.
    """
    data, items = {}, {}
    journal = [_run(NOW - 7200, slot_wait_s=15.4),
               _run(NOW - 3600, slot_wait_s=62.0),
               _run(NOW - 1800)]
    tst.tool_stats_tests_collect(journal, data, items)
    totals = {'wait_runs': 0, 'wait_sum': 0.0, 'durs': []}
    for day in data.values():
        one = day['clacoto']
        totals['wait_runs'] += one.get('wait_runs') or 0
        totals['wait_sum'] += one.get('wait_sum') or 0.0
        totals['durs'] += (one.get('tool_durs') or {}).get('slot_wait') or []
    assert totals['wait_runs'] == 2 and round(totals['wait_sum'], 1) == 77.4
    assert sorted(totals['durs']) == [15.4, 62.0]


def test_deploy_tests_trigger_counts_as_a_full_run_of_its_repo():
    """A `deploy_tests` run is a full run of the repo it ran in, under its own trigger — not
    folded into manual, and its fast/slot facts ride the same bucket."""
    data, items = {}, {}
    tst.tool_stats_tests_collect([_run(NOW - 3600, trigger='deploy_tests', fast=True,
                                       slot_wait_s=5.0, seconds=42.0)], data, items)
    bucket = data[sorted(data)[-1]]['clacoto']
    assert bucket['runs_deploy_tests'] == 1 and bucket['runs_full'] == 1
    assert bucket.get('runs_manual', 0) == 0
    assert bucket['tool_durs']['full'] == [42.0] and bucket['tool_durs']['fast'] == [42.0]
    assert bucket['wait_runs'] == 1


def test_coverage_event_lands_via_its_cwd_repo_when_the_label_is_not_in_the_index(tmp_path):
    """A coverage snapshot for a real checkout the registry does not know (a foreign repo)
    lands under the repo its cwd resolves to — the label alone would have dropped it."""
    repo = tmp_path / 'shop-service'
    repo.mkdir()
    (repo / '.git').mkdir()
    event = {'v': 1, 't': NOW - 86400, 'kind': 'tests.coverage', 'session': 's1',
             'project': 'shop-service', 'cwd': str(repo),
             'payload': {'repo': 'shop-service', 'tested': 59, 'total': 64, 'pct': 92.2}}
    data, items = {}, {}
    tst.tool_stats_tests_coverage_collect([], [event], data, now=NOW, root=str(tmp_path))
    day = sorted(data)[0]
    assert data[day]['shop-service'] == {'cov_tested': 59, 'cov_total': 64}


def test_slots_widget_spec_and_live_pool_state(tmp_path, monkeypatch):
    """The Tests section carries the `slots` widget; its `state` is the live pool: the cap with
    its source, the busy holders (repo, branch, pid, age) — read at collection, machine-wide.

    Search: slots widget model state, busy slot holder row, cap source in model.
    """
    from clacoto_tools.tests_ import tests_budget as tb
    from clacoto.tool_.tool_stats import TOOL_STATS_SLOT_WAIT_BORN
    from clacoto.tool_.tool_stats_base import tool_stats_base_is_hour_key
    monkeypatch.delenv('CLACOTO_TESTS_SLOTS', raising=False)
    monkeypatch.setenv('CLACOTO_TESTS_SLOT_DIR', str(tmp_path / 'pool'))
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_known_roots', lambda root='': [])
    tb.tests_budget_slots_set(4, who='dashboard')
    (tmp_path / 'pool' / 'full-1.json').write_text(json.dumps(
        {'pid': os.getpid(), 'repo': 'clacoto', 'cwd': '/x/clacoto', 'branch': 'dsh/card-7',
         'started': time.time() - 60}), encoding='utf-8')
    model = _model_with([_run(NOW - 3600, slot_wait_s=30.5)], tmp_path)
    section = next(s for s in model['sections'] if s['id'] == 'clacoto')
    widget = next(w for w in section['widgets'] if w['id'] == 'slots')
    assert widget['type'] == 'slots' and widget['wait_born'] == TOOL_STATS_SLOT_WAIT_BORN
    state = widget['state']
    assert state['count'] == 4 and state['source'] == 'setting' and state['busy'] == 1
    holder = state['holders'][0]
    assert (holder['repo'], holder['branch'], holder['pid']) == ('clacoto', 'dsh/card-7',
                                                                 os.getpid())
    assert holder['alive'] and 50 <= holder['age_s'] <= 130
    # model 26: the data dict carries two key families — a selection reads ONE of them, so the
    # sums below filter to the day family first (raw `sum(data.values())` would double-count).
    days = {k: v for k, v in section['data'].items() if not tool_stats_base_is_hour_key(k)}
    hours = {k: v for k, v in section['data'].items() if tool_stats_base_is_hour_key(k)}
    runs = sum((b.get('wait_runs') or 0) for day in days.values() for b in day.values())
    sums = round(sum((b.get('wait_sum') or 0.0) for day in days.values()
                     for b in day.values()), 1)
    assert runs == 1 and sums == 30.5            # the waited run rides the day×repo buckets
    # the run is one hour old: the same trail rides the hour×repo buckets of the recent window
    hour_runs = sum((b.get('wait_runs') or 0) for hour in hours.values() for b in hour.values())
    assert hour_runs == 1


def test_slots_widget_state_default_pool(tmp_path, monkeypatch):
    """Nothing stored, no env, no holders: the state answers the default cap and a quiet pool —
    the card renders the number with its source, never an empty object.

    Search: slots state default quiet pool.
    """
    monkeypatch.delenv('CLACOTO_TESTS_SLOTS', raising=False)
    monkeypatch.setenv('CLACOTO_TESTS_SLOT_DIR', str(tmp_path / 'nothing-here'))
    state = tst.tool_stats_tests_slots_state()
    assert state['source'] == 'default' and state['count'] >= 1
    assert state['holders'] == [] and state['busy'] == 0


def test_tests_page_spec_and_title():
    """The guard-rail Tests page: verdict + four tiles + flags left, the stacked trigger bar
    right; the land split rides the cross-tab the record itself carries, the nightly lane is an
    honest planned series; speed draws quantile lines; the memory gauge reads the cap the run
    got; every layout slot names a real widget.

    Search: tests page section spec, land cross-tab stacked series, planned nightly series,
    quantile stat lines refs, memory gauge cap limit, layout slots.
    """
    from clacoto.tool_.tool_stats import _tool_stats_sections
    section = next(s for s in _tool_stats_sections() if s['id'] == 'clacoto')
    assert section['title'] == 'Tests' and section['group'] == 'Quality'
    assert section['loop']['steps'] and section['loop']['parts']
    widgets = {w['id']: w for w in section['widgets']}
    runs = widgets['runs_day']
    assert runs['style'] == 'stack'
    assert [s['metric'] for s in runs['series'][:4]] == \
        ['runs_land_full', 'runs_land_ext', 'runs_precheck', 'runs_manual']
    assert any('planned' in s for s in runs['series'])      # the nightly lane: NEW DATA, no fake 0
    assert {s['metric'] for s in runs['totals']} >= {'runs'} and \
        any(s['metric'] == 'runs_fast' for s in runs['totals'])   # fast rides the totals, not a bar
    suite = widgets['suite_day']
    assert suite['stat_lines'] == ['median', 'p95'] and suite['dur_key'] == 'full'
    assert not any('goal' in r for r in suite.get('refs', []))
    assert widgets['fast_cmp']['type'] == 'planned' and widgets['fast_cmp']['from']
    assert widgets['fast_cmp']['hidden'] is True
    mem = widgets['mem_gauge']
    assert mem['type'] == 'gauge' and mem['items'] == 'mem_runs' and mem['slot'] == 0
    assert mem['limit'] == 'mem_cap_mib' and mem['fallback'] == 3072
    assert mem['look_ratio'] == tst.TESTS_MEM_LOOK_RATIO
    assert widgets['mem_vs_cap']['cap']['items'] == 'mem_runs'   # the tile shares the gauge's read
    assert widgets['slow_bars']['items'] == 'slowest' and widgets['slow_bars']['stat'] == 'median'
    cov = widgets['coverage']
    assert cov['num'] == 'cov_tested' and cov['den'] == 'cov_total'
    for sid in ('verdict', 'flags', 'faillog', 'slots'):   # kept frame + widgets
        assert sid in widgets
    layout = section['layout']
    slots = [layout['left']] + list(layout['right']) + list(layout['below'])
    assert set(slots) <= set(widgets), slots


def test_coverage_kpi_mirror(tmp_path, monkeypatch):
    """The coverage KPI is the pooled percent of the recorded counts, and the fast count stays a
    plain metric — both through the same Python mirror the page mirrors.

    Search: coverage kpi mirror pct, fast runs kpi value.
    """
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_known_roots', lambda root='': [])
    journal = [_run(NOW - 3600, trigger='integrate', fast=True, collected=10,
                    passed=10, seconds=5.0, suite='partial'),
               _ev('tests.coverage', {'repo': 'clacoto', 'tested': 3, 'total': 4, 'pct': 75.0},
                   NOW - 3500)]
    model = _model_with(journal, tmp_path)
    cl = next(s for s in model['sections'] if s['id'] == 'clacoto')
    kpis = {w['id']: w for w in cl['widgets'] if w['type'] == 'kpi'}
    assert tool_stats_kpi_value(model, 'clacoto', kpis['coverage'], model['days']) == 75.0
    assert tool_stats_kpi_value(model, 'clacoto', {'metric': 'runs_fast'}, model['days']) == 1


def test_fast_tile_dash_when_no_run_could_be_fast(tmp_path, monkeypatch):
    """A zero of the fast tile is a fact only when some integrate run in the window could have
    carried the marker. No integrate run at all → None (the page shows the `na` glyph, never a
    bare 0); an integrate run on or after the born day that was not fast → a real 0; an integrate
    run that predates the marker's birth → None again — history the marker never covered.

    Search: fast runs kpi dash na, born day marker history, no capable integrate runs.
    """
    monkeypatch.setattr('clacoto.tool_.tool_stats._tool_stats_known_roots', lambda root='': [])
    for name in ('a', 'b', 'c'):
        (tmp_path / name).mkdir()
    kpi = {'type': 'kpi', 'id': 'fast_runs', 'metric': 'runs_fast', 'capable': 'runs_integrate',
           'born': time.strftime('%Y-%m-%d', time.localtime(NOW - 5 * 86400)), 'na': '—'}
    manual = _model_with([_run(NOW - 3600, trigger='manual')], tmp_path / 'a')
    assert tool_stats_kpi_value(manual, 'clacoto', kpi, manual['days']) is None
    integrate = _model_with([_run(NOW - 3600, trigger='integrate')], tmp_path / 'b')
    assert tool_stats_kpi_value(integrate, 'clacoto', kpi, integrate['days']) == 0
    old = NOW - 10 * 86400                    # days before the marker was born, whatever today is
    preborn = _model_with([_run(old, trigger='integrate')], tmp_path / 'c')
    assert tool_stats_kpi_value(preborn, 'clacoto', kpi, preborn['days']) is None


def test_partial_and_fast_runs_keep_their_durations(tmp_path):
    """Data bug 5 of the guard-rail review: a narrowed run measured its wall time too — the
    speed card compared `full` against nothing. `partial` carries every non-full run,
    `fast` the `--fast` subset; an unmeasured run (0 s) still stays out of the quantiles."""
    rows = [_run(NOW - 7200, suite='full', seconds=300.0),
            _run(NOW - 3600, suite='partial', seconds=12.0),
            _run(NOW - 1800, suite='partial', seconds=4.0, fast=True),
            _run(NOW - 900, suite='partial', seconds=0.0, fast=True)]
    data, items = {}, {}
    tst.tool_stats_tests_collect(rows, data, items)
    day = time.strftime('%Y-%m-%d', time.localtime(NOW))
    durs = data[day]['clacoto']['tool_durs']
    assert durs['full'] == [300.0]
    assert durs['partial'] == [12.0, 4.0]
    assert durs['fast'] == [4.0]


def test_coverage_drops_folder_labels_and_carries_the_last_snapshot(tmp_path):
    """Data bug 1: a row labelled by a package folder no root answers for leaves the trend;
    each kept repo rides the quiet days with its last snapshot — and never before its first
    measurement."""
    repo = tmp_path / 'demo'
    (repo / '.git').mkdir(parents=True)
    day_old = NOW - 3 * 86400
    rows = [_ev('tests.coverage', {'repo': 'demo', 'tested': 1, 'total': 2, 'pct': 50.0},
                day_old, repo='demo'),
            _ev('tests.coverage', {'repo': 'scripts', 'tested': 25, 'total': 26, 'pct': 96.2},
                day_old, repo='demo')]        # a folder label with no folder among the roots
    data, items = {}, {}
    tst.tool_stats_tests_coverage_collect([repo], rows, data, now=NOW, root=str(repo))
    day = time.strftime('%Y-%m-%d', time.localtime(day_old))
    assert set(data[day]) == {'demo'}                     # 'scripts' never enters the sum
    quiet = time.strftime('%Y-%m-%d', time.localtime(NOW - 86400))
    assert data[quiet]['demo']['cov_total'] == 2          # the carry rides the quiet week
    today = time.strftime('%Y-%m-%d', time.localtime(NOW))
    assert data[today]['demo'] == {'cov_tested': 1, 'cov_total': 2}
    before = time.strftime('%Y-%m-%d', time.localtime(NOW - 5 * 86400))
    assert 'demo' not in (data.get(before) or {})         # no invention before the first row


def test_coverage_folder_label_resolves_to_the_repo_it_stands_in(tmp_path):
    """An old row labelled by a tool floor ('scripts') speaks for that floor's repository:
    the label finds its root by name, the root answers with the repo — no twin entries."""
    repo = tmp_path / 'plugin'
    (repo / '.git').mkdir(parents=True)
    real = repo / 'scripts'
    real.mkdir()                              # the floor the old label was taken from
    rows = [_ev('tests.coverage', {'repo': 'scripts', 'tested': 4, 'total': 8, 'pct': 50.0},
                NOW - 2 * 86400, repo='plugin')]
    data, items = {}, {}
    tst.tool_stats_tests_coverage_collect([real], rows, data, now=NOW, root=str(repo))
    day = time.strftime('%Y-%m-%d', time.localtime(NOW - 2 * 86400))
    assert data[day]['plugin'] == {'cov_tested': 4, 'cov_total': 8}


def test_review_named_planned_blocks_are_hidden_by_default():
    """Owner 20.12: only the low-value planned blocks the visual review's D4 names are pre-made
    hidden; every other base widget stays visible by default. Hidden is view state, the spec and
    its data remain in the model."""
    from clacoto.tool_.tool_stats import _tool_stats_sections
    sections = {s['id']: s for s in _tool_stats_sections()}
    hidden = []
    for sid, sec in sections.items():
        for w in sec['widgets']:
            if w.get('hidden') is True:
                hidden.append((sid, w['id']))
    assert set(hidden) == {('clacoto', 'fast_cmp'), ('code_lint', 'stop_look'),
                           ('code_lint', 'top_files')}
    for sid, wid in hidden:
        assert any(w['id'] == wid for w in sections[sid]['widgets']), wid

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


def _remarkable_by_time(journal):
    """The remarkable rows of a journal, oldest first, for the fixed-time tests."""
    items = {}
    tst.tool_stats_tests_remarkable_collect(journal, items)
    return sorted(items['remarkable'].values(), key=lambda row: row['t'])


def _git_repo(tmp_path, name):
    """A real git repo (and a member folder inside it) for the root-relation tests."""
    import subprocess
    root = tmp_path / name
    root.mkdir(parents=True)
    (root / 'pkg').mkdir()
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    return root
