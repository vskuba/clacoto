"""Tests of the `tool_find` bench: one check per row, a failure names the query (§6.1).

The rows and references live in `tool_find_bench` as data; the bench runs against the live
repository — the expected answers are real tools. The bench is built once per process (a module
fixture): the root inventory is cached per process, and repeating the search per check would be
two inventory counts wasted; the whole file fits in ~10 s even without spreading over workers.
The last tests are the generalization: foreign rows and a foreign search run by the same rules.
"""
import pytest

from clacoto.tool_.tool_find import TOOL_FIND_ROOTS_ENV
from clacoto.tool_.tool_find_bench import (BENCH_CHAINS, BENCH_FLAT, tool_find_bench_main, tool_find_bench,
                                           tool_find_bench_row_checks, tool_find_bench_row_good)

ALL_ROWS = [(query, want) for query, want in BENCH_FLAT] + list(BENCH_CHAINS)


@pytest.fixture(scope='module')
def bench(tmp_path_factory):
    """The bench once per module: every check below looks at an already-built row.

    The bench measures the shared layer: the launch directory's own project (the git
    toplevel above cwd) and any ambient extra roots must not mix their local tools into
    the answers — the search runs from a neutral empty directory, roots env cleared.
    """
    patch = pytest.MonkeyPatch()
    patch.delenv(TOOL_FIND_ROOTS_ENV, raising=False)
    patch.chdir(tmp_path_factory.mktemp('bench_neutral'))
    try:
        yield tool_find_bench()
    finally:
        patch.undo()


# The two rows-building checks are the bench itself: they sit out the default run (bench level,
# `clacoto_bench` — the logic checks below stay in it).


@pytest.mark.clacoto_bench
@pytest.mark.parametrize('query,expected', ALL_ROWS, ids=[query for query, _ in ALL_ROWS])
def test_bench_row(bench, query, expected):
    """The bench row is correct: No. 1 (or a weak answer) for the query, the step picks for a chain."""
    row = next(one for one in bench if one['query'] == query)
    # a chain's reference in the row is a list of steps, a flat one's (name or tuple) — as in the data
    want = list(expected) if 'seen' in row else expected
    assert row['expected'] == want, f'{query}: the reference in the data changed'
    assert row['actual'], f'{query}: the output is empty'
    assert row['ok'], f'{query}: reference {expected}, actual {row["actual"]}'


@pytest.mark.clacoto_bench
def test_bench_covers_all_rows(bench):
    """The bench gives a row for every data query: 18 flat and 3 chains."""
    queries = [row['query'] for row in bench]
    assert queries == [query for query, _ in ALL_ROWS]
    assert all({'query', 'expected', 'actual', 'ok', 'weak_path'} <= set(row) for row in bench)


def test_bench_lazy_check_covers_both_branches():
    """The lazy check inside the bench: a strong row does not call the top-up (`weak_path` false),
    a weak one calls it and stays correct on the `weak` reference: both branches under check."""
    rows = tool_find_bench(
        flat=[('сильный', 'good'), ('слабый', 'weak')], chains=[],
        find=lambda query, **_: [_hit('good')] * 3 if query == 'сильный'
        else [_hit('bad', coverage=0.2, confidence=10.0)])
    strong, weak = rows
    assert strong['ok'] and not strong['weak_path']
    assert weak['ok'] and weak['weak_path']


# ————— generalization: foreign rows and a foreign search —————


def test_bench_runs_project_rows_through_project_search():
    """The project bench: its own rows and its own search — the same verdict on foreign answers,
    and its own weakness predicate: the local-index hits of its own have no `coverage`."""
    answers = {'дашборд': [_hit('dashboard_login')], 'тишина': []}  # cyrillic-key: RU search query phrases — test data
    rows = tool_find_bench(
        flat=[('дашборд', 'dashboard_login'), ('тишина', 'weak')],
        chains=[('войти, найти транзакцию', ('dashboard_login', 'dashboard_tx_find'))],
        weak=lambda hits: not hits,
        find=lambda query, **_: answers.get(query, []),
        find_steps=lambda query: {'steps': [{'found': [_hit('dashboard_login')]},
                                           {'found': [_hit('dashboard_tx_find')]}]})
    assert [row['ok'] for row in rows] == [True, True, True]
    assert rows[1]['actual'] == []


