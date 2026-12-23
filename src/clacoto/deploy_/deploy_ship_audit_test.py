"""Tests for `deploy_ship_audit`: read-only ship status."""
import clacoto.deploy_.deploy_ship as ds
import clacoto.deploy_.deploy_ship_pins as dp
import clacoto.deploy_.deploy_ship_audit as da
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
                             worktree_root=tmp_path / 'base-ship-scratch',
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
