"""Step 2 tests: metadata, versions and tags of a plugin in a repository subfolder.
Search: place release tests, package version bump, prefixed plugin tag.
Documentation: deploy_place
"""

import json
import re
import subprocess

import pytest

from clacoto.deploy_ import deploy_meta as dm
from clacoto.deploy_ import deploy_version as dv
from clacoto.deploy_.deploy_place_test_helpers import _multi_plugin_repo
from clacoto.release_rule_ import release_rule_packages as rp


@pytest.fixture
def plugins(tmp_path):
    """A synthetic multi-plugin repository."""
    return _multi_plugin_repo(tmp_path)


def test_meta_pyprojects_finds_each_package_and_a_package_keeps_its_own(plugins):
    """Git-root metadata lists both plugins; a package root lists only its own pyproject."""
    assert dm.deploy_meta_pyprojects(plugins) == sorted([
        plugins / 'alpha' / 'pyproject.toml', plugins / 'beta' / 'pyproject.toml'])
    assert dm.deploy_meta_pyprojects(plugins / 'alpha') == [plugins / 'alpha' / 'pyproject.toml']
    assert dm.deploy_meta_project(plugins / 'alpha')[0]['name'] == 'alpha'


def test_bump_and_release_of_one_plugin_keep_the_other_untouched(plugins):
    """Bumping and releasing alpha edits alpha's declarations and tags alpha-v0.1.1 only."""
    alpha, beta = plugins / 'alpha', plugins / 'beta'
    got = dv.deploy_version_release(alpha, identity={'name': 'Rel', 'email': 'rel@example.com'})
    assert got['ok'], got['error']
    assert got['new'] == '0.1.1' and got['tag'] == 'alpha-v0.1.1'
    assert dv.deploy_version_read(alpha)['pyproject'] == '0.1.1'
    assert dv.deploy_version_read(beta)['pyproject'] == '0.1.0'
    assert _git(plugins, 'tag', '--list') == 'alpha-v0.1.1'
    assert json.loads((beta / '.claude-plugin' / 'plugin.json').read_text())['version'] == '0.1.0'


def test_tag_declared_uses_the_package_prefix(plugins):
    """A hand-declared plugin version gets its package-prefixed tag."""
    got = dv.deploy_version_tag_declared(plugins / 'alpha')
    assert got['ok'], got['error']
    assert got['tags'] == ['alpha-v0.1.0']
    assert _git(plugins, 'rev-parse', 'alpha-v0.1.0^{commit}') == _git(plugins, 'rev-parse', 'HEAD')


def test_package_tag_pattern_requires_the_plugin_prefix(plugins):
    """The package rule requires alpha-v for a subfolder package and names alpha."""
    rows = rp._lint_packages(plugins / 'alpha')
    assert rows[0][1] == 'alpha'
    assert re.fullmatch(rows[0][3], 'alpha-v0.1.0')
    assert not re.fullmatch(rows[0][3], 'v0.1.0')


def _git(repo, *args):
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()
