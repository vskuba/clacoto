"""`claude_plugin_venv_test`: version-aware venv sync, carry-over, write check, wrapper routing.

Search: plugin venv sync test, plugin venv update imports clacoto_tools, plugin venv alias clacoto.text_,
plugin venv degraded one line hint, venv wrapper python-legacy loop, carry-over blocks the switch,
checkout never writes the installed plugin data directory, same version different digest.

No test installs packages or touches the real `~/.claude`: the install command and the probe are
recorded or run against this interpreter, and the plugin data directory is a temp path.
"""
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from claude_plugin import claude_plugin_venv

ROOT = claude_plugin_venv.CLAUDE_PLUGIN_VENV_ROOT


def test_stamp_moves_on_version_and_requirements(tmp_path):
    """The stamp is `<version>@<pinned hash>`: a new plugin version always moves it, an old plain hash never matches."""
    root = _root(tmp_path, version='1.0.0', pinned='one\n')
    first = claude_plugin_venv.claude_plugin_venv_stamp(root)
    assert first == '1.0.0@' + hashlib.sha256(b'one\n').hexdigest()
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
        _make_venv_python(cmd)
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
    """After the refresh the legacy interpreter (now a dispatcher) imports `clacoto_tools` and the alias."""
    data = _old_venv(tmp_path)
    link = data / 'venv' / 'bin' / 'python'
    link.write_text(f'#!/bin/sh\nexec {sys.executable} "$@"\n', encoding='utf-8')
    link.chmod(0o755)
    calls = []

    def runner(cmd, **kw):
        calls.append([str(one) for one in cmd])
        if '-c' in cmd:
            return subprocess.run(cmd, **kw)       # the real import probe, on this interpreter
        _make_venv_python(cmd, execute=True)
        return SimpleNamespace(returncode= 0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data, create_missing=False, run=runner)
    assert report['ok'], report
    # `link` is the dispatcher now: running it must route into the switched generation.
    ok, detail = claude_plugin_venv.claude_plugin_venv_probe(link, ROOT)
    assert ok, detail


def test_probe_failure_leaves_old_venv_and_names_the_fix(tmp_path):
    """A failed import probe installs nothing new, writes no stamp, switches nothing."""
    data = _old_venv(tmp_path)
    old = claude_plugin_venv.claude_plugin_venv_stamp_read(data)
    calls = []

    def fake(cmd, **kw):
        calls.append([str(one) for one in cmd])
        _make_venv_python(cmd)
        if '-c' in cmd:
            return SimpleNamespace(returncode=1, stdout='',
                                   stderr="ModuleNotFoundError: No module named 'clacoto_tools'\n")
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data, create_missing=False, run=fake)
    assert not report['ok'] and report['action'] == 'failed', report
    assert 'fix:' in report['line'] and 'deploy_ship' in report['line']
    assert '--update' in report['line'] and 'pip install' not in report['line']
    assert 'Traceback' not in report['line'] and '\n' not in report['line']
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == old
    assert not (data / 'venvs' / 'current').exists()           # the old venv stays in charge


def test_read_only_checkout_line_names_the_update_command(tmp_path):
    """A checkout that may not write the shared venv points at the update command, not pip."""
    line = claude_plugin_venv._venv_read_only_line(tmp_path / 'data', ROOT)

    assert 'update it with:' in line and '\n' not in line
    assert 'deploy_ship' in line and '--update' in line
    assert 'pip install' not in line


def test_degraded_hint_is_one_line_and_keyed_by_stamp(tmp_path):
    """`degrade_say` speaks once per stamp; a version change speaks again."""
    data = tmp_path / 'data'
    first = claude_plugin_venv.claude_plugin_venv_degrade_say(
        ROOT, data, detail='import failed', now=1.0)
    assert first and 'fix:' in first
    assert claude_plugin_venv.claude_plugin_venv_degrade_say(ROOT, data) == ''
    marker = claude_plugin_venv.claude_plugin_venv_degraded_read(data)
    assert marker['stamp'] == claude_plugin_venv.claude_plugin_venv_stamp(ROOT)


def test_current_stamp_skips_install_and_probe_for_hook(tmp_path, monkeypatch):
    """The hook fast path: a fresh versioned stamp does not launch pip or the import probe."""
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    data = _versioned_current(tmp_path, stamp)

    def fake(cmd, **kw):
        raise AssertionError(f'unexpected launch: {cmd}')

    monkeypatch.setattr(claude_plugin_venv, '_venv_spawn_build', lambda *a, **k: fake(['spawn']))
    report = claude_plugin_venv.claude_plugin_venv_ensure(ROOT, data)
    assert report['ok'] and report['action'] == 'current'
    assert report['line'] == ''


def test_explicit_probe_resyncs_a_lying_stamp(tmp_path):
    """`sync(probe_current=True)` probes even a matching stamp; a broken venv is re-synced right away."""
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    data = _versioned_current(tmp_path, stamp)
    probes = []

    def fake(cmd, **kw):
        if '-c' in cmd:
            probes.append(cmd)
            return SimpleNamespace(returncode=0, stdout='', stderr='') if len(probes) > 1 \
                else SimpleNamespace(returncode=1, stdout='', stderr='broken import\n')
        _make_venv_python(cmd)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data, create_missing=False, probe_current=True, run=fake)
    assert report['ok'] and report['action'] == 'synced'
    assert len(probes) == 2


def test_ensure_never_probes_never_waits_never_locks(tmp_path, monkeypatch):
    """A start with any working venv returns at once: no probe, no lock, no spawn, no sleep."""
    sleeps = _fake_venv_clock(monkeypatch)
    for make_data in (_old_venv, lambda one: _versioned_current(one, '1.0.0@' + 'a' * 64)):
        data = make_data(tmp_path)

        def never(cmd, **kw):
            raise AssertionError(f'ensure must not run anything: {cmd}')

        def never_spawn(*a, **k):
            raise AssertionError('ensure must not spawn a build')

        def never_lock(*a, **k):
            raise AssertionError('ensure must not take the lock')

        monkeypatch.setattr(claude_plugin_venv.subprocess, 'run', never)
        monkeypatch.setattr(claude_plugin_venv, '_venv_spawn_build', never_spawn)
        monkeypatch.setattr(claude_plugin_venv, '_venv_lock_acquire', never_lock)
        report = claude_plugin_venv.claude_plugin_venv_ensure(ROOT, data)
        assert report['ok'], report
        assert report['action'] in ('current', 'stale', 'newer'), report
    assert sleeps == []


def test_stale_working_venv_is_used_at_once_and_speaks_once(tmp_path, monkeypatch):
    """A working venv with another stamp: immediate ok, no install, one update line spoken once."""
    root_stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    stored = root_stamp.split('@')[0] + '@' + 'b' * 64          # same version, other digest
    data = _versioned_current(tmp_path, stored)
    generations = {one.name for one in (data / 'venvs').iterdir()}

    def never(cmd, **kw):
        raise AssertionError(f'unexpected install: {cmd}')

    monkeypatch.setattr(claude_plugin_venv, '_venv_spawn_build', lambda *a, **k: never('spawn'))
    first = claude_plugin_venv.claude_plugin_venv_ensure(ROOT, data, now=1000.0)
    assert first['ok'] and first['action'] == 'stale', first
    assert 'update it with:' in first['line'] and '\n' not in first['line']
    assert 'deploy_ship' in first['line'] and '--update' in first['line']
    assert 'pip install' not in first['line']
    second = claude_plugin_venv.claude_plugin_venv_ensure(ROOT, data, now=1001.0)
    assert second['ok'] and second['line'] == ''            # already spoken for this stamp
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == stored
    assert {one.name for one in (data / 'venvs').iterdir()} == generations


def test_two_checkouts_same_version_different_digest_never_build(tmp_path, monkeypatch):
    """The stamp flap of round 3: two same-version roots alternate — no install, no stamp write."""
    first_root = _root(tmp_path / 'first', version='1.0.0', pinned='one\n')
    first_stamp = claude_plugin_venv.claude_plugin_venv_stamp(first_root)
    data = _versioned_current(tmp_path, first_stamp)
    second_root = _root(tmp_path / 'second', version='1.0.0', pinned='two\n')
    second_stamp = claude_plugin_venv.claude_plugin_venv_stamp(second_root)
    assert second_stamp != first_stamp                      # same version, different digest

    def never(cmd, **kw):
        raise AssertionError(f'unexpected install: {cmd}')

    monkeypatch.setattr(claude_plugin_venv, '_venv_spawn_build', lambda *a, **k: never('spawn'))
    for _ in range(5):
        for root, expected in ((second_root, 'stale'), (first_root, 'current')):
            report = claude_plugin_venv.claude_plugin_venv_ensure(root, data)
            assert report['ok'] and report['action'] == expected, report
            assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == first_stamp
            assert (data / 'venvs' / second_stamp).exists() is False
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == first_stamp
    assert (data / 'venvs' / 'current').readlink() == Path(first_stamp)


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
        _make_venv_python(cmd)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        root, data, create_missing=False, run=fake)
    assert report['ok'], report
    installs = [one for one in calls if 'pip' in one]
    assert len(installs) == 2 and any('-r' in one for one in installs)
    member_run = [one for one in installs if str(member) in ' '.join(one)]
    assert member_run and '--no-deps' in member_run[0]
    assert not any(one == '-e' or one.startswith('--editable') for one in calls for one in one)
    command = claude_plugin_venv.claude_plugin_venv_command_install(
        data, root, which=lambda name: '/usr/bin/uv')
    assert command.count('&&') == 1 and '--no-deps' in command


def test_split_repo_cache_keeps_one_install_command(tmp_path):
    """A cache without the member (the split-repo era) keeps the single pinned-install behaviour."""
    root = _root(tmp_path, version='1.0.0', pinned='one\n')
    argvs = claude_plugin_venv.claude_plugin_venv_argvs_install(
        tmp_path / 'data', root, which=lambda name: '/usr/bin/uv')
    assert len(argvs) == 1 and '-r' in argvs[0]
    assert '&&' not in claude_plugin_venv.claude_plugin_venv_command_install(
        tmp_path / 'data', root, which=lambda name: '/usr/bin/uv')


