"""The live-HOME guard: the shared test isolation fails a run when a test writes the real home.

The plugin state lives under the person's home — the session switch log under
``~/.local/state``, the settings under ``~/.claude`` — and 2026-12-17 showed
what an unbound test process does there: recipe fixtures and refused-hook probes landed in the
real switch log. The shared isolation redirects ``HOME`` per test, so a leak needs a test that
forgets it: a real-env module import, a daemon handler answering outside the redirect window, a
subprocess started with an env that has no ``HOME`` (where ``expanduser`` silently falls back
to the passwd entry — the real home). This module installs an ``sys.addaudithook`` observer over
the test process itself: every write-open, mkdir, rename, remove or rmtree whose resolved path
lies under the REAL home (read from the passwd database, never from ``$HOME``) is recorded,
together with the test that ran; every subprocess launched with an env lacking ``HOME``, or
carrying the real one, too.

The one exemption is the toolchain's own bytecode traffic (see ``_live_home_bytecode_cache``):
when a suite runs from a copy that sits under the watched home — the base's dependent step runs
a plugin from ``~/.claude/plugins/cache/`` and 2026-12-20 showed every ``__pycache__`` compile
landing in the verdict — the interpreter's and pytest's assertion-rewrite caches are not test
behaviour. The verdict keeps the first `TESTS_LIVE_HOME_KEEP` violations whole and counts the
rest, so a run that leaked everywhere still answers in bounded memory and the message ends
with "and N more".

This is a **universal tool** (rule 8): it imports no core module. ``tests_isolation`` adopts it
as autouse fixtures in the shared plugin: the watch installs with the plugin import (collection
included), each test opens an attribution window (a ``clacoto_real_env`` mark may touch the
machine on purpose), and the session verdict fails the run listing every write that landed
outside the sandbox home. ``CLACOTO_TESTS_ALLOW_REAL_HOME=1`` is the whole-run escape hatch for
a suite that must face the machine; the per-test allowance is the marker, not this variable.

Search: guard tests against writing the real HOME, audit hook for test isolation, subprocess
Documentation: tests_isolation
env missing HOME, switch log polluted by tests, pytest __pycache__ bytecode cache flagged
by the live HOME guard.
"""
import os
import pwd
import re
import sys
import threading
from pathlib import Path

# The real-home subtrees whose writes the guard watches: the plugin's caches, state dirs,
# Claude Code's settings — everything the 17.12 pollution touched, and their neighbours.
TESTS_LIVE_HOME_WATCH = ('.cache', '.local', '.claude', '.claude.json', '.claude-plugin', '.config')

# The one deliberate opt-out, for a run that must face the machine (the lead's, not the suite's).
TESTS_LIVE_HOME_ALLOW_ENV = 'CLACOTO_TESTS_ALLOW_REAL_HOME'
# How many violations the verdict keeps whole; the rest are one count, so a run that leaked
# everywhere still answers in bounded memory (the first 200 are the incident report).
TESTS_LIVE_HOME_KEEP = 200

_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

# The bytecode cache's own traffic, exempt from the watch: the interpreter compiles every imported
# module into a `__pycache__` directory beside its source and pytest's assertion rewriting does
# the same to the test modules, each writing the `.pyc` through a `.pyc.<pid>` temp renamed into
# place. Those are the toolchain, not test behaviour — a suite run from a copy under the watched
# home would otherwise report every compile as a leak.
_BYTECODE_DIR = '__pycache__'
_PYC_TEMP_SUFFIX = re.compile(r'\.pyc\.\d+$')

_lock = threading.RLock()
_state = {'roots': (), 'real_home': '', 'allow': False, 'installed': False,
          'test_allow': False, 'current': '(suite setup)', 'violations': [], 'overflow': 0}


def tests_live_home_guard_real_home() -> str:
    """The person's home as the OS knows it — the passwd entry, never the redirected `$HOME`.

    Search: real home while HOME points to the sandbox, pwd.getpwuid home for the guard.
    """
    return str(Path(pwd.getpwuid(os.getuid()).pw_dir).resolve())


def tests_live_home_guard_install(real_home=None) -> tuple:
    """Start watching the real home from this process: installs the audit hook once, idempotent.

    Search: install the live HOME guard at session start, addaudithook write watch.

    ``real_home`` redirects the watch (a self-test watches a decoy home); ``tests_isolation``
    calls this bare at import, so collection itself is watched. Returns the watched prefixes.
    """
    home = str(Path(real_home or tests_live_home_guard_real_home()).resolve())
    with _lock:
        _state['real_home'] = home
        _state['roots'] = tuple(os.path.join(home, one) for one in TESTS_LIVE_HOME_WATCH)
        _state['allow'] = os.environ.get(TESTS_LIVE_HOME_ALLOW_ENV, '').strip() == '1'
        if not _state['installed']:
            sys.addaudithook(_live_home_guard_audit)
            _state['installed'] = True
        return _state['roots']


