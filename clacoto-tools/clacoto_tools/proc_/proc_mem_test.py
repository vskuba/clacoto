"""Tests for `proc_mem`: parsing `/proc/meminfo` — bytes, `mem_used`, edge paths — offline.

The real `/proc/meminfo` is replaced with a file in `tmp_path` via `builtins.open`:
what is checked is the real parsing, not a mock call. The smoke CLI test reads the live
`/proc/meminfo` only on Linux — read-only, no writes and no network.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from clacoto_tools.proc_.proc_mem import proc_mem_stat

REPO = Path(__file__).resolve().parents[2]


MEMINFO = (
    'MemTotal:        1000000 kB\n'
    'MemFree:            5000 kB\n'
    'MemAvailable:     400000 kB\n'
    'Buffers:            1000 kB\n'
    'Cached:           200000 kB\n'
    'SwapTotal:         512000 kB\n'
    'SwapFree:          256000 kB\n'
)


def test_stat_reads_wanted_fields_as_bytes_and_counts_used(monkeypatch, tmp_path):
    """Fields from meminfo — in bytes (kB×1024), and `mem_used` is total minus available."""
    _stub_meminfo(monkeypatch, tmp_path, MEMINFO)
    assert proc_mem_stat() == {
        'mem_total': 1000000 * 1024,
        'mem_available': 400000 * 1024,
        'mem_used': (1000000 - 400000) * 1024,
        'swap_total': 512000 * 1024,
        'swap_free': 256000 * 1024,
    }


def test_stat_ignores_fields_that_were_not_asked(monkeypatch, tmp_path):
    """`MemFree`, `Buffers`, `Cached` do not reach the answer: the measure is `MemAvailable`."""
    _stub_meminfo(monkeypatch, tmp_path, MEMINFO)
    assert set(proc_mem_stat()) == {'mem_total', 'mem_available', 'mem_used',
                                    'swap_total', 'swap_free'}


def test_stat_without_available_counts_everything_as_used(monkeypatch, tmp_path):
    """A kernel without `MemAvailable` (old): used — the whole total, no available key."""
    _stub_meminfo(monkeypatch, tmp_path, 'MemTotal: 1000 kB\nSwapTotal: 0 kB\n')
    out = proc_mem_stat()
    assert out['mem_used'] == 1000 * 1024 and 'mem_available' not in out


def test_stat_without_total_carries_no_used_key(monkeypatch, tmp_path):
    """`mem_used` is counted only when total is known; swap alone — with no used."""
    _stub_meminfo(monkeypatch, tmp_path, 'SwapTotal: 10 kB\nSwapFree: 4 kB\n')
    assert proc_mem_stat() == {'swap_total': 10240, 'swap_free': 4096}


def test_stat_empty_file_is_empty_dict(monkeypatch, tmp_path):
    """The file exists but is empty — an empty dict, not a fabricated `{'mem_used': 0}`."""
    _stub_meminfo(monkeypatch, tmp_path, '')
    assert proc_mem_stat() == {}


def test_stat_missing_file_is_empty_dict(monkeypatch, tmp_path):
    """Not Linux (macOS): no file — an empty answer instead of a crash, as the docstring promises."""
    _stub_meminfo(monkeypatch, tmp_path, missing=True)
    assert proc_mem_stat() == {}


def test_stat_non_numeric_value_is_empty_dict(monkeypatch, tmp_path):
    """A non-number in kB (`ValueError`) — the whole answer is empty, not half a parsed summary."""
    _stub_meminfo(monkeypatch, tmp_path, 'MemTotal: 1000 kB\nSwapFree: nan kB\n')
    assert proc_mem_stat() == {}


def test_stat_line_without_value_is_empty_dict(monkeypatch, tmp_path):
    """A line «SwapFree:» without a number (`IndexError`) — also an empty answer, not a traceback."""
    _stub_meminfo(monkeypatch, tmp_path, 'MemAvailable: 1 kB\nSwapFree:\n')
    assert proc_mem_stat() == {}


def test_stat_is_all_or_nothing_when_a_line_breaks_midway(monkeypatch, tmp_path):
    """The parsing is atomic: a broken line after a valid one — the whole answer is empty."""
    _stub_meminfo(monkeypatch, tmp_path, 'MemTotal: 1024 kB\nSwapFree: broken kB\n')
    assert proc_mem_stat() == {}


@pytest.mark.skipif(sys.platform != 'linux', reason='live /proc/meminfo only on Linux')
def test_cli_prints_json_summary_and_exits_zero():
    """Smoke: `python -m proc_.proc_mem` on a live machine — JSON with the same arithmetic, code 0."""
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.proc_.proc_mem'],
                          cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)},
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out['mem_used'] == out['mem_total'] - out['mem_available'] > 0


def _stub_meminfo(monkeypatch, tmp_path, text=None, missing=False):
    """A stub file in place of `/proc/meminfo`: text, or `missing` — the file is absent (not Linux)."""
    path = tmp_path / 'meminfo'
    if not missing:
        path.write_text(text, encoding='utf-8')
    real_open = open

    def fake_open(file, *args, **kwargs):
        if str(file) == '/proc/meminfo':
            if missing:
                raise FileNotFoundError(2, 'No such file or directory', '/proc/meminfo')
            file = str(path)
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr('builtins.open', fake_open)
    return path