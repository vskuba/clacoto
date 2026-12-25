"""Tests for the lekalo14 section: runs and faults add up, the size of a description is the last one."""
from clacoto.tool_.tool_stats_base import tool_stats_base_day_key, tool_stats_base_hour_key
from clacoto.tool_.tool_stats_lekalo14 import TOOL_STATS_LEKALO14_RUNS_CAP, tool_stats_lekalo14_collect

T = 1_700_000_000.0


def test_a_day_sums_runs_and_faults_and_keeps_the_last_size():
    """Two runs of one day, given out of order: the flow is a sum, the state is the newest."""
    data, items = _collect([_run(T + 60, rules=120), _run(T, errors=3, rules=100, tool=2, page=1),
                            {'t': T, 'kind': 'tests.run', 'payload': {}}])
    bucket, = data[tool_stats_base_day_key(T)].values()
    assert bucket == {'runs': 2, 'failed': 1, 'errors': 3, 'seconds': 3.0, 'files': 10, 'patterns': 2,
                      'validators': 1, 'rules': 120, 'by_rule': {'tool': [2, 1], 'page': [1, 1]}}
    assert items['roots'] == {'alpha': {'root': '/work/alpha'}}, 'the folder of the last run that names one'
    newest, oldest = items['runs'].values()
    assert (newest['ok'], oldest['ok'], oldest['rules_hit']) == (True, False, [['tool', 2], ['page', 1]])
    assert set(items['by_rule']) == {'tool', 'page'}


def test_the_hour_pass_adds_no_second_row():
    """The same run read for the hours stands in the list once."""
    data, items = _collect([_run(T)])
    tool_stats_lekalo14_collect([_run(T)], data, items, bucket_key=tool_stats_base_hour_key)
    assert len(items['runs']) == 1 and tool_stats_base_hour_key(T) in data


def test_the_list_of_runs_is_capped():
    """The oldest runs leave the list, never the sums."""
    count = TOOL_STATS_LEKALO14_RUNS_CAP + 5
    data, items = _collect([_run(T + one) for one in range(count)])
    assert len(items['runs']) == TOOL_STATS_LEKALO14_RUNS_CAP
    assert min(row['t'] for row in items['runs'].values()) == T + 5
    assert sum(one['runs'] for day in data.values() for one in day.values()) == count


def _run(t, errors=0, rules=100, repo='alpha', **by_rule):
    return {'t': t, 'kind': 'lekalo14.check', 'cwd': '', 'payload': {
        'repo': repo, 'root': f'/work/{repo}', 'stage': 'land', 'ok': not errors, 'seconds': 1.5, 'errors': errors,
        'by_rule': by_rule, 'files': 10, 'patterns': 2, 'validators': 1, 'rules': rules}}


def _collect(journal, bucket_key=None):
    data, items = {}, {}
    tool_stats_lekalo14_collect(journal, data, items, bucket_key=bucket_key)
    return data, items
