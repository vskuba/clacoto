"""
One headless Chrome launch owns its folder, its temporary directory and its process group.

Search: start headless chrome with private tmpdir, own chrome profile and temporary folder, stop chrome process group, clean up chrome temporary files
Documentation: web_headless

Chrome writes component downloads and URL-fetcher entries into the process's `TMPDIR`, not
into `--user-data-dir`; a launcher that removes only the profile leaves those entries in
`/tmp`. Here the profile and `TMPDIR` are two directories inside one folder with a fixed
prefix and the owner's pid/start time. The process starts in its own session (a process
group), is stopped as a group, waited for, and the folder is removed on a normal return, an
exception, a timeout, SIGTERM and SIGHUP of the owner. A folder left by a killed owner is
swept by the next launch: its recorded Chrome pid, start time and exact profile path decide
whether the orphan group is stopped before the folder is removed. Only names with this
prefix are ever touched.
"""
import contextlib
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time

# The one prefix of every owned folder; stale sweeping matches only this.
WEB_HEADLESS_PREFIX = 'webh_'

# The wait for a polite stop and for the group to disappear, seconds.
WEB_HEADLESS_STOP_WAIT = 5.0
WEB_HEADLESS_GROUP_WAIT = 5.0
WEB_HEADLESS_GROUP_STEP = 0.01

_FOLDER_RE = re.compile(
    r'^' + re.escape(WEB_HEADLESS_PREFIX) + r'(\d+)_(\d+)_[0-9a-f]{4}$')

# Chrome's ProcessSingleton adds this to the process TMPDIR; a Unix socket path is at most
# 107 bytes.  A long caller temp root would make Chrome die before the page is even loaded.
_SOCKET_TAIL = len('/com.google.Chrome.XXXXXX/SingletonSocket')
_SOCKET_MAX = 107

# The file inside an owned folder that records Chrome's pid (= its group id) and start time.
_CHROME_RECORD = 'chrome.pid'

_ACTIVE = []
_SIGNALS = (signal.SIGTERM, signal.SIGHUP)
_SIGNAL_INSTALLED = False
_PREV_HANDLERS = {}
_HANDLING_SIGNAL = False


@contextlib.contextmanager
def web_headless_chrome(argv=None, *, env=None, stdout=None, stderr=None,
                        text=False, encoding=None, errors=None):
    """
    Start one headless Chrome in an owned folder; yield the session and clean up on exit.

    Search: start headless chrome owned folder, private TMPDIR for chrome, stop whole chrome process group, remove chrome temporary folder

    The owned folder contains `profile/` (passed as `--user-data-dir`) and `tmp/` (the
    child's `TMPDIR`, `TEMP` and `TMP`). A previous folder with the same prefix whose owner
    pid and start time are no longer alive is removed before this launch. The folder is
    removed after the process group has been stopped and waited for.

    Args:
        argv: browser argv; `--user-data-dir` is inserted here and must not be passed.
            None — create the folder/session and let `.start()` or `.run()` launch a pass.
        env: extra environment values merged over the inherited environment; the private
            temp trio wins over it.
        stdout, stderr, text, encoding, errors: the `subprocess.Popen` stream arguments.
        yields: a session with `proc`, `folder`, `profile`, `tmpdir`, `start`, `run` and
            `communicate`.

    Raises:
        ValueError: `argv` already names `--user-data-dir`.
        OSError, subprocess.SubprocessError: the browser could not start.
    """
    folder = _make_folder()
    session = _HeadlessSession(folder, env=env)
    _register(session)
    try:
        if argv is not None:
            session.start(argv, stdout=stdout, stderr=stderr, text=text,
                          encoding=encoding, errors=errors)
        yield session
    finally:
        session._close()


def web_headless_run(argv, *, timeout=None, env=None, stdout=subprocess.PIPE,
                     stderr=subprocess.PIPE, text=False, encoding=None, errors=None):
    """
    Run one address-to-exit headless Chrome in an owned folder and return its result.

    Search: run headless chrome and collect output, one shot chrome command with private tmpdir, timeout a chrome command

    Args:
        argv: browser argv without `--user-data-dir`; the launcher adds the owned profile.
        timeout: seconds to wait for exit; None — no ceiling.
        env, stdout, stderr, text, encoding, errors: as in `subprocess.run` and
            `web_headless_chrome`.
        returns: `subprocess.CompletedProcess` with stdout/stderr from the streams asked.

    Raises:
        subprocess.TimeoutExpired: the command did not finish in time; its group is stopped
            and its folder removed before the error propagates.
    """
    with web_headless_chrome(env=env, stdout=stdout, stderr=stderr, text=text,
                             encoding=encoding, errors=errors) as chrome:
        return chrome.run(argv, timeout=timeout, stdout=stdout, stderr=stderr,
                          text=text, encoding=encoding, errors=errors)