def test_write_check_only_the_installed_copy(tmp_path, monkeypatch):
    """Writes are allowed with `CLAUDE_PLUGIN_DATA` set or when the registry names this root."""
    data = tmp_path / 'data'
    data.mkdir()
    other = tmp_path / 'installed'
    monkeypatch.delenv('CLAUDE_PLUGIN_DATA')
    assert claude_plugin_venv._venv_write_allowed(tmp_path / 'checkout', data) is False
    registry = tmp_path / 'home' / '.claude' / 'plugins' / 'installed_plugins.json'
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(json.dumps(
        {'version': 2, 'plugins': {'clacoto@clacoto': [
            {'scope': 'user', 'installPath': str(other)}]}}), encoding='utf-8')
    assert claude_plugin_venv._venv_write_allowed(tmp_path / 'checkout', data) is False
    assert claude_plugin_venv._venv_write_allowed(other, data) is True
    registry.write_text('{ broken', encoding='utf-8')
    assert claude_plugin_venv._venv_write_allowed(other, data) is False
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(data))
    assert claude_plugin_venv._venv_write_allowed(tmp_path / 'checkout', data) is True


def test_checkout_session_hook_leaves_data_dir_untouched(tmp_path, monkeypatch):
    """A SessionStart hook run from a checkout does not write one byte into the installed venv."""
    home = tmp_path / 'home'
    data = home / '.claude' / 'plugins' / 'data' / 'clacoto-clacoto'
    current_bin = data / 'venvs' / 'current' / 'bin'
    current_bin.mkdir(parents=True)
    python = current_bin / 'python'
    python.write_text(f'#!/bin/sh\nexec {sys.executable} "$@"\n', encoding='utf-8')
    python.chmod(0o755)
    (data / 'sentinel').write_text('do not touch me', encoding='utf-8')
    registry = home / '.claude' / 'plugins' / 'installed_plugins.json'
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(json.dumps(
        {'version': 2, 'plugins': {'clacoto@clacoto': [
            {'scope': 'user', 'installPath': str(tmp_path / 'cache-copy')}]}
         }), encoding='utf-8')
    before = _tree_state(data)
    env = {key: value for key, value in os.environ.items() if key != 'CLAUDE_PLUGIN_DATA'}
    env['HOME'] = str(home)
    foreign = tmp_path / 'foreign'
    foreign.mkdir()
    done = subprocess.run(
        ['sh', str(ROOT / 'hooks' / 'hook.sh'), 'session'],
        input=json.dumps({'cwd': str(foreign), 'source': 'startup'}).encode('utf-8'),
        capture_output=True, timeout=30, env=env, cwd=str(foreign))
    assert done.returncode == 0, done.stderr.decode('utf-8', errors='replace')
    assert done.stdout.startswith(b'{"hookSpecificOutput"'), done.stdout
    assert b'fix:' not in done.stdout                          # no failure noise from a checkout
    assert _tree_state(data) == before                   # byte-for-byte and mtime-for-mtime


def test_flock_releases_immediately_when_owner_is_killed(tmp_path):
    """A SIGKILLed lock owner releases the kernel flock at once; no stale-file wait remains."""
    lock = tmp_path / 'data' / 'venv-install.flock'
    code = (
        'import sys, time\n'
        'sys.path.insert(0, sys.argv[1])\n'
        'from claude_plugin.claude_plugin_venv import _venv_lock_acquire\n'
        'assert _venv_lock_acquire(sys.argv[2], 0)\n'
        'print("locked", flush=True)\n'
        'time.sleep(60)\n')
    proc = subprocess.Popen(
        [sys.executable, '-c', code, str(ROOT / 'scripts'), str(lock)],
        stdout=subprocess.PIPE, text=True,
        env={**os.environ, 'HOME': str(tmp_path / 'home')})
    try:
        assert proc.stdout.readline().strip() == 'locked'
    finally:
        proc.kill()
        proc.wait(timeout=5)
    try:
        assert claude_plugin_venv._venv_lock_acquire(lock, 0)
    finally:
        claude_plugin_venv._venv_lock_release(lock)


def test_old_pid_lock_dead_never_delays_live_is_bounded(tmp_path, monkeypatch):
    """Old-code lock: a dead pid never delays and is removed; a live pid sleeps out the fake bound."""
    monkeypatch.setattr(claude_plugin_venv, 'CLAUDE_PLUGIN_VENV_LEGACY_LOCK_WAIT', 0.4)
    sleeps = _fake_venv_clock(monkeypatch)
    dead = subprocess.Popen([sys.executable, '-c', 'pass'])
    dead.wait()
    data = _old_venv(tmp_path)
    lock = data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_LOCK_FILE
    lock.write_text(str(dead.pid), encoding='utf-8')
    calls = []

    def fake(cmd, **kw):
        calls.append([str(one) for one in cmd])
        _make_venv_python(cmd)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data, create_missing=False, run=fake)
    assert report['ok'], report                          # no wait: the pid is dead
    assert sleeps == []
    assert not lock.exists()
    assert (data / 'venvs' / 'current' / 'bin' / 'python').is_file()

    data2 = _old_venv(tmp_path / 'live')
    lock2 = data2 / claude_plugin_venv.CLAUDE_PLUGIN_VENV_LOCK_FILE
    lock2.write_text(str(os.getpid()), encoding='utf-8')  # a live old installer
    calls.clear()
    report2 = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data2, create_missing=False, run=fake)
    assert report2['action'] == 'running' and report2['ok'] and not calls, report2
    assert 'already running' in report2['line']               # kept serving, said once
    assert sleeps == [0.1, 0.1, 0.1, 0.1]
    assert lock2.exists() and lock2.read_text(encoding='utf-8') == str(os.getpid())
    assert (data2 / 'venv' / 'bin' / 'python').is_file()           # the old venv still serves

    # Once the old owner is gone, the next fast start clears the dead pid file and wraps the
    # legacy path for direct consumers.
    lock2.write_text(str(dead.pid), encoding='utf-8')
    repaired = claude_plugin_venv.claude_plugin_venv_ensure(
        ROOT, data2, now=5000.0)
    assert repaired['ok'] and repaired['action'] == 'stale', repaired
    current = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data2, create_missing=False, run=fake)
    assert current['ok'] and current['action'] == 'synced'
    assert sleeps == [0.1, 0.1, 0.1, 0.1]
    assert not lock2.exists()
    assert claude_plugin_venv.CLAUDE_PLUGIN_VENV_WRAPPER_MARK in (
        data2 / 'venv' / 'bin' / 'python').read_text(encoding='utf-8')


def test_legacy_lock_grace_and_stale_age_turn_old_locks_dead(tmp_path):
    """A pid-less lock dies after its grace, and any legacy lock dies after the stale age."""
    data = tmp_path / 'data'
    data.mkdir()
    lock = data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_LOCK_FILE
    lock.write_text('', encoding='utf-8')
    now = time.time()
    grace_old = now - claude_plugin_venv.CLAUDE_PLUGIN_VENV_LEGACY_LOCK_GRACE - 1
    os.utime(lock, (grace_old, grace_old))
    assert claude_plugin_venv._venv_legacy_lock_state(data) == ('dead', None)
    lock.write_text(str(os.getpid()), encoding='utf-8')
    stale_old = now - claude_plugin_venv.CLAUDE_PLUGIN_VENV_LOCK_STALE - 1
    os.utime(lock, (stale_old, stale_old))
    assert claude_plugin_venv._venv_legacy_lock_state(data) == ('dead', os.getpid())


def test_sync_lock_held_waits_the_bound_then_uses_the_present_venv(tmp_path, monkeypatch):
    """A held build lock makes sync sleep out the fake bound, then keep the present venv."""
    data = _old_venv(tmp_path)
    sleeps = _fake_venv_clock(monkeypatch)
    real_fcntl = claude_plugin_venv.fcntl

    def blocked_flock(*args, **kwargs):
        raise BlockingIOError

    monkeypatch.setattr(claude_plugin_venv, 'fcntl', SimpleNamespace(
        flock=blocked_flock, LOCK_EX=real_fcntl.LOCK_EX, LOCK_NB=real_fcntl.LOCK_NB,
        LOCK_UN=real_fcntl.LOCK_UN))
    calls = []

    def fake(cmd, **kw):
        calls.append([str(one) for one in cmd])
        raise AssertionError(f'unexpected install while the lock is held: {cmd}')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data, create_missing=False, run=fake, wait_seconds=0.6)
    assert report['ok'] and report['action'] == 'running', report   # present venv answers
    assert calls == []
    assert sleeps == [0.05] * 12


def test_old_root_never_replaces_newer_venv(tmp_path, monkeypatch):
    """An older root keeps the newer venv, installs nothing, and speaks reload once."""
    newer_root = _root(tmp_path / 'newer', version='9.9.9', pinned='one\n')
    newer_stamp = claude_plugin_venv.claude_plugin_venv_stamp(newer_root)
    data = _versioned_current(tmp_path, newer_stamp)
    old_root = _root(tmp_path / 'older', version='1.0.0', pinned='one\n')

    def fake(cmd, **kw):
        raise AssertionError(f'unexpected install: {cmd}')

    monkeypatch.setattr(claude_plugin_venv, '_venv_spawn_build', lambda *a, **k: fake('spawn'))
    report = claude_plugin_venv.claude_plugin_venv_sync(old_root, data, run=fake)
    assert report['ok'] and report['action'] == 'newer', report
    assert 'reload plugins' in report['line']
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == newer_stamp
    first = claude_plugin_venv.claude_plugin_venv_ensure(old_root, data, now=10.0)
    assert first['ok'] and first['action'] == 'newer'
    assert 'reload plugins' in first['line']
    second = claude_plugin_venv.claude_plugin_venv_ensure(old_root, data, now=11.0)
    assert second['line'] == ''


def test_equal_version_different_hash_refreshes_and_keeps_previous_generation(tmp_path):
    """At equal versions an explicit refresh installs the new digest; the previous generation stays."""
    first_root = _root(tmp_path / 'first', version='1.0.0', pinned='one\n')
    data = _old_venv(tmp_path)

    def first_fake(cmd, **kw):
        _make_venv_python(cmd)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    first = claude_plugin_venv.claude_plugin_venv_sync(first_root, data, run=first_fake)
    assert first['ok'], first
    first_stamp = claude_plugin_venv.claude_plugin_venv_stamp(first_root)
    second_root = _root(tmp_path / 'second', version='1.0.0', pinned='two\n')
    second_stamp = claude_plugin_venv.claude_plugin_venv_stamp(second_root)
    assert second_stamp != first_stamp and second_stamp.startswith('1.0.0@')
    second = claude_plugin_venv.claude_plugin_venv_sync(
        second_root, data,
        run=lambda cmd, **kw: (_make_venv_python(cmd),
                               SimpleNamespace(returncode=0, stdout='', stderr=''))[1])
    assert second['ok'], second
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == second_stamp
    venvs = data / 'venvs'
    assert (venvs / first_stamp / 'bin' / 'python').is_file()      # previous generation stays
    assert (venvs / second_stamp / 'bin' / 'python').is_file()
    assert (venvs / 'current').is_symlink()

    old_time = time.time() - 25 * 3600
    os.utime(venvs / first_stamp, (old_time, old_time))
    third_root = _root(tmp_path / 'third', version='1.0.0', pinned='three\n')
    third_stamp = claude_plugin_venv.claude_plugin_venv_stamp(third_root)
    third = claude_plugin_venv.claude_plugin_venv_sync(
        third_root, data,
        run=lambda cmd, **kw: (_make_venv_python(cmd),
                               SimpleNamespace(returncode=0, stdout='', stderr=''))[1])
    assert third['ok'], third
    assert (venvs / first_stamp).is_dir()                          # finished: never removed
    assert (venvs / second_stamp).is_dir()                         # previous: kept
    assert (venvs / third_stamp / 'bin' / 'python').is_file()


