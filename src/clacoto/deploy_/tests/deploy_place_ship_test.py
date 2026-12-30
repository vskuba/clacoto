"""Step 4 tests: release rows, stamp, installed plugin rows and pin addresses.
Search: place ship tests, release row subdirectory, install URL subdirectory.
Documentation: deploy_place
"""

import json

import pytest

from clacoto.deploy_ import deploy_ship_pins as pins
from clacoto.deploy_ import deploy_ship_release as dsr
from clacoto.deploy_.deploy_place_test_helpers import _multi_plugin_repo
from claude_plugin import claude_plugin_venv


@pytest.fixture
def plugins(tmp_path):
    """A synthetic multi-plugin repository."""
    return _multi_plugin_repo(tmp_path)


def test_repo_rows_mark_the_plugin_subdirectory_and_source(plugins):
    """Alpha's row names alpha, carries subdirectory alpha and points at the git root."""
    rows = dsr._ship_repo_rows(plugins / 'alpha', 'a' * 40)
    assert len(rows) == 1
    row = rows[0]
    assert row['name'] == 'alpha'
    assert row['subdirectory'] == 'alpha'
    assert row['source'] == str(plugins.resolve())
    assert row['commit'] == 'a' * 40


def test_installed_plugin_row_gets_the_marketplace_subdirectory(plugins):
    """A registry entry for a git-root install resolves the plugin's package subdirectory."""
    home = plugins.parent / 'claude'
    registry = home / 'plugins' / 'installed_plugins.json'
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({'plugins': {'alpha@plugins-market': [
        {'installPath': str(plugins), 'gitCommitSha': 'b' * 40, 'version': '0.1.0'}]}}),
        encoding='utf-8')
    rows = dsr._ship_package_rows(plugins / 'alpha', 'b' * 40, claude_home=home)
    row = {one['name']: one for one in rows}['alpha']
    assert row['subdirectory'] == 'alpha'
    assert row['plugin_copy'] is True
    assert row['source'] == str(plugins.resolve())


def test_release_prepare_stamps_a_subfolder_plugin_and_the_venv_url_has_the_fragment(plugins):
    """The release list row's subdirectory flows to the install URL as #subdirectory."""
    home = plugins.parent / 'claude'
    registry = home / 'plugins' / 'installed_plugins.json'
    registry.parent.mkdir(parents=True)
    head = 'c' * 40
    registry.write_text(json.dumps({'plugins': {'alpha@plugins-market': [
        {'installPath': str(plugins), 'gitCommitSha': head, 'version': '0.1.0'}]}}),
        encoding='utf-8')
    prepared = dsr._ship_release_prepare(
        plugins.parent / 'data', plugins / 'alpha', head, home, update=True)
    merged = {one['name']: one for one in prepared['merged']}
    assert merged['alpha']['subdirectory'] == 'alpha'
    assert prepared['stamp'].startswith('0.1.0@')
    url = claude_plugin_venv._venv_release_source_url(
        merged['alpha']['source'], merged['alpha']['commit'], merged['alpha']['subdirectory'])
    assert url.endswith('#subdirectory=alpha')
    assert '@' + head in url


def test_pins_of_a_subfolder_plugin_are_found_and_bumped(plugins, monkeypatch, tmp_path):
    """A consumer pinning alpha through #subdirectory is discovered from the package root."""
    import subprocess

    def git(repo, *args):
        done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    old = '1' * 40
    remote = 'https://example.com/plugins.git'
    git(plugins, 'remote', 'add', 'origin', remote)
    head = git(plugins, 'rev-parse', 'HEAD')
    consumer = tmp_path / 'consumer'
    consumer.mkdir()
    git(consumer, 'init', '-q', '-b', 'master')
    (consumer / 'requirements-pinned.txt').write_text(
        f'alpha @ git+{remote}@{old}#subdirectory=alpha\n', encoding='utf-8')
    git(consumer, 'add', '-A')
    git(consumer, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'pins')
    monkeypatch.setattr(pins, 'deploy_dependent_roots', lambda: [consumer])
    got = pins.deploy_ship_pins(plugins / 'alpha', worktree_root=tmp_path / 'base', dry_run=True)
    assert got['ok'], got['error']
    assert got['repo'] == 'alpha'
    assert got['rows'][0]['pins'] == [old]
    assert got['rows'][0]['branch'] == 'ship-pins-' + head[:12]
    assert got['consumers'][0]['revs'] == [old]
