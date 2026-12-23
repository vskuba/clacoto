"""The one release-lock check: a release owns the data directory through its flock.

Search: release lock held check, directory flock, release owns data directory.
Documentation: claude_plugin_runtime

`ship.lock` is only the holder description. The lock itself is a `flock` on the data
directory, so a stale holder file never looks like a live release and an edit of the file
never releases the lock. The release, deploy lint and the SessionStart hook all ask this
one helper instead of carrying their own copy of the try-lock.
"""
import fcntl
import json
import os
import sys
import time
from pathlib import Path

CLAUDE_PLUGIN_RELEASE_LOCK_FILE = 'ship.lock'


def claude_plugin_release_lock_held(data) -> bool:
    """Whether a release holds the directory flock on `data`.

    Search: release lock held check, directory flock held, release owns data directory.
    """
    directory = Path(data)
    try:
        fd = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        except OSError:
            return False
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def claude_plugin_release_lock_acquire(data_dir, holder=None):
    """Take the data-directory flock and write its holder; return `(handle, path_or_reason)`.

    Search: acquire release lock, take data directory flock, write ship.lock holder.
    """
    data = Path(data_dir)
    data.mkdir(parents=True, exist_ok=True)
    path = data / CLAUDE_PLUGIN_RELEASE_LOCK_FILE
    try:
        dir_fd = os.open(str(data), os.O_RDONLY)
    except OSError as bad:
        return None, f'cannot lock the data directory {data}: {bad}'
    try:
        fcntl.flock(dir_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(dir_fd)
        try:
            handle = open(path, 'r', encoding='utf-8')
        except OSError:
            return None, 'unknown holder'
        with handle:
            handle.seek(0)
            return None, handle.read().strip() or 'unknown holder'
    except OSError as bad:
        os.close(dir_fd)
        return None, f'cannot lock the data directory {data}: {bad}'
    if holder is None:
        holder = {'pid': os.getpid(), 'user': os.environ.get('USER', ''),
                  'started': int(time.time()), 'repo': '', 'argv': ' '.join(sys.argv)}
    handle = open(path, 'a+', encoding='utf-8')
    handle.seek(0)
    handle.truncate()
    handle.write(json.dumps(holder))
    handle.flush()
    return (dir_fd, handle), path


def claude_plugin_release_lock_still(handle, path) -> str:
    """'' while this release still holds the directory flock, else the reason it does not.

    Search: release lock still held, directory flock still ours, lock replaced reason.
    """
    if handle is None:
        return ''
    if isinstance(handle, tuple):
        dir_fd = handle[0]
        try:
            fcntl.flock(dir_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return f'lock of {path} was taken by another release'
        except OSError as bad:
            return f'lock file {path} cannot be checked: {bad}'
        return ''
    try:
        if os.stat(path).st_ino != os.fstat(handle.fileno()).st_ino:
            return f'lock file {path} was replaced during the release'
    except OSError as bad:
        return f'lock file {path} cannot be checked: {bad}'
    return ''


def claude_plugin_release_lock_release(handle) -> None:
    """Clear the holder file, release the directory flock and close both handles.

    Search: release lock cleanup, clear ship.lock holder, drop directory flock.
    """
    if handle is None:
        return
    if isinstance(handle, tuple):
        dir_fd, handle = handle
    else:
        dir_fd = None
    if handle is not None:
        for action in (lambda: (handle.seek(0), handle.truncate(), handle.flush()),
                       lambda: fcntl.flock(handle.fileno(), fcntl.LOCK_UN), handle.close):
            try:
                action()
            except OSError:
                pass
    if dir_fd is not None:
        try:
            fcntl.flock(dir_fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(dir_fd)
        except OSError:
            pass
