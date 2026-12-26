"""The owned Chrome launch: a real browser leaves no entries in the caller's temporary root.

The cases close the owned folder by each way the launcher promises to survive: a normal
return, a Python exception, a timeout and SIGTERM of the owner process. A stale folder from
a killed owner is swept by the next start, and nothing outside the launcher's prefix is
touched.
"""
import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import time

import pytest
import shutil

from clacoto_tools.web_.web_headless import (WEB_HEADLESS_PREFIX, web_headless_chrome,
                                             web_headless_run)
from clacoto_tools.web_.web_shot import web_shot_argv, web_shot_browser


def test_real_chrome_normal_close_leaves_no_temp_entries(tmp_path, monkeypatch, short_scratch):
    """A real Chrome runs, then closes normally: its owned folder and the temp root are empty."""
    browser = web_shot_browser()
    scratch, _home = _isolated(tmp_path, monkeypatch, short_scratch)
    args = _chrome_args(browser)
    with web_headless_chrome(args, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL) as chrome:
        folder = chrome.folder
        assert os.path.isdir(chrome.profile)
        assert os.path.isdir(chrome.tmpdir)
        assert chrome.tmpdir == os.path.join(folder, 'tmp')
        assert _proc_env(chrome.proc.pid).get('TMPDIR') == chrome.tmpdir
        time.sleep(3.2)
    assert not os.path.exists(folder)
    assert os.listdir(scratch) == []


def test_real_chrome_exception_close_leaves_no_temp_entries(tmp_path, monkeypatch, short_scratch):
    """An exception inside the owned block still kills Chrome and removes its folder."""
    browser = web_shot_browser()
    scratch, _home = _isolated(tmp_path, monkeypatch, short_scratch)
    with pytest.raises(RuntimeError, match='boom'):
        with web_headless_chrome(_chrome_args(browser), stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL) as chrome:
            folder = chrome.folder
            raise RuntimeError('boom')
    assert not os.path.exists(folder)
    assert os.listdir(scratch) == []


