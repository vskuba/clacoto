"""`claude_plugin_venv_test`: version-aware venv sync, pinned install, import probe, one-time hint.

Search: plugin venv sync test, plugin venv update imports clacoto_tools, plugin venv alias clacoto.text_,
plugin venv degraded one line hint.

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
        _make_venv_python(cmd, execute=True)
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
        _make_venv_python(cmd)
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
    """The hook fast path: a fresh versioned stamp does not launch pip or the import probe."""
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    data = _versioned_current(tmp_path, stamp)

    def fake(cmd, **kw):
        raise AssertionError(f'unexpected launch: {cmd}')

    report = claude_plugin_venv.claude_plugin_venv_ensure(
        ROOT, data, create_missing=False, run=fake)
    assert report['ok'] and report['action'] == 'current'
    assert report['line'] == ''


def test_session_probe_resyncs_a_lying_stamp(tmp_path):
    """SessionStart probes even a matching stamp; a broken venv is re-synced right away."""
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
    started = time.monotonic()
    try:
        assert claude_plugin_venv._venv_lock_acquire(lock, 0)
        assert time.monotonic() - started < 1.0
    finally:
        claude_plugin_venv._venv_lock_release(lock)


def test_legacy_pid_lock_dead_is_removed_and_live_is_kept(tmp_path):
    """Old-code lock: a dead pid is removed safely; a live pid is never stolen."""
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
        ROOT, data, create_missing=False, run=fake, wait_seconds=0)
    assert report['ok'], report
    assert not lock.exists()
    assert (data / 'venvs' / 'current' / 'bin' / 'python').is_file()

    live_pid = os.getpid()
    data2 = tmp_path / 'live' / 'data'
    _old_venv(tmp_path / 'live')
    shutil.move(str(tmp_path / 'live' / 'data'), str(data2))
    lock2 = data2 / claude_plugin_venv.CLAUDE_PLUGIN_VENV_LOCK_FILE
    lock2.write_text(str(live_pid), encoding='utf-8')
    calls.clear()
    report2 = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data2, create_missing=False, run=fake, wait_seconds=0)
    assert report2['ok'], report2
    assert lock2.exists() and lock2.read_text(encoding='utf-8') == str(live_pid)
    assert (data2 / 'venvs' / 'current' / 'bin' / 'python').is_file()
    assert calls
    # Once the old owner is gone, the next fast start clears the dead pid file and wraps the
    # legacy path for direct consumers.
    lock2.write_text(str(dead.pid), encoding='utf-8')
    repaired = claude_plugin_venv.claude_plugin_venv_ensure(
        ROOT, data2, create_missing=False, run=fake)
    assert repaired['ok'] and repaired['action'] == 'current', repaired
    assert not lock2.exists()
    assert claude_plugin_venv.CLAUDE_PLUGIN_VENV_WRAPPER_MARK in (
        data2 / 'venv' / 'bin' / 'python').read_text(encoding='utf-8')


def test_old_root_never_replaces_newer_venv(tmp_path):
    """An older root keeps the newer venv, installs nothing, and speaks reload once."""
    newer_root = _root(tmp_path / 'newer', version='9.9.9', pinned='one\n')
    newer_stamp = claude_plugin_venv.claude_plugin_venv_stamp(newer_root)
    data = _versioned_current(tmp_path, newer_stamp)
    old_root = _root(tmp_path / 'older', version='1.0.0', pinned='one\n')
    calls = []

    def fake(cmd, **kw):
        calls.append([str(one) for one in cmd])
        raise AssertionError(f'unexpected install: {cmd}')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        old_root, data, create_missing=False, run=fake, wait_seconds=0)
    assert report['ok'] and report['action'] == 'newer', report
    assert 'reload plugins' in report['line']
    assert calls == []
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == newer_stamp
    first = claude_plugin_venv.claude_plugin_venv_ensure(old_root, data, run=fake, now=10.0)
    assert first['ok'] and first['action'] == 'newer'
    assert 'reload plugins' in first['line']
    second = claude_plugin_venv.claude_plugin_venv_ensure(old_root, data, run=fake, now=11.0)
    assert second['line'] == ''
    assert calls == []


def test_equal_version_different_hash_refreshes_and_keeps_previous_generation(tmp_path):
    """At equal versions a different digest refreshes; the previous generation stays until old."""
    first_root = _root(tmp_path / 'first', version='1.0.0', pinned='one\n')
    data = _old_venv(tmp_path)
    first_calls = []

    def first_fake(cmd, **kw):
        first_calls.append([str(one) for one in cmd])
        _make_venv_python(cmd)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    first = claude_plugin_venv.claude_plugin_venv_sync(
        first_root, data, create_missing=False, run=first_fake, wait_seconds=0)
    assert first['ok'], first
    first_stamp = claude_plugin_venv.claude_plugin_venv_stamp(first_root)
    second_root = _root(tmp_path / 'second', version='1.0.0', pinned='two\n')
    second_stamp = claude_plugin_venv.claude_plugin_venv_stamp(second_root)
    assert second_stamp != first_stamp and second_stamp.startswith('1.0.0@')
    second = claude_plugin_venv.claude_plugin_venv_sync(
        second_root, data, create_missing=False,
        run=lambda cmd, **kw: (_make_venv_python(cmd),
                               SimpleNamespace(returncode=0, stdout='', stderr=''))[1],
        wait_seconds=0)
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
        third_root, data, create_missing=False,
        run=lambda cmd, **kw: (_make_venv_python(cmd),
                               SimpleNamespace(returncode=0, stdout='', stderr=''))[1],
        wait_seconds=0)
    assert third['ok'], third
    assert not (venvs / first_stamp).exists()                     # old and unused: removed
    assert (venvs / second_stamp).is_dir()                         # previous: kept
    assert (venvs / third_stamp / 'bin' / 'python').is_file()


def test_ten_concurrent_starts_install_once(tmp_path):
    """Ten simultaneous starts share one versioned build and one install pass."""
    data = _old_venv(tmp_path)
    calls = []
    guard = threading.Lock()

    def fake(cmd, **kw):
        _make_venv_python(cmd)
        with guard:
            calls.append([str(one) for one in cmd])
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    def one_start(_):
        return claude_plugin_venv.claude_plugin_venv_ensure(
            ROOT, data, create_missing=False, run=fake, wait_seconds=5)

    with ThreadPoolExecutor(max_workers=10) as pool:
        reports = list(pool.map(one_start, range(10)))
    assert all(one['ok'] for one in reports), reports
    assert sum(1 for cmd in calls if '-m' in cmd and 'venv' in cmd) == 1
    assert sum(1 for cmd in calls if '-r' in cmd) == 1
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    assert (data / 'venvs' / stamp / 'bin' / 'python').is_file()
    assert (data / 'venvs' / 'current').is_symlink()


def test_killed_build_is_not_current_and_next_start_recovers(tmp_path, monkeypatch):
    """A killed install never marks its partial venv current; the next start rebuilds cleanly."""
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
    env = {**os.environ, 'HOME': str(tmp_path / 'home'),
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


def test_automatic_start_waits_at_most_the_brief_bound(tmp_path):
    """A busy build lock makes an automatic start wait the brief bound, then use the present venv."""
    data = _old_venv(tmp_path)
    lock = data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_FLOCK_FILE
    code = (
        'import sys, time\n'
        'sys.path.insert(0, sys.argv[1])\n'
        'from claude_plugin.claude_plugin_venv import _venv_lock_acquire\n'
        'assert _venv_lock_acquire(sys.argv[2], 0)\n'
        'print("locked", flush=True)\n'
        'time.sleep(60)\n')
    holder = subprocess.Popen(
        [sys.executable, '-c', code, str(ROOT / 'scripts'), str(lock)],
        stdout=subprocess.PIPE, text=True,
        env={**os.environ, 'HOME': str(tmp_path / 'home')})
    calls = []

    def fake(cmd, **kw):
        calls.append([str(one) for one in cmd])
        raise AssertionError(f'unexpected install while the lock is held: {cmd}')

    try:
        assert holder.stdout.readline().strip() == 'locked'
        started = time.monotonic()
        report = claude_plugin_venv.claude_plugin_venv_ensure(
            ROOT, data, create_missing=False, run=fake, wait_seconds=0.6)
        elapsed = time.monotonic() - started
    finally:
        holder.kill()
        holder.wait(timeout=5)
    assert report['ok'] and report['action'] == 'running', report
    assert calls == []
    assert 0.4 <= elapsed < 1.5


def test_automatic_background_build_switches_current(tmp_path):
    """The real automatic path builds in a detached child and switches the current link."""
    data = _old_venv(tmp_path)
    fakebin = tmp_path / 'fakebin'
    fakebin.mkdir()
    fake_python = tmp_path / 'fake-python'
    fake_python.write_text(
        '#!/bin/sh\n'
        'target="$3"\n'
        'mkdir -p "$target/bin"\n'
        'printf "#!/bin/sh\\nexit 0\\n" > "$target/bin/python"\n'
        'chmod +x "$target/bin/python"\n'
        'exit 0\n', encoding='utf-8')
    fake_python.chmod(0o755)
    log = tmp_path / 'uv-calls'
    fake_uv = fakebin / 'uv'
    fake_uv.write_text(
        '#!/bin/sh\n'
        f'printf "%s\\n" "$*" >> {log}\n'
        'exit 0\n', encoding='utf-8')
    fake_uv.chmod(0o755)
    old_path = os.environ.get('PATH', '')
    os.environ['PATH'] = str(fakebin) + os.pathsep + old_path
    try:
        report = claude_plugin_venv.claude_plugin_venv_ensure(
            ROOT, data, create_missing=False, wait_seconds=5, python=str(fake_python))
    finally:
        os.environ['PATH'] = old_path
    assert report['ok'] and report['action'] in ('synced', 'created'), report
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    assert (data / 'venvs' / stamp / 'bin' / 'python').is_file()
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == stamp
    calls = log.read_text(encoding='utf-8').splitlines() if log.exists() else []
    assert len(calls) >= 1
    assert claude_plugin_venv.CLAUDE_PLUGIN_VENV_WRAPPER_MARK in (
        data / 'venv' / 'bin' / 'python').read_text(encoding='utf-8')


def test_new_venv_survives_old_legacy_stamp_downgrade(tmp_path):
    """The old code rewriting the shared legacy stamp cannot select an older venv for new code."""
    data = _old_venv(tmp_path)
    calls = []

    def fake(cmd, **kw):
        calls.append([str(one) for one in cmd])
        _make_venv_python(cmd)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data, create_missing=False, run=fake, wait_seconds=0)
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
    calls.clear()

    def refuse(cmd, **kw):
        raise AssertionError(f'unexpected install after old code changed legacy state: {cmd}')

    report2 = claude_plugin_venv.claude_plugin_venv_ensure(
        ROOT, data, create_missing=False, run=refuse)
    assert report2['ok'] and report2['action'] == 'current', report2
    assert target.is_dir() and (target / 'bin' / 'python').is_file()
    assert calls == []


def test_cleanup_keeps_previous_and_live_generations(tmp_path, monkeypatch):
    """Old generations stay while the previous or a live process uses them; unknown keeps all."""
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
        assert previous.is_dir() and live.is_dir()
        assert not old.exists(), claude_plugin_venv._venv_live_generations(data)
    finally:
        proc.kill()
        proc.wait(timeout=5)

    lock = claude_plugin_venv._venv_lock_file(data)
    assert claude_plugin_venv._venv_lock_acquire(lock, 0)
    try:
        claude_plugin_venv._venv_cleanup_children(data)
    finally:
        claude_plugin_venv._venv_lock_release(lock)
    assert not live.exists() and not previous.exists()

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
    """The first sync carries legacy packages and console scripts; both script paths run."""
    data = _old_venv(tmp_path)
    site = data / 'venv' / 'lib' / 'python3.11' / 'site-packages'
    legacy_script = data / 'venv' / 'bin' / 'demo-script'
    _make_dist_info(site, 'demo-pkg', '1.0', 'demo_pkg', 'carried-ok',
                    script='demo-script',
                    shebang=str(data / 'venv' / 'bin' / 'python'))

    def fake(cmd, **kw):
        _make_venv_python(cmd)
        if '-m' in cmd and 'venv' in cmd:
            target = Path(str(cmd[-1]))
            target_site = target / 'lib' / 'python3.11' / 'site-packages'
            target_site.mkdir(parents=True, exist_ok=True)
            python = target / 'bin' / 'python'
            python.write_text(
                '#!/bin/sh\n'
                f'PYTHONPATH={shlex.quote(str(target_site))} '
                f'exec {shlex.quote(sys.executable)} "$@"\n', encoding='utf-8')
            python.chmod(0o755)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data, create_missing=False, run=fake, wait_seconds=0)
    assert report['ok'], report
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    target = data / 'venvs' / stamp
    target_site = target / 'lib' / 'python3.11' / 'site-packages'
    assert (target_site / 'demo_pkg' / '__init__.py').is_file()
    assert (target_site / 'demo-pkg-1.0.dist-info' / 'METADATA').is_file()
    target_script = target / 'bin' / 'demo-script'
    assert target_script.read_text(encoding='utf-8').splitlines()[0] == \
        f'#!{target / "bin" / "python"}'
    env = {**os.environ, 'HOME': str(tmp_path / 'home')}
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
    old_time = time.time() - 100
    new_time = time.time() - 10
    os.utime(old_dist, (old_time, old_time))
    os.utime(new_dist, (new_time, new_time))

    def fake(cmd, **kw):
        _make_venv_python(cmd)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        root, data, create_missing=False, run=fake, wait_seconds=0)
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


def test_carry_over_failure_is_logged_and_switch_still_happens(tmp_path, monkeypatch):
    """A broken carry-over is logged, never blocks the atomic switch."""
    data = _old_venv(tmp_path)
    site = data / 'venv' / 'lib' / 'python3.11' / 'site-packages'
    _make_dist_info(site, 'demo-pkg', '1.0', 'demo_pkg', 'ok')

    def fail(*args, **kwargs):
        raise OSError('carry boom')

    monkeypatch.setattr(claude_plugin_venv, '_venv_copy_file', fail)

    def fake(cmd, **kw):
        _make_venv_python(cmd)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    report = claude_plugin_venv.claude_plugin_venv_sync(
        ROOT, data, create_missing=False, run=fake, wait_seconds=0)
    assert report['ok'], report
    assert (data / 'venvs' / 'current').is_symlink()
    assert claude_plugin_venv.claude_plugin_venv_stamp_read(data) == (
        claude_plugin_venv.claude_plugin_venv_stamp(ROOT))
    log = (data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_LOG_FILE).read_text(encoding='utf-8')
    assert 'carry-over failed for distribution demo-pkg' in log
    assert 'carry boom' in log


def test_killed_hook_group_does_not_kill_detached_build(tmp_path):
    """SIGKILLing the hook's process group leaves the detached build running and current switching."""
    data = _old_venv(tmp_path)
    fakebin = tmp_path / 'fakebin'
    fakebin.mkdir()
    marker = tmp_path / 'uv-started'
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
        f'if [ ! -f {marker} ]; then\n'
        f'    touch {marker}\n'
        '    sleep 2.5\n'
        'fi\n'
        'exit 0\n', encoding='utf-8')
    fake_uv.chmod(0o755)
    env = {**os.environ, 'HOME': str(tmp_path / 'home'),
           'PATH': str(fakebin) + os.pathsep + os.environ.get('PATH', '')}
    helper_code = (
        'import sys\n'
        'sys.path.insert(0, sys.argv[1])\n'
        'from claude_plugin.claude_plugin_venv import claude_plugin_venv_ensure\n'
        'claude_plugin_venv_ensure(sys.argv[2], sys.argv[3], create_missing=False,\n'
        '    wait_seconds=2, python=sys.argv[4])\n')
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
    next_code = (
        'import sys\n'
        'sys.path.insert(0, sys.argv[1])\n'
        'from claude_plugin.claude_plugin_venv import claude_plugin_venv_ensure\n'
        'r = claude_plugin_venv_ensure(sys.argv[2], sys.argv[3], wait_seconds=2)\n'
        'raise SystemExit(0 if r.get("ok") else 1)\n')
    started = time.monotonic()
    done = subprocess.run(
        [sys.executable, '-c', next_code, str(ROOT / 'scripts'), str(ROOT), str(data)],
        env=env, capture_output=True, timeout=5)
    elapsed = time.monotonic() - started
    assert done.returncode == 0, done.stderr.decode('utf-8', errors='replace')
    assert elapsed < 2.0


