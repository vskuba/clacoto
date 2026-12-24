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
        json.dumps({'folder': chrome.folder, 'pid': chrome.proc.pid}), encoding='utf-8')
    time.sleep(120)
'''


def _chrome_args(browser):
    """A live headless Chrome: remote debugging keeps it open until the launcher stops it."""
    return web_shot_argv(browser, (400, 300)) + ['--remote-debugging-port=0', 'about:blank']


def _child_env(ready, scratch, home):
    """The child owner's isolated environment."""
    env = os.environ.copy()
    env.update(_env_paths(scratch, home))
    env['READY'] = ready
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


def _proc_env(pid):
    """The environment Chrome was started with."""
    try:
        raw = pathlib.Path(f'/proc/{pid}/environ').read_bytes()
    except OSError:
        return {}
    return {item.partition('=')[0]: item.partition('=')[2]
            for item in raw.decode('utf-8', 'replace').split('\0') if '=' in item}


def _self_start():
    """The start time of this process, as /proc field 22."""
    raw = pathlib.Path('/proc/self/stat').read_text(encoding='utf-8')
    return int(raw.rsplit(')', 1)[1].split()[19])


def _wait_file(path, tries=150):
    """Wait for the child to write its ready file without a clock comparison."""
    for _ in range(tries):
        if path.is_file() and path.read_text(encoding='utf-8'):
            return
        time.sleep(0.1)
    raise TimeoutError(f'the child did not write {path}')
