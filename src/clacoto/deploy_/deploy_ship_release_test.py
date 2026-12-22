"""Tests for `deploy_ship_release`: release lists, discovery, package rows and ranges."""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
import pytest
import clacoto.deploy_.deploy_ship as ds
import clacoto.deploy_.deploy_ship_switch as dw
import clacoto.deploy_.deploy_ship_release as dl
import clacoto.deploy_.deploy_ship_pins as dp
import clacoto.deploy_.deploy_ship_audit as da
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
    old_build = dw.claude_plugin_venv_release_build

    def watched_build(data, payload, timeout=None):
        calls.append(payload['stamp'])
        return old_build(data, payload, timeout=timeout)

    monkeypatch.setattr(dw, 'claude_plugin_venv_release_build', watched_build)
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
    path.write_text(path.read_text(encoding='utf-8').replace('0.1.0', '0.2.0'),
                    encoding='utf-8')
    _commit(repo, 'pyproject.toml', path.read_text(encoding='utf-8'), 'new package version')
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
    assert _git(repo, 'rev-parse', 'origin/master') == old_remote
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
    second = ds.deploy_ship(other, update=True, worktree_root=tmp_path / 'other-base',
                            claude_home=claude)
    assert second['ok'], second['error']

    core_pyproject = repo / 'pyproject.toml'
    core_pyproject.write_text(
        core_pyproject.read_text(encoding='utf-8').replace('0.1.0', '0.1.1'), encoding='utf-8')
    _commit(repo, 'pyproject.toml', core_pyproject.read_text(encoding='utf-8'), 'core bump')

    other_pyproject.write_text(
        other_pyproject.read_text(encoding='utf-8').replace('0.1.0', '0.2.0'), encoding='utf-8')
    _commit(other, 'pyproject.toml', other_pyproject.read_text(encoding='utf-8'), 'other bump')

    original = ds._ship_release_lock_acquire
    fired = [False]

    def racing_acquire(data_dir, main, res):
        if not fired[0]:
            fired[0] = True
            got = ds.deploy_ship(other, update=True,
                                 worktree_root=tmp_path / 'race-base',
                                 claude_home=claude)
            assert got['ok'], got['error']
        return original(data_dir, main, res)

    monkeypatch.setattr(dw, '_ship_release_lock_acquire', racing_acquire)
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)
    assert res['ok'], res['error']
    rows = {one['name']: one for one in res['release']['packages']}
    assert rows['other']['version'] == '0.2.0'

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

