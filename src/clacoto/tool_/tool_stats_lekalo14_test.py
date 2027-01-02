"""Tests for the lekalo14 section: runs and faults add up, the size of a description is the last one."""
from clacoto.tool_.tool_stats_base import tool_stats_base_day_key, tool_stats_base_hour_key
from clacoto.tool_.tool_stats_lekalo14 import (TOOL_STATS_LEKALO14_RUNS_CAP, TOOL_STATS_LEKALO14_UNNAMED,
                                                 tool_stats_lekalo14_collect, tool_stats_lekalo14_rule)

T = 1_700_000_000.0


def test_a_day_sums_runs_and_faults_and_keeps_the_last_size():
    """Two runs of one day, given out of order: the flow is a sum, the state is the newest."""
    data, items = _collect([_run(T + 60, rules=120), _run(T, errors=3, rules=100, tool=2, page=1),
                            {'t': T, 'kind': 'tests.run', 'payload': {}}])
    bucket, = data[tool_stats_base_day_key(T)].values()
    assert bucket == {'runs': 2, 'failed': 1, 'errors': 3, 'seconds': 3.0, 'files': 10, 'patterns': 2,
                      'validators': 1, 'rules': 120, 'by_rule': {'Tool': [2, 1], 'Page': [1, 1]}}
    assert items['roots'] == {'alpha': {'root': '/work/alpha'}}, 'the folder of the last run that names one'
    newest, oldest = items['runs'].values()
    assert (newest['ok'], oldest['ok'], oldest['rules_hit']) == (True, False, [['Tool', 2], ['Page', 1]])
    assert set(items['by_rule']) == {'Tool', 'Page'}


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


def test_equal_faults_have_one_name():
    """Hashes, names and paths leave the text; a line of a pattern stays whole."""
    names = {
        'page fingerprint 383aedf0 for the page body, found page body fingerprint 0af623bd': 'Page fingerprint is old',
        'tool stats_maps fingerprint a8eea52d, found fingerprint fa6deac9 in src/a/stats_maps.py': 'Tool fingerprint is old',
        'hook_sample needs a description and a list of patterns, and nothing else': 'Needs a description and a list of patterns',
        'Line is missing: # * — *': 'Line is missing: # * — *', 'src/a.py': 'src/a.py'}
    assert {text: tool_stats_lekalo14_rule(text) for text in names} == names


def test_every_error_has_a_rule_and_equal_ones_add_up():
    """The rules of a day add up to its errors: a failed run without a list is a row of its own."""
    event = _run(T, errors=5)
    event['payload']['by_rule'] = {'tool a_b fingerprint 11111111, found': 1, 'tool c_d fingerprint 22222222, found': 2}
    data, _items = _collect([event, _run(T + 1, errors=1)])
    bucket, = data[tool_stats_base_day_key(T)].values()
    assert bucket['by_rule'] == {'Tool fingerprint is old': [3, 1], TOOL_STATS_LEKALO14_UNNAMED: [3, 2]}
    assert sum(count for count, _runs in bucket['by_rule'].values()) == bucket['errors'] == 6


def test_fixed_t_is_the_first_later_passing_run_of_the_same_project():
    """A failed run is fixed by the first later passing run of its project, never by an
    earlier one, a later one of another project, or a second later pass."""
    _data, items = _collect([
        _run(T, errors=2, repo='alpha'),            # fixed by the pass at T + 100
        _run(T - 100, repo='alpha'),                # earlier pass: fixes nothing
        _run(T + 100, repo='alpha'),                # first later pass of alpha
        _run(T + 200, repo='alpha'),                # second later pass: not the first
        _run(T + 50, repo='beta'),                  # later pass of another project
        _run(T + 300, errors=1, repo='beta'),       # beta failure, no later pass of beta
        _run(T + 400, errors=1, repo='gamma'),      # fixed by gamma's later pass
        _run(T + 500, repo='gamma'),
    ])
    rows = {row['t']: row for row in items['runs'].values()}
    assert rows[T]['fixed_t'] == T + 100
    assert rows[T - 100]['fixed_t'] is None, 'a passing run holds no fixed_t'
    assert rows[T + 300]['fixed_t'] is None, 'another project pass does not fix it'
    assert rows[T + 400]['fixed_t'] == T + 500
    assert rows[T + 500]['fixed_t'] is None


def _run(t, errors=0, rules=100, repo='alpha', **by_rule):
    return {'t': t, 'kind': 'lekalo14.check', 'cwd': '', 'payload': {
        'repo': repo, 'root': f'/work/{repo}', 'stage': 'land', 'ok': not errors, 'seconds': 1.5, 'errors': errors,
        'by_rule': by_rule, 'files': 10, 'patterns': 2, 'validators': 1, 'rules': rules}}


def _collect(journal, bucket_key=None):
    data, items = {}, {}
    tool_stats_lekalo14_collect(journal, data, items, bucket_key=bucket_key)
    return data, items
