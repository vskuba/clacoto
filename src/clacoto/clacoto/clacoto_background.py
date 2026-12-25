"""The shared machinery of a self-refreshing background cache: lock files and a detached spawn.

Search: background refresh lock, detached low priority worker spawn, stale lock takeover,
stale worker pid recovery, atomic lock claim.
Documentation: clacoto_report

The stats report tick and the loop verdict worker are two callers of one mechanism. Both write
a lock (owner pid and timestamp), spawn a low-priority detached process once, leave the lock
to the child, and let a later tick take a stale lock over. This module owns those three moves;
the callers own their paths, their readiness rules and their child command. It is stdlib-only
at import so a hook may use it without loading the heavy report chain.
"""
import os
import time


def clacoto_background_lock_fresh(lock: str, stale_s: float, now: float = 0.0,
                                  check_pid: bool = False) -> bool:
    """Whether a lock stands and is younger than the stale window — one `stat`.

    Search: background lock fresh check, stale lock age check, dead worker lock check

    Args:
        lock: the lock file path.
        stale_s: seconds after which a lock is a dead worker's, whatever its pid says.
        now: "now" in epoch seconds; 0 — `time.time()`.
        check_pid: when true, a lock naming a pid that is no longer alive is stale even if its
            timestamp is young. The stats lock keeps its historical age-only rule; the loop
            worker wants a crashed child recovered on the next due tick.

    Returns:
        bool: True — a live worker owns the lock; False — missing or stale.
    """
    now = float(now or time.time())
    try:
        st = os.stat(lock)
    except OSError:
        return False
    if now - st.st_mtime >= stale_s:
        return False
    if check_pid:
        try:
            with open(lock, encoding='utf-8') as handle:
                pid = int(handle.read().split()[0])
        except (OSError, ValueError, IndexError):
            return False
        if pid <= 0:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass                       # alive, owned by another user
        except OSError:
            return False
    return True


def clacoto_background_lock_acquire(lock: str, stale_s: float, now: float = 0.0,
                                    check_pid: bool = False) -> bool:
    """Take a lock atomically (`O_CREAT|O_EXCL`); a live lock held by another — False.

    Search: acquire background refresh lock, atomic lock creation, take over stale lock

    A stale lock (older than the window, or with a dead owner when `check_pid` is on) is
    unlinked and retaken. The lock carries this process's pid and the timestamp; a spawn
    rewrites it with the child's pid so the child owns and releases it at the end.

    Args:
        lock: the lock file path.
        stale_s: the stale window in seconds.
        now: "now" in epoch seconds; 0 — `time.time()`.
        check_pid: whether a dead owner's younger lock may be taken over.

    Returns:
        bool: True — the lock is ours; False — another worker holds it or the folder is
        unwritable.
    """
    now = float(now or time.time())
    try:
        os.makedirs(os.path.dirname(lock), exist_ok=True)
    except OSError:
        return False
    for _attempt in range(2):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            if clacoto_background_lock_fresh(lock, stale_s, now, check_pid):
                return False
            try:
                os.unlink(lock)
                continue
            except OSError:
                return False
        except OSError:
            return False
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write(f'{os.getpid()} {now}\n')
        except OSError:
            return False
        return True
    return False


def clacoto_background_lock_own(lock: str) -> bool:
    """Whether the lock names this very process: a spawned worker finds the lock its parent handed over.

    Search: does this process own the lock, lock handed over to the child, own pid in the lock file

    Args:
        lock: the lock file path.

    Returns:
        bool: True — the pid in the lock is ours; False — another one, no lock or an unreadable one.
    """
    try:
        with open(lock, encoding='utf-8') as handle:
            return int(handle.read().split()[0]) == os.getpid()
    except (OSError, ValueError, IndexError):
        return False


def clacoto_background_lock_release(lock: str, stale_s: float, now: float = 0.0,
                                    check_pid: bool = False) -> None:
    """Release a lock when this process owns it (or it went stale); failure-soft.

    Search: release background refresh lock, remove lock file

    The pid in the lock names the owner. A foreign fresh lock is left alone — its owner is
    still at work. A stale lock is dropped anyway: its owner is gone.

    Args:
        lock: the lock file path.
        stale_s: the stale window in seconds.
        now: "now" in epoch seconds; 0 — `time.time()`.
        check_pid: whether a dead owner's younger lock is stale too.
    """
    try:
        with open(lock, encoding='utf-8') as handle:
            text = handle.read()
        pid = int(text.split()[0])
    except (OSError, ValueError, IndexError):
        pid = -1
    if pid not in (os.getpid(), -1) and clacoto_background_lock_fresh(
            lock, stale_s, now, check_pid):
        return
    try:
        os.unlink(lock)
    except OSError:
        pass


def clacoto_background_spawn(argv: list, lock: str, log_path: str, env: dict | None = None,
                             cwd: str | None = None, preexec_fn=None, now: float = 0.0) -> bool:
    """Spawn a detached low-priority child and hand it the lock; failure-soft.

    Search: spawn detached background worker, low priority child process, background worker lock

    The child gets a new session (`start_new_session` — it outlives the hook), stdin from
    /dev/null and its output appended to `log_path`. The lock must already be held by the
    caller; this writes the child's pid into it, so the child owns it and releases it when the
    work lands. A spawn failure releases the lock.

    Args:
        argv: the child command.
        lock: the lock file path the caller acquired.
        log_path: the file stdout and stderr append to; its folder is created.
        env: the child environment; None — the current environment.
        cwd: the child working directory; None — the current one.
        preexec_fn: the child setup hook (the nice call), or None.
        now: "now" in epoch seconds for the lock timestamp; 0 — `time.time()`.

    Returns:
        bool: True — the child process was started; False — the spawn failed and the lock was
        released.
    """
    try:
        import subprocess                                    # the rare spawn path only
        folder = os.path.dirname(os.path.abspath(log_path))
        os.makedirs(folder, exist_ok=True)
        with open(log_path, 'ab') as log:
            child = subprocess.Popen(
                list(argv), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                start_new_session=True, preexec_fn=preexec_fn, env=env, cwd=cwd)
        stamp = float(now or time.time())
        with open(lock, 'w', encoding='utf-8') as handle:
            handle.write(f'{child.pid} {stamp}\n')
        return True
    except OSError:
        try:
            os.unlink(lock)
        except OSError:
            pass
        return False


def clacoto_background_nice(level: int):
    """Return the child setup hook that lowers the worker's priority by `level`.

    Search: background worker nice function, low priority child setup

    Args:
        level: the niceness increment passed to `os.nice`.

    Returns:
        callable: a zero-argument function for `preexec_fn`.
    """
    def _nice() -> None:
        os.nice(level)
    return _nice