def test_ten_concurrent_syncs_install_once(tmp_path):
    """Ten simultaneous explicit syncs share one versioned build and one install pass."""
    data = _old_venv(tmp_path)
    calls = []
    guard = threading.Lock()

    def fake(cmd, **kw):
        _make_venv_python(cmd)
        with guard:
            calls.append([str(one) for one in cmd])
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    def one_start(_):
        return claude_plugin_venv.claude_plugin_venv_sync(
            ROOT, data, create_missing=False, run=fake, wait_seconds=10)

    with ThreadPoolExecutor(max_workers=10) as pool:
        reports = list(pool.map(one_start, range(10)))
    assert all(one['ok'] for one in reports), reports
    assert sum(1 for cmd in calls if '-m' in cmd and 'venv' in cmd) == 1
    assert sum(1 for cmd in calls if '-r' in cmd) == 1
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    assert (data / 'venvs' / stamp / 'bin' / 'python').is_file()
    assert (data / 'venvs' / 'current').is_symlink()


def test_twenty_stale_hooks_with_dead_lock_start_at_once(tmp_path, monkeypatch):
    """The round-3 incident shape: stale venv, dead old lock, degraded marker — 20 hooks, 0 builds."""
    data = _old_venv(tmp_path)
    dead = subprocess.Popen([sys.executable, '-c', 'pass'])
    dead.wait()
    lock = data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_LOCK_FILE
    lock.write_text(str(dead.pid), encoding='utf-8')
    claude_plugin_venv.claude_plugin_venv_degraded_write(
        data, claude_plugin_venv.claude_plugin_venv_stamp(ROOT), ts=time.time(),
        error='another session is syncing the plugin venv')
    spawns = []

    def record_spawn(*args, **kwargs):
        spawns.append(args)
        return True

    monkeypatch.setattr(claude_plugin_venv, '_venv_spawn_build', record_spawn)

    waits = []                               # a wait is a call to sleep, not a number of seconds
    monkeypatch.setattr(claude_plugin_venv.time, 'sleep', waits.append)

    def one_start(_):
        return claude_plugin_venv.claude_plugin_venv_ensure(ROOT, data)

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(one_start, range(20)))
    assert all(report['ok'] and report['action'] == 'stale' for report in results), results
    assert waits == []                                     # no wait, no 4-minute hang
    assert spawns == []                                    # the working venv serves as is


def test_twenty_first_installs_share_one_build(tmp_path, monkeypatch):
    """Without any working venv the background builders are many but the install pass is one."""
    data = tmp_path / 'data'
    data.mkdir()
    fakebin = tmp_path / 'fakebin'
    fakebin.mkdir()
    build_log = tmp_path / 'builds'
    fake_python = tmp_path / 'fake-python'
    fake_python.write_text(
        '#!/bin/sh\n'
        f'printf "%s\\n" "$*" >> {build_log}\n'
        'target="$3"\n'
        'mkdir -p "$target/bin"\n'
        'printf "#!/bin/sh\\nexit 0\\n" > "$target/bin/python"\n'
        'chmod +x "$target/bin/python"\n'
        'sleep 0.3\n'
        'exit 0\n', encoding='utf-8')
    fake_python.chmod(0o755)
    monkeypatch.setenv('PATH', str(fakebin) + os.pathsep + os.environ.get('PATH', ''))
    with ThreadPoolExecutor(max_workers=20) as pool:
        started = list(pool.map(
            lambda _: claude_plugin_venv.claude_plugin_venv_refresh_start(
                ROOT, data, python=str(fake_python)), range(20)))
    assert any(started)
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if (data / 'venvs' / 'current').is_symlink():
            break
        time.sleep(0.05)
    assert (data / 'venvs' / 'current' / 'bin' / 'python').is_file()
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == stamp
    builds = build_log.read_text(encoding='utf-8').splitlines() if build_log.exists() else []
    assert len([one for one in builds if '-m venv' in one]) == 1


def test_first_install_refresh_starts_one_detached_build(tmp_path):
    """`refresh_start` spawns one builder for a machine without a venv and returns at once."""
    data = tmp_path / 'data'
    data.mkdir()
    fake_python = tmp_path / 'fake-python'
    fake_python.write_text(
        '#!/bin/sh\n'
        'target="$3"\n'
        'mkdir -p "$target/bin"\n'
        'printf "#!/bin/sh\\nexit 0\\n" > "$target/bin/python"\n'
        'chmod +x "$target/bin/python"\n'
        'exit 0\n', encoding='utf-8')
    fake_python.chmod(0o755)
    started = claude_plugin_venv.claude_plugin_venv_refresh_start(
        ROOT, data, python=str(fake_python))
    assert started, started                                   # a detached builder was started
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    wrapper = data / 'venv' / 'bin' / 'python'
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:                        # the wrapper is the builder's last file
        if claude_plugin_venv.claude_plugin_venv_stamp_read(data) == stamp and wrapper.is_file():
            break
        time.sleep(0.05)
    assert (data / 'venvs' / 'current' / 'bin' / 'python').is_file()
    assert claude_plugin_venv.CLAUDE_PLUGIN_VENV_WRAPPER_MARK in wrapper.read_text(encoding='utf-8')
    # A working venv now exists: refresh stays quiet and starts nothing.
    assert claude_plugin_venv.claude_plugin_venv_refresh_start(ROOT, data) is False


def test_killed_build_is_not_current_and_next_start_recovers(tmp_path):
    """A killed install never marks its partial venv current; the next sync rebuilds cleanly."""
    root = _root(tmp_path / 'plugin-build', version='2.0.0', pinned='one\n')
    data = tmp_path / 'data'
    data.mkdir(parents=True)
    fakebin = tmp_path / 'fakebin'
    fakebin.mkdir()
    marker = tmp_path / 'install-started'
    fake_python = tmp_path / 'fake-python'
    fake_python.write_text(
        '#!/bin/sh\n'
        'target="$3"\n'
        'mkdir -p "$target/bin"\n'
        'printf "#!/bin/sh\\nexit 0\\n" > "$target/bin/python"\n'
        'chmod +x "$target/bin/python"\n'
        'exit 0\n', encoding='utf-8')
    fake_python.chmod(0o755)
    fake_uv = fakebin / 'uv'
    fake_uv.write_text(
        '#!/bin/sh\n'
        f'touch {marker}\n'
        'sleep 60\n', encoding='utf-8')
    fake_uv.chmod(0o755)
    env = {**os.environ, 'HOME': str(tmp_path / 'home'), 'CLAUDE_PLUGIN_DATA': str(data),
           'PATH': str(fakebin) + os.pathsep + os.environ.get('PATH', '')}
    code = (
        'import sys\n'
        'sys.path.insert(0, sys.argv[1])\n'
        'from claude_plugin.claude_plugin_venv import claude_plugin_venv_sync\n'
        'r = claude_plugin_venv_sync(sys.argv[2], sys.argv[3], create_missing=True,\n'
        '                           wait_seconds=0, python=sys.argv[4])\n'
        'raise SystemExit(0 if r.get("ok") else 1)\n')
    child = subprocess.Popen(
        [sys.executable, '-c', code, str(ROOT / 'scripts'), str(root), str(data),
         str(fake_python)],
        start_new_session=True, env=env)
    try:
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert marker.exists(), 'the fake install did not start'
    finally:
        os.killpg(child.pid, 9)
        child.wait(timeout=5)
    assert not (data / 'venvs' / 'current').exists()
    assert not (data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_STAMP_FILE).exists()

    calls = []

    def fake(cmd, **kw):
        calls.append([str(one) for one in cmd])
        _make_venv_python(cmd)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        root, data, create_missing=True, run=fake, wait_seconds=2)
    assert report['ok'], report
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(root)
    assert (data / 'venvs' / 'current' / 'bin' / 'python').is_file()
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == stamp
    assert calls and any('-m' in one and 'venv' in one for one in calls)


