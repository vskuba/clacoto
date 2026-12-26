"""Tests for the `release_rule_entry_points` release rule: a good case and a breaking case.

Search: release_rule_entry_points tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import pytest



def test_entry_points_exist_good(tmp_path):
    """An entry point that leads to a module, or to a name in it, is fine."""
    root = _make_repo(tmp_path)
    _write(root / 'src' / 'my_pkg' / '__init__.py', 'def thing():\n    return 1\n')
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.entry-points."demo.group"]\nthing = "my_pkg:thing"\nbare = "my_pkg"\n')
    _assert_ok(deploy_lint(str(root)))

@pytest.mark.parametrize('case', ['missing_module', 'missing_name', 'bad_shape'])
def test_entry_points_exist_breaks(tmp_path, case):
    """A missing module, a missing name, or a bad `module:name` shape stops."""
    root = _make_repo(tmp_path)
    _write(root / 'src' / 'my_pkg' / '__init__.py', 'def thing():\n    return 1\n')
    if case == 'missing_module':
        entry = 'thing = "no_such_module:thing"'
    elif case == 'missing_name':
        entry = 'thing = "my_pkg:other"'
    else:
        entry = 'thing = "my_pkg:"'
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.entry-points."demo.group"]\n' + entry + '\n')
    _assert_stop(deploy_lint(str(root)), 'entry_points_exist')

def test_entry_points_exist_finds_modules_through_setuptools_package_dir(tmp_path):
    """A package whose modules live under the pyproject package-dir folder is found."""
    root = _make_repo(tmp_path)
    _write(root / 'scripts' / 'my_pkg' / '__init__.py', 'def thing():\n    return 1\n')
    _write(root / 'scripts' / 'top_mod.py', 'value = 1\n')
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.entry-points."demo.group"]\n'
           'thing = "my_pkg:thing"\ntop = "top_mod:value"\n'
           '\n[tool.setuptools]\npackage-dir = { "" = "scripts" }\n'
           'packages = ["my_pkg"]\npy-modules = ["top_mod"]\n')
    _assert_ok(deploy_lint(str(root)))

def test_entry_points_exist_finds_modules_through_setuptools_find_where(tmp_path):
    """A package under the pyproject packages.find.where folder is found."""
    root = _make_repo(tmp_path)
    _write(root / 'lib' / 'my_pkg' / '__init__.py', 'def thing():\n    return 1\n')
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.entry-points."demo.group"]\nthing = "my_pkg:thing"\n'
           '\n[tool.setuptools.packages.find]\nwhere = ["lib"]\n')
    _assert_ok(deploy_lint(str(root)))

def test_entry_points_exist_finds_a_mapped_package_directory(tmp_path):
    """A named package-dir mapping locates that package's module tree."""
    root = _make_repo(tmp_path)
    _write(root / 'lib' / 'my_pkg' / '__init__.py', 'def thing():\n    return 1\n')
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.entry-points."demo.group"]\nthing = "my_pkg:thing"\n'
           '\n[tool.setuptools.package-dir]\nmy_pkg = "lib/my_pkg"\n')
    _assert_ok(deploy_lint(str(root)))

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
