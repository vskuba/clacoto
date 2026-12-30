"""Tests for `deploy_ship_release`: release lists, discovery, package rows and ranges."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
import pytest
import clacoto.deploy_.deploy_ship as ds
import clacoto.pipeline_.pipeline_switch as psw
import clacoto.deploy_.deploy_ship_release as dl
import clacoto.deploy_.deploy_ship_pins as dp
from claude_plugin import claude_plugin_venv
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord
from clacoto.deploy_.deploy_ship_test_helpers import *  # noqa: F401,F403

def test_release_list_carries_package_version_commit_status_and_journal(tmp_path):
    """A release writes releases/<version@digest>.json with the package rows and transitions."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    claude = tmp_path / 'claude'
    res = ds.deploy_ship(repo, ['feature'], push=True,
                         worktree_root=tmp_path / 'base', claude_home=claude)

    assert res['ok'], res['error']
    data = Path(res['data_dir'])
    files = sorted((data / 'releases').glob('*.json'))
    assert len(files) == 1
    payload = json.loads(files[0].read_text(encoding='utf-8'))
    assert payload['stamp'].startswith(payload['packages'][0]['version'] + '@')
    assert len(payload['stamp'].split('@', 1)[1]) == 64
    assert files[0].name == f'{payload["stamp"]}.json'
    assert payload['packages'][0]['name'] == 'clacoto'
    assert payload['packages'][0]['version'] == '0.1.1'
    assert payload['packages'][0]['commit'] == res['head']
    assert payload['packages'][0]['source']
    assert len(payload['packages'][0]['commit']) == 40
    assert payload['result'] == 'live'
    states = [one['result'] for one in payload['journal']]
    assert states.index('built') < states.index('checked') < states.index('live')
    assert payload['journal'][-1]['result'] == 'live'
    assert isinstance(payload['locked'], dict)

def test_range_that_excludes_a_listed_version_stops_before_the_build(tmp_path, monkeypatch):
    """A dependency floor outside the list marks the release failed and calls no builder."""
    repo, _remote = _make_repo(tmp_path)
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "ext"\nversion = "0.1.0"\n'
        'dependencies = ["clacoto>=9.0.0"]\n', encoding='utf-8')
    _commit(repo, 'pyproject.toml', (repo / 'pyproject.toml').read_text(encoding='utf-8'),
            'extension floor')
    _feature(repo)
    claude = tmp_path / 'claude'
    _registry(claude, 'clacoto@clacoto', 'a' * 40, '0.1.0')
    calls = []
    old_build = dl.claude_plugin_venv_release_build

    def watched_build(data, payload, timeout=None):
        calls.append(payload['stamp'])
        return old_build(data, payload, timeout=timeout)

    monkeypatch.setattr(dl, 'claude_plugin_venv_release_build', watched_build)
    res = ds.deploy_ship(repo, ['feature'], push=True,
                         worktree_root=tmp_path / 'base', claude_home=claude)

    assert not res['ok']
    row = _row(res, 'release_list')
    assert row['result'] == 'failed' and row['reason'] == 'range_excluded'
    assert 'clacoto' in res['error'] and '9.0.0' in res['error']
    assert 'release clacoto first' in res['error']
    assert calls == []
    assert not any(one['step'] == 'build' for one in res['steps'])
    data = Path(res['data_dir'])
    files = list((data / 'releases').glob('*.json'))
    assert len(files) == 1
    payload = json.loads(files[0].read_text(encoding='utf-8'))
    assert payload['result'] == 'failed' and 'range excludes' in payload['reason']
    assert not (data / 'venvs' / 'current').exists()

