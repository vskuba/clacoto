"""`claude_plugin_session_test`: SessionStart ensures the plugin venv by requirements hash.

Three things this file holds onto: the first session starts a background venv build (`Popen`
is replaced — the test does not install pythons and does not wait for pip); a session with the same requirements hash
stays silent — reinstall only when the hash changes; the hook never breaks the session — any
input (both broken JSON and a foreign cwd) returns 0.

The home directory and `CLAUDE_PLUGIN_DATA` are replaced: the tests do not touch the real `~/.claude`.
"""
import json
from types import SimpleNamespace

import pytest

from claude_plugin import claude_plugin_session


def test_first_session_kicks_install(tmp_path, monkeypatch):
    """First call: the lock is taken, the background script installs the venv and writes the requirements hash."""
    calls = _spawner(monkeypatch)
    line = claude_plugin_session._ensure_venv()
    assert 'being built in the background' in line
    assert len(calls) == 1
    script = calls[0][0][-1]
    assert '-m venv' in script and 'pip install' in script
    assert claude_plugin_session.CLAUDE_PLUGIN_SESSION_HASH_FILE in script
    assert (tmp_path / 'data' / 'venv-install.lock').exists()


def test_same_hash_stays_silent(tmp_path, monkeypatch):
    """The hash matched — the venv is fresh: neither a launch nor a line."""
    _spawner(monkeypatch)
    _settle_hash(tmp_path)
    assert claude_plugin_session._ensure_venv() == ''


def test_changed_requirements_reinstall(tmp_path, monkeypatch):
    """The hash did not match (the requirements changed) — background reinstall."""
    calls = _spawner(monkeypatch)
    claude_plugin_session._ensure_venv()
    _settle_hash(tmp_path)
    (tmp_path / 'data' / claude_plugin_session.CLAUDE_PLUGIN_SESSION_HASH_FILE).write_text(
        'stale-hash', encoding='utf-8')
    assert 'being built in the background' in claude_plugin_session._ensure_venv()
    assert len(calls) == 2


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
    """The freshness stamp is the sha256 of the pinned export — a regenerated lock moves it."""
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
    """Write the hash, as if the background build had already finished."""
    data = tmp_path / 'data'
    data.mkdir(parents=True, exist_ok=True)
    (data / claude_plugin_session.CLAUDE_PLUGIN_SESSION_HASH_FILE).write_text(
        claude_plugin_session._venv_requirements_hash(), encoding='utf-8')
    (data / 'venv-install.lock').unlink(missing_ok=True)