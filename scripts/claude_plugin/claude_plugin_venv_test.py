"""`claude_plugin_venv_test`: version-aware venv sync, pinned install, import probe, one-time hint.

Search: plugin venv sync test, plugin venv update imports clacoto_tools, plugin venv alias clacoto.text_,
plugin venv degraded one line hint.

No test installs packages or touches the real `~/.claude`: the install command and the probe are
recorded or run against this interpreter, and the plugin data directory is a temp path.
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from claude_plugin import claude_plugin_venv

ROOT = claude_plugin_venv.CLAUDE_PLUGIN_VENV_ROOT


def test_stamp_moves_on_version_and_requirements(tmp_path):
    """The stamp is `<version>@<pinned hash>`: a new plugin version always moves it, an old plain hash never matches."""
    root = _root(tmp_path, version='1.0.0', pinned='one\n')
    first = claude_plugin_venv.claude_plugin_venv_stamp(root)
    assert first == f'1.0.0@{hashlib.sha256(b"one\n").hexdigest()}'
    _root(tmp_path, version='2.0.0', pinned='one\n')
    second = claude_plugin_venv.claude_plugin_venv_stamp(root)
    assert second != first
    assert second.startswith('2.0.0@')
    _root(tmp_path, version='2.0.0', pinned='two\n')
    third = claude_plugin_venv.claude_plugin_venv_stamp(root)
    assert third != second
    assert third != hashlib.sha256(b'one\n').hexdigest()


def test_sync_old_venv_installs_pinned_and_probes_alias(tmp_path):
    """An old venv (stale stamp) re-syncs from the pinned export and passes the `clacoto_tools` + alias probe."""
    data = _old_venv(tmp_path)
    calls = []

    def fake(cmd, **kw):
        calls.append([str(one) for one in cmd])
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data, create_missing=False, run=fake)
    assert report['ok'], report
    assert report['action'] == 'synced'
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == (
        claude_plugin_venv.claude_plugin_venv_stamp(ROOT))
    install = [one for one in calls if 'install' in one]
    probe = [one for one in calls if '-c' in one]
    assert install and any('-r' in one for one in install)
    assert any(claude_plugin_venv.CLAUDE_PLUGIN_VENV_PINNED in ' '.join(one) for one in install)
    assert probe and claude_plugin_venv.CLAUDE_PLUGIN_VENV_PROBE in probe[0]
    assert 'clacoto_tools' in probe[0][-1] and 'clacoto.text_' in probe[0][-1]


def test_alias_import_works_after_sync(tmp_path):
    """After the refresh the venv interpreter imports `clacoto_tools` and the moved `clacoto.text_` alias."""
    data = _old_venv(tmp_path)
    link = data / 'venv' / 'bin' / 'python'
    link.write_text(f'#!/bin/sh\nexec {sys.executable} "$@"\n', encoding='utf-8')
    link.chmod(0o755)
    calls = []

    def runner(cmd, **kw):
        calls.append([str(one) for one in cmd])
        if '-c' in cmd:
            return subprocess.run(cmd, **kw)       # the real import probe, on this interpreter
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data, create_missing=False, run=runner)
    assert report['ok'], report
    ok, detail = claude_plugin_venv.claude_plugin_venv_probe(link, ROOT)
    assert ok, detail


def test_probe_failure_leaves_old_stamp_and_speaks_once(tmp_path):
    """A failed import probe writes no stamp; the hint is one clear line, spoken once for that version."""
    data = _old_venv(tmp_path)
    old = claude_plugin_venv.claude_plugin_venv_stamp_read(data)
    calls = []

    def fake(cmd, **kw):
        calls.append([str(one) for one in cmd])
        if '-c' in cmd:
            return SimpleNamespace(returncode=1, stdout='',
                                   stderr="ModuleNotFoundError: No module named 'clacoto_tools'\n")
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    first = claude_plugin_venv.claude_plugin_venv_ensure(
        ROOT, data, create_missing=False, run=fake, now=1000.0)
    assert not first['ok']
    assert first['line']
    assert 'fix:' in first['line'] and 'pip install -r' in first['line']
    assert 'Traceback' not in first['line'] and '\n' not in first['line']
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == old
    before = len(calls)
    second = claude_plugin_venv.claude_plugin_venv_ensure(
        ROOT, data, create_missing=False, run=fake, now=1001.0)
    assert second['line'] == ''
    assert len(calls) == before                       # not retried on every hook call


def test_current_stamp_skips_install_and_probe_for_hook(tmp_path):
    """The hook fast path: a fresh stamp does not launch pip or the import probe."""
    data = _old_venv(tmp_path)
    claude_plugin_venv.claude_plugin_venv_stamp_write(
        data, claude_plugin_venv.claude_plugin_venv_stamp(ROOT))

    def fake(cmd, **kw):
        raise AssertionError(f'unexpected launch: {cmd}')

    report = claude_plugin_venv.claude_plugin_venv_ensure(
        ROOT, data, create_missing=False, run=fake)
    assert report['ok'] and report['action'] == 'current'
    assert report['line'] == ''


def test_session_probe_resyncs_a_lying_stamp(tmp_path):
    """SessionStart probes even a matching stamp; a broken venv is re-synced right away."""
    data = _old_venv(tmp_path)
    claude_plugin_venv.claude_plugin_venv_stamp_write(
        data, claude_plugin_venv.claude_plugin_venv_stamp(ROOT))
    probes = []

    def fake(cmd, **kw):
        if '-c' in cmd:
            probes.append(cmd)
            return SimpleNamespace(returncode=0, stdout='', stderr='') if len(probes) > 1 \
                else SimpleNamespace(returncode=1, stdout='', stderr='broken import\n')
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_ensure(
        ROOT, data, create_missing=False, probe_current=True, run=fake)
    assert report['ok'] and report['action'] == 'synced'
    assert len(probes) == 2


def test_degraded_hint_is_one_line_and_keyed_by_stamp(tmp_path):
    """`degrade_say` speaks once per stamp; a version change speaks again."""
    data = tmp_path / 'data'
    first = claude_plugin_venv.claude_plugin_venv_degrade_say(
        ROOT, data, detail='import failed', now=1.0)
    assert first and 'fix:' in first
    assert claude_plugin_venv.claude_plugin_venv_degrade_say(ROOT, data) == ''
    marker = claude_plugin_venv.claude_plugin_venv_degraded_read(data)
    assert marker['stamp'] == claude_plugin_venv.claude_plugin_venv_stamp(ROOT)


def test_stamp_moves_on_tools_only_land(tmp_path):
    """The monorepo stamp carries the tools member sources: a tools-only change re-syncs the venv."""
    root = _root(tmp_path, version='1.0.0', pinned='one\n')
    before = claude_plugin_venv.claude_plugin_venv_stamp(root)
    member = root / claude_plugin_venv.CLAUDE_PLUGIN_VENV_TOOLS_DIR
    (member / 'clacoto_tools').mkdir(parents=True)
    (member / 'pyproject.toml').write_text('[project]\nname = "clacoto-tools"\n', encoding='utf-8')
    (member / 'clacoto_tools' / 'a.py').write_text('A = 1\n', encoding='utf-8')
    with_member = claude_plugin_venv.claude_plugin_venv_stamp(root)
    assert with_member != before and with_member.startswith('1.0.0@')
    (member / 'clacoto_tools' / 'a.py').write_text('A = 2\n', encoding='utf-8')
    assert claude_plugin_venv.claude_plugin_venv_stamp(root) != with_member


def test_sync_installs_the_member_non_editably(tmp_path):
    """The monorepo sync adds one command: a `--no-deps` NON-editable install of `clacoto-tools/`."""
    root = _root(tmp_path, version='1.0.0', pinned='one\n')
    member = root / claude_plugin_venv.CLAUDE_PLUGIN_VENV_TOOLS_DIR
    member.mkdir()
    (member / 'pyproject.toml').write_text('[project]\nname = "clacoto-tools"\n', encoding='utf-8')
    data = _old_venv(tmp_path)
    calls = []

    def fake(cmd, **kw):
        calls.append([str(one) for one in cmd])
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        root, data, create_missing=False, run=fake)
    assert report['ok'], report
    installs = [one for one in calls if 'pip' in one]
    assert len(installs) == 2 and any('-r' in one for one in installs)
    member_run = [one for one in installs if str(member) in ' '.join(one)]
    assert member_run and '--no-deps' in member_run[0]
    assert not any(one == '-e' or one.startswith('--editable') for one in calls for one in one)
    command = claude_plugin_venv.claude_plugin_venv_install_command(
        data, root, which=lambda name: '/usr/bin/uv')
    assert command.count('&&') == 1 and '--no-deps' in command


def test_split_repo_cache_keeps_one_install_command(tmp_path):
    """A cache without the member (the split-repo era) keeps the single pinned-install behaviour."""
    root = _root(tmp_path, version='1.0.0', pinned='one\n')
    argvs = claude_plugin_venv.claude_plugin_venv_install_argvs(
        tmp_path / 'data', root, which=lambda name: '/usr/bin/uv')
    assert len(argvs) == 1 and '-r' in argvs[0]
    assert '&&' not in claude_plugin_venv.claude_plugin_venv_install_command(
        tmp_path / 'data', root, which=lambda name: '/usr/bin/uv')


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    """Replaced home and plugin data directory: no test touches the real `~/.claude`."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(tmp_path / 'data'))


def _root(tmp_path, version='1.0.0', pinned=''):
    """A minimal plugin root: manifest version plus pinned export."""
    root = tmp_path / 'plugin'
    (root / '.claude-plugin').mkdir(parents=True, exist_ok=True)
    (root / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'name': 'clacoto', 'version': version}), encoding='utf-8')
    (root / claude_plugin_venv.CLAUDE_PLUGIN_VENV_PINNED).write_text(pinned, encoding='utf-8')
    return root


def _old_venv(tmp_path):
    """A data directory with an existing old venv interpreter and a stale pre-version stamp."""
    data = tmp_path / 'data'
    venv_bin = data / 'venv' / 'bin'
    venv_bin.mkdir(parents=True, exist_ok=True)
    python = venv_bin / 'python'
    python.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    python.chmod(0o755)
    (data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_STAMP_FILE).write_text(
        'old-plain-requirements-hash', encoding='utf-8')
    return data