def test_update_mode_skips_landing_and_push_and_uses_the_local_release_head(tmp_path, monkeypatch):
    """--update runs steps 3–7 only: no integrate, no push, and the new list names the new commit."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)

    assert first['ok'], first['error']
    assert _row(first, 'integrate')['reason'] == 'update'
    assert _row(first, 'push')['reason'] == 'update'
    old_remote = _git(repo, 'rev-parse', 'master')
    path = repo / 'pyproject.toml'
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', path.read_text(encoding='utf-8'), 'new package version')
    _git(repo, 'push', '-q', 'origin', 'master')
    head = _git(repo, 'rev-parse', 'master')

    def forbidden(*args, **kwargs):
        raise AssertionError('update mode must not land')

    monkeypatch.setattr(ds, 'deploy_integrate', forbidden)
    again = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)

    assert again['ok'], again['error']
    assert _row(again, 'integrate')['result'] == 'skipped'
    assert _row(again, 'push')['result'] == 'skipped'
    assert _git(repo, 'rev-parse', 'master') == head
    assert _git(repo, 'rev-parse', 'origin/master') == head
    assert old_remote != head
    data = Path(again['data_dir'])
    latest = json.loads(sorted((data / 'releases').glob('*.json'))[-1].read_text(encoding='utf-8'))
    assert latest['packages'][0]['version'] == '0.2.0'
    assert latest['packages'][0]['commit'] == head
    assert latest['result'] == 'live'

def test_update_without_a_repository_reads_the_installed_plugin_rows(tmp_path):
    """A packages-only machine updates from the registry: no repo, no publish, new list live."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    old = _git(repo, 'rev-parse', 'master')
    _registry(claude, 'clacoto@clacoto', 'b' * 40, '0.2.0')
    again = ds.deploy_ship('', update=True, data_dir=first['data_dir'],
                           worktree_root=tmp_path / 'base', claude_home=claude)

    assert again['ok'], again['error']
    assert _row(again, 'release_list')['result'] == 'ok'
    assert _row(again, 'publish')['reason'] == 'no_repo'
    data = Path(first['data_dir'])
    latest = sorted((data / 'releases').glob('*.json'))[-1]
    payload = json.loads(latest.read_text(encoding='utf-8'))
    assert payload['result'] == 'live'
    assert payload['packages'][0]['version'] == '0.2.0'
    assert payload['packages'][0]['commit'] == 'b' * 40
    assert old != 'b' * 40

def test_a_plugin_of_a_shared_repository_is_installed_from_its_folder(tmp_path):
    """The installed copy holds the package alone: its marketplace names the folder in the repository."""
    claude, clone = tmp_path / 'claude', tmp_path / 'clone'
    listed = [{'name': 'acme-one', 'source': './acme-one'}, {'name': 'acme-two', 'source': './packs/acme-two'}]
    (clone / '.claude-plugin').mkdir(parents=True)
    (clone / '.claude-plugin' / 'marketplace.json').write_text(json.dumps({'plugins': listed}), encoding='utf-8')
    plugins = {}
    for name in ('acme-one', 'acme-two', 'acme-three'):
        copy = claude / 'plugins' / 'cache' / 'acme' / name / '0.1.0'
        copy.mkdir(parents=True)
        (copy / 'pyproject.toml').write_text(f'[project]\nname = "{name}"\nversion = "0.1.0"\n', encoding='utf-8')
        plugins[f'{name}@acme'] = [{'installPath': str(copy), 'version': '0.1.0', 'gitCommitSha': 'a' * 40}]
    (claude / 'plugins' / 'installed_plugins.json').write_text(json.dumps({'plugins': plugins}), encoding='utf-8')
    (claude / 'plugins' / 'known_marketplaces.json').write_text(json.dumps({'acme': {
        'source': {'source': 'github', 'repo': 'acme/plugins'}, 'installLocation': str(clone)}}), encoding='utf-8')
    rows = {row['name']: (row['source'], row.get('subdirectory', '')) for row in dl._ship_installed_rows(claude)}
    source = 'https://github.com/acme/plugins'
    assert rows == {'acme-one': (source, 'acme-one'), 'acme-two': (source, 'packs/acme-two'), 'acme-three': (source, '')}


