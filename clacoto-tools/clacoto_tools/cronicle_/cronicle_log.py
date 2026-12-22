"""Cronicle log cleanup: keep only the last days, remove the rest.

Search: cronicle log cleanup, delete old cronicle archives, trim cronicle logs, cronicle disk space, log archives retention.
Documentation: cronicle

Cronicle cleans up after itself halfway. It rotates its own daily log itself —
filing it into `logs/archives/[yyyy]/[mm]/[dd]/[filename]-…log.gz` (the
`log_archive_path` setting in its `conf/config.json`) — but then never deletes
the archives. In the wild this accumulated 208 files and 30 MB over two months.

The second half, `data/jobs` with the run history, is none of this module's
business: Cronicle cleans it itself in nightly maintenance (`maintenance`) by
the `job_data_expire_days` setting. It is set via the environment variable
`CRONICLE_job_data_expire_days` — not here. We only show the size of that pile,
and here is why: the setting from the variable applies **in memory**, on disk
in `config.json` the old value remains, and there is no way to check whether it
arrived other than by the directory size.

⚠ **Where the logs lie is known to the caller.** The default path is
`data/cronicle` from the project root: that is how compose mounts it, and that
is how it worked before the move to the shared layer. A project that mounts
Cronicle differently passes its own directory as a parameter — a hardcoded
path would make the module non-portable.
"""

import os
import time

from clacoto_tools.logging_.logging_ import logger_info
from clacoto_tools.config_.config_root import config_root_project_root

# Default Cronicle directory, from the project root. Inside it are both the
# logs (`logs/`) and the run history (`data/jobs`).
CRONICLE_LOG_BASE = os.path.join('data', 'cronicle')

# Directories we clean — relative to the Cronicle directory. Both inside its
# logs: daily-rotation archives and logs of individual runs. The second is
# usually empty (Cronicle writes them into `data/jobs`), but occurs on old
# installations, and there is no reason to let it grow.
CRONICLE_LOG_DIRS = (
    os.path.join('logs', 'archives'),
    os.path.join('logs', 'jobs'),
)

# How many days of logs we keep.
CRONICLE_LOG_KEEP_DAYS = 3

# Run history: Cronicle cleans it itself, we only show the size (see the
# module docstring).
CRONICLE_LOG_JOBS_DIR = os.path.join('data', 'jobs')

# ⚠ The guard against someone else's directory lives in `_inside`: we clean
# only what lies **inside** the passed Cronicle directory. Path kinship is
# checked, not substring containment: before the move there was a
# `data/cronicle/logs` marker here, and it worked right up to the first project
# that mounted Cronicle differently — there the cleanup would silently do
# nothing. Silent inaction is worse than a refusal: the directory grows while
# the cronjob reports success.


def cronicle_log_prune(keep_days: int = CRONICLE_LOG_KEEP_DAYS, base_dir: str = '') -> dict:
    """
    Delete Cronicle logs older than `keep_days` days.

    Search: delete cronicle logs older than a few days, prune run history and archives, cronicle disk housekeeping

    Args:
        keep_days: how many last days to keep. Never less than one: zero would
            mean "remove today's log too", including the one Cronicle is
            writing into right now.
        base_dir: Cronicle directory. Empty — `data/cronicle` from the project root.

    Returns:
        `{'files': int, 'bytes': int, 'dirs': int, 'kept_days': int}` — how many
        files and bytes were freed and how many emptied directories removed.
    """
    keep_days = max(int(keep_days or 0), 1)
    deadline = time.time() - keep_days * 86400
    stats = {'files': 0, 'bytes': 0, 'dirs': 0, 'kept_days': keep_days}

    base = _base(base_dir)
    for rel_dir in CRONICLE_LOG_DIRS:
        root = os.path.join(base, rel_dir)
        if not os.path.isdir(root) or not _inside(root, base):
            continue
        _prune_dir(root, deadline, stats)

    logger_info(f"🧹 Cronicle logs: removed {stats['files']} files, "
                f"freed {stats['bytes'] // 1024} KB, directories {stats['dirs']}, "
                f"kept the last {keep_days} days.")
    return stats


def cronicle_log_sizes(base_dir: str = '') -> dict:
    """
    Size of both Cronicle piles in bytes: log archives and run history.

    Search: size of the cronicle log piles, how much disk do cronicle logs take, log archives and history bytes

    Returns:
        `{'archives': int, 'jobs': int}`. No directory — zero, this is not an
        error: on a fresh installation Cronicle has not rotated anything yet.
    """
    base = _base(base_dir)

    return {
        'archives': _dir_size(os.path.join(base, CRONICLE_LOG_DIRS[0])),
        'jobs': _dir_size(os.path.join(base, CRONICLE_LOG_JOBS_DIR)),
    }