def test_old_dead_lock_and_degraded_stamp_twenty_hooks_one_build(tmp_path, monkeypatch):
    """Today's incident: a dead old pid lock and a stale degraded marker still build exactly once."""
    data = _old_venv(tmp_path)
    dead = subprocess.Popen([sys.executable, '-c', 'pass'])
    dead.wait()
    lock = data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_LOCK_FILE
    lock.write_text(str(dead.pid), encoding='utf-8')
    stamp = claude_plugin_venv.claude_plugin_venv_stamp(ROOT)
    claude_plugin_venv.claude_plugin_venv_degraded_write(
        data, stamp, ts=time.time(), error='another session is syncing the plugin venv')
    fakebin = tmp_path / 'fakebin'
    fakebin.mkdir()
    build_log = tmp_path / 'builds'
    uv_log = tmp_path / 'uv-calls'
    fake_python = tmp_path / 'fake-python'
    fake_python.write_text(
        '#!/bin/sh\n'
        f'printf "%s\\n" "$*" >> {build_log}\n'
        'target="$3"\n'
        'mkdir -p "$target/bin"\n'
        'printf "#!/bin/sh\\nexit 0\\n" > "$target/bin/python"\n'
        'chmod +x "$target/bin/python"\n'
        'exit 0\n', encoding='utf-8')
    fake_python.chmod(0o755)
    fake_uv = fakebin / 'uv'
    fake_uv.write_text(
        '#!/bin/sh\n'
        f'printf "%s\\n" "$*" >> {uv_log}\n'
        'case "$*" in *requirements-pinned.txt*) sleep 0.3;; esac\n'
        'exit 0\n', encoding='utf-8')
    fake_uv.chmod(0o755)
    monkeypatch.setenv('PATH', str(fakebin) + os.pathsep + os.environ.get('PATH', ''))

    def one_start(_):
        started = time.monotonic()
        report = claude_plugin_venv.claude_plugin_venv_ensure(
            ROOT, data, create_missing=False, wait_seconds=2, python=str(fake_python))
        return report, time.monotonic() - started

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(one_start, range(20)))
    assert all(report['ok'] for report, _ in results), results
    assert max(elapsed for _, elapsed in results) < 2.0
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if claude_plugin_venv.claude_plugin_venv_stamp_read(data) == stamp and \
                (data / 'venvs' / 'current').is_symlink():
            break
        time.sleep(0.05)
    assert (data / 'venvs' / 'current' / 'bin' / 'python').is_file()
    builds = build_log.read_text(encoding='utf-8').splitlines() if build_log.exists() else []
    assert len([line for line in builds if '-m venv' in line]) == 1
    uv_calls = uv_log.read_text(encoding='utf-8').splitlines() if uv_log.exists() else []
    assert len([line for line in uv_calls if 'requirements-pinned.txt' in line]) == 1
    assert not lock.exists()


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