def test_killed_spawner_leaves_the_detached_builder_running(tmp_path):
    """SIGKILLing the hook's process group leaves the detached build running and current switching."""
    data = tmp_path / 'data'
    data.mkdir()
    fakebin = tmp_path / 'fakebin'
    fakebin.mkdir()
    marker = tmp_path / 'build-started'
    fake_python = tmp_path / 'fake-python'
    fake_python.write_text(
        '#!/bin/sh\n'
        f'if [ ! -f {marker} ]; then touch {marker}; fi\n'
        'target="$3"\n'
        'mkdir -p "$target/bin"\n'
        'printf "#!/bin/sh\\nexit 0\\n" > "$target/bin/python"\n'
        'chmod +x "$target/bin/python"\n'
        'sleep 2.0\n'
        'exit 0\n', encoding='utf-8')
    fake_python.chmod(0o755)
    env = {**os.environ, 'HOME': str(tmp_path / 'home'), 'CLAUDE_PLUGIN_DATA': str(data)}
    helper_code = (
        'import sys\n'
        'sys.path.insert(0, sys.argv[1])\n'
        'from claude_plugin.claude_plugin_venv import claude_plugin_venv_refresh_start\n'
        'claude_plugin_venv_refresh_start(sys.argv[2], sys.argv[3], python=sys.argv[4])\n')
    helper = subprocess.Popen(
        [sys.executable, '-c', helper_code, str(ROOT / 'scripts'), str(ROOT),
         str(data), str(fake_python)],
        start_new_session=True, env=env, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert marker.exists(), 'the fake build did not start'
        os.killpg(helper.pid, 9)
        helper.wait(timeout=5)
    finally:
        if helper.poll() is None:
            os.killpg(helper.pid, 9)
            helper.wait(timeout=5)
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if claude_plugin_venv.claude_plugin_venv_stamp_read(data) == stamp and \
                (data / 'venvs' / 'current').is_symlink():
            break
        time.sleep(0.05)
    assert (data / 'venvs' / 'current' / 'bin' / 'python').is_file()
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == stamp


def test_new_venv_survives_old_legacy_stamp_downgrade(tmp_path, monkeypatch):
    """The old code rewriting the shared legacy stamp cannot select an older venv for new code."""
    data = _old_venv(tmp_path)

    def fake(cmd, **kw):
        _make_venv_python(cmd)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(ROOT, data, run=fake)
    assert report['ok'], report
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    target = data / 'venvs' / stamp
    wrapper = data / 'venv' / 'bin' / 'python'
    assert target.is_dir() and wrapper.is_file()
    assert claude_plugin_venv.CLAUDE_PLUGIN_VENV_WRAPPER_MARK in wrapper.read_text(
        encoding='utf-8')
    # The old code keeps its own legacy stamp/venv: overwrite the mirror and the legacy files.
    (data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_STAMP_FILE).write_text(
        '0.1.115@deadbeef', encoding='utf-8')
    (data / 'venv' / 'legacy-mutated').write_text('old session', encoding='utf-8')

    def refuse(cmd, **kw):
        raise AssertionError(f'unexpected install after old code changed legacy state: {cmd}')

    monkeypatch.setattr(claude_plugin_venv, '_venv_spawn_build', lambda *a, **k: refuse('spawn'))
    report2 = claude_plugin_venv.claude_plugin_venv_ensure(ROOT, data)
    # The generation's own stamp is what counts: the legacy mirror alone cannot demote it.
    assert report2['ok'] and report2['action'] == 'current', report2
    assert target.is_dir() and (target / 'bin' / 'python').is_file()


def test_session_cleanup_never_removes_a_finished_generation(tmp_path, monkeypatch):
    """Session start cleans its own unfinished leftovers but every finished generation stays."""
    data = _versioned_current(tmp_path, '1.0.0@one')
    venvs = data / 'venvs'
    previous = venvs / 'previous@one'
    old = venvs / 'old@one'
    live = venvs / 'live@one'
    for name, one in (('previous', previous), ('old', old), ('live', live)):
        _make_generation(one, f'1.0.0@{name}')
    old_time = time.time() - 25 * 3600
    for one in (previous, old, live):
        os.utime(one, (old_time, old_time))
    unfinished = venvs / 'unfinished@one'
    (unfinished / 'bin').mkdir(parents=True)
    (unfinished / 'bin' / 'python').write_text('', encoding='utf-8')
    stale = venvs / '.current-stale'
    stale.write_text('', encoding='utf-8')
    proc = subprocess.Popen(
        [sys.executable, '-c', 'import time; time.sleep(60)'],
        env={**os.environ, 'VIRTUAL_ENV': str(live)})
    try:
        deadline = time.monotonic() + 5
        environ = Path(claude_plugin_venv.CLAUDE_PLUGIN_VENV_PROC) / str(proc.pid) / 'environ'
        while time.monotonic() < deadline:
            try:
                if f'VIRTUAL_ENV={live}'.encode() in environ.read_bytes():
                    break
            except OSError:
                pass
            time.sleep(0.02)
        lock = claude_plugin_venv._venv_lock_file(data)
        assert claude_plugin_venv._venv_lock_acquire(lock, 0)
        try:
            claude_plugin_venv._venv_cleanup_children(data, keep={'previous@one'})
        finally:
            claude_plugin_venv._venv_lock_release(lock)
        assert previous.is_dir() and live.is_dir() and old.is_dir()
        assert not unfinished.exists() and not stale.exists()
    finally:
        proc.kill()
        proc.wait(timeout=5)

    lock = claude_plugin_venv._venv_lock_file(data)
    assert claude_plugin_venv._venv_lock_acquire(lock, 0)
    try:
        claude_plugin_venv._venv_cleanup_children(data)
    finally:
        claude_plugin_venv._venv_lock_release(lock)
    assert previous.is_dir() and live.is_dir() and old.is_dir()

    unknown = venvs / 'unknown@one'
    _make_generation(unknown, '1.0.0@unknown')
    os.utime(unknown, (old_time, old_time))
    monkeypatch.setattr(claude_plugin_venv, '_venv_live_generations', lambda data: None)
    lock = claude_plugin_venv._venv_lock_file(data)
    assert claude_plugin_venv._venv_lock_acquire(lock, 0)
    try:
        claude_plugin_venv._venv_cleanup_children(data)
    finally:
        claude_plugin_venv._venv_lock_release(lock)
    assert unknown.is_dir()


def test_release_cleanup_reports_old_and_removes_nothing(tmp_path, monkeypatch):
    """Green-release cleanup names and sizes the old ones with one command and removes nothing."""
    data = _versioned_current(tmp_path, '1.0.0@current')
    venvs = data / 'venvs'
    old_time = time.time()
    for index in range(4):
        target = venvs / f'1.0.0@old-{index}'
        _make_generation(target, f'1.0.0@old-{index}')
        (target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE).write_text(
            json.dumps(_release(f'1.0.0@old-{index}', [])), encoding='utf-8')
        stamp_time = old_time - (4 - index) * 3600
        os.utime(target, (stamp_time, stamp_time))
    monkeypatch.setattr(claude_plugin_venv, '_venv_live_generations',
                                        lambda data: {'1.0.0@old-0'})
    report = claude_plugin_venv.claude_plugin_venv_release_cleanup(data)

    assert report['ok'], report
    assert (venvs / 'current').is_symlink()
    for index in range(4):
        assert (venvs / f'1.0.0@old-{index}').is_dir()
    assert report['removed'] == []
    assert report['old'] == ['1.0.0@old-1']
    assert report['bytes'] == report['sizes']['1.0.0@old-1'] > 0
    assert '1.0.0@old-1' in report['line']
    assert 'cct deploy_.deploy_env --apply' in report['line']


def test_release_cleanup_keeps_previous_under_a_fresh_sibling_name(tmp_path, monkeypatch):
    """A previous generation stored under a fresh sibling name is still the way back and is not reported."""
    data = _versioned_current(tmp_path, '1.0.0@current')
    venvs = data / 'venvs'
    previous = venvs / '1.0.0@previous~42'
    _make_generation(previous, '1.0.0@previous')
    (previous / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE).write_text(
        json.dumps(_release('1.0.0@previous', [])), encoding='utf-8')
    old_time = time.time()
    for index in range(3):
        older = venvs / f'1.0.0@older-{index}'
        _make_generation(older, f'1.0.0@older-{index}')
        (older / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE).write_text(
            json.dumps(_release(f'1.0.0@older-{index}', [])), encoding='utf-8')
        os.utime(older, (old_time - (index + 1) * 60, old_time - (index + 1) * 60))
    monkeypatch.setattr(claude_plugin_venv, '_venv_live_generations', lambda data: set())
    report = claude_plugin_venv.claude_plugin_venv_release_cleanup(
        data, previous='1.0.0@previous')

    assert report['ok'] and report['old'] == ['1.0.0@older-2'], report
    assert previous.is_dir()
    assert all((venvs / f'1.0.0@older-{index}').is_dir() for index in range(3))


def test_release_cleanup_leaves_unknown_generations_alone(tmp_path, monkeypatch):
    """A generation without a release list is unknown: previous and older both stay unreported."""
    data = _versioned_current(tmp_path, '1.0.0@current')
    for name in ('1.0.0@previous', '1.0.0@older'):
        _make_generation(data / 'venvs' / name, name)
    monkeypatch.setattr(claude_plugin_venv, '_venv_live_generations', lambda data: set())
    report = claude_plugin_venv.claude_plugin_venv_release_cleanup(data, previous='1.0.0@previous')

    assert report['ok'] and report['removed'] == [] and report['old'] == [], report
    assert (data / 'venvs' / '1.0.0@previous').is_dir()
    assert (data / 'venvs' / '1.0.0@older').is_dir()


def test_cleanup_logs_when_more_than_four_generations_stay(tmp_path):
    """Five recent generations stay and the install log gets one warning line."""
    data = _versioned_current(tmp_path, '1.0.0@one')
    venvs = data / 'venvs'
    for index in range(4):
        _make_generation(venvs / f'keep-{index}@one', f'1.0.0@keep{index}')
    lock = claude_plugin_venv._venv_lock_file(data)
    assert claude_plugin_venv._venv_lock_acquire(lock, 0)
    try:
        claude_plugin_venv._venv_cleanup_children(data)
    finally:
        claude_plugin_venv._venv_lock_release(lock)
    generations = [one for one in venvs.iterdir() if one.is_dir() and not one.is_symlink()]
    assert len(generations) == 5
    log = (data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_LOG_FILE).read_text(encoding='utf-8')
    assert 'keeping 5 plugin venv generations' in log


def test_first_migration_carries_legacy_distribution_and_console_script(tmp_path):
    """The first sync carries legacy packages and scripts, verifies the import, then switches."""
    data = _old_venv(tmp_path)
    site = data / 'venv' / 'lib' / 'python3.11' / 'site-packages'
    legacy_script = data / 'venv' / 'bin' / 'demo-script'
    _make_dist_info(site, 'demo-pkg', '1.0', 'demo_pkg', 'carried-ok',
                    script='demo-script',
                    shebang=str(data / 'venv' / 'bin' / 'python'))
    calls = []

    def fake(cmd, **kw):
        calls.append([str(one) for one in cmd])
        _make_venv_python(cmd)
        if '-m' in cmd and 'venv' in cmd:
            target_site = Path(str(cmd[-1])) / 'lib' / 'python3.11' / 'site-packages'
            target_site.mkdir(parents=True, exist_ok=True)
            python = Path(str(cmd[-1])) / 'bin' / 'python'
            python.write_text(
                '#!/bin/sh\n'
                f'PYTHONPATH={shlex.quote(str(target_site))} '
                f'exec {shlex.quote(sys.executable)} "$@"\n', encoding='utf-8')
            python.chmod(0o755)
        if '-c' in cmd:
            return SimpleNamespace(returncode=0, stdout='', stderr='')
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(ROOT, data, run=fake)
    assert report['ok'], report
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    target = data / 'venvs' / stamp
    target_site = target / 'lib' / 'python3.11' / 'site-packages'
    assert (target_site / 'demo_pkg' / '__init__.py').is_file()
    assert (target_site / 'demo-pkg-1.0.dist-info' / 'METADATA').is_file()
    target_script = target / 'bin' / 'demo-script'
    assert target_script.read_text(encoding='utf-8').splitlines()[0] == \
        f'#!{target / "bin" / "python"}'
    # The switch waits for the carried import to verify in the new venv.
    verifies = [one for one in calls if '-c' in one and 'importlib' in ' '.join(one)]
    probes = [one for one in calls if '-c' in one and 'clacoto_tools' in ' '.join(one)]
    assert verifies and verifies[-1] not in probes
    env = {key: value for key, value in os.environ.items() if key != 'CLAUDE_PLUGIN_DATA'}
    env['HOME'] = str(tmp_path / 'home')
    legacy_run = subprocess.run([str(legacy_script)], capture_output=True, text=True,
                                timeout=10, env=env)
    assert legacy_run.returncode == 0, legacy_run.stderr
    assert legacy_run.stdout.strip() == 'carried-ok'
    target_run = subprocess.run([str(target_script)], capture_output=True, text=True,
                                timeout=10, env=env)
    assert target_run.returncode == 0, target_run.stderr
    assert target_run.stdout.strip() == 'carried-ok'
    log = (data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_LOG_FILE).read_text(encoding='utf-8')
    assert 'carried over distribution demo-pkg' in log


def test_carry_over_skips_pinned_and_takes_newest_duplicate(tmp_path):
    """A pinned distribution is not copied; two dist-info dirs of one package resolve newest."""
    root = _root(tmp_path, version='1.0.0', pinned='demo-pkg==1.0\n')
    data = _old_venv(tmp_path)
    site = data / 'venv' / 'lib' / 'python3.11' / 'site-packages'
    _make_dist_info(site, 'demo-pkg', '1.0', 'demo_pkg', 'pinned')
    old_dist = _make_dist_info(site, 'extra-pkg', '1.0', 'extra_pkg', 'old')
    new_dist = _make_dist_info(site, 'extra-pkg', '2.0', 'extra_pkg', 'new')
    os.utime(old_dist, (time.time() - 100, time.time() - 100))
    os.utime(new_dist, (time.time() - 10, time.time() - 10))

    def fake(cmd, **kw):
        _make_venv_python(cmd)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(root, data, run=fake)
    assert report['ok'], report
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(root)
    target_site = data / 'venvs' / stamp / 'lib' / 'python3.11' / 'site-packages'
    assert (target_site / 'extra_pkg' / '__init__.py').read_text(
        encoding='utf-8').strip() == "VALUE = 'new'"
    assert (target_site / 'extra-pkg-2.0.dist-info').is_dir()
    assert not (target_site / 'extra-pkg-1.0.dist-info').exists()
    assert not (target_site / 'demo_pkg').exists()
    assert not (target_site / 'demo-pkg-1.0.dist-info').exists()
    log = (data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_LOG_FILE).read_text(encoding='utf-8')
    assert 'carried over distribution extra-pkg' in log
    assert 'demo-pkg' not in log


def test_carry_over_copy_failure_blocks_the_switch(tmp_path, monkeypatch):
    """A distribution that cannot be copied: the old venv stays active, the switch never happens."""
    data = _old_venv(tmp_path)
    site = data / 'venv' / 'lib' / 'python3.11' / 'site-packages'
    _make_dist_info(site, 'demo-pkg', '1.0', 'demo_pkg', 'ok')
    legacy_python = data / 'venv' / 'bin' / 'python'
    legacy_python.write_text(f'#!/bin/sh\nexec {sys.executable} "$@"\n', encoding='utf-8')
    legacy_python.chmod(0o755)
    before = claude_plugin_venv.claude_plugin_venv_stamp_read(data)

    def fail(*args, **kwargs):
        raise OSError('carry boom')

    monkeypatch.setattr(claude_plugin_venv, '_venv_copy_file', fail)

    def fake(cmd, **kw):
        _make_venv_python(cmd, execute=True)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(ROOT, data, run=fake)
    assert not report['ok'] and report['action'] == 'failed', report
    assert 'carry-over failed' in report['line'] and '\n' not in report['line']
    assert not (data / 'venvs' / 'current').exists()            # the old venv is still in charge
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == before
    assert claude_plugin_venv.CLAUDE_PLUGIN_VENV_WRAPPER_MARK not in legacy_python.read_text(
        encoding='utf-8')                                       # legacy path untouched
    ensure = claude_plugin_venv.claude_plugin_venv_ensure(ROOT, data)
    assert ensure['ok'] and ensure['action'] == 'stale', ensure  # the old service stays up
    log = (data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_LOG_FILE).read_text(encoding='utf-8')
    assert 'carry-over failed for distribution demo-pkg' in log
    assert 'carry boom' in log


def test_carried_import_failure_blocks_the_switch(tmp_path, monkeypatch):
    """Carried files that do not import: the switch is blocked, the old venv stays in charge."""
    data = _old_venv(tmp_path)
    site = data / 'venv' / 'lib' / 'python3.11' / 'site-packages'
    _make_dist_info(site, 'demo-pkg', '1.0', 'demo_pkg', 'ok')
    before = claude_plugin_venv.claude_plugin_venv_stamp_read(data)
    monkeypatch.setattr(claude_plugin_venv, '_venv_carry_verify',
                        lambda python, imports, run=None: ['demo_pkg'])

    def fake(cmd, **kw):
        _make_venv_python(cmd)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(ROOT, data, run=fake)
    assert not report['ok'] and report['action'] == 'failed', report
    assert 'demo_pkg' in report['line'] and '\n' not in report['line']
    assert not (data / 'venvs' / 'current').exists()            # nothing switched in
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == before
    ensure = claude_plugin_venv.claude_plugin_venv_ensure(ROOT, data)
    assert ensure['ok'] and ensure['action'] == 'stale', ensure


@pytest.mark.parametrize('layout', ['py_to_py3', 'py3_to_py', 'py311_to_py3', 'absolute', 'plain'])
def test_wrapper_layouts_never_loop_under_syncing_flag(tmp_path, layout):
    """Every legacy link layout: with the syncing flag every python name runs the REAL base once."""
    data = tmp_path / 'data'
    bin_dir = data / 'venv' / 'bin'
    bin_dir.mkdir(parents=True)
    real = _interp(bin_dir / 'real-interpreter', 'BASE')       # the real base interpreter
    if layout == 'py_to_py3':
        _interp(bin_dir / 'python3', 'BASE')
        (bin_dir / 'python').symlink_to('python3')
    elif layout == 'py3_to_py':
        _interp(bin_dir / 'python', 'BASE')
        (bin_dir / 'python3').symlink_to('python')
    elif layout == 'py311_to_py3':
        _interp(bin_dir / 'python3', 'BASE')
        (bin_dir / 'python3.11').symlink_to('python3')
        (bin_dir / 'python').symlink_to('python3')
    elif layout == 'absolute':
        (bin_dir / 'python').symlink_to(real)
        (bin_dir / 'python3').symlink_to(real)
    else:
        _interp(bin_dir / 'python', 'BASE')
        _interp(bin_dir / 'python3', 'BASE')
    assert claude_plugin_venv._venv_wrapper_install(data, str(_interp(
        tmp_path / 'base-python', 'BASE')))
    legacy = bin_dir / 'python-legacy'
    assert legacy.is_file() and not claude_plugin_venv._venv_is_wrapper(legacy.resolve())
    for name in ('python', 'python3', 'python3.11'):
        one = bin_dir / name
        if one.exists() and not one.is_symlink():
            assert claude_plugin_venv._venv_is_wrapper(one), (layout, name)
    syncing = {key: value for key, value in os.environ.items()
               if key != 'CLAUDE_PLUGIN_DATA'}
    syncing['CLACOTO_PLUGIN_VENV_SYNCING'] = '1'
    for name in ('python', 'python3', 'python3.11'):
        one = bin_dir / name
        if not one.exists():
            continue
        done = subprocess.run([str(one), '-c', 'pass'], capture_output=True,
                              timeout=10, env=syncing)          # a loop would time out
        assert done.returncode == 0, (layout, name, done.stderr)
        assert b'BASE' in done.stdout, (layout, name, done)
    # Without the flag every name routes into the current generation.
    current_bin = data / 'venvs' / 'current' / 'bin'
    current_bin.mkdir(parents=True)
    _interp(current_bin / 'python', 'CURRENT')
    plain = {key: value for key, value in os.environ.items() if key != 'CLAUDE_PLUGIN_DATA'}
    for name in ('python', 'python3', 'python3.11'):
        one = bin_dir / name
        if not one.exists():
            continue
        done = subprocess.run([str(one), '-c', 'pass'], capture_output=True,
                              timeout=10, env=plain)
        assert done.returncode == 0 and b'CURRENT' in done.stdout, (layout, name, done)
    assert not claude_plugin_venv._venv_legacy_python_needs_wrapper(data)


def test_old_rename_bug_python_legacy_link_is_repaired(tmp_path):
    """The round-3 bug: `python-legacy` pointing back at the dispatcher is a loop — repaired."""
    data = tmp_path / 'data'
    bin_dir = data / 'venv' / 'bin'
    bin_dir.mkdir(parents=True)
    _interp(bin_dir / 'python3', 'BASE')
    (bin_dir / 'python').symlink_to('python3')
    assert claude_plugin_venv._venv_wrapper_install(data, str(_interp(
        tmp_path / 'base-python', 'BASE')))
    (bin_dir / 'python-legacy').unlink()
    (bin_dir / 'python-legacy').symlink_to('python3')            # what the old rename left behind
    assert claude_plugin_venv._venv_legacy_python_needs_wrapper(data)
    assert claude_plugin_venv._venv_wrapper_install(data, str(tmp_path / 'base-python'))
    assert not claude_plugin_venv._venv_legacy_python_needs_wrapper(data)
    syncing = {key: value for key, value in os.environ.items()
               if key != 'CLAUDE_PLUGIN_DATA'}
    syncing['CLACOTO_PLUGIN_VENV_SYNCING'] = '1'
    done = subprocess.run([str(bin_dir / 'python'), '-c', 'pass'], capture_output=True,
                          timeout=10, env=syncing)               # 4 minutes of spinning before
    assert done.returncode == 0 and b'BASE' in done.stdout, done


# ------------------------------------------------------------------ release builder

_TINY_IDENTITY = {
    'GIT_AUTHOR_NAME': 'Test Author', 'GIT_AUTHOR_EMAIL': 'author@example.com',
    'GIT_COMMITTER_NAME': 'Test Author', 'GIT_COMMITTER_EMAIL': 'author@example.com',
}

_TINY_BACKEND = '''import base64, hashlib, pathlib, re, zipfile


def _meta():
    text = pathlib.Path('pyproject.toml').read_text(encoding='utf-8')
    name = re.search(r'(?m)^name\\s*=\\s*"([^"]+)"', text).group(1)
    version = re.search(r'(?m)^version\\s*=\\s*"([^"]+)"', text).group(1)
    return name, version


def get_requires_for_build_wheel(config_settings=None):
    return []


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    name, version = _meta()
    dist = name.replace('-', '_')
    root = pathlib.Path('.')
    files = []
    for path in sorted(root.rglob('*.py')):
        if path.name == 'backend.py':
            continue
        files.append((path.as_posix(), path.read_bytes()))
    metadata = f'Metadata-Version: 2.1\\nName: {name}\\nVersion: {version}\\n'.encode()
    files.append((f'{dist}-{version}.dist-info/METADATA', metadata))
    files.append((f'{dist}-{version}.dist-info/WHEEL',
                  b'Wheel-Version: 1.0\\nGenerator: tiny\\nRoot-Is-Purelib: true\\n'
                  b'Tag: py3-none-any\\n'))
    records = []
    for rel, data in files:
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()
        records.append(f'{rel},sha256={digest},{len(data)}')
    records.append(f'{dist}-{version}.dist-info/RECORD,,')
    wheel = pathlib.Path(wheel_directory) / f'{dist}-{version}-py3-none-any.whl'
    with zipfile.ZipFile(wheel, 'w') as z:
        for rel, data in files:
            z.writestr(rel, data)
        z.writestr(f'{dist}-{version}.dist-info/RECORD', '\\n'.join(records) + '\\n')
    return wheel.name
'''


def test_release_build_installs_only_the_release_list_and_copies_it(tmp_path):
    """A release build is a fresh generation from the list; no current, no carry-over, list inside."""
    _root_dir, core, core_commit = _tiny_repo(
        tmp_path / 'core', 'clacoto', '0.1.0',
        {'clacoto/__init__.py': '__version__ = "0.1.0"\n',
         'clacoto/text_/__init__.py': '',
         'clacoto/text_/text_short.py': 'def text_short(value=""):\n    return value\n',
         'clacoto_tools/__init__.py': 'VALUE = "ok"\n'})
    data = tmp_path / 'data'
    release = _release('0.1.0@release', [_core_row(core, core_commit)])
    report = claude_plugin_venv.claude_plugin_venv_release_build(data, release, timeout=120)

    assert report['ok'], report
    target = data / 'venvs' / '0.1.0@release'
    assert target.is_dir()
    assert not (data / 'venvs' / 'current').exists()
    assert json.loads((target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE).read_text(
        encoding='utf-8')) == release
    assert (target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE).read_text(
        encoding='utf-8').strip() == '0.1.0@release'
    done = subprocess.run([str(target / 'bin' / 'python'), '-c',
                           'import clacoto, clacoto_tools, clacoto.text_; print(clacoto.__version__)'],
                          capture_output=True, text=True, timeout=60,
                          env={**os.environ, 'PYTHONPATH': ''})
    assert done.returncode == 0 and done.stdout.strip() == '0.1.0', done.stderr


def test_release_probe_sees_the_environment_and_never_the_sources_beside_it(tmp_path, monkeypatch):
    """Sources on the caller's PYTHONPATH neither hide a broken environment nor break a good one."""
    _root_dir, core, core_commit = _tiny_repo(
        tmp_path / 'core', 'clacoto', '0.1.0',
        {'clacoto/__init__.py': '', 'clacoto_tools/__init__.py': ''})
    good = tmp_path / 'good'
    (good / 'clacoto' / 'text_').mkdir(parents=True)
    for name in ('clacoto/__init__.py', 'clacoto/text_/__init__.py', 'clacoto/text_/text_short.py'):
        (good / name).write_text('', encoding='utf-8')
    monkeypatch.setenv('PYTHONPATH', str(good))
    report = claude_plugin_venv.claude_plugin_venv_release_build(
        tmp_path / 'data', _release('0.1.0@broken', [_core_row(core, core_commit)]), timeout=120)
    assert not report['ok'] and 'text_' in report['error']


def test_release_build_timeout_keeps_current_and_removes_its_target(tmp_path):
    """A timed-out build removes its own unfinished directory and leaves current untouched."""
    _root_dir, core, core_commit = _tiny_repo(
        tmp_path / 'core', 'clacoto', '0.1.0',
        {'clacoto/__init__.py': '__version__ = "0.1.0"\n',
         'clacoto/text_/__init__.py': '',
         'clacoto/text_/text_short.py': 'def text_short(value=""):\n    return value\n',
         'clacoto_tools/__init__.py': 'VALUE = "ok"\n'})
    data = tmp_path / 'data'
    first = claude_plugin_venv.claude_plugin_venv_release_build(
        data, _release('0.1.0@good', [_core_row(core, core_commit)]), timeout=120)
    assert first['ok'], first
    switched = claude_plugin_venv.claude_plugin_venv_release_switch(data, '0.1.0@good')
    assert switched['ok'], switched
    old_link = os.readlink(data / 'venvs' / 'current')

    def timeout_run(cmd, **kw):
        target = Path(cmd[-1])
        target.mkdir(parents=True, exist_ok=True)
        raise subprocess.TimeoutExpired(cmd, kw.get('timeout') or 0)

    failed = claude_plugin_venv.claude_plugin_venv_release_build(
        data, _release('0.1.0@slow', [_core_row(core, core_commit)]), timeout=0.01,
        run=timeout_run)

    assert not failed['ok']
    assert 'timed out' in failed['error']
    assert os.readlink(data / 'venvs' / 'current') == old_link
    assert not (data / 'venvs' / '0.1.0@slow').exists()


def test_release_build_failure_keeps_current_and_other_generations(tmp_path):
    """A failed build removes only its own unfinished directory and never moves current."""
    _root_dir, core, core_commit = _tiny_repo(
        tmp_path / 'core', 'clacoto', '0.1.0',
        {'clacoto/__init__.py': '__version__ = "0.1.0"\n',
         'clacoto/text_/__init__.py': '',
         'clacoto/text_/text_short.py': 'def text_short(value=""):\n    return value\n',
         'clacoto_tools/__init__.py': 'VALUE = "ok"\n'})
    data = tmp_path / 'data'
    first = claude_plugin_venv.claude_plugin_venv_release_build(
        data, _release('0.1.0@good', [_core_row(core, core_commit)]), timeout=120)
    assert first['ok'], first
    switched = claude_plugin_venv.claude_plugin_venv_release_switch(data, '0.1.0@good')
    assert switched['ok'], switched
    old_link = os.readlink(data / 'venvs' / 'current')

    broken = _release('0.1.0@bad', [
        {'name': 'clacoto', 'version': '0.1.0', 'source': str(core),
         'commit': '0' * 40}])
    failed = claude_plugin_venv.claude_plugin_venv_release_build(data, broken, timeout=120)

    assert not failed['ok']
    assert os.readlink(data / 'venvs' / 'current') == old_link
    assert (data / 'venvs' / '0.1.0@good').is_dir()
    assert not (data / 'venvs' / '0.1.0@bad').exists()


def test_release_switch_refuses_missing_unfinished_and_red_probe(tmp_path):
    """Switch only accepts a complete generation whose release list and probe are green."""
    data = tmp_path / 'data'
    missing = claude_plugin_venv.claude_plugin_venv_release_switch(data, '1.0.0@missing')
    assert not missing['ok'] and 'missing' in missing['error']

    target = data / 'venvs' / '1.0.0@unfinished'
    (target / 'bin').mkdir(parents=True)
    python = target / 'bin' / 'python'
    python.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    python.chmod(0o755)
    (target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE).write_text(
        json.dumps(_release('1.0.0@unfinished', [])), encoding='utf-8')
    unfinished = claude_plugin_venv.claude_plugin_venv_release_switch(data, '1.0.0@unfinished')
    assert not unfinished['ok'] and 'unfinished' in unfinished['error']
    assert not (data / 'venvs' / 'current').exists()

    (target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE).write_text(
        '1.0.0@unfinished', encoding='utf-8')

    def red_probe(cmd, **kw):
        return SimpleNamespace(returncode=1, stdout='', stderr='probe red')

    refused = claude_plugin_venv.claude_plugin_venv_release_switch(
        data, '1.0.0@unfinished', run=red_probe)
    assert not refused['ok'] and 'probe' in refused['error']
    assert not (data / 'venvs' / 'current').exists()


def test_session_start_accepts_a_release_generation_as_current(tmp_path):
    """Stamp compare, fast report, ensure, sync and cleanup accept a release environment."""
    root = _root(tmp_path, version='0.1.0', pinned='')
    _root_dir, core, core_commit = _tiny_repo(
        tmp_path / 'core', 'clacoto', '0.1.0',
        {'clacoto/__init__.py': '__version__ = "0.1.0"\n',
         'clacoto/text_/__init__.py': '',
         'clacoto/text_/text_short.py': 'def text_short(value=""):\n    return value\n',
         'clacoto_tools/__init__.py': 'VALUE = "ok"\n'})
    data = tmp_path / 'data'
    release_stamp = '0.1.0@release-list-digest'
    built = claude_plugin_venv.claude_plugin_venv_release_build(
        data, _release(release_stamp, [_core_row(core, core_commit)]), timeout=120)
    assert built['ok'], built
    switched = claude_plugin_venv.claude_plugin_venv_release_switch(data, release_stamp)
    assert switched['ok'], switched
    root_stamp = claude_plugin_venv.claude_plugin_venv_stamp(root)
    assert root_stamp.startswith('0.1.0@') and root_stamp != release_stamp

    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == release_stamp
    fast = claude_plugin_venv._venv_fast_report(
        data, root, root_stamp, release_stamp, data / 'venvs' / 'current' / 'bin' / 'python',
        sys.executable)
    assert fast and fast['action'] == 'current', fast
    ensured = claude_plugin_venv.claude_plugin_venv_ensure(root, data)
    assert ensured['action'] == 'current' and ensured['ok'] and not ensured['line'], ensured

    calls = []

    def no_build(cmd, **kw):
        calls.append([str(one) for one in cmd])
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    synced = claude_plugin_venv.claude_plugin_venv_sync(
        root, data, create_missing=False, run=no_build)
    assert synced['action'] == 'current' and synced['ok'], synced
    assert not any('venv' in one or 'install' in one for one in calls), calls

    claude_plugin_venv._venv_cleanup_children(data)
    assert (data / 'venvs' / release_stamp).is_dir()


def test_release_build_takes_a_finished_same_stamp_generation_checked(
        tmp_path, monkeypatch):
    """A finished same-stamp environment is reused after list, file, pip-check and probe checks."""
    _root_dir, core, core_commit = _tiny_repo(
        tmp_path / 'core', 'clacoto', '0.1.0',
        {'clacoto/__init__.py': '__version__ = "0.1.0"\n',
         'clacoto/text_/__init__.py': '',
         'clacoto/text_/text_short.py': 'def text_short(value=""):\n    return value\n',
         'clacoto_tools/__init__.py': 'VALUE = "ok"\n'})
    data = tmp_path / 'data'
    stamp = '0.1.0@same'
    release = _release(stamp, [_core_row(core, core_commit)])
    first = claude_plugin_venv.claude_plugin_venv_release_build(data, release, timeout=120)
    assert first['ok'] and first['reused'] is False, first
    target = data / 'venvs' / stamp
    before = {str(one): one.read_bytes() for one in target.rglob('*') if one.is_file()}

    def no_build(cmd, **kw):
        raise AssertionError(f'nothing should be built: {cmd}')

    monkeypatch.setattr(claude_plugin_venv, '_venv_run', no_build)
    again = claude_plugin_venv.claude_plugin_venv_release_build(data, release, timeout=120)

    assert again['ok'] and again['reused'] is True, again
    assert Path(again['path']) == target
    assert again['detail'].startswith(f'took the finished environment {stamp}: ')
    assert again['detail'].endswith(' packages checked')
    assert all(one.read_bytes() == before[str(one)] for one in target.rglob('*') if one.is_file())
    assert not list((data / 'venvs').glob(stamp + '~*'))


def test_release_build_refuses_a_finished_generation_with_an_edited_file(tmp_path):
    """A hand-edited file in a finished environment refuses reuse and names the move command."""
    _root_dir, core, core_commit = _tiny_repo(
        tmp_path / 'core', 'clacoto', '0.1.0',
        {'clacoto/__init__.py': '__version__ = "0.1.0"\n',
         'clacoto/text_/__init__.py': '',
         'clacoto/text_/text_short.py': 'def text_short(value=""):\n    return value\n',
         'clacoto_tools/__init__.py': 'VALUE = "ok"\n'})
    data = tmp_path / 'data'
    stamp = '0.1.0@edited'
    release = _release(stamp, [_core_row(core, core_commit)])
    first = claude_plugin_venv.claude_plugin_venv_release_build(data, release, timeout=120)
    assert first['ok'], first
    target = data / 'venvs' / stamp
    site = next(target.glob('lib/python*/site-packages'))
    edited = site / 'clacoto' / '__init__.py'
    edited.write_text(edited.read_text(encoding='utf-8') + '# edited by hand\n', encoding='utf-8')

    again = claude_plugin_venv.claude_plugin_venv_release_build(data, release, timeout=120)

    assert not again['ok'] and again['reused'] is False
    assert 'cannot be reused' in again['error']
    assert 'hash differs' in again['error'] and 'clacoto/__init__.py' in again['error']
    assert f'cct deploy_.deploy_env --apply {stamp}' in again['error']
    assert '# edited by hand' in edited.read_text(encoding='utf-8')
    assert target.is_dir() and not list((data / 'venvs').glob(stamp + '~*'))


def test_release_build_refuses_a_finished_generation_with_an_extra_package(tmp_path):
    """An installed distribution outside the release list refuses reuse and names the move command."""
    _root_dir, core, core_commit = _tiny_repo(
        tmp_path / 'core', 'clacoto', '0.1.0',
        {'clacoto/__init__.py': '__version__ = "0.1.0"\n',
         'clacoto/text_/__init__.py': '',
         'clacoto/text_/text_short.py': 'def text_short(value=""):\n    return value\n',
         'clacoto_tools/__init__.py': 'VALUE = "ok"\n'})
    data = tmp_path / 'data'
    stamp = '0.1.0@extra'
    release = _release(stamp, [_core_row(core, core_commit)])
    first = claude_plugin_venv.claude_plugin_venv_release_build(data, release, timeout=120)
    assert first['ok'], first
    target = data / 'venvs' / stamp
    _make_dist_info(next(target.glob('lib/python*/site-packages')),
                    'extra', '1.2.3', 'extra_module')

    again = claude_plugin_venv.claude_plugin_venv_release_build(data, release, timeout=120)

    assert not again['ok'] and again['reused'] is False
    assert 'extra installed package extra 1.2.3' in again['error']
    assert f'cct deploy_.deploy_env --apply {stamp}' in again['error']
    assert target.is_dir() and not list((data / 'venvs').glob(stamp + '~*'))


def test_release_build_refuses_a_finished_stamp_with_another_release_list(tmp_path):
    """A same-stamp directory whose stored package row changed refuses reuse without rebuilding."""
    _root_dir, core, core_commit = _tiny_repo(
        tmp_path / 'core', 'clacoto', '0.1.0',
        {'clacoto/__init__.py': '__version__ = "0.1.0"\n',
         'clacoto/text_/__init__.py': '',
         'clacoto/text_/text_short.py': 'def text_short(value=""):\n    return value\n',
         'clacoto_tools/__init__.py': 'VALUE = "ok"\n'})
    data = tmp_path / 'data'
    stamp = '0.1.0@stored'
    release = _release(stamp, [_core_row(core, core_commit)])
    first = claude_plugin_venv.claude_plugin_venv_release_build(data, release, timeout=120)
    assert first['ok'], first
    target = data / 'venvs' / stamp
    changed = _release(stamp, [_core_row(core, 'f' * 40)])

    again = claude_plugin_venv.claude_plugin_venv_release_build(data, changed, timeout=120)

    assert not again['ok'] and again['reused'] is False
    assert 'stored package rows differ' in again['error']
    assert target.is_dir()
    stored = json.loads((target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE).read_text(
        encoding='utf-8'))
    assert stored['packages'][0]['commit'] == core_commit


def test_release_build_refuses_a_finished_generation_with_a_red_probe(tmp_path, monkeypatch):
    """A finished generation whose probe is red refuses reuse and is left on disk."""
    _root_dir, core, core_commit = _tiny_repo(
        tmp_path / 'core', 'clacoto', '0.1.0',
        {'clacoto/__init__.py': '__version__ = "0.1.0"\n',
         'clacoto/text_/__init__.py': '',
         'clacoto/text_/text_short.py': 'def text_short(value=""):\n    return value\n',
         'clacoto_tools/__init__.py': 'VALUE = "ok"\n'})
    data = tmp_path / 'data'
    stamp = '0.1.0@red-probe'
    release = _release(stamp, [_core_row(core, core_commit)])
    first = claude_plugin_venv.claude_plugin_venv_release_build(data, release, timeout=120)
    assert first['ok'], first
    monkeypatch.setattr(claude_plugin_venv, 'claude_plugin_venv_probe',
                        lambda *args, **kwargs: (False, 'probe red'))

    again = claude_plugin_venv.claude_plugin_venv_release_build(data, release, timeout=120)

    assert not again['ok'] and again['reused'] is False
    assert 'probe red' in again['error']
    assert f'cct deploy_.deploy_env --apply {stamp}' in again['error']
    assert (data / 'venvs' / stamp).is_dir()

def test_session_build_leaves_every_finished_old_generation(tmp_path):
    """A session build plants finished old generations and removes none, even the same-stamp one."""
    data = _old_venv(tmp_path)
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    venvs = data / 'venvs'
    venvs.mkdir(parents=True)
    same = venvs / stamp
    _make_generation(same, stamp)
    (same / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE).write_text(
        json.dumps(_release(stamp, [])), encoding='utf-8')
    older = venvs / '1.0.0@older'
    _make_generation(older, '1.0.0@older')
    (older / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE).write_text(
        json.dumps(_release('1.0.0@older', [])), encoding='utf-8')
    old_time = time.time() - 25 * 3600
    os.utime(same, (old_time, old_time))
    os.utime(older, (old_time, old_time))

    def fake(cmd, **kw):
        _make_venv_python(cmd)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data, create_missing=False, run=fake)

    assert report['ok'], report
    assert same.is_dir() and older.is_dir()
    assert Path(os.readlink(venvs / 'current')).name != same.name


