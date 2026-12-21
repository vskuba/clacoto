"""Tests for `proc_top`: walking `/proc/<pid>/statm` — order, bytes, skipping the dead — offline.

The `/proc` listing and the reading of `statm`/`comm` are replaced with a tree in `tmp_path`:
the sorting and the page arithmetic are real, the mock only stands in for the file source.
The live `/proc` is touched only by the smoke CLI test on Linux.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from clacoto_tools.proc_ import proc_top
from clacoto_tools.proc_.proc_top import proc_top_mem

REPO = Path(__file__).resolve().parents[2]


def test_top_sorts_by_rss_descending_and_reports_bytes(monkeypatch, tmp_path):
    """The heavy ones first; `rss` is pages × page size; the name is cut from the newline."""
    _stub_proc(monkeypatch, tmp_path, {
        1: ('light', '1 10 3 4 5 6 7'),
        2: ('heavy', '1 100 3 4 5 6 7'),
        3: ('mid', '1 50 3 4 5 6 7'),
    })
    assert proc_top_mem(limit=10) == [
        {'pid': 2, 'name': 'heavy', 'rss': 100 * 4096},
        {'pid': 3, 'name': 'mid', 'rss': 50 * 4096},
        {'pid': 1, 'name': 'light', 'rss': 10 * 4096},
    ]


def test_top_page_size_multiplies_statm_pages(monkeypatch, tmp_path):
    """The page size comes from `_page_size`, not hard-coded: 16 KiB — different bytes."""
    _stub_proc(monkeypatch, tmp_path, {7: ('one', '1 2 3 4 5 6 7')}, page=16384)
    assert proc_top_mem(limit=5) == [{'pid': 7, 'name': 'one', 'rss': 2 * 16384}]


def test_top_limit_cuts_after_sorting_not_before(monkeypatch, tmp_path):
    """`limit` cuts the already sorted list: the top-2 gets the heavy ones, not the first pids."""
    _stub_proc(monkeypatch, tmp_path, {
        1: ('first', '1 1 0 0 0 0 0'),
        2: ('second', '1 900 0 0 0 0 0'),
        3: ('third', '1 500 0 0 0 0 0'),
    })
    assert [row['name'] for row in proc_top_mem(limit=2)] == ['second', 'third']


def test_top_zero_limit_yields_single_row(monkeypatch, tmp_path):
    """`limit=0` — not an empty list: `max(1, limit)` keeps one row (the code's contract)."""
    _stub_proc(monkeypatch, tmp_path, {4: ('solo', '1 5 0 0 0 0 0')})
    assert len(proc_top_mem(limit=0)) == 1


def test_top_skips_processes_without_statm_or_comm(monkeypatch, tmp_path):
    """A process died between listdir and reading — no row for it, the rest come through."""
    _stub_proc(monkeypatch, tmp_path, {
        10: ('alive', '1 20 0 0 0 0 0'),
        11: (None, '1 99 0 0 0 0 0'),      # no comm
        12: ('nostatm', None),             # no statm
    })
    assert proc_top_mem() == [{'pid': 10, 'name': 'alive', 'rss': 20 * 4096}]


def test_top_skips_malformed_statm_lines(monkeypatch, tmp_path):
    """One field, or garbage instead of the second column — the process is skipped, not crashed on."""
    _stub_proc(monkeypatch, tmp_path, {
        13: ('short', '1\n'),
        14: ('garbage', '1 not-a-number 3 4 5 6 7'),
        15: ('ok', '1 7 0 0 0 0 0'),
    })
    assert proc_top_mem() == [{'pid': 15, 'name': 'ok', 'rss': 7 * 4096}]


def test_top_ignores_non_digit_proc_entries(monkeypatch, tmp_path):
    """`self`, `net`, and other non-numeric undergrowth in `/proc` do not reach the output."""
    _stub_proc(monkeypatch, tmp_path, {})
    assert proc_top_mem() == []


def test_top_unreadable_proc_is_empty_list(monkeypatch, tmp_path):
    """Not Linux: `/proc` itself does not list — an empty list instead of a traceback."""
    _stub_proc(monkeypatch, tmp_path, {}, fail_listdir=True)
    assert proc_top_mem() == []


def test_page_size_asks_kernel_once_and_caches(monkeypatch):
    """`_page_size` asks `sysconf` once and remembers it in `_PROC_PAGE`."""
    calls = []

    def fake_sysconf(name):
        calls.append(name)
        return 16384

    monkeypatch.setattr(proc_top, '_PROC_PAGE', None)
    monkeypatch.setattr(os, 'sysconf', fake_sysconf)
    assert proc_top._page_size() == 16384 and proc_top._page_size() == 16384
    assert calls == ['SC_PAGE_SIZE']


def test_page_size_falls_back_to_4096_when_sysconf_fails(monkeypatch):
    """`sysconf` throws — the 4096 fallback, otherwise the whole top would be zeros."""
    def boom(name):
        raise ValueError('no sysconf here')

    monkeypatch.setattr(proc_top, '_PROC_PAGE', None)
    monkeypatch.setattr(os, 'sysconf', boom)
    assert proc_top._page_size() == 4096


@pytest.mark.skipif(sys.platform != 'linux', reason='live /proc only on Linux')
def test_cli_prints_json_sorted_and_exits_zero():
    """Smoke: `python -m proc_.proc_top -n 3` — a JSON list of at most three, the heavy ones first."""
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.proc_.proc_top', '-n', '3'],
                          cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)},
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    rows = json.loads(proc.stdout)
    assert 0 < len(rows) <= 3
    assert all(a['rss'] >= b['rss'] for a, b in zip(rows, rows[1:]))


def _stub_proc(monkeypatch, tmp_path, procs, page=4096, fail_listdir=False):
    """A fake `/proc`: `procs` = {pid: (comm|None, statm line|None)}.

    `comm=None` — no comm file, `statm=None` — no statm file: the process must
    be skipped, not crash the walk. `fail_listdir` — a non-Linux simulation.
    """
    root = tmp_path / 'proc'
    root.mkdir(parents=True, exist_ok=True)
    for pid, (comm, statm) in procs.items():
        d = root / str(pid)
        d.mkdir(parents=True)
        if statm is not None:
            (d / 'statm').write_text(statm, encoding='utf-8')
        if comm is not None:
            (d / 'comm').write_text(comm + '\n', encoding='utf-8')
    for junk in ('self', 'net'):      # non-numeric listdir entries must be cut
        (root / junk).mkdir(exist_ok=True)
    monkeypatch.setattr(proc_top, '_PROC_PAGE', page)
    real_listdir, real_open = os.listdir, open

    def fake_listdir(path):
        if str(path) == '/proc':
            if fail_listdir:
                raise OSError(2, 'No such file or directory', '/proc')
            return real_listdir(root)
        return real_listdir(path)

    def fake_open(file, *args, **kwargs):
        name = str(file)
        if name.startswith('/proc/'):
            file = str(root / name[len('/proc/'):])
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(os, 'listdir', fake_listdir)
    monkeypatch.setattr('builtins.open', fake_open)