"""`claude_plugin_session_test`: SessionStart ensures the plugin venv by version and requirements hash.

Three things this file holds onto: the first session starts a background venv build (`Popen` is
replaced — the test does not install pythons and does not wait for pip); a venv with the same
version-and-requirements stamp stays silent; a changed stamp on an existing venv is synced
synchronously with the import probe; the hook never breaks the session — any input (both broken
JSON and a foreign cwd) returns 0.

The home directory and `CLAUDE_PLUGIN_DATA` are replaced: the tests do not touch the real `~/.claude`.
"""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from claude_plugin import claude_plugin_session, claude_plugin_venv


def test_first_session_kicks_install(tmp_path, monkeypatch):
    """First call: the background builder is started and the session gets the waiting line."""
    calls = _spawner(monkeypatch)
    line = claude_plugin_session._ensure_venv()
    assert 'being built in the background' in line
    assert len(calls) == 1
    assert calls[0][0] == claude_plugin_session.CLAUDE_PLUGIN_ROOT
    assert calls[0][1] == tmp_path / 'data'
    assert not (tmp_path / 'data' / 'venv').exists()


def test_same_stamp_stays_silent(tmp_path, monkeypatch):
    """The version and requirements stamp matched and the import probe passed — no launch, no line."""
    _spawner(monkeypatch)
    _settle_hash(tmp_path)
    monkeypatch.setattr(claude_plugin_venv, 'claude_plugin_venv_probe',
                        lambda *a, **kw: (True, ''))
    assert claude_plugin_session._ensure_venv() == ''


def test_changed_requirements_reinstall(tmp_path, monkeypatch):
    """The stamp does not match a WORKING venv — the start uses it at once, no install, one line."""
    calls = _spawner(monkeypatch)
    _settle_hash(tmp_path)
    metadata = (tmp_path / 'data' / 'venvs' / 'current'
                / claude_plugin_venv.CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE)
    metadata.write_text('stale-hash', encoding='utf-8')
    (tmp_path / 'data' / claude_plugin_session.CLAUDE_PLUGIN_SESSION_HASH_FILE).write_text(
        'stale-hash', encoding='utf-8')
    run_calls = _sync_runner(monkeypatch)
    line = claude_plugin_session._ensure_venv()
    assert 'update it with:' in line and '\n' not in line     # one line, names the command
    assert 'deploy_ship' in line and '--update' in line
    assert 'pip install' not in line
    assert run_calls == []                                     # a start never installs anything
    assert calls == []                                         # and starts no background build


def test_register_project_registers_an_installed_checkout(tmp_path, monkeypatch):
    """SessionStart registers an installed project once, silently; a plain repo stays out."""
    import subprocess
    from clacoto.project import project_registry as reg
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(tmp_path / 'projects.json'))
    root = tmp_path / 'acme'
    root.mkdir()
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    for rel in reg.PROJECT_REGISTRY_REQUIRED_FILES:
        file = root / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('', encoding='utf-8')
    claude_plugin_session._register_project(str(root))
    assert [row['name'] for row in reg.project_registry_list()] == ['acme']
    plain = tmp_path / 'plain'
    plain.mkdir()
    subprocess.run(['git', 'init', '-q', str(plain)], check=True)
    claude_plugin_session._register_project(str(plain))
    assert [row['name'] for row in reg.project_registry_list()] == ['acme']


def test_session_offers_connect_once_in_a_plain_checkout(tmp_path, monkeypatch):
    """A plain git checkout gets the question, the yes/no commands and the no-init-without-yes rule."""
    from clacoto.project import project_registry as reg
    root = _git_repo(tmp_path / 'plain')
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(tmp_path / 'projects.json'))
    monkeypatch.setattr(claude_plugin_session, '_ensure_venv', lambda: '')
    say = claude_plugin_session.claude_plugin_session_say(str(root))
    assert 'Connect Clacoto to this project?' in say
    assert 'This repository has no Clacoto' in say
    assert 'cct init' in say and 'cct projects decline' in say
    assert str(root.resolve()) in say
    assert "Do not run `cct init` without the person's yes." in say