def test_real_chrome_timeout_close_leaves_no_temp_entries(tmp_path, monkeypatch, short_scratch):
    """A hung Chrome is stopped by the timeout and its folder is gone before the error returns."""
    browser = web_shot_browser()
    scratch, _home = _isolated(tmp_path, monkeypatch, short_scratch)
    with pytest.raises(subprocess.TimeoutExpired):
        web_headless_run(_chrome_args(browser), timeout=0.5,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert os.listdir(scratch) == []


def test_real_chrome_sigterm_of_owner_leaves_no_temp_entries(tmp_path, monkeypatch, short_scratch):
    """SIGTERM of the owner process stops Chrome, waits and removes the owned folder."""
    scratch, home = _isolated(tmp_path, monkeypatch, short_scratch)
    ready = tmp_path / 'ready.json'
    child = subprocess.Popen(
        [sys.executable, '-c', _SIGTERM_CHILD, str(ready)],
        env=_child_env(str(ready), scratch, home), stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE, text=True)
    folder = None
    try:
        _wait_file(ready)
        info = json.loads(ready.read_text(encoding='utf-8'))
        folder = pathlib.Path(info['folder'])
        assert folder.is_dir()
        assert _proc_env(info['pid']).get('TMPDIR') == str(folder / 'tmp')
        child.send_signal(signal.SIGTERM)
        child.wait(timeout=15)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        if child.returncode not in (-signal.SIGTERM, 128 + signal.SIGTERM):
            raise AssertionError(f'child exit {child.returncode}: {child.stderr.read()}')
    assert folder is not None
    assert not folder.exists()
    assert os.listdir(scratch) == []


def test_stale_folders_are_swept_only_with_their_prefix(tmp_path, monkeypatch, short_scratch):
    """A dead owner's folder is swept; a live owner's folder and foreign names stay."""
    scratch, _home = _isolated(tmp_path, monkeypatch, short_scratch)
    now = _self_start()
    dead = scratch / f'{WEB_HEADLESS_PREFIX}999999_1_0000'
    reused = scratch / f'{WEB_HEADLESS_PREFIX}{os.getpid()}_1_0000'
    live = scratch / f'{WEB_HEADLESS_PREFIX}{os.getpid()}_{now}_0000'
    stranger = scratch / 'com.google.Chrome.KEEP'
    unrelated = scratch / 'unrelated.txt'
    for folder in (dead, reused, live, stranger):
        folder.mkdir()
        (folder / 'x').write_text('x', encoding='utf-8')
    unrelated.write_text('x', encoding='utf-8')
    fake = tmp_path / 'fake.sh'
    fake.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    fake.chmod(0o755)

    web_headless_run([str(fake)], timeout=5)

    assert not dead.exists()
    assert not reused.exists()
    assert live.is_dir()
    assert stranger.is_dir()
    assert unrelated.is_file()



@pytest.mark.parametrize('signal_number', [signal.SIGINT, signal.SIGHUP, signal.SIGTERM],
                         ids=['SIGINT', 'SIGHUP', 'SIGTERM'])
def test_real_chrome_signal_to_owner_group_stops_chrome(tmp_path, monkeypatch, short_scratch,
                                                        signal_number):
    """SIGINT, SIGHUP and SIGTERM to the owner group stop Chrome and remove its folder."""
    scratch, home = _isolated(tmp_path, monkeypatch, short_scratch)
    ready = tmp_path / 'ready.json'
    child = _spawn_owner(ready, scratch, home)
    folder = None
    try:
        _wait_file(ready)
        info = json.loads(ready.read_text(encoding='utf-8'))
        folder = pathlib.Path(info['folder'])
        assert _wait_chrome_pids(scratch)
        os.killpg(child.pid, signal_number)
        child.wait(timeout=20)
        assert _chrome_pids_with_scratch(scratch) == []
        assert not folder.exists()
        assert os.listdir(scratch) == []
        if signal_number != signal.SIGINT:
            assert child.returncode in (-signal_number, 128 + signal_number)
    finally:
        _cleanup_owner(child, scratch)


def test_real_chrome_sigkill_orphan_is_swept_by_next_launch(tmp_path, monkeypatch,
                                                           short_scratch):
    """SIGKILL leaves Chrome, its record and folder; the next launch sweeps the orphan first."""
    scratch, home = _isolated(tmp_path, monkeypatch, short_scratch)
    ready = tmp_path / 'ready.json'
    child = _spawn_owner(ready, scratch, home)
    folder = None
    try:
        _wait_file(ready)
        info = json.loads(ready.read_text(encoding='utf-8'))
        folder = pathlib.Path(info['folder'])
        record = folder / 'chrome.pid'
        assert record.is_file()
        assert _record_pid_start(record) == (info['chrome_pid'],
                                             _pid_start(info['chrome_pid']))
        assert _wait_chrome_pids(scratch)
        os.kill(child.pid, signal.SIGKILL)
        child.wait(timeout=10)
        assert child.returncode == -signal.SIGKILL
        assert _chrome_pids_with_scratch(scratch)
        assert folder.is_dir()
        web_headless_run([sys.executable, '-c', 'pass'], timeout=5)
        assert _chrome_pids_with_scratch(scratch) == []
        assert not folder.exists()
        assert os.listdir(scratch) == []
    finally:
        _cleanup_owner(child, scratch)


def test_real_chrome_previous_sighup_handler_still_runs(tmp_path, monkeypatch, short_scratch):
    """A SIGHUP handler installed before the launcher runs after Chrome cleanup."""
    scratch, home = _isolated(tmp_path, monkeypatch, short_scratch)
    ready = tmp_path / 'ready.json'
    marker = tmp_path / 'previous-handler.txt'
    child = _spawn_owner(ready, scratch, home, script=_PREV_HANDLER_CHILD,
                         extra={'MARK': str(marker)})
    folder = None
    try:
        _wait_file(ready)
        info = json.loads(ready.read_text(encoding='utf-8'))
        folder = pathlib.Path(info['folder'])
        child.send_signal(signal.SIGHUP)
        for _ in range(200):
            if marker.is_file():
                break
            time.sleep(0.05)
        assert marker.read_text(encoding='utf-8') == str(signal.SIGHUP)
        assert child.poll() is None
        assert _chrome_pids_with_scratch(scratch) == []
        assert not folder.exists()
        assert os.listdir(scratch) == []
    finally:
        _cleanup_owner(child, scratch)


def test_stale_record_with_foreign_cmdline_keeps_process(tmp_path, monkeypatch, short_scratch):
    """A stale folder's recorded pid is not killed when its command line uses another place."""
    scratch, _home = _isolated(tmp_path, monkeypatch, short_scratch)
    stale = scratch / f'{WEB_HEADLESS_PREFIX}{os.getpid()}_1_0000'
    (stale / 'profile').mkdir(parents=True)
    proc = subprocess.Popen(
        [sys.executable, '-c', 'import time; time.sleep(60)',
         '--user-data-dir=' + str(stale / 'profile') + '-other'],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        start = _pid_start(proc.pid)
        assert start is not None
        (stale / 'chrome.pid').write_text(f'{proc.pid} {start}\n', encoding='utf-8')
        web_headless_run([sys.executable, '-c', 'pass'], timeout=5)
        assert proc.poll() is None
        assert not stale.exists()
        assert os.listdir(scratch) == []
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


@pytest.fixture
def short_scratch():
    """A short private TMPDIR under /tmp; a long pytest path can exceed Chrome's socket limit."""
    path = pathlib.Path(tempfile.mkdtemp(prefix='webh-t-', dir='/tmp'))
    yield path
    shutil.rmtree(path, ignore_errors=True)


_SIGTERM_CHILD = '''
import json, os, pathlib, subprocess, time
from clacoto_tools.web_.web_headless import web_headless_chrome
from clacoto_tools.web_.web_shot import web_shot_argv, web_shot_browser
browser = web_shot_browser()
args = web_shot_argv(browser, (400, 300)) + ['--remote-debugging-port=0', 'about:blank']
with web_headless_chrome(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as chrome:
    pathlib.Path(os.environ['READY']).write_text(
        json.dumps({'folder': chrome.folder, 'pid': chrome.proc.pid,
                    'chrome_pid': chrome.proc.pid}), encoding='utf-8')
    time.sleep(120)
'''


def _chrome_args(browser):
    """A live headless Chrome: remote debugging keeps it open until the launcher stops it."""
    return web_shot_argv(browser, (400, 300)) + ['--remote-debugging-port=0', 'about:blank']


def _child_env(ready, scratch, home, extra=None):
    """The child owner's isolated environment."""
    env = os.environ.copy()
    env.update(_env_paths(scratch, home))
    env['READY'] = ready
    if extra:
        env.update(extra)
    root = pathlib.Path(__file__).resolve().parents[2]
    env['PYTHONPATH'] = str(root) + os.pathsep + env.get('PYTHONPATH', '')
    return env


def _env_paths(scratch, home):
    """The temp trio, HOME and caches inside the test's own scratch."""
    paths = {'TMPDIR': str(scratch), 'TEMP': str(scratch), 'TMP': str(scratch),
             'HOME': str(home)}
    for key, leaf in (('XDG_CACHE_HOME', 'cache'), ('XDG_CONFIG_HOME', 'config')):
        paths[key] = str(home / leaf)
    return paths


def _isolated(tmp_path, monkeypatch, scratch):
    """Point tempfile and Chrome at test-owned folders, never the real temp or HOME."""
    home = tmp_path / 'home'
    home.mkdir(exist_ok=True)
    for key, value in _env_paths(scratch, home).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(tempfile, 'tempdir', None)
    return scratch, home


def _proc_env(pid, tries=200):
    """The environment Chrome was started with; its start script replaces itself by the browser
    a few times, and in such a moment the kernel shows an empty one, so ask again."""
    for _ in range(tries):
        try:
            raw = pathlib.Path(f'/proc/{pid}/environ').read_bytes()
        except OSError:
            raw = b''
        if raw:
            return {item.partition('=')[0]: item.partition('=')[2]
                    for item in raw.decode('utf-8', 'replace').split('\0') if '=' in item}
        time.sleep(0.01)
    return {}


_PREV_HANDLER_CHILD = '''
import json, os, pathlib, signal, subprocess, sys, time
from clacoto_tools.web_.web_headless import web_headless_chrome
from clacoto_tools.web_.web_shot import web_shot_argv, web_shot_browser
def previous(signum, frame):
    pathlib.Path(os.environ['MARK']).write_text(str(signum), encoding='utf-8')
signal.signal(signal.SIGHUP, previous)
browser = web_shot_browser()
args = web_shot_argv(browser, (400, 300)) + ['--remote-debugging-port=0', 'about:blank']
with web_headless_chrome(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as chrome:
    pathlib.Path(os.environ['READY']).write_text(
        json.dumps({'folder': chrome.folder, 'pid': chrome.proc.pid,
                    'chrome_pid': chrome.proc.pid}), encoding='utf-8')
    time.sleep(120)
'''


def _spawn_owner(ready, scratch, home, script=_SIGTERM_CHILD, extra=None):
    """Start one isolated owner process in its own process group."""
    return subprocess.Popen(
        [sys.executable, '-c', script, str(ready)],
        env=_child_env(str(ready), scratch, home, extra), stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE, text=True, start_new_session=True,
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.default_int_handler))


def _cleanup_owner(child, scratch):
    """Stop a test owner and any Chrome still using this test's scratch path."""
    if child.poll() is None:
        child.kill()
        child.wait(timeout=5)
    for pid in _chrome_pids_with_scratch(scratch):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def _wait_chrome_pids(scratch, tries=200):
    """Wait briefly for Chrome's process line to name this test's scratch path."""
    for _ in range(tries):
        pids = _chrome_pids_with_scratch(scratch)
        if pids:
            return pids
        time.sleep(0.01)
    return []


def _chrome_pids_with_scratch(scratch):
    """Pids whose command line names this scratch path and a Chrome profile."""
    needle = str(scratch).encode()
    pids = []
    for name in os.listdir('/proc'):
        if not name.isdigit():
            continue
        try:
            cmdline = pathlib.Path(f'/proc/{name}/cmdline').read_bytes()
        except OSError:
            continue
        if needle in cmdline and b'--user-data-dir=' in cmdline:
            pids.append(int(name))
    return pids


def _pid_start(pid):
    """The start time of pid from /proc, or None when it is gone."""
    try:
        raw = pathlib.Path(f'/proc/{pid}/stat').read_text(encoding='utf-8')
    except OSError:
        return None
    try:
        return int(raw.rsplit(')', 1)[1].split()[19])
    except (IndexError, ValueError):
        return None


def _record_pid_start(record):
    """The pid and start time written in a Chrome process record."""
    fields = record.read_text(encoding='utf-8').split()
    assert len(fields) == 2, fields
    return int(fields[0]), int(fields[1])


def _self_start():
    """The start time of this process, as /proc field 22."""
    raw = pathlib.Path('/proc/self/stat').read_text(encoding='utf-8')
    return int(raw.rsplit(')', 1)[1].split()[19])


def _wait_file(path, tries=3000):
    """Wait for the child to write its ready file without a clock comparison."""
    for _ in range(tries):
        if path.is_file() and path.read_text(encoding='utf-8'):
            return
        time.sleep(0.005)
    raise TimeoutError(f'the child did not write {path}')