class _HeadlessSession:
    """The owned folder and the currently running Chrome process group."""

    def __init__(self, folder, env=None):
        self.folder = folder
        self.profile = os.path.join(folder, 'profile')
        self.tmpdir = os.path.join(folder, 'tmp')
        self.proc = None
        self._env = env
        self._closed = False

    def start(self, argv, *, stdout=None, stderr=None, text=False,
              encoding=None, errors=None):
        """Stop the previous pass (if any) and start Chrome in the same owned folder."""
        self._stop_current()
        argv = list(argv)
        if not argv:
            raise ValueError('a Chrome launch needs at least the browser argv')
        if any(arg.startswith('--user-data-dir=') for arg in argv):
            raise ValueError('the launcher owns --user-data-dir; do not pass it')
        command = [argv[0], f'--user-data-dir={self.profile}', *argv[1:]]
        self.proc = subprocess.Popen(
            command, env=self._child_env(), stdout=stdout, stderr=stderr,
            text=text, encoding=encoding, errors=errors, start_new_session=True)
        try:
            self._write_chrome_record()
        except OSError:
            self._stop_current()
            raise
        return self.proc

    def run(self, argv, *, timeout=None, stdout=None, stderr=None, text=False,
            encoding=None, errors=None):
        """Start one pass in the owned folder and return its CompletedProcess."""
        self.start(argv, stdout=stdout, stderr=stderr, text=text,
                   encoding=encoding, errors=errors)
        return self.communicate(timeout=timeout)

    def communicate(self, timeout=None):
        """Wait for the current pass and return its output; a timeout stops the group."""
        proc = self.proc
        if proc is None:
            raise RuntimeError('Chrome is not running')
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self._stop_current()
            raise
        return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)

    def _write_chrome_record(self):
        """Write Chrome's pid and start time inside the owned folder for a later sweep."""
        proc = self.proc
        started = 0
        for _ in range(100):
            started = _owner_start(proc.pid) or 0
            if started or proc.poll() is not None:
                break
            time.sleep(0.005)
        with open(os.path.join(self.folder, _CHROME_RECORD), 'w', encoding='utf-8') as handle:
            handle.write(f'{proc.pid} {started}\n')

    def _close(self):
        """Remove the folder once this session's process group is gone; idempotent."""
        if self._closed:
            return
        with _signals_blocked():
            self._closed = True
            try:
                self._stop_current()
            finally:
                _unregister(self)
                shutil.rmtree(self.folder, ignore_errors=True)

    def _stop_current(self):
        """Stop the current process group, wait, and forget the handle."""
        proc = self.proc
        if proc is None:
            return
        _stop_process_group(proc)
        self.proc = None

    def _child_env(self):
        """The inherited environment plus the private temp trio."""
        child = os.environ.copy()
        if self._env:
            child.update({str(key): str(value) for key, value in self._env.items()})
        child['TMPDIR'] = child['TEMP'] = child['TMP'] = self.tmpdir
        return child


def _make_folder():
    """Create the owned folder, its profile and its private TMPDIR."""
    start = _owner_start(os.getpid())
    start = start if start is not None else 0
    root = _launch_root(start)
    _sweep_stale(root)
    folder = None
    for _ in range(20):
        name = f'{WEB_HEADLESS_PREFIX}{os.getpid()}_{start}_{os.urandom(2).hex()}'
        folder = os.path.join(root, name)
        try:
            os.mkdir(folder, 0o700)
            break
        except FileExistsError:
            folder = None
    if folder is None:
        raise FileExistsError(f'could not create an owned folder under {root}')
    try:
        os.makedirs(os.path.join(folder, 'profile'))
        os.makedirs(os.path.join(folder, 'tmp'))
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder


def _launch_root(start):
    """The caller's temp root, or /tmp when a long path would break Chrome's socket."""
    sample = f'{WEB_HEADLESS_PREFIX}{os.getpid()}_{start}_0000'
    root = tempfile.gettempdir()
    if _fits_socket(root, sample):
        return root
    fallback = '/tmp'
    if os.path.isdir(fallback) and _fits_socket(fallback, sample):
        return fallback
    return root


def _fits_socket(root, name):
    """Whether Chrome's singleton socket under this folder fits the Unix path limit."""
    return len(os.path.join(root, name, 'tmp')) + _SOCKET_TAIL <= _SOCKET_MAX


def _sweep_stale(root):
    """Remove only this prefix's folders under root whose owner pid and start time are dead."""
    try:
        entries = list(os.scandir(root))
    except OSError:
        return
    for entry in entries:
        match = _FOLDER_RE.match(entry.name)
        if match is None:
            continue
        try:
            if not entry.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue
        pid, started = int(match.group(1)), int(match.group(2))
        if _owner_start(pid) == started:
            continue
        _stop_stale_chrome(entry.path)
        shutil.rmtree(entry.path, ignore_errors=True)


def _stop_stale_chrome(folder):
    """Stop the recorded Chrome group only when pid, start time and profile path all match."""
    record = os.path.join(folder, _CHROME_RECORD)
    try:
        with open(record, encoding='utf-8') as handle:
            fields = handle.read().split()
    except OSError:
        return
    if len(fields) != 2:
        return
    try:
        pid, started = int(fields[0]), int(fields[1])
    except ValueError:
        return
    if started <= 0 or _owner_start(pid) != started:
        return
    if not _process_uses_folder(pid, folder):
        return
    _stop_group_pid(pid)