def test_session_does_not_offer_an_installed_or_declined_checkout(tmp_path, monkeypatch):
    """An installed project and a declined repository never get the question."""
    from clacoto.project import project_registry as reg
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(tmp_path / 'projects.json'))
    monkeypatch.setattr(claude_plugin_session, '_ensure_venv', lambda: '')
    installed = _installed_repo(tmp_path / 'installed')
    assert 'Connect Clacoto to this project?' not in \
        claude_plugin_session.claude_plugin_session_say(str(installed))
    declined = _git_repo(tmp_path / 'declined')
    reg.project_registry_decline(declined)
    assert 'Connect Clacoto to this project?' not in \
        claude_plugin_session.claude_plugin_session_say(str(declined))


def test_session_does_not_offer_inside_a_subagent_payload(tmp_path, monkeypatch):
    """The hook payload's agent fields mark a subagent session — no question there."""
    from clacoto.project import project_registry as reg
    root = _git_repo(tmp_path / 'plain')
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(tmp_path / 'projects.json'))
    monkeypatch.setattr(claude_plugin_session, '_ensure_venv', lambda: '')
    for payload in ({'cwd': str(root), 'agent_id': 'agent-1', 'agent_type': 'Explore'},
                    {'cwd': str(root), 'agent_type': 'Explore'}):
        say = claude_plugin_session.claude_plugin_session_say(str(root), payload)
        assert 'Connect Clacoto to this project?' not in say


def test_session_does_not_offer_inside_a_card_of_the_board(tmp_path, monkeypatch):
    """A card works alone: by its session id or its shell it is known, and it never asks the person."""
    from clacoto.project import project_registry as reg
    root = _git_repo(tmp_path / 'plain')
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(tmp_path / 'projects.json'))
    monkeypatch.setattr(claude_plugin_session, '_ensure_venv', lambda: '')
    from clacoto.clacoto import clacoto_journal as journal
    monkeypatch.delenv(journal.TOOL_USAGE_DSH_SHELL_ENV, raising=False)
    for name in (*journal.TOOL_USAGE_SESSION_ENV, journal.TOOL_USAGE_SYNTHETIC_ENV, journal.TOOL_USAGE_PROBE_ENV):
        monkeypatch.delenv(name, raising=False)
    question = 'Connect Clacoto to this project?'
    live = {'cwd': str(root), 'session_id': '7d4a9659-2250-4cd3-b67a-98aabe4a1acd'}
    assert question in claude_plugin_session.claude_plugin_session_say(str(root), live)
    card = {'cwd': str(root), 'session_id': 'continuous-7d4a9659-2250-4cd3-b67a-98aabe4a1acd'}
    assert question not in claude_plugin_session.claude_plugin_session_say(str(root), card)
    monkeypatch.setenv(journal.TOOL_USAGE_DSH_SHELL_ENV, '1')
    assert question not in claude_plugin_session.claude_plugin_session_say(str(root), {'cwd': str(root)})


def test_session_does_not_offer_layer_plugin_or_old_core_checkouts(tmp_path, monkeypatch):
    """The layer, a plugin and an old `.clacoto/core` checkout are not asked."""
    from clacoto.project import project_registry as reg
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(tmp_path / 'projects.json'))
    monkeypatch.setattr(claude_plugin_session, '_ensure_venv', lambda: '')
    layer = _git_repo(tmp_path / 'layer')
    (layer / 'src' / 'clacoto' / 'project').mkdir(parents=True)
    (layer / 'src' / 'clacoto' / 'project' / 'project.py').write_text('', encoding='utf-8')
    plugin = _git_repo(tmp_path / 'plugin')
    (plugin / '.claude-plugin').mkdir()
    (plugin / '.claude-plugin' / 'plugin.json').write_text('{}', encoding='utf-8')
    old = _git_repo(tmp_path / 'old-core')
    (old / '.clacoto' / 'core').mkdir(parents=True)
    outside = tmp_path / 'outside-git'
    outside.mkdir()
    for folder in (layer, plugin, old, outside):
        say = claude_plugin_session.claude_plugin_session_say(str(folder))
        assert 'Connect Clacoto to this project?' not in say