def tests_live_home_guard_violations() -> list:
    """The recorded writes outside the sandbox, one line each — empty means the suite stayed home.

    Search: test violations of the real HOME, guard report lines for the session teardown.

    At most `TESTS_LIVE_HOME_KEEP` lines: the first ones whole, the rest as one count
    (`tests_live_home_guard_overflow`) — a run that leaked everywhere answers in bounded memory.
    """
    with _lock:
        return list(_state['violations'])


def tests_live_home_guard_overflow() -> int:
    """How many violations the kept list dropped past `TESTS_LIVE_HOME_KEEP` — 0 when all fit.

    Search: live HOME guard overflow count, violations beyond the kept list.
    """
    with _lock:
        return int(_state['overflow'])


def tests_live_home_guard_summary() -> dict:
    """The run's home-write fact: the total violation count and the first paths, `~`-relative.

    Search: home write summary for the journal, first violation paths with tilde, total
    home violations count.

    The `tests.home_write` journal row is built from this: `count` is every violation
    (the kept list plus the overflow), `paths` the first five distinct paths the kept
    lines name, with the real home spelled `~` — never an absolute home path. Lines
    that name no path (a subprocess env without HOME) contribute to the count only.
    """
    with _lock:
        violations = list(_state['violations'])
        home = str(_state['real_home'] or '')
        overflow = int(_state['overflow'])
    paths, seen = [], set()
    for line in violations:
        path = _live_home_violation_path(line, home)
        if path and path not in seen:
            seen.add(path)
            paths.append(path)
            if len(paths) >= 5:
                break
    return {'count': len(violations) + overflow, 'paths': paths}


def _live_home_violation_path(line: str, home: str) -> str:
    """The first home path one violation line names, `~`-relative; '' when it names none."""
    if not home:
        return ''
    for token in str(line or '').split():
        token = token.strip('\'"')
        if token.startswith('HOME='):
            token = token[len('HOME='):].strip('\'"')
        if token == home:
            return '~'
        if token.startswith(home + os.sep):
            return '~' + token[len(home):]
    return ''


def tests_live_home_guard_reset() -> None:
    """Forget recorded violations — only the guard's own test calls it, to leave the session
    verdict clean after demonstrating a detection (a suite run never reaches this).

    Search: clear live HOME guard violations for the guard self test.
    """
    with _lock:
        _state['violations'] = []
        _state['overflow'] = 0


def tests_live_home_guard_purge(attribution: str) -> list:
    """Drop the violations recorded under `attribution` (the caller's node id), return them.

    Search: guard self test removes its own demonstrated violations from the session verdict.

    Only the guard's own test calls this: it installs a decoy home and writes there on purpose,
    and those lines must not join the session verdict. Anything else recorded before or after —
    a real leak by another test — stays untouched.
    """
    with _lock:
        kept, mine = [], []
        for one in _state['violations']:
            (mine if one.startswith(attribution) else kept).append(one)
        _state['violations'] = kept
        return mine


def tests_live_home_guard_window_open(name: str, allows_real: bool = False) -> None:
    """Open the attribution window of one test: its writes are recorded under `name`.

    Search: attribute the violation to the running test, clacoto_real_env allowance window.
    """
    with _lock:
        _state['current'] = name
        _state['test_allow'] = bool(allows_real)


def tests_live_home_guard_window_close() -> None:
    """Close the attribution window: a marked test's allowance never carries past it.

    Search: reset the real-home allowance after a marked test.
    """
    with _lock:
        _state['current'] = '(between tests)'
        _state['test_allow'] = False


