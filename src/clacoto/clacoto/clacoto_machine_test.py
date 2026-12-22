"""Checks for `clacoto_machine`: the stamp reads version+sha, the refresh runs once per version.

Search: clacoto_machine tests, machine refresh stamp tests, once per version refresh tests.
"""
import json
import time

from clacoto.clacoto import clacoto_machine as cm


def test_stamp_reads_the_manifest_version(tmp_path):
    """The version comes from plugin.json; without a git sha the stamp is the bare version."""
    root = _plugin(tmp_path, '1.2.3')
    assert cm.clacoto_machine_stamp(root) == '1.2.3'


def test_stamp_unknown_when_nothing_readable(tmp_path):
    """A directory with no manifest and no git answers '' — the caller skips silently."""
    assert cm.clacoto_machine_stamp(tmp_path / 'nope') == ''


def test_stamp_includes_the_git_sha(tmp_path, monkeypatch):
    """A git checkout adds the short sha, so a same-version reinstall reads as new."""
    root = _plugin(tmp_path, '1.2.3')

    class _Got:
        returncode = 0
        stdout = 'abcdef1234567890\n'

    monkeypatch.setattr(cm.subprocess, 'run', lambda *a, **k: _Got())
    assert cm.clacoto_machine_stamp(root) == '1.2.3@abcdef123456'


def test_stamp_uses_registry_git_commit_sha_for_a_non_git_cache(tmp_path, monkeypatch):
    """The real-machine layout: the cache is a version-named export with no .git — the commit comes
    from the registry's gitCommitSha (matched by installPath), not from git rev-parse."""
    root = _plugin(tmp_path, '0.1.1')                      # no .git inside
    sha = 'c6f964917a12f363ac2dbf696487deef3c98bd9d'
    _registry(tmp_path, monkeypatch, root, version='0.1.1', git_sha=sha)
    assert cm.clacoto_machine_stamp(root) == f'0.1.1@{sha[:12]}'


def test_stamp_two_lands_same_version_different_commit(tmp_path, monkeypatch):
    """Two lands without a version bump share one dir name — only gitCommitSha tells them apart,
    so the stamp moves and the refresh fires again (the bug: a version-only stamp never moved)."""
    root = _plugin(tmp_path, '0.1.1')
    _registry(tmp_path, monkeypatch, root, version='0.1.1', git_sha='a' * 40)
    first = cm.clacoto_machine_stamp(root)
    _registry(tmp_path, monkeypatch, root, version='0.1.1', git_sha='b' * 40)
    second = cm.clacoto_machine_stamp(root)
    assert first == '0.1.1@' + 'a' * 12
    assert second == '0.1.1@' + 'b' * 12
    assert first != second


def test_stamp_registry_version_sha_is_not_the_commit(tmp_path, monkeypatch):
    """An unversioned plugin's registry `version` is a short sha — the stamp must use the manifest
    version and the full gitCommitSha, never the registry version field as the commit."""
    root = _plugin(tmp_path, '0.1.0')
    full = '138a683358e82aa67ff487356ebaaae9119e88bb'
    _registry(tmp_path, monkeypatch, root, version='138a683358e8', git_sha=full)
    assert cm.clacoto_machine_stamp(root) == f'0.1.0@{full[:12]}'


def test_refresh_runs_once_then_current(tmp_path):
    """The first call refreshes and claims the stamp; the next sees it current and does nothing."""
    root = _plugin(tmp_path)
    stamp = tmp_path / 'data' / 'machine.json'
    calls = []
    first = cm.clacoto_machine_refresh(root, stamp, refresh=lambda: calls.append(1), name='ext')
    assert first['action'] == 'refreshed' and first['ok']
    assert calls == [1]
    second = cm.clacoto_machine_refresh(root, stamp, refresh=lambda: calls.append(2), name='ext')
    assert second['action'] == 'current'
    assert calls == [1]                                   # not run again for the same version


def test_refresh_new_version_runs_again(tmp_path):
    """A moved version refreshes again — the stamp is per version, not per machine."""
    root = _plugin(tmp_path, '0.1.0')
    stamp = tmp_path / 'data' / 'machine.json'
    calls = []
    cm.clacoto_machine_refresh(root, stamp, refresh=lambda: calls.append(1))
    (root / '.claude-plugin' / 'plugin.json').write_text(json.dumps({'version': '0.2.0'}),
                                                         encoding='utf-8')
    again = cm.clacoto_machine_refresh(root, stamp, refresh=lambda: calls.append(2))
    assert again['action'] == 'refreshed'
    assert calls == [1, 2]