def test_release_reads_its_base_after_taking_the_lock(tmp_path, monkeypatch):
    """A release that finishes before our lock must be in our base, not silently reverted."""
    repo, _remote = _make_repo(tmp_path, name='core')
    other, _other_remote = _make_repo(tmp_path, name='other')
    claude = tmp_path / 'claude'
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']

    other_pyproject = other / 'pyproject.toml'
    other_pyproject.write_text(
        other_pyproject.read_text(encoding='utf-8').replace('name = "clacoto"', 'name = "other"'),
        encoding='utf-8')
    _commit(other, 'pyproject.toml', other_pyproject.read_text(encoding='utf-8'), 'other package')
    _git(other, 'push', '-q', 'origin', 'master')
    second = ds.deploy_ship(other, update=True, worktree_root=tmp_path / 'other-base',
                            claude_home=claude)
    assert second['ok'], second['error']

    core_pyproject = repo / 'pyproject.toml'
    _bump_core_version(repo, '0.1.0', '0.1.1')
    _commit(repo, 'pyproject.toml', core_pyproject.read_text(encoding='utf-8'), 'core bump')
    _git(repo, 'push', '-q', 'origin', 'master')

    _bump_core_version(other, '0.1.0', '0.2.0')
    _commit(other, 'pyproject.toml', other_pyproject.read_text(encoding='utf-8'), 'other bump')
    _git(other, 'push', '-q', 'origin', 'master')

    original = psw._ship_release_lock_acquire
    fired = [False]

    def racing_acquire(data_dir, main, res):
        if not fired[0]:
            fired[0] = True
            got = ds.deploy_ship(other, update=True,
                                 worktree_root=tmp_path / 'race-base',
                                 claude_home=claude)
            assert got['ok'], got['error']
        return original(data_dir, main, res)

    monkeypatch.setattr(psw, '_ship_release_lock_acquire', racing_acquire)
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert res['ok'], res['error']
    rows = {one['name']: one for one in res['release']['packages']}
    assert rows['other']['version'] == '0.2.0'

def test_a_release_takes_the_library_pin_of_the_released_repository_not_of_its_installed_copy(tmp_path):
    """The installed copy still pins the old kit: the list must carry the pin of the new commit."""
    old, new = '1' * 40, '2' * 40

    def pin(folder, rev, version):
        text = (folder / 'pyproject.toml').read_text(encoding='utf-8').split('\n[tool.uv.sources]')[0]
        (folder / 'pyproject.toml').write_text(
            text + '\n[tool.uv.sources]\n'
            f'ui-kit = {{ git = "https://example.com/ui-kit.git", rev = "{rev}" }}\n'
            f'clacoto = {{ git = "https://example.com/core.git", rev = "{rev}" }}\n', encoding='utf-8')
        (folder / 'uv.lock').write_text(
            f'version = 1\n\n[[package]]\nname = "ui-kit"\nversion = "{version}"\n'
            f'source = {{ git = "https://example.com/ui-kit.git?rev={rev}" }}\n', encoding='utf-8')

    core, _remote = _make_release_repo(tmp_path)
    extension, _extension_remote, _old_head = _make_release_package(
        tmp_path / 'ext', 'ext', '1.0.0', pinned='shared==1.0\n')
    pin(extension, old, '0.1.23')
    _git(extension, 'add', '-A')
    _git(extension, 'commit', '-qm', 'old kit')
    installed = tmp_path / 'installed'
    shutil.copytree(extension, installed)
    pin(extension, new, '0.1.30')
    _git(extension, 'commit', '-qam', 'new kit')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', _git(installed, 'rev-parse', 'HEAD'), '1.0.0', installed)
    _add_registry_entry(claude, 'clacoto@clacoto', _git(core, 'rev-parse', 'HEAD'), '1.0.0', core)
    prepared = ds._ship_release_prepare(
        tmp_path / 'data', extension, _git(extension, 'rev-parse', 'HEAD'), claude, update=True)

    names = {one['name']: one for one in prepared['merged']}
    assert (names['ui-kit']['version'], names['ui-kit']['commit']) == ('0.1.30', new)
    assert names['ext']['commit'] == _git(extension, 'rev-parse', 'HEAD')
    assert names['clacoto']['commit'] == _git(core, 'rev-parse', 'HEAD')    # a plugin: its own release


