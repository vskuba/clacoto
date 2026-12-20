"""Tests for tests_order: splitting a run into "blame the change" and "order victims" — without network.

Real pytest is not launched: subprocess.run is stubbed, commands are assembled and
counted by a fake. A live launch of an isolated node is already integration, it has
no place here.
"""
import sys
import types

import pytest

import clacoto_tools.tests_.tests_order as order
from clacoto_tools.tests_.tests_order import TESTS_ORDER_FAILED_RE


# ————— output parsing —————


def test_failed_re_grabs_only_full_nodeids():
    """FAILED lines with a `file::test` node are needed; a dash and an indent are not them."""
    report = (
        'FAILED a_test.py::test_one - assert False\n'
        'passed, FAILED without nodeid\n'      # no "::" — not a node
        '   FAILED b_test.py::test_two\n'      # with an indent — not line start
        'FAILED c_test.py::test_three\n'
    )

    assert TESTS_ORDER_FAILED_RE.findall(report) == ['a_test.py::test_one', 'c_test.py::test_three']


def test_order_raises_when_nothing_failed():
    """A run without FAILED has nothing to analyze — an honest RuntimeError, not an empty list."""
    with pytest.raises(RuntimeError, match='FAILED'):
        order.tests_order('10 passed in 1.20s')


# ————— restart one by one —————


def test_order_reruns_each_failed_node_isolated(monkeypatch):
    """Each fallen node — its own pytest, quietly and without cache, the same interpreter."""
    runs: list = []
    monkeypatch.setattr(order.subprocess, 'run', _fake_run(runs, green=('b_test.py::test_beta',)))

    rows = order.tests_order('FAILED a_test.py::test_alpha - boom\nFAILED b_test.py::test_beta - boom\n')

    assert rows == [
        {'nodeid': 'a_test.py::test_alpha', 'alone_ok': False},
        {'nodeid': 'b_test.py::test_beta', 'alone_ok': True},
    ]
    assert [cmd[0] for cmd, _ in runs] == [sys.executable, sys.executable]
    assert runs[0][0][1:4] == ['-m', 'pytest', 'a_test.py::test_alpha']
    assert '-q' in runs[0][0] and 'no:cacheprovider' in runs[0][0]
    assert runs[0][1]['text'] is True and runs[0][1]['timeout'] == 300


def test_order_dedups_repeated_nodes_keeps_order(monkeypatch):
    """The same node from two lines — one restart; order — by first appearance."""
    runs: list = []
    monkeypatch.setattr(order.subprocess, 'run', _fake_run(runs, green=()))

    rows = order.tests_order('FAILED x_test.py::test_second\nFAILED y_test.py::test_first\n'
                       'FAILED x_test.py::test_second\n')

    assert [r['nodeid'] for r in rows] == ['x_test.py::test_second', 'y_test.py::test_first']
    assert len(runs) == 2


def test_order_passes_extra_marks(monkeypatch):
    """Additional arguments (e.g. `-m chat`) reach the isolated launch."""
    runs: list = []
    monkeypatch.setattr(order.subprocess, 'run', _fake_run(runs, green=()))

    order.tests_order('FAILED a_test.py::test_one\n', extra=('-m', 'chat'))

    cmd = runs[0][0]
    assert cmd[cmd.index('no:cacheprovider') + 1:] == ['-m', 'chat']


# ————— report in words —————


def test_format_puts_blame_first_and_victims_second():
    """First the change culprits, then the order victims — do not mix the lists."""
    text = order.tests_order_format([
        {'nodeid': 'b_test.py::test_victim', 'alone_ok': True},
        {'nodeid': 'a_test.py::test_blame', 'alone_ok': False},
    ])

    assert 'fail alone too' in text
    assert text.index('a_test.py::test_blame') < text.index('green alone') < text.index('b_test.py::test_victim')


def test_format_says_edit_is_clean_when_alone_green():
    """All green alone — the change is clean, and that is the first report line."""
    text = order.tests_order_format([{'nodeid': 'x::t', 'alone_ok': True}])

    assert text.splitlines()[0] == 'no solo failures, the change is clean'
    assert 'green alone' in text and '   x::t' in text


def test_format_says_no_order_victims_when_all_blamed():
    """All fall alone too — no order victims, no second list."""
    text = order.tests_order_format([{'nodeid': 'x::t', 'alone_ok': False}])

    assert 'fail alone too' in text
    assert 'no order victims' in text
    assert '   x::t' in text


def test_format_empty_rows_says_both_nothing():
    """Neither culprits nor victims — both truthful lines in place."""
    text = order.tests_order_format([])

    assert 'no solo failures' in text
    assert 'no order victims' in text


# ————— helpers —————


def _fake_run(runs, green):
    """subprocess.run call recording: only nodes from `green` are green."""
    def run(cmd, **kwargs):
        runs.append((cmd, kwargs))
        return types.SimpleNamespace(returncode=0 if cmd[3] in green else 1)

    return run
