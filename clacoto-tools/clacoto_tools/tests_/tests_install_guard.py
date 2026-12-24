"""No test installs real packages: `uv pip install`, `uv sync` and `pip install` fail the run.

Search: test installs real packages, uv pip install in a test, guard install in test.
Documentation: tests_isolation

The isolation plugin watches `subprocess.Popen` and records every install-shaped launch under
the test that ran it. A test that really needs one install is marked `real_install` (the
`CLACOTO_TESTS_INSTALL_OK=1` whole-run escape hatch); every other test gets the environment as
a parameter or a stub, never a real package. The session verdict names each offender.
"""
import os
import sys
import threading

TESTS_INSTALL_MARKER = 'real_install'
TESTS_INSTALL_OK_ENV = 'CLACOTO_TESTS_INSTALL_OK'

_lock = threading.RLock()
_state = {'installed': False, 'allow': False, 'current': '(suite setup)',
          'test_allow': False, 'violations': []}


def tests_install_guard_install() -> None:
    """Install the audit hook once, idempotent; the plugin calls this at import."""
    with _lock:
        _state['allow'] = os.environ.get(TESTS_INSTALL_OK_ENV, '').strip() == '1'
        if not _state['installed']:
            sys.addaudithook(_tests_install_guard_audit)
            _state['installed'] = True


def tests_install_guard_window_open(name: str, allowed: bool = False) -> None:
    """Open the attribution window of one test: its installs are recorded under `name`."""
    with _lock:
        _state['current'] = name
        _state['test_allow'] = bool(allowed)


def tests_install_guard_window_close() -> None:
    """Close the attribution window: a marked test's allowance never carries past it."""
    with _lock:
        _state['current'] = '(between tests)'
        _state['test_allow'] = False


def tests_install_guard_violations() -> list:
    """The recorded installs, one line each — empty means no test installed a real package."""
    with _lock:
        return list(_state['violations'])


def tests_install_guard_purge(attribution: str) -> list:
    """Drop the violations recorded under `attribution`, return them — for the guard self-test."""
    with _lock:
        kept, mine = [], []
        for one in _state['violations']:
            (mine if one.startswith(attribution) else kept).append(one)
        _state['violations'] = kept
        return mine


def tests_install_guard_classify(args) -> str:
    """The violation line for one `subprocess.Popen` argv — '' when it is no install.

    Search: classify subprocess argv as uv pip install, pip install, uv sync.

    Pure: reads nothing but the argv `sys.addaudithook` delivers. `uv pip install`,
    `uv sync`, `pip install`, `python -m pip install` — the package names and flags do
    not matter, only the shape.
    """
    if len(args) < 2 or not isinstance(args[1], (list, tuple)) or not args[1]:
        return ''
    argv = [str(one) for one in args[1]]
    if argv[0].rsplit('/', 1)[-1] == 'uv' and len(argv) > 1 and argv[1] in ('pip', 'sync'):
        if argv[1] == 'sync' or 'install' in argv[2:]:
            # The land venv's own `uv pip install --python <land>/venv` is the machinery,
            # not a test installing a package; a test's own install has no `--python`.
            if '--python' in argv:
                return ''
            return 'install: ' + ' '.join(argv)
    if argv[0].rsplit('/', 1)[-1] == 'pip' and 'install' in argv[1:]:
        # A plugin venv's own interpreter installing into itself is machinery, not a
        # test installing a package; a test's own `pip` sits on PATH or in its home venv.
        if '/venvs/' in argv[0] or '/venv/bin/' in argv[0] or 'basetemp' in argv[0]:
            return ''
        return 'install: ' + ' '.join(argv)
    if len(argv) > 3 and argv[1] == '-m' and argv[2] == 'pip' and 'install' in argv[3:]:
        # Any venv's own interpreter installing into itself is machinery, not a stray
        # install into the running environment; a bare `python` on PATH still counts.
        if '/venvs/' in argv[0] or '/venv/bin/' in argv[0] or 'basetemp' in argv[0]:
            return ''
        return 'install: ' + ' '.join(argv)
    return ''


def _tests_install_guard_audit(event, args) -> None:
    """The hook body: record an install launch under the current test window."""
    try:
        if event != 'subprocess.Popen':
            return
        with _lock:
            if _state['allow'] or _state['test_allow']:
                return
            line = tests_install_guard_classify(args)
            if line:
                _state['violations'].append(f'{_state["current"]}: {line}')
    except Exception:  # noqa: BLE001 — a broken observer must never break the run it watches
        pass