def _process_uses_folder(pid, folder):
    """Whether pid's command line names exactly this owned folder as its profile."""
    try:
        raw = open(f'/proc/{pid}/cmdline', 'rb').read().decode('utf-8', 'replace')
    except OSError:
        return False
    profile = os.path.join(folder, 'profile')
    for path in (folder, profile):
        needle = f'--user-data-dir={path}'
        at = raw.find(needle)
        while at != -1:
            before = raw[at - 1] if at else '\0'
            end = at + len(needle)
            after = raw[end] if end < len(raw) else '\0'
            if before in '\0\t\n ' and after in '\0\t\n ':
                return True
            at = raw.find(needle, at + 1)
    return False


def _stop_group_pid(pid):
    """SIGTERM a recorded Chrome group, wait, then SIGKILL what remains."""
    if not _group_alive(pid):
        return
    _signal_group(pid, signal.SIGTERM)
    _wait_group(pid, WEB_HEADLESS_STOP_WAIT)
    if _group_alive(pid):
        _signal_group(pid, signal.SIGKILL)
        _wait_group(pid, WEB_HEADLESS_GROUP_WAIT)


def _owner_start(pid):
    """The start time of pid from /proc, or None when it is gone."""
    try:
        raw = open(f'/proc/{pid}/stat', encoding='utf-8').read()
    except OSError:
        return None
    try:
        return int(raw.rsplit(')', 1)[1].split()[19])
    except (IndexError, ValueError):
        return None


def _stop_process_group(proc):
    """SIGTERM the whole group; wait; SIGKILL what is left; reap the leader."""
    pgid = proc.pid
    _signal_group(pgid, signal.SIGTERM)
    if proc.poll() is None:
        _wait_proc(proc, WEB_HEADLESS_STOP_WAIT)
    if proc.poll() is not None:
        _wait_group(pgid, WEB_HEADLESS_STOP_WAIT)
    if _group_alive(pgid):
        _signal_group(pgid, signal.SIGKILL)
        _wait_group(pgid, WEB_HEADLESS_GROUP_WAIT)
    if proc.poll() is None:
        _wait_proc(proc, WEB_HEADLESS_GROUP_WAIT)


def _signal_group(pgid, signum):
    """Send one signal to the group, ignoring a group that is already gone."""
    try:
        os.killpg(pgid, signum)
    except (ProcessLookupError, PermissionError):
        pass


def _group_alive(pgid):
    """Whether any process still belongs to the group."""
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_group(pgid, timeout):
    """Wait until the group disappears or the timeout ends."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _group_alive(pgid):
            return
        time.sleep(WEB_HEADLESS_GROUP_STEP)


def _wait_proc(proc, timeout):
    """Reap the leader if it exits within the timeout; no exception on timeout."""
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        pass


def _register(session):
    """Track the active session and install cleanup signal handlers when needed."""
    _ACTIVE.append(session)
    if threading.current_thread() is threading.main_thread():
        _install_signal()


def _unregister(session):
    """Forget one session; restore the previous handlers when the last one goes."""
    if session in _ACTIVE:
        _ACTIVE.remove(session)
    if not _ACTIVE and _SIGNAL_INSTALLED \
            and threading.current_thread() is threading.main_thread():
        _restore_signal()


def _install_signal():
    """Install the SIGTERM and SIGHUP cleanup handlers once in the main thread."""
    global _SIGNAL_INSTALLED
    if _SIGNAL_INSTALLED:
        return
    for signum in _SIGNALS:
        _PREV_HANDLERS[signum] = signal.getsignal(signum)
        signal.signal(signum, _on_signal)
    _SIGNAL_INSTALLED = True


def _restore_signal():
    """Put the previous SIGTERM and SIGHUP handlers back."""
    global _SIGNAL_INSTALLED
    if not _SIGNAL_INSTALLED:
        return
    for signum, previous in list(_PREV_HANDLERS.items()):
        signal.signal(signum, previous if previous is not None else signal.SIG_DFL)
    _PREV_HANDLERS.clear()
    _SIGNAL_INSTALLED = False


def _on_signal(signum, frame):
    """Clean every active session, then hand the signal to the previous handler."""
    global _HANDLING_SIGNAL
    if _HANDLING_SIGNAL:
        return
    previous = _PREV_HANDLERS.get(signum)
    _HANDLING_SIGNAL = True
    try:
        for session in list(_ACTIVE):
            try:
                session._close()
            except Exception:
                pass
    finally:
        _HANDLING_SIGNAL = False
    _restore_signal()
    if callable(previous):
        previous(signum, frame)
    elif previous == signal.SIG_IGN:
        return
    else:
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)


@contextlib.contextmanager
def _signals_blocked():
    """Keep cleanup signals from interrupting a cleanup that is removing the folder."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    try:
        old = signal.pthread_sigmask(signal.SIG_BLOCK, set(_SIGNALS))
    except (AttributeError, OSError):
        yield
        return
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, old)