# ------------------------------------------------------------------ helpers

# ——— release attacks: the hook never moves `current`; cleanup keeps a live generation ———

def test_session_hook_never_moves_current_during_a_release(tmp_path, monkeypatch):
    """One owner of `current`: the hook asks the release lock and only says the command."""
    data = tmp_path / 'd'
    _release_generation(data, '0.1.1@rel')
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(data))
    claude_plugin_venv.claude_plugin_venv_stamp_write(data, '0.1.1@rel')
    monkeypatch.setattr(claude_plugin_venv, 'claude_plugin_venv_stamp',
                        lambda root=None: '0.1.2@new')
    monkeypatch.setattr(claude_plugin_venv, 'claude_plugin_venv_probe',
                        lambda *args, **kwargs: (True, ''))

    def run(argv, **kwargs):
        if 'venv' in argv:
            path = Path(argv[-1]) / 'bin'
            path.mkdir(parents=True)
            (path / 'python').write_text('')
        return subprocess.CompletedProcess(argv, 0)

    import clacoto.deploy_.deploy_ship_release as release
    lock, _ = release._ship_release_lock_acquire(data, 'release in progress', {})
    try:
        report = claude_plugin_venv.claude_plugin_venv_sync(Path.cwd(), data, run=run)
    finally:
        release._ship_lock_release(lock)
    assert os.readlink(data / 'venvs' / 'current') == '0.1.1@rel', \
        f'hook moved current during a release: {report["action"]}'
    assert report['action'] == 'release'
    assert 'deploy_ship' in report['line']


