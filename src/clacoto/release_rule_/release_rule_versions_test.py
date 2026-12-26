"""Tests for the `release_rule_versions` release rule: a good case and a breaking case.

Search: release_rule_versions tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import json
import pytest



def test_version_agrees_good(tmp_path):
    """Checks version agrees good."""
    _assert_ok(deploy_lint(str(_make_repo(tmp_path))))

@pytest.mark.parametrize('relative,text', [
    ('pyproject.toml', None),
    ('.claude-plugin/plugin.json', json.dumps({'name': 'clacoto', 'version': '9.9.9'})),
    ('src/clacoto/clacoto/clacoto_extensions.py', "CLACOTO_BASE_VERSION = '9.9.9'\n"),
    ('clacoto-tools/pyproject.toml',
     '[project]\nname = "clacoto-tools"\nversion = "9.9.9"\n'),
    ('clacoto-tools/clacoto_tools/__init__.py', '__version__ = "9.9.9"\n'),
    ('src/clacoto/__init__.py', '__version__ = "9.9.9"\n'),
    ('src/clacoto/docs_/about/clacoto_tools.json', json.dumps({'version': '9.9.9'})),
])
def test_version_agrees_breaks_on_a_differing_place(tmp_path, relative, text):
    """Checks version agrees breaks on a differing place."""
    root = _make_repo(tmp_path)
    if relative == 'pyproject.toml':
        path = root / relative
        path.write_text(path.read_text(encoding='utf-8').replace('0.1.0', '9.9.9'),
                        encoding='utf-8')
    else:
        _write(root / relative, text)
    res = deploy_lint(str(root))
    _assert_stop(res, 'version_agrees')

def test_version_agrees_treats_pep440_equivalent_versions_as_one(tmp_path):
    """1.0 and 1.0.0 are the same version, even when written differently."""
    root = _make_repo(tmp_path, core='1.0')
    _write(root / '.claude-plugin' / 'plugin.json',
           json.dumps({'name': 'clacoto', 'version': '1.0.0'}))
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