def test_refresh_from_an_older_open_session_leaves_the_newer_version(tmp_path, monkeypatch):
    """A session still running the old plugin copy must not put the old code back."""
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'config'))
    stamp = tmp_path / 'data' / 'machine.json'
    calls = []
    cm.clacoto_machine_refresh(_plugin(tmp_path / 'new', '0.1.10'), stamp, refresh=lambda: calls.append('new'))
    old = cm.clacoto_machine_refresh(_plugin(tmp_path / 'old', '0.1.9'), stamp,
                                     refresh=lambda: calls.append('old'))
    assert old['action'] == 'superseded'
    assert calls == ['new']
    assert json.loads(stamp.read_text())['stamp'] == '0.1.10'


def test_refresh_after_a_deliberate_rollback_runs(tmp_path, monkeypatch):
    """When the install registry points at the older copy, the refresh follows it."""
    stamp = tmp_path / 'data' / 'machine.json'
    calls = []
    cm.clacoto_machine_refresh(_plugin(tmp_path / 'new', '0.1.10'), stamp, refresh=lambda: calls.append('new'))
    old = _plugin(tmp_path / 'old', '0.1.9')
    _registry(tmp_path, monkeypatch, old, version='0.1.9', git_sha='a' * 40)
    assert cm.clacoto_machine_refresh(old, stamp, refresh=lambda: calls.append('old'))['action'] == 'refreshed'
    assert calls == ['new', 'old']


def test_refresh_failure_is_recorded_not_raised_and_not_retried(tmp_path):
    """A raising refresh is one failed report; the stamp is claimed so it is not retried."""
    root = _plugin(tmp_path)
    stamp = tmp_path / 'data' / 'machine.json'

    def _boom():
        raise RuntimeError('nope')

    first = cm.clacoto_machine_refresh(root, stamp, refresh=_boom, name='ext')
    assert first['action'] == 'failed' and 'nope' in first['error']
    assert 'ext' in first['line'] and '\n' not in first['line']
    stored = json.loads(stamp.read_text(encoding='utf-8'))
    assert stored['ok'] is False
    second = cm.clacoto_machine_refresh(root, stamp, refresh=_boom, name='ext')
    assert second['action'] == 'current'                  # at most once per version, even on failure


def test_refresh_background_command_claims_and_spawns(tmp_path, monkeypatch):
    """A command is spawned detached through the outcome wrapper and the claim lock is kept."""
    root = _plugin(tmp_path)
    stamp = tmp_path / 'data' / 'machine.json'
    spawned = []

    class _Popen:
        def __init__(self, cmd, **kw):
            spawned.append((cmd, kw))

    class _NoGit:
        returncode = 1
        stdout = ''

    monkeypatch.setattr(cm.subprocess, 'run', lambda *a, **k: _NoGit())
    monkeypatch.setattr(cm.subprocess, 'Popen', _Popen)
    report = cm.clacoto_machine_refresh(root, stamp, command=['echo', 'hi'], name='ext')
    assert report['action'] == 'started' and report['ok']
    assert spawned and spawned[0][0][-2:] == ['echo', 'hi']
    assert '--run-child' in spawned[0][0]
    assert spawned[0][1]['start_new_session'] is True
    assert 'background' in report['line']
    stored = json.loads(stamp.read_text(encoding='utf-8'))
    assert stored['ok'] is False and stored['pending'] is True and stored['background'] is True
    assert stamp.with_name(stamp.name + '.lock').exists()


def test_refresh_background_child_records_success_and_failure(tmp_path):
    """The detached child writes the real exit outcome into the stamp and releases its lock."""
    root = _plugin(tmp_path)
    stamp = tmp_path / 'data' / 'machine.json'
    stamp.parent.mkdir(parents=True)
    lock = stamp.with_name(stamp.name + '.lock')
    current = cm.clacoto_machine_stamp(root)
    lock.write_text('pid', encoding='utf-8')
    assert cm._machine_refresh_child([str(stamp), str(lock), current, '--', 'true']) == 0
    stored = json.loads(stamp.read_text(encoding='utf-8'))
    assert stored['stamp'] == current and stored['ok'] is True
    assert not lock.exists()
    lock.write_text('pid', encoding='utf-8')
    assert cm._machine_refresh_child([str(stamp), str(lock), current, '--', 'false']) == 1
    stored = json.loads(stamp.read_text(encoding='utf-8'))
    assert stored['ok'] is False and stored['background'] is True
    assert 'exit status 1' in stored['error']
    assert not lock.exists()