def test_cleanup_keeps_a_generation_a_current_started_process_runs(tmp_path):
    """A process started as `venvs/current/bin/python` keeps the generation it started with."""
    data = tmp_path / 'd'
    venvs = data / 'venvs'
    venvs.mkdir(parents=True)

    def generation(name):
        subprocess.run([sys.executable, '-m', 'venv', '--without-pip', str(venvs / name)],
                       check=True)
        (venvs / name / '.clacoto-release.json').write_text(json.dumps({'stamp': name}))
        (venvs / name / '.clacoto-plugin-stamp').write_text(name)

    generation('1@a')
    (venvs / 'current').symlink_to('1@a')
    proc = subprocess.Popen([str(venvs / 'current' / 'bin' / 'python'), '-c',
                             'import time; time.sleep(60)'])
    try:
        time.sleep(0.3)
        for index, name in enumerate(('2@b', '3@c', '4@d', '5@e')):
            generation(name)
            os.utime(venvs / name, (time.time() + index + 1,) * 2)
        (venvs / 'current').unlink()
        (venvs / 'current').symlink_to('5@e')
        report = claude_plugin_venv.claude_plugin_venv_release_cleanup(data, previous='4@d')
    finally:
        proc.kill()
        proc.wait(timeout=5)
    assert (venvs / '1@a').is_dir(), f'environment removed under a running process: {report["removed"]}'


