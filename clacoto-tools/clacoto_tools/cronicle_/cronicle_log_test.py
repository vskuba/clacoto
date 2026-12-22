"""Tests for `cronicle_log`: cleanup by deadline, guards, sizes, report — offline, everything in tmp_path.

Files are created in a temporary directory, mtime set by hand; the live
Cronicle directory, the network and the journal (via replacement) are not touched.
"""
import os
import types

import clacoto_tools.cronicle_.cronicle_log as log_mod
from clacoto_tools.cronicle_.cronicle_log import (
    _dir_size,
    _file_size,
    _inside,
    _size_text,
    cronicle_log_prune,
    cronicle_log_report,
    cronicle_log_sizes,
)

DAY = 86400


# ————— cleanup by deadline —————

def test_prune_removes_old_keeps_recent_and_empty_dirs(tmp_path, monkeypatch):
    """Older than the deadline — file and emptied date swept out; fresh and root — in place."""
    _silence(monkeypatch)
    base = str(tmp_path)
    old = _touch(os.path.join(base, 'logs', 'archives', '2026', '01', '05', 'a.log.gz'), age_days=5)
    fresh = _touch(os.path.join(base, 'logs', 'archives', '2026', '06', '15', 'b.log.gz'), age_days=0.5)

    stats = cronicle_log_prune(keep_days=3, base_dir=base)

    assert not os.path.exists(old), 'a file older than the deadline must disappear'
    assert os.path.exists(fresh), 'the fresh log must not be touched'
    root = os.path.join(base, 'logs', 'archives')
    assert os.path.isdir(root), 'the archives root stays: Cronicle writes into it'
    assert not os.path.isdir(os.path.join(root, '2026', '01')), 'the emptied date is removed'
    assert stats['files'] == 1 and stats['bytes'] > 0
    assert stats['kept_days'] == 3
    # The 05th and month 01 emptied — two directories; 2026 still stands with 06 inside.
    assert stats['dirs'] == 2


def test_prune_zero_days_clamped_to_one(tmp_path, monkeypatch):
    """Zero turns into one day: the cleanup does not "remove today's log too"."""
    _silence(monkeypatch)
    base = str(tmp_path)
    two_days = _touch(os.path.join(base, 'logs', 'archives', 'x.log'), age_days=2)
    today = _touch(os.path.join(base, 'logs', 'archives', 'today.log'), age_days=0.2)

    stats = cronicle_log_prune(keep_days=0, base_dir=base)

    assert stats['kept_days'] == 1
    assert not os.path.exists(two_days) and os.path.exists(today)


def test_prune_second_target_dir_also_cleaned(tmp_path, monkeypatch):
    """`logs/jobs` is the second cleanup target: the old is removed there too."""
    _silence(monkeypatch)
    base = str(tmp_path)
    old = _touch(os.path.join(base, 'logs', 'jobs', 'run-1.log'), age_days=10)

    stats = cronicle_log_prune(keep_days=3, base_dir=base)

    assert not os.path.exists(old) and stats['files'] == 1


def test_prune_missing_dirs_is_quiet_zero(tmp_path, monkeypatch):
    """Fresh installation without rotation — zeros, not an error."""
    _silence(monkeypatch)
    stats = cronicle_log_prune(keep_days=3, base_dir=str(tmp_path / 'nowhere'))
    assert stats == {'files': 0, 'bytes': 0, 'dirs': 0, 'kept_days': 3}


def test_prune_never_follows_symlink_out(tmp_path, monkeypatch):
    """Symlink from archives outside: the cleanup does not dereference it — the target lives on."""
    _silence(monkeypatch)
    base = str(tmp_path / 'cronicle')
    outside = str(tmp_path / 'outside.log')
    _touch(outside, age_days=9)
    link = os.path.join(base, 'logs', 'archives', 'escape.log')
    os.makedirs(os.path.dirname(link), exist_ok=True)
    os.symlink(outside, link)
    stamp = log_mod.time.time() - 9 * DAY
    os.utime(link, (stamp, stamp), follow_symlinks=False)

    cronicle_log_prune(keep_days=3, base_dir=base)

    assert os.path.exists(outside), 'a foreign file via symlink cannot be deleted'


