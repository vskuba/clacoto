"""Tests for the `release_rule_floors` release rule: a good case and a breaking case.

Search: release_rule_floors tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *




def test_floors_cover_pins_good(tmp_path):
    """Checks floors cover pins good."""
    _assert_ok(deploy_lint(str(_make_repo(tmp_path))))

def test_floors_cover_pins_treats_equivalent_floor_and_pin_as_equal(tmp_path):
    """A 1.0 floor already covers the 1.0.0 release under PEP 440."""
    root = _make_repo(tmp_path, dependencies=['"clacoto-tools>=1.0"'])
    _assert_ok(deploy_lint(str(root)))

def test_floors_cover_pins_breaks_when_tools_floor_is_lower(tmp_path):
    """Checks floors cover pins breaks when tools floor is lower."""
    root = _make_repo(tmp_path)
    _write(root / 'requirements.txt', 'clacoto-tools>=0.9.0,<2\n')
    _assert_stop(deploy_lint(str(root)), 'floors_cover_pins')

def test_floors_cover_pins_breaks_when_core_floor_is_lower(tmp_path):
    """Checks floors cover pins breaks when core floor is lower."""
    lock = ('[[package]]\nname = "clacoto"\nversion = "0.2.0"\n'
            'source = { git = "https://example.com/core?rev=' + FULL + '#' + FULL + '" }\n'
            '[[package]]\nname = "clacoto-tools"\nversion = "1.0.0"\n'
            'source = { editable = "clacoto-tools" }\n')
    root = _make_repo(tmp_path, dependencies=['"clacoto>=0.1.0"'], uv_lock=lock)
    _assert_stop(deploy_lint(str(root)), 'floors_cover_pins')

def test_floors_cover_pins_breaks_on_a_non_numeric_floor(tmp_path):
    """Checks floors cover pins breaks on a non numeric floor."""
    root = _make_repo(tmp_path)
    _write(root / 'requirements.txt', 'clacoto-tools>=1.0.0rc1,<2\n')
    _assert_stop(deploy_lint(str(root)), 'floors_cover_pins')

def test_floors_cover_pins_breaks_when_export_pins_higher(tmp_path):
    """Checks floors cover pins breaks when the pinned export names a higher release."""
    root = _make_repo(tmp_path)
    _write(root / 'requirements-pinned.txt', 'clacoto-tools==1.1.0\n')
    _assert_stop(deploy_lint(str(root)), 'floors_cover_pins')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