def test_a_declined_repository_is_not_invited_in_other_words(tmp_path, monkeypatch):
    """The no is final: the general hint does not call to connect the project either."""
    from clacoto.project import project_registry as reg
    monkeypatch.setattr(claude_plugin_session, '_ensure_venv', lambda: '')
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(tmp_path / 'projects.json'))
    declined = _git_repo(tmp_path / 'declined')
    reg.project_registry_decline(declined)
    say = claude_plugin_session.claude_plugin_session_say(str(declined))
    assert 'Connect' not in say and 'init' not in say and 'setup' not in say, say


def test_session_does_not_offer_a_linked_worktree_of_a_declined_repository(tmp_path, monkeypatch):
    """The no answer lives on the main checkout and covers its linked worktrees."""
    import subprocess
    from clacoto.project import project_registry as reg
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(tmp_path / 'projects.json'))
    monkeypatch.setattr(claude_plugin_session, '_ensure_venv', lambda: '')
    main = _git_repo(tmp_path / 'main')
    card = tmp_path / 'card'
    subprocess.run(['git', '-C', str(main), 'worktree', 'add', '-q', '-b', 'card-1',
                    str(card)], check=True, capture_output=True)
    reg.project_registry_decline(main)
    assert 'Connect Clacoto to this project?' not in \
        claude_plugin_session.claude_plugin_session_say(str(card))


def test_session_common_case_reads_registry_once_without_git(tmp_path, monkeypatch):
    """A registered or declined root: one registry read for the whole hook, no git call from it."""
    from clacoto.project import project_registry as reg
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(tmp_path / 'projects.json'))
    monkeypatch.setattr(claude_plugin_session, '_ensure_venv', lambda: '')
    monkeypatch.setattr(claude_plugin_session, 'claude_plugin_launcher_project',
                        lambda cwd=None: (_ for _ in ()).throw(AssertionError('launcher git')))
    installed = _installed_repo(tmp_path / 'installed')
    reg.project_registry_register(installed)
    declined = _git_repo(tmp_path / 'declined')
    reg.project_registry_decline(declined)
    reads = []
    original = reg.project_registry_read

    def counted(path=None):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(reg, 'project_registry_read', counted)
    monkeypatch.setattr(reg, 'project_registry_main_root',
                        lambda p: (_ for _ in ()).throw(AssertionError('git called')))
    for root in (installed, declined):
        reads.clear()
        claude_plugin_session.claude_plugin_session_say(str(root))
        assert len(reads) == 1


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


def _git_repo(path):
    """A plain git checkout without any Clacoto files."""
    import subprocess
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(['git', 'init', '-q', str(path)], check=True)
    return path


def _installed_repo(path):
    """A git checkout with the required files of an installed project."""
    from clacoto.project import project_registry as reg
    _git_repo(path)
    for rel in reg.PROJECT_REGISTRY_REQUIRED_FILES:
        file = path / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('', encoding='utf-8')
    return path


def _spawner(monkeypatch):
    """Replacement of the background launcher: the list of `(root, data, python)` calls."""
    calls = []

    def fake(root=None, data=None, python=None):
        calls.append((root, data, python))
        return True

    monkeypatch.setattr(claude_plugin_session, 'claude_plugin_venv_refresh_start', fake)
    return calls


def _settle_hash(tmp_path):
    """Write the stamp and an existing versioned venv interpreter, as if the build had finished."""
    data = tmp_path / 'data'
    data.mkdir(parents=True, exist_ok=True)
    stamp = claude_plugin_session._venv_stamp()
    target = data / 'venvs' / stamp
    venv_bin = target / 'bin'
    venv_bin.mkdir(parents=True, exist_ok=True)
    (venv_bin / 'python').write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    (target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE).write_text(
        stamp, encoding='utf-8')
    (data / 'venvs' / 'current').symlink_to(stamp)
    (data / claude_plugin_session.CLAUDE_PLUGIN_SESSION_HASH_FILE).write_text(
        stamp, encoding='utf-8')


def _sync_runner(monkeypatch):
    """Replacement of the install and probe launches: records argv, succeeds every command."""
    calls = []

    def fake(cmd, **kw):
        calls.append([str(one) for one in cmd])
        if '-m' in cmd and 'venv' in cmd:
            target = Path(str(cmd[-1])) / 'bin'
            target.mkdir(parents=True, exist_ok=True)
            python = target / 'python'
            python.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
            python.chmod(0o755)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    monkeypatch.setattr(claude_plugin_venv.subprocess, 'run', fake)
    return calls