def cronicle_log_report(stats: dict, sizes: dict) -> str:
    """
    Report line: what was removed and how much remains.

    Search: cronicle log cleanup report line, what was removed and how much remains, daily log pruning summary

    The report is short and goes out once a day, so no headings and lists — a
    person reads it at a glance in the notification feed.
    """
    return (f"🧹 Cronicle logs (keeping {stats.get('kept_days', CRONICLE_LOG_KEEP_DAYS)} days): "
            f"removed {stats.get('files', 0)} files, {_size_text(stats.get('bytes', 0))}. "
            f"Remaining: archives {_size_text(sizes.get('archives', 0))}, "
            f"run history {_size_text(sizes.get('jobs', 0))}.")


def _base(base_dir: str) -> str:
    """Cronicle directory: the passed one or `data/cronicle` from the project root.

    The same trick as `_dir` in `mysql_/mysql_seed.py` — and the copy there is
    deliberate: both are four-liners, both already call `config_root_project_root`, and a
    shared helper for them would tie the Cronicle journal to database seeding
    (`rule/code_structure.md`, §3).
    """
    if base_dir:
        return os.path.abspath(base_dir)

    return os.path.join(str(config_root_project_root()), CRONICLE_LOG_BASE)


def _inside(path: str, base: str) -> bool:
    """
    Whether `path` lies inside `base` — the guard before deletion (see the comment above).

    Both paths are made absolute and dereferenced: a symlink outside would
    otherwise pass the check and lead the cleanup into someone else's
    directory. `base` itself does not count as "inside itself" — the cleanup
    must not remove the whole Cronicle directory.
    """
    try:
        path, base = os.path.realpath(path), os.path.realpath(base)

        return path != base and os.path.commonpath([path, base]) == base
    except (OSError, ValueError):
        # ValueError — paths on different drives (Windows) or a mix of relative
        # and absolute. Both mean "not inside", not a reason to crash.
        return False


def _dir_size(path: str) -> int:
    """
    Disk space under the directory — the same as `du` shows.

    We count the directories themselves too, and this is no trifle: Cronicle
    lays the run history out into nested hash directories, hundreds of
    thousands of them, and on disk they take more than the files themselves.
    Without this count the report diverged from `du` twofold. Symlinks are
    counted by themselves, not by the target.
    """
    if not os.path.isdir(path):
        return 0

    total = 0
    for dir_path, _dir_names, file_names in os.walk(path):
        for name in [None] + list(file_names):
            entry = dir_path if name is None else os.path.join(dir_path, name)
            try:
                total += _file_size(os.lstat(entry))
            except OSError:
                continue

    return total


def _file_size(info) -> int:
    """
    Occupied space, not file length: we count blocks, like `du`.

    The difference here is not cosmetic. Cronicle's run history accumulates
    110 thousand tiny files: by length that is 121 MB, but on disk 1.1 GB,
    because each occupies a whole block. A length-based report would understate
    disk usage almost tenfold, and the whole point of the report is to see in
    time that the directory is growing.

    `st_blocks` is counted in 512-byte units regardless of the file system.
    It is absent on Windows — there we fall back to length: the service lives
    in linux containers, and this branch is only needed so the module imports
    anywhere.
    """
    blocks = getattr(info, 'st_blocks', None)

    return blocks * 512 if blocks is not None else info.st_size


def _size_text(size: int) -> str:
    """
    Bytes for a human: KB, MB, GB by thresholds.

    Three steps, because the report is read at a glance: "0.0 MB" on an empty
    directory and "1765.9 MB" on a full one are equally useless — the first
    does not show that there is something there, the second does not let you
    grasp the order of magnitude in one look.
    """
    size = int(size or 0)
    if size < 1024 * 1024:
        return f'{size // 1024} KB'
    if size < 1024 * 1024 * 1024:
        return f'{size / (1024 * 1024):.1f} MB'

    return f'{size / (1024 * 1024 * 1024):.2f} GB'


def _prune_dir(root: str, deadline: float, stats: dict) -> None:
    """Walk the directory bottom-up: files first, then emptied directories."""
    for dir_path, _dir_names, file_names in os.walk(root, topdown=False):
        for name in file_names:
            path = os.path.join(dir_path, name)
            _prune_file(path, deadline, stats)

        # We do not touch `root` itself: Cronicle writes into it and will not recreate it.
        if dir_path != root:
            _prune_empty_dir(dir_path, stats)


def _prune_file(path: str, deadline: float, stats: dict) -> None:
    """Delete a file if it is older than the deadline. Symlinks are neither touched nor dereferenced."""
    try:
        info = os.lstat(path)
    except OSError:
        return
    if info.st_mtime >= deadline:
        return

    try:
        os.remove(path)
    except OSError as e:
        # A busy or foreign file is no reason to crash the cleanup: the rest is cleaned anyway.
        logger_info(f"🧹 Cronicle logs: failed to remove {path}: {type(e).__name__}")
        return

    stats['files'] += 1
    stats['bytes'] += _file_size(info)


def _prune_empty_dir(path: str, stats: dict) -> None:
    """Remove a directory if nothing is left in it: otherwise empty dates pile up."""
    try:
        if os.listdir(path):
            return
        os.rmdir(path)
    except OSError:
        return

    stats['dirs'] += 1