def test_release_list_discovers_disabled_extensions_and_git_library(tmp_path):
    """Every installed Python extension counts, even disabled, and its git library is listed."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, extension_remote, _old_head = _make_release_package(
        tmp_path / 'ext', 'ext', '1.0.0', pinned='shared==1.0\n')
    library_rev = '1' * 40
    pyproject = extension / 'pyproject.toml'
    pyproject.write_text(
        pyproject.read_text(encoding='utf-8') +
        '\n[tool.uv.sources]\n'
        f'ui-kit = {{ git = "https://example.com/ui-kit.git", rev = "{library_rev}" }}\n',
        encoding='utf-8')
    (extension / 'uv.lock').write_text(
        'version = 1\n\n[[package]]\nname = "ui-kit"\nversion = "0.1.23"\n'
        f'source = {{ git = "https://example.com/ui-kit.git?rev={library_rev}" }}\n',
        encoding='utf-8')
    _git(extension, 'add', '-A')
    _git(extension, 'commit', '-qm', 'git library pin')
    _git(extension, 'push', '-q', 'origin', 'master')
    head = _git(extension, 'rev-parse', 'HEAD')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', head, '1.0.0', extension, enabled=False)
    data = tmp_path / 'data'
    prepared = ds._ship_release_prepare(
        data, repo, _git(repo, 'rev-parse', 'master'), claude, update=True)

    names = {one['name']: one for one in prepared['merged']}
    assert {'clacoto', 'ext', 'ui-kit'} <= set(names)
    assert names['ext']['source'] == str(extension_remote)
    assert names['ui-kit']['source'] == 'https://example.com/ui-kit.git'
    assert names['ui-kit']['commit'] == library_rev
    assert names['ui-kit']['version'] == '0.1.23'
    assert names['ext']['plugin_copy'] is True
    assert names['ui-kit']['plugin_copy'] is False
    assert prepared['locked'] == {'shared': '1.0'}



# ——— release-list attacks: the lock, the data folder, the merged rows ———

def test_release_lock_survives_a_deleted_lock_file(tmp_path):
    """The lock lives on the data directory: deleting `ship.lock` keeps the first holder."""
    handle, _path = dl._ship_release_lock_acquire(tmp_path / 'd', 'x', {})
    assert handle
    (tmp_path / 'd' / 'ship.lock').unlink()
    handle2, _ = dl._ship_release_lock_acquire(tmp_path / 'd', 'y', {})
    assert handle2 is None, 'two releases hold the lock'
    dl._ship_lock_release(handle)


def test_data_dir_ignores_a_foreign_plugin_folder(tmp_path, monkeypatch):
    """`CLAUDE_PLUGIN_DATA` of another plugin does not move the release into it."""
    claude = tmp_path / 'claude'
    (claude / 'plugins' / 'data' / 'clacoto-clacoto').mkdir(parents=True)
    other = claude / 'plugins' / 'data' / 'other-market'
    other.mkdir()
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(other))
    assert dl._ship_data_dir('', claude).name == 'clacoto-clacoto', \
        'release goes into the folder of another plugin'


def test_data_dir_prefers_the_core_folder_over_the_alphabet(tmp_path):
    """`clacoto-clacoto` beats `clacoto-backup` even though the alphabet sorts it last."""
    claude = tmp_path / 'claude'
    for name in ('clacoto-clacoto', 'clacoto-backup'):
        (claude / 'plugins' / 'data' / name).mkdir(parents=True)
    assert dl._ship_data_dir('', claude).name == 'clacoto-clacoto', \
        'a folder earlier in the alphabet wins'


def test_installed_copy_newer_than_the_list_wins(tmp_path):
    """An installed copy newer than the list is not silently replaced by the older list row."""
    got = _attack_rows(tmp_path, [_attack_package('ext', '1.0.0', 'a' * 40)],
                       [('ext', '1.1.0', 'b' * 40)])
    versions = [one['version'] for one in got['merged'] if one['name'] == 'ext']
    assert versions == ['1.1.0'], f'silent downgrade: installed copy 1.1.0, environment gets {versions}'


def test_removed_plugin_leaves_the_list(tmp_path):
    """A plugin row without a registry entry is named and leaves the list."""
    got = _attack_rows(tmp_path, [_attack_package('gone', '1.0.0', 'a' * 40)], [])
    assert 'gone' not in [one['name'] for one in got['merged']], 'a removed plugin is installed for ever'
    assert 'gone' in got['dropped']


def test_two_spellings_of_one_package_are_one_row():
    """`my_ext` and `my-ext` are one package: the merge keys by the normalised name."""
    got = dl._ship_release_merge([_attack_package('my_ext', '1.0.0', 'a' * 40)],
                                 [_attack_package('my-ext', '1.1.0', 'b' * 40)])
    assert len(got) == 1, 'one package twice in the list'
    assert got[0]['version'] == '1.1.0'


# ——— second attack round ———

def test_release_lock_can_be_taken_again_after_release(tmp_path):
    """Releasing the lock frees the directory; the next acquire holds it alone."""
    handle, _path = dl._ship_release_lock_acquire(tmp_path / 'd', 'x', {})
    assert handle
    assert dl._ship_release_lock_still(handle, tmp_path / 'd' / 'ship.lock') == ''
    dl._ship_lock_release(handle)
    handle2, _ = dl._ship_release_lock_acquire(tmp_path / 'd', 'y', {})
    assert handle2, 'the lock was not freed'
    dl._ship_lock_release(handle2)


def test_data_dir_follows_the_registry_marketplace(tmp_path, monkeypatch):
    """The registry key `clacoto@other-market` names folder `clacoto-other-market`."""
    claude = tmp_path / 'claude'
    (claude / 'plugins' / 'data' / 'clacoto-other-market').mkdir(parents=True)
    (claude / 'plugins' / 'data' / 'clacoto-clacoto').mkdir(parents=True)
    _add_registry_entry(claude, 'clacoto@other-market', 'a' * 40, '0.1.0', tmp_path / 'install')
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(claude / 'plugins' / 'data' / 'clacoto-clacoto'))
    assert dl._ship_data_dir('', claude).name == 'clacoto-other-market'
    assert 'clacoto-other-market' in dl._ship_data_dir_mismatch('', claude)
    monkeypatch.delenv('CLAUDE_PLUGIN_DATA')
    assert dl._ship_data_dir('', claude).name == 'clacoto-other-market'


def _attack_rows(tmp_path, base_packages, installed):
    """A current release list plus registry rows, for the merged-list attacks."""
    data = tmp_path / 'd'
    (data / 'releases').mkdir(parents=True)
    (data / 'venvs' / 's').mkdir(parents=True)
    (data / 'venvs' / 'current').symlink_to('s')
    (data / 'releases' / 's.json').write_text(json.dumps(
        {'stamp': 's', 'result': 'live', 'packages': base_packages, 'locked': {}}))
    repo, _remote = _make_repo(tmp_path)
    for name, version, commit in installed:
        root = tmp_path / name
        root.mkdir()
        _git(root, 'init', '-q')
        _add_registry_entry(tmp_path / 'claude', f'{name}@{name}', commit, version, root)
    return dl._ship_release_prepare(data, repo, _git(repo, 'rev-parse', 'HEAD'),
                                    tmp_path / 'claude', True)


def _attack_package(name, version, commit):
    return {'name': name, 'version': version, 'commit': commit,
            'source': 'https://example.com/' + name}
