"""Tests for `adb_file`: parsing the toybox `ls -l`, picking the fresh file, push/pull — without a device.

`adb` is not called: the `ls` output and the `push`/`pull` result are stand-ins, the local files
are from `tmp_path`. What is checked is exactly what holds the logic in this module: the regex
parsing the directory line, telling a file from a directory and «fresh» from «old».
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import clacoto_tools.adb_.adb_file as file_mod
from clacoto_tools.adb_.adb_file import adb_file_latest, adb_file_ls, adb_file_pull, adb_file_push

REPO = Path(__file__).resolve().parents[2]

# The real toybox `ls -l` output: permissions, links, owner, group, size,
# date [time], name — old files have no time.
LISTING = """total 1024
-rw-rw---- 1 u0_a152 media_rw 15234 2026-12-05 11:22 report_20261205.pdf
drwxrwx--x 2 u0_a152 media_rw 4096 2026-11-01 Download
-rw-rw---- 1 shell ext_data_rw 12 2024-05-05 old name with spaces.txt
lrwxrwxrwx 1 root root 12 2026-12-01 09:00 latest -> /sdcard/Download/report_20261205.pdf
""".strip()


# ————— the directory parse —————

def test_adb_file_ls_parses_toybox_listing(monkeypatch):
    """An `ls -l` line becomes a dict; `total` and the rest of the noise are not a file."""
    _fake_ls(monkeypatch, LISTING)
    assert adb_file_ls('/sdcard/Download') == [
        {'name': 'report_20261205.pdf', 'size': 15234, 'mtime': '2026-12-05 11:22', 'dir': False},
        {'name': 'Download', 'size': 4096, 'mtime': '2026-11-01', 'dir': True},
        {'name': 'old name with spaces.txt', 'size': 12, 'mtime': '2024-05-05', 'dir': False},
        {'name': 'latest -> /sdcard/Download/report_20261205.pdf', 'size': 12,
         'mtime': '2026-12-01 09:00', 'dir': False},
    ]


def test_adb_file_ls_pattern_filters_by_name(monkeypatch):
    """The filter is a shell mask by name, and it does not affect the parse of the other lines."""
    _fake_ls(monkeypatch, LISTING)
    assert [r['name'] for r in adb_file_ls('/sdcard/Download', '*.pdf')] == \
        ['report_20261205.pdf', 'latest -> /sdcard/Download/report_20261205.pdf']


def test_adb_file_ls_names_missing_dir(monkeypatch):
    """The directory is missing — `RuntimeError` with the path, not an empty list «all clean»."""
    _fake_ls(monkeypatch, "ls: '/sdcard/Nope': No such file or directory")
    with pytest.raises(RuntimeError, match='/sdcard/Nope'):
        adb_file_ls('/sdcard/Nope')


def test_adb_file_ls_unparsable_listing_is_empty(monkeypatch):
    """An unintelligible output — an empty list: the regex is not made to silently invent files."""
    _fake_ls(monkeypatch, '')
    assert adb_file_ls('/sdcard/Download') == []


# ————— the fresh file —————

def test_adb_file_latest_ignores_directories(monkeypatch):
    """A directory fresher than all the files is not a file: a download into it does not count."""
    _fake_ls(monkeypatch, LISTING)
    assert adb_file_latest('/sdcard/Download')['name'] == 'report_20261205.pdf'


def test_adb_file_latest_sorts_by_time_not_by_listing_order(monkeypatch):
    """`ls -l` is not sorted by time — the freshest is taken, not the last one."""
    _fake_ls(monkeypatch, """-rw-rw---- 1 u0_a152 media_rw 10 2026-12-05 09:00 a.pdf
-rw-rw---- 1 u0_a152 media_rw 10 2026-12-05 11:22 c.pdf
-rw-rw---- 1 u0_a152 media_rw 10 2026-01-02 23:59 b.pdf""")
    assert adb_file_latest('/sdcard/Download')['name'] == 'c.pdf'


def test_adb_file_latest_minutes_beat_date_only(monkeypatch):
    """Old files have dates without a time — the string comparison does not confuse them."""
    _fake_ls(monkeypatch, """-rw-rw---- 1 u0_a152 media_rw 10 2026-12-05 00:01 today.pdf
