"""Tests for `deploy_ship_audit`: read-only status and rule audit."""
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

def test_status_reports_landed_pushed_installed_running_and_pinned(tmp_path, monkeypatch):
    """--status is read-only and derives all five facts from git, the registry, systemd and pins."""
    base, base_remote = _make_repo(tmp_path, name='base', plugin=True)
    old = _git(base, 'rev-parse', 'master')
    _git(base, 'remote', 'add', 'github', 'https://github.com/example/base')
    _feature(base)
    consumer, _consumer_remote = _make_consumer(tmp_path, name='consumer', old=old)
    claude = tmp_path / 'claude'
    _registry(claude, 'base@base', old, '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(base))
    monkeypatch.setattr(dp, 'deploy_dependent_roots', lambda: [consumer])
    records = [_service_record('base')]
    _patch_service_discover(monkeypatch, records)
    monkeypatch.setattr(da, 'systemd_service_record_discover',
                        lambda: {'records': records, 'errors': []})
    shipped = ds.deploy_ship(base, ['feature'], push=True, pins=True,
                             worktree_root=tmp_path / 'base',
                             claude_home=claude)
    assert shipped['ok'], shipped['error']
    head = _git(base, 'rev-parse', 'master')
    assert _git(base_remote, 'rev-parse', 'master') == head

    status = ds.deploy_ship_status(base, claude_home=claude)

    assert status['ok'], status['error']
    assert status['landed']['sha'] == head and status['landed']['ahead_of_remote'] == 0
    assert status['pushed']['in_sync'] is True
    assert status['installed']['installed'] is True and status['installed']['current'] is True
    assert status['running']['units'][0]['unit'] == 'base.service'
    assert status['running']['units'][0]['state'] == 'active'
    assert status['pinned'][0]['root'] == str(consumer)
    assert status['pinned'][0]['current'] is False
    text = ds.deploy_ship_format(status)
    assert 'landed:' in text and 'pushed:' in text and 'installed:' in text
    assert 'running: base.service' in text and 'pinned: consumer' in text

def test_audit_is_read_only_and_reports_rules_with_evidence(tmp_path):
    """The § 9 audit returns met/not_met/not_checked rows and does not change the data dir."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    claude = tmp_path / 'claude'
    shipped = ds.deploy_ship(repo, ['feature'], push=True,
                             worktree_root=tmp_path / 'base', claude_home=claude)
    assert shipped['ok'], shipped['error']
    data = Path(shipped['data_dir'])
    before = sorted(str(one.relative_to(data)) for one in data.rglob('*'))

    audit = ds.deploy_ship_audit(repo, data_dir=str(data), claude_home=claude)

    after = sorted(str(one.relative_to(data)) for one in data.rglob('*'))
    assert before == after
    assert audit['runtime_environments']['count'] >= 1
    assert audit['releases']
    assert audit['lock_agrees'] in (True, False, None)
    statuses = {one['status'] for one in audit['rules']}
    assert statuses <= {'met', 'not_met', 'not_checked'}
    assert {one['rule'] for one in audit['rules']} == set(ds._ship_audit_rule_names())
    assert all('evidence' in one for one in audit['rules'])
    text = ds._ship_audit_format(audit)
    assert 'release audit' in text and 'one_runtime_environment' in text


def test_audit_before_the_first_release_list_reports_rules(tmp_path):
    """The active environment is older than release lists: the audit still gives every rule a row."""
    repo, _remote = _make_repo(tmp_path)
    data = tmp_path / 'data'
    (data / 'venvs' / '0.1.0@old').mkdir(parents=True)
    (data / 'venvs' / 'current').symlink_to('0.1.0@old')
    audit = ds.deploy_ship_audit(repo, data_dir=str(data), claude_home=tmp_path / 'claude')

    assert not audit['error']
    rules = {one['rule']: one['status'] for one in audit['rules']}
    assert set(rules) == set(ds._ship_audit_rule_names())
    assert rules['release_list_and_journal'] == 'not_met'


def test_audit_names_units_and_pinned_files_pointing_outside_venvs(tmp_path):
    """Audit names an outside environment when a unit or a pinned settings file points into it."""
    data = tmp_path / 'data'
    legacy = data / 'venv' / 'bin'
    legacy.mkdir(parents=True)
    (legacy / 'python').write_text('', encoding='utf-8')
    units = tmp_path / 'home' / '.config' / 'systemd' / 'user'
    units.mkdir(parents=True)
    (units / 'legacy.service').write_text(
        f'[Service]\nExecStart={legacy / "python"} -m service\n', encoding='utf-8')
    claude = tmp_path / 'claude'
    claude.mkdir(exist_ok=True)
    (claude / 'settings.json').write_text(json.dumps({
        'plugins': {'options': {
            'CLAUDE_PLUGIN_OPTION_PYTHON': str(legacy / 'python')}}}), encoding='utf-8')

    audit = ds.deploy_ship_audit(data_dir=str(data), claude_home=str(claude))

    assert str(legacy.parent) in audit['runtime_environments']['outside']
    refs = audit['outside_references']
    assert any(one['kind'] == 'unit' and one['path'].endswith('legacy.service')
               for one in refs)
    assert any(one['kind'] == 'pinned' and one['path'].endswith('settings.json')
               for one in refs)
    text = ds._ship_audit_format(audit)
    assert 'outside env:' in text and 'legacy.service' in text and 'settings.json' in text