def tests_live_home_guard_classify(event, args) -> str:
    """The violation line for one audit event — '' when the event is a harmless one.

    Search: classify an audit event as a write outside the sandbox home, subprocess env
    without HOME detection, __pycache__ bytecode writes ignored by the guard.

    Reads `args` — the shape `sys.addaudithook` delivers
    (`https://docs.python.org/3/library/audit-events.html`) — and, for `os.mkdir`, whether
    the destination folder already exists (an existing folder is not a write). Watches the
    write-shaped opens (a mode with w/a/x/+, and an `open` event whose mode is None — os.open,
    Path.touch, tempfile — by its flags: WRITE|CREAT|APPEND|TRUNC), the destructive filesystem
    calls (a rename counts by its DESTINATION, an unlink/rmdir by
    its path, a mkdir only when the folder is new),
    and `subprocess.Popen` envs: a child launched without `HOME` in a hand-built env resolves
    `~` through the passwd entry — the real home; a child handed the real home explicitly is
    the same leak spelled out. Bytecode-cache traffic (see `_live_home_bytecode_cache`) is
    exempt: the write branches skip it, the subprocess branches keep `_live_home_under` as is.
    """
    roots = _state['roots']
    if not roots:
        return ''
    if event == 'open':
        path, mode = args[0], args[1]
        flags = int(args[2]) if len(args) > 2 and args[2] is not None else 0
        write_mode = bool(mode) and any(ch in str(mode) for ch in 'wax+')
        write_flags = mode is None and bool(flags & _WRITE_FLAGS)
        if write_mode or write_flags:
            if _live_home_watched(path, roots):
                if mode is not None:
                    return f'open({mode!r}) {path}'
                return f'open(flags={flags}) {path}'
    elif event == 'os.mkdir':
        if not os.path.isdir(args[0]) and _live_home_watched(args[0], roots):
            return f'{event} {args[0]}'
    elif event in ('os.remove', 'os.rmdir', 'os.truncate', 'shutil.rmtree'):
        if _live_home_watched(args[0], roots):
            return f'{event} {args[0]}'
    elif event in ('os.rename', 'os.replace'):
        if _live_home_watched(args[1], roots):
            return f'{event} -> {args[1]}'
    elif event == 'os.link':
        if _live_home_watched(args[1], roots):
            return f'os.link -> {args[1]}'
    elif event == 'subprocess.Popen':
        env = args[3] if len(args) > 3 else None
        who = Path(str(args[0])).name if args[0] else '?'
        if isinstance(env, dict):
            if 'HOME' not in env:
                if who in ('ldconfig', 'ldconfig.real'):
                    return ''                       # the loader-cache probe reads no home
                return f'subprocess {who}: an env without HOME (the child resolves ~ at the real home)'
            if _live_home_under(env.get('HOME', ''), (_state['real_home'],)):
                return f'subprocess {who}: HOME={env.get("HOME")!r} is the real home'
        elif env is None and _live_home_under(os.environ.get('HOME', ''), roots):
            return (f'subprocess {who}: env=None while this process carries HOME at the real home')
    return ''


def _live_home_under(path, roots) -> bool:
    """Whether a raw path resolves into one of the watched prefixes (the path may not exist)."""
    if isinstance(path, int):                         # a file descriptor (os.fdopen, os.open on fd)
        return False
    try:
        text = os.path.abspath(os.path.expanduser(str(path)))
    except (OSError, ValueError):
        return False
    return any(text == root or text.startswith(root + os.sep) for root in roots)


def _live_home_bytecode_cache(path) -> bool:
    """Whether a raw path is the bytecode cache's own traffic, exempt from the watch.

    Search: ignore __pycache__ .pyc writes in the live HOME guard, pytest assertion-rewrite
    cache temp file and rename, interpreter bytecode cache directory.

    The shape decides, narrowly: the `__pycache__` directory itself (the cache root a writer
    mkdirs first), or a path with a `__pycache__` segment whose name is a `.pyc` — final
    (`module.cpython-314.pyc`, `module.cpython-314-pytest-9.1.1.pyc`) or the `.pyc.<pid>` temp
    the writer renames into place. An ordinary file inside a `__pycache__`, a `.pyc` outside
    one, and everything else keep standing in the verdict.
    """
    if isinstance(path, int):
        return False
    try:
        text = os.path.abspath(os.path.expanduser(str(path)))
    except (OSError, ValueError):
        return False
    text = text.rstrip(os.sep) or os.sep
    name = os.path.basename(text)
    if name == _BYTECODE_DIR:
        return True
    return _BYTECODE_DIR in text.split(os.sep) and (
        name.endswith('.pyc') or bool(_PYC_TEMP_SUFFIX.search(name)))


def _live_home_watched(path, roots) -> bool:
    """A write the guard records: it lies under a watched prefix and is not bytecode traffic."""
    return _live_home_under(path, roots) and not _live_home_bytecode_cache(path)


def _live_home_guard_audit(event, args) -> None:
    """The hook body: classify, and record what the current test window does not allow."""
    try:
        if event.startswith('sys.') or event in ('import', 'importlib'):
            return
        with _lock:
            if _state['allow'] or _state['test_allow'] or not _state['roots']:
                return
            line = tests_live_home_guard_classify(event, args)
            if line:
                if len(_state['violations']) < TESTS_LIVE_HOME_KEEP:
                    _state['violations'].append(f"{_state['current']}: {line}")
                else:
                    _state['overflow'] += 1
    except Exception:  # noqa: BLE001 — a broken observer must never break the run it watches
        pass
