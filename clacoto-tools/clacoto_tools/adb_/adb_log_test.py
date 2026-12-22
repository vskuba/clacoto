"""Tests for `adb_log`: building the logcat commands and refusing to filter «for nothing» — without a device.

`adb` is not called, `adb_run` only records the arguments: the whole meaning of the module is in
what line goes to the device. What is checked: `-d` (without it logcat does not exit), the level
and tag filters, the selection by process and the error messages.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto_tools.adb_.adb_log as log_mod
from clacoto_tools.adb_.adb_log import (ADB_LOG_LEVELS, ADB_LOG_LINES, adb_log_clear, adb_log_crash,
                          adb_log_pid, adb_log_read)

REPO = Path(__file__).resolve().parents[2]


# ————— the log tail —————

def test_adb_log_read_always_dumps_and_exits(monkeypatch):
    """`-d` is required: without it logcat does not exit and hangs the caller until the timeout."""
    calls = _fake_run(monkeypatch)
    adb_log_read(serial='S1')
    assert calls == [(('shell', 'logcat', '-d', '-v', 'time', '-t', str(ADB_LOG_LINES)), 'S1')]


def test_adb_log_read_keeps_only_the_requested_tail(monkeypatch):
    """The tail size goes as a whole number — logcat does not understand a fractional line count."""
    calls = _fake_run(monkeypatch)
    adb_log_read(lines=50.7)
    assert calls[0][0][-1] == '50'


@pytest.mark.parametrize('level, mark', [('E', 'E'), ('e', 'E'), (' W ', 'W'), ('F', 'F')])
def test_adb_log_read_filters_by_level(level, mark, monkeypatch):
    """The level is one letter of the `*:letter` filter; case and spaces do not matter."""
    calls = _fake_run(monkeypatch)
    adb_log_read(level=level)
    assert calls[0][0][-1] == f'*:{mark}'


def test_adb_log_read_unknown_level_lists_levels(monkeypatch):
    """No level among the six letters — the refusal lists the allowed ones, adb is not called."""
    calls = _fake_run(monkeypatch)
    with pytest.raises(ValueError, match='V, D, I, W, E, F'):
        adb_log_read(level='Q')
    assert calls == []


def test_adb_log_read_by_tag_mutes_everything_else(monkeypatch):
    """The tag filter mutes the rest with `*:S` — otherwise the tag only adds to the general stream."""
    calls = _fake_run(monkeypatch)
    adb_log_read(tag='MyApp')
    assert calls[0][0][-2:] == ('MyApp:V', '*:S')


def test_adb_log_read_tag_and_level_combined(monkeypatch):
    """The tag and the level work together: `Tag:E`, the rest is off."""
    calls = _fake_run(monkeypatch)
    adb_log_read(tag='Crash', level='error')
    assert calls[0][0][-2:] == ('Crash:E', '*:S')


def test_adb_log_read_by_package_uses_process_id(monkeypatch):
    """The selection by application goes by the process number, not by the name in the line."""
    calls = _fake_run(monkeypatch, pids={'com.example': '4321\r\n'})
    adb_log_read(package='com.example', serial='S2')
    args, serial = calls[-1]
    assert '--pid=4321' in args and serial == 'S2'


def test_adb_log_read_of_stopped_package_never_reaches_logcat(monkeypatch):
    """The application is not running — the refusal is enough, no point in running the general buffer."""
    calls = _fake_run(monkeypatch, pids={})
    with pytest.raises(RuntimeError, match='com.example'):
        adb_log_read(package='com.example')
    assert [args for args, _ in calls] == [('shell', 'pidof', '-s', 'com.example')]


# ————— the crash buffer and the cleanup —————

def test_adb_log_crash_reads_separate_buffer(monkeypatch):
    """Crashes are a separate buffer `-b crash`, not a filtered general one."""
    calls = _fake_run(monkeypatch)
    adb_log_crash(lines=50)
    assert calls == [(('shell', 'logcat', '-d', '-b', 'crash', '-v', 'time', '-t', '50'), '')]


def test_adb_log_clear_empties_all_buffers(monkeypatch):
    """The cleanup is `-c -b all`: after it the cause of the action is searched, not the noise of past runs."""
    calls = _fake_run(monkeypatch)
    assert adb_log_clear(serial='S1') is None
    assert calls == [(('shell', 'logcat', '-c', '-b', 'all'), 'S1')]


# ————— the process number —————

def test_adb_log_pid_strips_console_noise(monkeypatch):
    """`pidof` answers with a line break — the number goes into the filter."""
    _fake_run(monkeypatch, pids={'com.example': ' 4321\r\n'})
    assert adb_log_pid('com.example') == 4321


@pytest.mark.parametrize('answer', ['', 'pidof: failed', 'not found'])
def test_adb_log_pid_without_process_says_what_is_unfiltable(answer, monkeypatch):
    """There is no process — `RuntimeError` with the package name: there is nothing to filter the log by."""
    _fake_run(monkeypatch, pids={'com.example': answer})
    with pytest.raises(RuntimeError, match='com.example'):
        adb_log_pid('com.example')


def test_adb_log_level_check_accepts_spoken_names():
    """The level is searched by the first letter: 'error' and 'E' are the same filter."""
    assert [log_mod._level_check(name) for name in ('e', ' E', 'error', 'verbose')] == \
        ['E', 'E', 'E', 'V']
    assert set(ADB_LOG_LEVELS) == {'V', 'D', 'I', 'W', 'E', 'F'}


# ————— CLI —————

def test_adb_log_cli_bad_level_exits_before_calling_adb():
    """A level letter from the six — code 1 and the list of levels, adb is not touched."""
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.adb_.adb_log', 'read', '--level', 'Q'],
                          cwd=str(REPO), env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)},
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 1 and 'error:' in proc.stderr and 'V, D, I, W, E, F' in proc.stderr


# ————— stand-ins —————


def _fake_run(monkeypatch, pids: dict | None = None, out: str = '01-01 00:00:00 I/tag: ok') -> list:
    """The journal of adb calls; `pidof` answers by the package, the rest is a log line."""
    calls: list = []

    def run(*args, serial: str = '', **kwargs):
        calls.append((args, serial))
        if args[:3] == ('shell', 'pidof', '-s'):
            return (pids or {}).get(args[3], '')
        return out

    monkeypatch.setattr(log_mod, 'adb_run', run)
    return calls