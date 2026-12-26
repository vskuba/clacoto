"""Tests for the `release_rule_holders` release rule: a good case and a breaking case.

Search: release_rule_holders tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *




def test_rule_holders_exist_breaks(tmp_path):
    """Missing ids/holders, bad holders, duplicate ids and unnamed lint rules all stop."""
    cases = [
        ('missing id', ['| | rule | deploy_lint:version_agrees |'], 'no id'),
        ('missing holder', ['| r0 | rule | |'], 'no holder'),
        ('missing by-hand reason', ['| r0 | rule | by hand: |'], 'no reason'),
        ('unknown lint', ['| r0 | rule | deploy_lint:not_a_rule |'], 'not a deploy_lint rule'),
        ('unknown step', ['| r0 | rule | deploy_ship:not_a_step |'], 'not a deploy_ship step'),
        ('missing test file', ['| r0 | rule | tests/nope_test.py::test_x |'],
         'does not exist'),
        ('missing test name', ['| r0 | rule | tests/sample_test.py::test_nope |'],
         'no top-level test'),
        ('duplicate id', ['| r0 | one | deploy_lint:version_agrees |',
                          '| r0 | two | deploy_lint:version_agrees |'], 'already used'),
    ]
    for index, (label, extra, expected) in enumerate(cases):
        root = _make_repo(tmp_path / f'case{index}')
        rows = _holder_rows()
        if label == 'duplicate id':
            rows = [rows[0]] + [rows[0]] + rows[1:]
        else:
            rows = extra + rows[1:]
        _write(root / 'docs' / 'rule' / 'deploy.md', _holder_table(rows))
        if 'test file' in label or 'test name' in label:
            _write(root / 'tests' / 'sample_test.py', 'def test_nope_placeholder():\n    pass\n')
        res = deploy_lint(str(root))
        _assert_stop(res, 'rule_holders_exist')
        row = _rule(res, 'rule_holders_exist')
        assert any(expected in one['fact'] for one in row['findings']), (label, row)

    root = _make_repo(tmp_path / 'orphan')
    rows = _holder_rows(skip=('version_agrees',))
    _write(root / 'docs' / 'rule' / 'deploy.md', _holder_table(rows))
    res = deploy_lint(str(root))
    _assert_stop(res, 'rule_holders_exist')
    assert any('version_agrees' in one['fact'] and 'no rule holder' in one['fact']
               for one in _rule(res, 'rule_holders_exist')['findings'])

def test_rule_holders_exist_good_with_test_and_by_hand(tmp_path):
    """A page with all lint rules, a real test holder and a by-hand reason is green."""
    root = _make_repo(tmp_path)
    _write(root / 'tests' / 'sample_test.py', 'def test_ok():\n    pass\n')
    rows = _holder_rows() + [
        '| test-row | a test-held rule | tests/sample_test.py::test_ok |',
        '| hand-row | a hand-held rule | by hand: a person reads this |',
    ]
    _write(root / 'docs' / 'rule' / 'deploy.md', _holder_table(rows))
    res = deploy_lint(str(root))
    _assert_ok(res)

def test_rule_holders_exist_skips_without_rule_pages(tmp_path):
    """A repository without deploy rule pages is not checked by the holder rule."""
    root = _make_repo(tmp_path)
    res = deploy_lint(str(root))
    _assert_ok(res)

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