def test_refresh_failed_background_is_retried_after_cooldown(tmp_path, monkeypatch):
    """A failed background attempt is retried once the cooldown passed, not every session immediately."""
    root = _plugin(tmp_path)
    stamp = tmp_path / 'data' / 'machine.json'
    stamp.parent.mkdir(parents=True)
    current = cm.clacoto_machine_stamp(root)

    class _NoGit:
        returncode = 1
        stdout = ''

    spawned = []
    monkeypatch.setattr(cm.subprocess, 'run', lambda *a, **k: _NoGit())
    monkeypatch.setattr(cm.subprocess, 'Popen', lambda cmd, **kw: spawned.append(cmd)
                        or type('P', (), {'pid': 42})())
    stamp.write_text(json.dumps({'stamp': current, 'ok': False, 'background': True,
                                 'ts': 100.0}), encoding='utf-8')
    first = cm.clacoto_machine_refresh(root, stamp, command=['true'], name='ext')
    assert first['action'] == 'started' and len(spawned) == 1
    # Simulate the child finishing with a failure and no lock; the fresh failure is not retried at once.
    lock = stamp.with_name(stamp.name + '.lock')
    lock.unlink(missing_ok=True)
    fresh = {'stamp': current, 'ok': False, 'background': True, 'ts': time.time()}
    stamp.write_text(json.dumps(fresh), encoding='utf-8')
    second = cm.clacoto_machine_refresh(root, stamp, command=['true'], name='ext')
    assert second['action'] == 'current' and len(spawned) == 1
    stamp.write_text(json.dumps({'stamp': current, 'ok': False, 'background': True,
                                 'ts': 0.0}), encoding='utf-8')
    third = cm.clacoto_machine_refresh(root, stamp, command=['true'], name='ext')
    assert third['action'] == 'started' and len(spawned) == 2


def test_refresh_waits_while_background_child_is_running(tmp_path, monkeypatch):
    """Another session sees the live lock and does not spawn a second refresh for the same version."""
    root = _plugin(tmp_path)
    stamp = tmp_path / 'data' / 'machine.json'
    stamp.parent.mkdir(parents=True)
    current = cm.clacoto_machine_stamp(root)
    lock = stamp.with_name(stamp.name + '.lock')
    lock.write_text('pid', encoding='utf-8')
    stamp.write_text(json.dumps({'stamp': current, 'ok': False, 'background': True,
                                 'pending': True, 'ts': time.time()}), encoding='utf-8')
    spawned = []
    monkeypatch.setattr(cm, '_machine_git_sha', lambda root: '')
    monkeypatch.setattr(cm.subprocess, 'Popen', lambda *a, **k: spawned.append(a))
    report = cm.clacoto_machine_refresh(root, stamp, command=['true'], name='ext')
    assert report['action'] == 'running' and report['line'] == '' and not spawned


def test_refresh_unknown_stamp_skips_silently(tmp_path):
    """An unreadable version skips with no line and no stamp written."""
    stamp = tmp_path / 'data' / 'machine.json'
    report = cm.clacoto_machine_refresh(tmp_path / 'nope', stamp, refresh=lambda: None)
    assert report['action'] == 'skipped' and report['line'] == ''
    assert not stamp.exists()


def test_refresh_held_lock_reports_running(tmp_path):
    """A live claim lock held by another session answers running, not a second refresh."""
    root = _plugin(tmp_path)
    stamp = tmp_path / 'data' / 'machine.json'
    stamp.parent.mkdir(parents=True)
    lock = stamp.with_name(stamp.name + '.lock')
    lock.write_text('999999', encoding='utf-8')
    calls = []
    report = cm.clacoto_machine_refresh(root, stamp, refresh=lambda: calls.append(1))
    assert report['action'] == 'running'
    assert calls == []


def _plugin(tmp_path, version='0.1.0'):
    """A fake plugin install with a manifest version (no git — the sha half is empty)."""
    root = tmp_path / 'plugin'
    (root / '.claude-plugin').mkdir(parents=True)
    (root / '.claude-plugin' / 'plugin.json').write_text(json.dumps({'version': version}),
                                                         encoding='utf-8')
    return root


def _registry(tmp_path, monkeypatch, root, version, git_sha):
    """Point CLAUDE_CONFIG_DIR at a fake home whose registry names `root` installed at git_sha."""
    home = tmp_path / 'claude-home'
    registry = home / 'plugins' / 'installed_plugins.json'
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(json.dumps({'plugins': {'plug@market': [
        {'installPath': str(root), 'version': version, 'gitCommitSha': git_sha}]}}),
        encoding='utf-8')
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(home))
    return registry