def test_prune_skips_archives_symlinked_outside(tmp_path, monkeypatch):
    """Whole `archives` is a symlink outside: the `_inside` guard must stay silent and not clean."""
    _silence(monkeypatch)
    base = str(tmp_path / 'cronicle')
    elsewhere = tmp_path / 'elsewhere' / 'deep'
    victim = _touch(str(elsewhere / 'old.log'), age_days=9)
    os.makedirs(os.path.join(base, 'logs'), exist_ok=True)
    os.symlink(str(elsewhere), os.path.join(base, 'logs', 'archives'))

    stats = cronicle_log_prune(keep_days=3, base_dir=base)

    assert os.path.exists(victim), 'the cleanup would go into a foreign directory via the symlink'
    assert stats['files'] == 0


# ————— the `_inside` guard —————

def test_inside_paths(tmp_path):
    """Inside — only what lies under the directory; the directory itself is not "inside" itself."""
    base = str(tmp_path)
    assert _inside(os.path.join(base, 'logs', 'a'), base)
    assert not _inside(base, base)
    assert not _inside(str(tmp_path.parent), base)


def test_inside_rejects_relative_mix_and_bogus():
    """A mix of relative and absolute and trivial paths — "not inside", without a crash."""
    assert not _inside('logs/archives', '/nonexistent-base-xyz')
    assert not _inside('', '')


# ————— sizes —————

def test_sizes_reports_both_heaps(tmp_path, monkeypatch):
    """Archives and run history counted separately; no directory — zero."""
    import stat
    monkeypatch.setattr(log_mod, '_file_size',
                        lambda info: info.st_size if stat.S_ISREG(info.st_mode) else 0)
    base = str(tmp_path)
    _touch(os.path.join(base, 'logs', 'archives', 'a.gz'), age_days=1, size=1000)
    _touch(os.path.join(base, 'data', 'jobs', 'day', 'j.json'), age_days=1, size=2000)

    assert cronicle_log_sizes(base_dir=base) == {'archives': 1000, 'jobs': 2000}
    assert cronicle_log_sizes(base_dir=str(tmp_path / 'nope')) == {'archives': 0, 'jobs': 0}


def test_dir_size_counts_directories_too(tmp_path, monkeypatch):
    """Directories are in the count too (like `du`): hundreds of thousands of hash directories are gigabytes."""
    monkeypatch.setattr(log_mod, '_file_size', lambda info: 512)
    root = tmp_path / 'jobs'
    _touch(str(root / 'a' / 'b' / 'f.json'), age_days=0)

    # root + a + b + f.json = 4 entries of 512.
    assert _dir_size(str(root)) == 4 * 512


def test_file_size_blocks_not_length():
    """We measure blocks (like `du`), not length: 110 thousand one-byte files — a gigabyte on disk."""
    assert _file_size(types.SimpleNamespace(st_blocks=8, st_size=1)) == 8 * 512
    assert _file_size(types.SimpleNamespace(st_blocks=None, st_size=7)) == 7


# ————— report —————

def test_size_text_steps_by_thresholds():
    """KB up to a megabyte, MB up to a gigabyte, then GB: the order reads at one glance."""
    assert _size_text(0) == '0 KB'
    assert _size_text(3 * 1024) == '3 KB'
    assert _size_text(2 * 1024 * 1024 + 512 * 1024) == '2.5 MB'
    assert _size_text(3 * 1024 ** 3) == '3.00 GB'


def test_report_line_holds_both_halves():
    """Report line: how much removed and how much remains — both piles named."""
    line = cronicle_log_report(
        {'files': 12, 'bytes': 4096, 'dirs': 3, 'kept_days': 3},
        {'archives': 2 * 1024 * 1024, 'jobs': 512 * 1024})

    assert 'keeping 3 days' in line
    assert 'removed 12 files' in line and '4 KB' in line
    assert 'archives 2.0 MB' in line and 'run history 512 KB' in line


def test_report_survives_missing_keys():
    """Empty dictionaries — the same zeros and default value, not a `KeyError`."""
    line = cronicle_log_report({}, {})
    assert 'removed 0 files' in line and 'archives 0 KB' in line


def _touch(path: str, age_days: float, size: int = 10) -> str:
    """File with content and age in days: age is mtime, as in Cronicle's rotation."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as handle:
        handle.write(b'x' * size)
    stamp = (log_mod.time.time() - age_days * DAY)
    os.utime(path, (stamp, stamp))
    return path


def _silence(monkeypatch):
    monkeypatch.setattr(log_mod, 'logger_info', lambda *a, **k: None)