-rw-rw---- 1 u0_a152 media_rw 10 2026-12-04 old.pdf""")
    assert adb_file_latest('/sdcard/Download')['name'] == 'today.pdf'


def test_adb_file_latest_of_only_dirs_is_no_download(monkeypatch):
    """The directory holds only directories — this is «nothing downloaded», not a fresh file."""
    _fake_ls(monkeypatch, 'drwxrwx--x 2 u0_a152 media_rw 4096 2026-11-01 Download')
    with pytest.raises(RuntimeError, match="no files under"):
        adb_file_latest('/sdcard/Download')


def test_adb_file_latest_reports_pattern_it_found_nothing_for(monkeypatch):
    """No file matched the mask — the mask itself is visible in the error."""
    _fake_ls(monkeypatch, LISTING)
    with pytest.raises(RuntimeError, match='\\.docx'):
        adb_file_latest('/sdcard/Download', '*.docx')


# ————— push and pull —————

def test_adb_file_push_sends_local_file_to_remote_path(monkeypatch, tmp_path):
    """Push puts the local file at the given path and returns it for the chain."""
    local = tmp_path / 'print.pdf'
    local.write_bytes(b'%PDF-1.4')
    calls = _fake_run(monkeypatch)
    assert adb_file_push(str(local), '/sdcard/Download/print.pdf', serial='S1') == \
        '/sdcard/Download/print.pdf'
    assert calls == [(('push', str(local), '/sdcard/Download/print.pdf'), 'S1')]


def test_adb_file_push_without_local_file_says_so(monkeypatch, tmp_path):
    """The local file is missing — `ValueError` before any adb: there is nothing to transfer."""
    calls = _fake_run(monkeypatch)
    with pytest.raises(ValueError, match='not on the machine'):
        adb_file_push(str(tmp_path / 'none.pdf'), '/sdcard/x.pdf')
    assert calls == []


def test_adb_file_pull_creates_missing_dir_and_returns_landed_file(monkeypatch, tmp_path):
    """Pull creates the directory on the host and names the file that arrived, not the directory into it."""
    target = tmp_path / 'out' / 'nested' / 'report_1.pdf'

    def pull(*args, **kwargs):
        remote_path, local_dir = args[1], args[2]
        (Path(local_dir) / Path(remote_path).name).write_bytes(b'%PDF-1.4')

    monkeypatch.setattr(file_mod, 'adb_run', pull)
    assert adb_file_pull('/sdcard/Download/report_1.pdf', str(target.parent)) == str(target)
    assert target.is_file()


def test_adb_file_pull_reports_file_that_never_landed(monkeypatch, tmp_path):
    """`adb pull` reported a zero code, the file is missing — an error with the path on the host."""
    monkeypatch.setattr(file_mod, 'adb_run', lambda *args, **kwargs: '')
    with pytest.raises(RuntimeError, match='report.pdf did not appear'):
        adb_file_pull('/sdcard/report.pdf', str(tmp_path))


# ————— CLI —————

def test_adb_file_cli_push_without_local_file_exits_cleanly():
    """Push of a nonexistent file — code 1 and «error:», without a stack and without an adb call."""
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.adb_.adb_file', 'push', '/nonexistent/x.pdf',
                           '/sdcard/x.pdf'], cwd=str(REPO), env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)},
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 1 and 'error:' in proc.stderr and 'not on the machine' in proc.stderr


# ————— stand-ins —————


def _fake_run(monkeypatch) -> list:
    """The journal of adb calls: `((args, serial), ...)`; the adb answer is empty."""
    calls: list = []

    def run(*args, serial: str = '', **kwargs):
        calls.append((args, serial))
        return ''

    monkeypatch.setattr(file_mod, 'adb_run', run)
    return calls


def _fake_ls(monkeypatch, out: str):
    """The `ls -l` output on the device — pre-written lines."""
    monkeypatch.setattr(file_mod, 'adb_run', lambda *args, **kwargs: out)