def test_bench_chain_step_passes_when_expected_visible_in_more():
    """Step visibility: the reference counts even as the second — the step's pick or a visible "more"
    (`TOOL_FIND_STEPS_PER_STEP` hits), the order of the peaks adds no accuracy."""
    def steps(query, **_):
        return {'steps': [{'found': [_hit('other_first'), _hit('dashboard_login')]},
                          {'found': [_hit('dashboard_tx_find')]}]}

    rows = tool_find_bench(flat=[], find_steps=steps,
                           chains=[('войти, найти транзакцию', ('dashboard_login', 'dashboard_tx_find'))])
    assert rows[0]['ok'] is True
    assert rows[0]['actual'] == ['other_first', 'dashboard_tx_find']
    assert rows[0]['seen'] == [['other_first', 'dashboard_login'], ['dashboard_tx_find']]


def test_bench_chain_fails_when_step_missing():
    """A missing step is invisible and fails the row, even if every shown step is correct."""
    def steps(query, **_):
        return {'steps': [{'found': [_hit('dashboard_login')]}]}

    rows = tool_find_bench(flat=[], find_steps=steps,
                           chains=[('войти, найти транзакцию', ('dashboard_login', 'dashboard_tx_find'))])
    assert rows[0]['ok'] is False
    assert rows[0]['actual'] == ['dashboard_login']


def test_bench_chain_without_find_steps_searches_pieces_by_finder():
    """A chain without `find_steps`: the query is cut, each step is searched by the passed search —
    a project need only name `find`, its own chain reranker is not required."""
    seen = []

    def find(query, limit=None, **_):
        seen.append(query)
        name = {'снять дашик': 'dashboard_shot', 'слить логи': 'logs_rollout'}.get(query)  # cyrillic-key: RU search query phrases — test data
        return [_hit(name)] if name else []

    rows = tool_find_bench(flat=[], find=find,
                           chains=[('снять дашик, слить логи', ('dashboard_shot', 'logs_rollout'))])
    assert rows[0]['ok'] is True
    assert rows[0]['actual'] == ['dashboard_shot', 'logs_rollout']
    assert 'снять дашик' in seen and 'слить логи' in seen


def test_bench_flat_tuple_accepts_any_of_the_names():
    """A tuple reference: No. 1 is correct as any of the allowed names — an intent without a single
    tool (like «хочу залогиниться» in the bench rows) passes with No. 1 any of the set."""
    rows = tool_find_bench(flat=[('дашборд', ('dashboard_login', 'dashboard_alt'))],
                           find=lambda query, **_: [_hit('dashboard_alt')])
    assert rows[0]['ok'] is True
    assert rows[0]['expected'] == ('dashboard_login', 'dashboard_alt')
    rows = tool_find_bench(flat=[('дашборд', ('dashboard_login', 'dashboard_alt'))],
                           find=lambda query, **_: [_hit('other_name')])
    assert rows[0]['ok'] is False


def test_bench_row_counts_single_and_tuple_expected():
    """The row's check count: a flat one — one (including with a tuple reference), a chain —
    by steps; a failed flat row — zero passed."""
    assert tool_find_bench_row_checks({'expected': 'db_query'}) == 1
    assert tool_find_bench_row_checks({'expected': ('a', 'b')}) == 1
    assert tool_find_bench_row_checks({'expected': ['a', 'b'], 'seen': [['a'], ['b']]}) == 2
    assert tool_find_bench_row_good({'expected': ('a', 'b'), 'actual': ['c'], 'ok': False}) == 0
    assert tool_find_bench_row_good({'expected': ['a', 'b'], 'seen': [['a'], ['c']], 'ok': False}) == 1


def test_bench_cli_help_prints_usage(capsys):
    """`--help` prints the usage and exits with code 0: the bench CLI is a real argument parse."""
    with pytest.raises(SystemExit) as info:
        tool_find_bench_main(['--help'])
    assert info.value.code == 0
    assert 'usage' in capsys.readouterr().out


def _hit(name, coverage=0.9, confidence=100.0):
    """A hit of the search-record shape: a name, coverage and a confidence above the found floor."""
    return {'kind': 'func', 'where': f'acme_/{name}.py', 'name': name, 'coverage': coverage,
            'weight': 30.0, 'confidence': confidence}