def _versioned_current(tmp_path, stamp):
    """A data directory whose stable link selects a complete versioned venv at `stamp`."""
    data = tmp_path / 'data'
    target = data / 'venvs' / stamp
    venv_bin = target / 'bin'
    venv_bin.mkdir(parents=True, exist_ok=True)
    python = venv_bin / 'python'
    python.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    python.chmod(0o755)
    (target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE).write_text(
        stamp, encoding='utf-8')
    (data / 'venvs' / 'current').symlink_to(stamp)
    (data / claude_plugin_venv.CLAUDE_PLUGIN_VENV_STAMP_FILE).write_text(
        stamp, encoding='utf-8')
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
    (package / '__init__.py').write_text(f'VALUE = {value!r}\n', encoding='utf-8')
    dist = site / f'{name}-{version}.dist-info'
    dist.mkdir(parents=True, exist_ok=True)
    (dist / 'METADATA').write_text(
        f'Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n', encoding='utf-8')
    records = [
        f'{module}/__init__.py,,',
        f'{name}-{version}.dist-info/METADATA,,',
        f'{name}-{version}.dist-info/RECORD,,',
    ]
    if script:
        venv_root = site.parents[2]
        script_path = venv_root / 'bin' / script
        script_path.parent.mkdir(parents=True, exist_ok=True)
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
