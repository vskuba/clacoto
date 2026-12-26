"""Tests for the `release_rule_core_pins` release rule: a good case and a breaking case.

Search: release_rule_core_pins tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *
import clacoto.release_rule_.release_rule_core_pins as dr

from clacoto_tools.git_.git_command import git_command_ask



def test_core_pins_agree_good(tmp_path, monkeypatch):
    """All add-ons pin the same core commit: no finding."""
    
    root = _pin_repo(tmp_path, 'self', 'a' * 40)
    monkeypatch.setattr(dr, 'deploy_dependent_roots',
                        lambda: [_pin_repo(tmp_path, 'other', 'a' * 40)])
    _assert_ok(deploy_lint(str(root)))

def test_core_pins_agree_breaks(tmp_path, monkeypatch):
    """One add-on pinning another core commit stops the set."""
    
    root = _pin_repo(tmp_path, 'self', 'a' * 40)
    monkeypatch.setattr(dr, 'deploy_dependent_roots',
                        lambda: [_pin_repo(tmp_path, 'other', 'b' * 40)])
    res = deploy_lint(str(root))
    _assert_stop(res, 'core_pins_agree')
    assert any('b' * 40 in one['fact'] for one in _rule(res, 'core_pins_agree')['findings'])

def test_core_pins_go_ahead_one_by_one(tmp_path, monkeypatch):
    """The first add-on may pin a newer core than the rest; one that fell behind stops until it catches up."""
    
    (tmp_path / 'work').mkdir()
    core = _git_repo(tmp_path / 'work')
    (core / 'src' / 'clacoto' / 'clacoto').mkdir(parents=True, exist_ok=True)
    old = git_command_ask(core, 'rev-parse', 'HEAD')
    _git(core, 'commit', '-q', '--allow-empty', '-m', 'next')
    new = git_command_ask(core, 'rev-parse', 'HEAD')
    first, second = _pin_repo(core.parent, 'first', new), _pin_repo(core.parent, 'second', old)
    past = _pin_repo(tmp_path / 'cache', 'first', old)
    for one in (first, second):
        _git(one, 'init', '-q')
    monkeypatch.setattr(dr, 'deploy_dependent_roots', lambda: [past, second])
    assert dr.release_rule_core_pins({'repo': first}) == []
    monkeypatch.setattr(dr, 'deploy_dependent_roots', lambda: [first])
    [found] = dr.release_rule_core_pins({'repo': second})
    assert new in found['fact'] and new in found['fix']
    assert [name for name, _scope, stage, _check, _wait in dl._DEPLOY_LINT_RULES
            if name == 'core_pins_agree' and stage == 'land'], 'said before the landing, not after it'

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