# ——— second attack round ———

def test_process_generation_from_virtual_env(tmp_path):
    """`VIRTUAL_ENV` naming a generation answers it; naming `current` before a switch is unknown."""
    data = tmp_path / 'd'
    venvs = data / 'venvs'
    for name in ('gen1', 'gen2'):
        (venvs / name / 'bin').mkdir(parents=True)
    (venvs / 'current').symlink_to('gen1')
    os.utime(venvs / 'current', (time.time() - 1, time.time() - 1), follow_symlinks=False)
    named = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],
                             env={**os.environ, 'VIRTUAL_ENV': str(venvs / 'gen1')})
    via_link = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],
                                env={**os.environ, 'VIRTUAL_ENV': str(venvs / 'current')})
    try:
        time.sleep(0.2)
        assert claude_plugin_venv._venv_process_generation(
            named.pid, venvs, venvs / 'current') == ('generation', 'gen1')
        assert claude_plugin_venv._venv_process_generation(
            via_link.pid, venvs, venvs / 'current') == ('current', '')
        (venvs / 'current').unlink()
        (venvs / 'current').symlink_to('gen2')
        assert claude_plugin_venv._venv_process_generation(
            via_link.pid, venvs, venvs / 'current') == ('unknown', '')
    finally:
        named.kill()
        named.wait(timeout=5)
        via_link.kill()
        via_link.wait(timeout=5)


