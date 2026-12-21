"""`claude_plugin_session_test`: SessionStart ensures the plugin venv by version and requirements hash.

Three things this file holds onto: the first session starts a background venv build (`Popen` is
replaced — the test does not install pythons and does not wait for pip); a venv with the same
version-and-requirements stamp stays silent; a changed stamp on an existing venv is synced
synchronously with the import probe; the hook never breaks the session — any input (both broken
JSON and a foreign cwd) returns 0.

The home directory and `CLAUDE_PLUGIN_DATA` are replaced: the tests do not touch the real `~/.claude`.
"""
import json
from types import SimpleNamespace

import pytest

from claude_plugin import claude_plugin_session, claude_plugin_venv


def test_first_session_kicks_install(tmp_path, monkeypatch):
    """First call: the lock is taken, the background script installs the venv, probes imports and writes the stamp."""
    calls = _spawner(monkeypatch)
    line = claude_plugin_session._ensure_venv()
    assert 'being built in the background' in line
    assert len(calls) == 1
    script = calls[0][0][-1]
    assert '-m venv' in script and 'pip install' in script
    assert claude_plugin_session.CLAUDE_PLUGIN_SESSION_HASH_FILE in script
    assert 'clacoto_tools' in script and 'clacoto.text_' in script
    assert (tmp_path / 'data' / 'venv-install.lock').exists()


def test_same_stamp_stays_silent(tmp_path, monkeypatch):
    """The version and requirements stamp matched and the import probe passed — no launch, no line."""
    _spawner(monkeypatch)
    _settle_hash(tmp_path)
    monkeypatch.setattr(claude_plugin_venv, 'claude_plugin_venv_probe',
                        lambda *a, **kw: (True, ''))
    assert claude_plugin_session._ensure_venv() == ''


def test_changed_requirements_reinstall(tmp_path, monkeypatch):
    """The stamp did not match an existing venv — a synchronous sync with the import probe."""
    calls = _spawner(monkeypatch)
    _settle_hash(tmp_path)
    (tmp_path / 'data' / claude_plugin_session.CLAUDE_PLUGIN_SESSION_HASH_FILE).write_text(
        'stale-hash', encoding='utf-8')
    run_calls = _sync_runner(monkeypatch)
    line = claude_plugin_session._ensure_venv()
    assert 'was synced' in line
    assert any('-r' in call for call in run_calls)
    assert any(call[1:2] == ['-c'] for call in run_calls if len(call) > 1)
    stored = (tmp_path / 'data' / claude_plugin_session.CLAUDE_PLUGIN_SESSION_HASH_FILE).read_text(
        encoding='utf-8')
    assert stored == claude_plugin_session._venv_stamp()
    assert calls == []


def test_session_never_fails(monkeypatch):
    """Any input — 0: broken JSON and a foreign cwd have no right to break the session."""
    _spawner(monkeypatch)
    assert claude_plugin_session.claude_plugin_session_run(b'{deficit') == 0
    assert claude_plugin_session.claude_plugin_session_run(
        json.dumps({'cwd': '/nowhere/at/all'}).encode()) == 0


def test_install_reads_the_pinned_export(tmp_path, monkeypatch):
    """The venv installs FROM the committed pinned export, not the unpinned floors."""
    monkeypatch.setattr(claude_plugin_session.shutil, 'which', lambda name: None)
    cmd = claude_plugin_session._venv_install_command(tmp_path / 'data')
    assert claude_plugin_session.CLAUDE_PLUGIN_SESSION_PINNED in cmd
    assert 'pip install' in cmd and '-r' in cmd


def test_install_prefers_uv_when_present(tmp_path, monkeypatch):
    """With uv on PATH the install is `uv pip install --python …` reading the same pinned file."""
    monkeypatch.setattr(claude_plugin_session.shutil, 'which', lambda name: '/usr/bin/uv')
    cmd = claude_plugin_session._venv_install_command(tmp_path / 'data')
    assert cmd.startswith('uv pip install --python')
    assert claude_plugin_session.CLAUDE_PLUGIN_SESSION_PINNED in cmd


def test_hash_is_the_pinned_export_hash(tmp_path, monkeypatch):
    """The requirements half of the stamp is the sha256 of the pinned export."""
    import hashlib
    pinned = claude_plugin_session.CLAUDE_PLUGIN_ROOT / claude_plugin_session.CLAUDE_PLUGIN_SESSION_PINNED
    assert claude_plugin_session._venv_requirements_hash() == hashlib.sha256(pinned.read_bytes()).hexdigest()


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    """Replaced home and plugin data directory: the layout is the same everywhere."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(tmp_path / 'data'))


def _spawner(monkeypatch):
    """Replacement of the background launch: the list of calls `(command, kwargs)`."""
    calls = []

    def fake(cmd, **kw):
        calls.append((cmd, kw))
        return SimpleNamespace(pid=1)

    monkeypatch.setattr(claude_plugin_session, 'subprocess',
                        SimpleNamespace(Popen=fake, DEVNULL=None))
    return calls


def _settle_hash(tmp_path):
    """Write the stamp and an existing venv interpreter, as if the build had already finished."""
    data = tmp_path / 'data'
    data.mkdir(parents=True, exist_ok=True)
    venv_bin = data / 'venv' / 'bin'
    venv_bin.mkdir(parents=True, exist_ok=True)
    (venv_bin / 'python').write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    (data / claude_plugin_session.CLAUDE_PLUGIN_SESSION_HASH_FILE).write_text(
        claude_plugin_session._venv_stamp(), encoding='utf-8')
    (data / 'venv-install.lock').unlink(missing_ok=True)


def _sync_runner(monkeypatch):
    """Replacement of the install and probe launches: records argv, succeeds every command."""
    calls = []

    def fake(cmd, **kw):
        calls.append([str(one) for one in cmd])
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    monkeypatch.setattr(claude_plugin_venv.subprocess, 'run', fake)
    return calls
