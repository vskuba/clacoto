"""Step 3 tests: plugin identity, marketplace source, staleness and release tag discovery.
Search: place plugin tests, marketplace source subdirectory, installed plugin staleness.
Documentation: deploy_place
"""

import json
import os
import subprocess

import pytest

from clacoto.deploy_ import deploy_plugin as dp
from clacoto.deploy_ import deploy_ship as ship
from clacoto.deploy_.deploy_place_test_helpers import _multi_plugin_repo

_IDENTITY = {'GIT_AUTHOR_NAME': 'Test Author', 'GIT_AUTHOR_EMAIL': 'author@example.com',
             'GIT_COMMITTER_NAME': 'Test Author', 'GIT_COMMITTER_EMAIL': 'author@example.com'}


@pytest.fixture
def plugins(tmp_path):
    """A synthetic multi-plugin repository."""
    return _multi_plugin_repo(tmp_path)


def test_identity_reads_the_git_root_marketplace_and_plugin_subfolder(plugins):
    """The plugin key uses the package name and the root marketplace name."""
    alpha = dp.deploy_plugin_identity(plugins / 'alpha')
    assert alpha['plugin'] == 'alpha'
    assert alpha['marketplace'] == 'plugins-market'
    assert alpha['key'] == 'alpha@plugins-market'
    assert alpha['version'] == '0.1.0'


def test_manifest_check_accepts_the_marketplace_source_of_the_subfolder(plugins):
    """The marketplace entry source must point at the plugin's own subdirectory."""
    assert not [one for one in dp.deploy_plugin_manifest_check(plugins / 'alpha')
                if one['level'] == 'stop']
    path = plugins / '.claude-plugin' / 'marketplace.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    for entry in data['plugins']:
        if entry['name'] == 'alpha':
            entry['source'] = './beta'
    path.write_text(json.dumps(data), encoding='utf-8')
    found = dp.deploy_plugin_manifest_check(plugins / 'alpha')
    assert any(one['level'] == 'stop' and './alpha' in one['what'] for one in found)


def test_installed_plugin_is_not_stale_after_another_plugins_commit(plugins):
    """A later beta commit does not make an alpha install stale."""
    alpha = plugins / 'alpha'
    (alpha / 'src' / 'alpha.py').write_text('VALUE = "alpha2"\n', encoding='utf-8')
    _commit(plugins, 'alpha change')
    alpha_commit = _git(plugins, 'rev-parse', 'HEAD')
    (plugins / 'beta' / 'src' / 'beta.py').write_text('VALUE = "beta2"\n', encoding='utf-8')
    _commit(plugins, 'beta change')
    assert _git(plugins, 'rev-parse', 'HEAD') != alpha_commit
    home = plugins.parent / 'home'
    _write_registry(home, 'alpha@plugins-market', str(alpha), alpha_commit)
    assert dp.deploy_plugin_installed_stale(alpha, claude_home=home) == []
    initial = _git(plugins, 'rev-list', '--max-parents=0', 'HEAD')
    _write_registry(home, 'alpha@plugins-market', str(alpha), initial)
    assert any(one['level'] == 'look' for one in dp.deploy_plugin_installed_stale(
        alpha, claude_home=home))


def test_ship_tag_discovery_uses_the_plugin_prefix(plugins):
    """Alpha's release tag is discovered while beta's tag on the same commit is not."""
    _git(plugins, 'tag', 'alpha-v0.1.1')
    _git(plugins, 'tag', 'beta-v0.1.1')
    _git(plugins, 'tag', 'v0.1.1')
    assert ship._ship_local_release_tags(plugins / 'alpha', 'HEAD') == ['alpha-v0.1.1']
    assert ship._ship_local_release_tags(plugins / 'beta', 'HEAD') == ['beta-v0.1.1']


def _write_registry(home, key, path, commit):
    """Write the installed-plugin registry with one gitCommitSha entry."""
    target = home / 'plugins' / 'installed_plugins.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({'version': 2, 'plugins': {key: [
        {'scope': 'user', 'installPath': path, 'gitCommitSha': commit}]}}), encoding='utf-8')


def _git(repo, *args):
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _commit(repo, message):
    env = {**os.environ, **_IDENTITY}
    subprocess.run(['git', '-C', str(repo), 'add', '-A'], check=True, env=env)
    subprocess.run(['git', '-C', str(repo), 'commit', '-q', '-m', message], check=True, env=env)