def test_session_sync_and_refresh_stop_when_any_release_list_exists(tmp_path, monkeypatch):
    """A failed or rolled-back release list still owns the environment: no build, no carry."""
    data = _versioned_current(tmp_path, '1.0.0@old')
    releases = data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASES_DIR
    releases.mkdir(parents=True)
    (releases / '1.0.1@failed.json').write_text(
        json.dumps({'stamp': '1.0.1@failed', 'result': 'failed'}), encoding='utf-8')
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    report = claude_plugin_venv.claude_plugin_venv_sync(ROOT, data, run=run)

    assert report['ok'] and report['action'] == 'release', report
    assert 'deploy_ship' in report['line'] and '--update' in report['line']
    assert calls == []
    assert os.readlink(data / 'venvs' / 'current') == '1.0.0@old'

    started = []
    monkeypatch.setattr(claude_plugin_venv, '_venv_spawn_build',
                        lambda *args, **kwargs: started.append(args) or True)
    assert claude_plugin_venv.claude_plugin_venv_refresh_start(ROOT, data) is False
    assert started == []


def test_sync_honours_the_ship_lock_without_a_release_list(tmp_path, monkeypatch):
    """A held ship.lock alone is enough: the hook never switches, it only says the command."""
    data = tmp_path / 'd'
    (data / 'venvs' / 'gen1' / 'bin').mkdir(parents=True)
    (data / 'venvs' / 'gen1' / 'bin' / 'python').write_text('')
    (data / 'venvs' / 'current').symlink_to('gen1')
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(data))
    monkeypatch.setattr(claude_plugin_venv, 'claude_plugin_venv_stamp',
                        lambda root=None: '0.1.2@new')
    monkeypatch.setattr(claude_plugin_venv, 'claude_plugin_venv_probe',
                        lambda *args, **kwargs: (True, ''))

    def run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0)

    import clacoto.deploy_.deploy_ship_release as release
    lock, _ = release._ship_release_lock_acquire(data, 'release in progress', {})
    try:
        report = claude_plugin_venv.claude_plugin_venv_sync(Path.cwd(), data, run=run)
    finally:
        release._ship_lock_release(lock)
    assert report['action'] == 'release'
    assert os.readlink(data / 'venvs' / 'current') == 'gen1'


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    """Replaced home and plugin data directory: no test touches the real `~/.claude`.

    `CLAUDE_PLUGIN_DATA` set (any value) is the write check: every test here names its data
    directory explicitly, so the check is open by default; read-only tests clear it.
    """
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(tmp_path / 'data'))


@pytest.fixture(autouse=True)
def _no_real_uv(monkeypatch):
    """Hide the machine's `uv`: a fake interpreter must meet pip, and no test may install for real."""
    kept = [one for one in os.environ.get('PATH', '').split(os.pathsep)
            if one and not os.path.exists(os.path.join(one, 'uv'))]
    monkeypatch.setenv('PATH', os.pathsep.join(kept))


def _fake_venv_clock(monkeypatch):
    """Patch the plugin venv clock namespace, keeping real wall time; return recorded sleeps."""
    clock = {'now': 0.0}
    sleeps = []

    def fake_sleep(seconds):
        sleeps.append(seconds)
        clock['now'] += seconds

    monkeypatch.setattr(claude_plugin_venv, 'time', SimpleNamespace(
        time=time.time, time_ns=time.time_ns,
        monotonic=lambda: clock['now'], sleep=fake_sleep))
    return sleeps


def _tree_state(data: Path):
    """Digest of every file plus the mtime of every directory: one change anywhere shows up."""
    state = {}
    for path in sorted(data.rglob('*')):
        if path.is_symlink():
            state[str(path.relative_to(data))] = ('link', os.readlink(path), 0)
        elif path.is_file():
            state[str(path.relative_to(data))] = ('file', _sha(path), path.stat().st_mtime_ns)
        elif path.is_dir():
            state[str(path.relative_to(data))] = ('dir', '', path.stat().st_mtime_ns)
    return state


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def _interp(path: Path, tag: str) -> Path:
    """A stand-in interpreter: prints its tag, accepts any argv."""
    path.write_text(f'#!/bin/sh\necho {tag}\n', encoding='utf-8')
    path.chmod(0o755)
    return path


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


def _versioned_current(tmp_path, stamp):
    """A data directory whose stable link selects a complete versioned venv at `stamp`."""
    data = tmp_path / 'data'
    target = data / 'venvs' / str(stamp).replace('/', '_')
    venv_bin = target / 'bin'
    venv_bin.mkdir(parents=True, exist_ok=True)
    python = venv_bin / 'python'
    python.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    python.chmod(0o755)
    (target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE).write_text(
        str(stamp), encoding='utf-8')
    (data / 'venvs' / 'current').symlink_to(target.name)
    (data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_STAMP_FILE).write_text(
        str(stamp), encoding='utf-8')
    return data


def _make_generation(target, stamp='1.0.0@one'):
    """A minimal finished versioned generation with the active stamp metadata."""
    venv_bin = target / 'bin'
    venv_bin.mkdir(parents=True, exist_ok=True)
    python = venv_bin / 'python'
    python.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    python.chmod(0o755)
    (target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE).write_text(
        stamp, encoding='utf-8')


def _make_dist_info(site, name, version, module, value='ok', script=None, shebang=None):
    """Create a package plus its dist-info/RECORD (and an optional console script)."""
    package = site / module
    package.mkdir(parents=True, exist_ok=True)
    (package / '__init__.py').write_text(f"VALUE = '{value}'\n", encoding='utf-8')
    dist = site / f'{name}-{version}.dist-info'
    dist.mkdir(parents=True, exist_ok=True)
    (dist / 'METADATA').write_text(
        f'Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n', encoding='utf-8')
    (dist / 'RECORD').write_text('', encoding='utf-8')
    records = [f'{module}/__init__.py,,', f'{name}-{version}.dist-info/METADATA,,']
    if script:
        venv_root = dist.parents[3]                           # site-packages/lib/pythonX.Y/root
        script_path = venv_root / 'bin' / script
        script_path.parent.mkdir(parents=True, exist_ok=True)
        shebang = shebang or str(venv_root / 'bin' / 'python')
        script_path.write_text(
            f'#!{shebang}\nimport {module}\nprint({module}.VALUE)\n', encoding='utf-8')
        script_path.chmod(0o755)
        records.append(f'../../../bin/{script},,')
    (dist / 'RECORD').write_text('\n'.join(records) + '\n', encoding='utf-8')
    return dist


def _make_venv_python(cmd, execute=False):
    """Make a fake `python -m venv <dir>` create the interpreter the probe looks for."""
    if '-m' not in cmd or 'venv' not in cmd:
        return
    target = Path(str(cmd[-1]))
    venv_bin = target / 'bin'
    venv_bin.mkdir(parents=True, exist_ok=True)
    python = venv_bin / 'python'
    if execute:
        python.write_text(f'#!/bin/sh\nexec {sys.executable} "$@"\n', encoding='utf-8')
    else:
        python.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    python.chmod(0o755)


def _tiny_git(repo, *args):
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                          env={**os.environ, **_TINY_IDENTITY}, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _tiny_repo(root, name, version, modules=None, dependencies=()):
    """A tiny installable package with a local bare origin and a full commit."""
    root.mkdir(parents=True)
    (root / 'backend.py').write_text(_TINY_BACKEND, encoding='utf-8')
    (root / 'pyproject.toml').write_text(
        '[build-system]\nrequires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n\n'
        f'[project]\nname = "{name}"\nversion = "{version}"\n'
        f'dependencies = {json.dumps(list(dependencies))}\n', encoding='utf-8')
    for rel, text in (modules or {f'{name.replace("-", "_")}/__init__.py':
                                   f'VALUE = "{version}"\n'}).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    _tiny_git(root, 'init', '-q', '-b', 'main')
    _tiny_git(root, 'add', '-A')
    _tiny_git(root, 'commit', '-qm', 'base')
    bare = root.parent / f'{root.name}.git'
    bare.mkdir()
    _tiny_git(bare, 'init', '-q', '--bare')
    _tiny_git(bare, 'symbolic-ref', 'HEAD', 'refs/heads/main')
    _tiny_git(root, 'remote', 'add', 'origin', str(bare))
    _tiny_git(root, 'push', '-q', 'origin', 'main')
    return root, bare, _tiny_git(root, 'rev-parse', 'HEAD')


def _tiny_commit(repo, message='change'):
    _tiny_git(repo, 'add', '-A')
    _tiny_git(repo, 'commit', '-qm', message)
    _tiny_git(repo, 'push', '-q', 'origin', 'main')
    return _tiny_git(repo, 'rev-parse', 'HEAD')


def _release(stamp, packages, locked=None):
    return {'stamp': stamp, 'packages': packages, 'locked': locked or {}}


def _core_row(bare, commit, version='0.1.0'):
    return {'name': 'clacoto', 'version': version, 'source': str(bare), 'commit': commit}


def _release_generation(data, stamp):
    """One release generation with its list and stamp, pointed at by `current`."""
    generation = data / 'venvs' / stamp / 'bin'
    generation.mkdir(parents=True)
    (generation / 'python').write_text('')
    (generation.parent / '.clacoto-release.json').write_text(
        json.dumps({'stamp': stamp}))
    (generation.parent / '.clacoto-plugin-stamp').write_text(stamp)
    (data / 'venvs' / 'current').symlink_to(stamp)
