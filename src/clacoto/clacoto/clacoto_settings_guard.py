"""Refuse settings writes to the machine's real file from tests and sandboxes.

Search: settings guard, refuse real settings file under pytest, CLACOTO_TEST settings guard,
protect real home settings from tests.
Documentation: clacoto_settings

The settings store lives outside the repository, so a test or an ad-hoc probe can reach the
owner's `~/.config/clacoto/settings.json` by accident. This guard wraps the store's single
writer and refuses only the real file while the process runs under pytest, inside the test
sandbox, or with `CLACOTO_TEST` set. Scratch files and temporary homes stay writable, so the
isolation suite and its tests keep working.
"""
import os
import pwd
import sys
from pathlib import Path

from clacoto_tools.config_.config_setting import CLACOTO_SETTINGS_FILE_ENV

CLACOTO_TEST_ENV = 'CLACOTO_TEST'
CLACOTO_SETTINGS_GUARD_MARKER = '_clacoto_real_home_guard'


def clacoto_settings_guard_active(env=None, modules=None) -> bool:
    """Whether this process must refuse the machine's real settings file.

    Search: settings guard active, pytest sandbox CLACOTO_TEST marker.

    The marker covers the three ways a non-production process is recognised: the test runner
    (`PYTEST_CURRENT_TEST` or the loaded pytest module), the OS test sandbox marker, and the
    explicit `CLACOTO_TEST` switch.
    """
    env = os.environ if env is None else env
    modules = sys.modules if modules is None else modules
    if str(env.get(CLACOTO_TEST_ENV) or '').strip() not in ('', '0', 'false', 'no', 'off'):
        return True
    if env.get('PYTEST_CURRENT_TEST'):
        return True
    if env.get('CLACOTO_TESTS_SANDBOX') or env.get('CLACOTO_TESTS_SANDBOX_REAL_HOME'):
        return True
    return 'pytest' in modules


def clacoto_settings_real_home(env=None) -> Path:
    """The machine's real home, even while a test has redirected `HOME` to a scratch tree.

    Search: real home for settings guard, sandbox real home path.

    The sandbox passes the protected home in `CLACOTO_TESTS_SANDBOX_REAL_HOME`; without it the
    passwd entry names the owner's home. A failure falls back to `Path.home()`.
    """
    env = os.environ if env is None else env
    marked = str(env.get('CLACOTO_TESTS_SANDBOX_REAL_HOME') or '').strip()
    if marked:
        return Path(marked).expanduser()
    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (KeyError, OSError):
        return Path.home()


def clacoto_settings_real_file(env=None) -> Path:
    """The protected settings file under the real home.

    Search: real settings.json path, protected settings file.
    """
    return clacoto_settings_real_home(env) / '.config' / 'clacoto' / 'settings.json'


def clacoto_settings_path(env=None) -> Path:
    """The settings store path, mirroring the face's reader without naming it on the face.

    Search: settings guard target path, where the settings file is written.
    """
    env = os.environ if env is None else env
    override = str(env.get(CLACOTO_SETTINGS_FILE_ENV, '') or '').strip()
    if override:
        return Path(os.path.expandvars(os.path.expanduser(override)))
    return Path(os.path.expanduser('~/.config/clacoto/settings.json'))


def clacoto_settings_guard_check(path=None, env=None, modules=None) -> None:
    """Raise when this process may not write the real settings file.

    Search: check settings write target, refuse real settings write.

    Raises:
        OSError: the target resolves to the real settings file under a guard marker; the
            store's public setter catches it and returns its `_file` error.
    """
    if not clacoto_settings_guard_active(env, modules):
        return
    target = Path(path) if path is not None else clacoto_settings_path(env)
    try:
        matches = target.expanduser().resolve() == clacoto_settings_real_file(env).resolve()
    except OSError:
        return
    if matches:
        raise OSError(
            f'refusing to write the real settings file {target} from a test or sandbox '
            'process')


def clacoto_settings_guard_install() -> bool:
    """Wrap the store's single writer with the real-file guard; idempotent.

    Search: install settings guard, wrap config setting writer.

    Returns:
        bool: True when the guard stands (already installed or installed now); False when the
        store cannot be imported in this checkout.
    """
    try:
        from clacoto_tools.config_ import config_setting as store  # noqa: PLC0415 — lazy
    except Exception:                                  # noqa: BLE001 — a tools-only checkout
        return False
    # The frozen tools face exposes the public setters, not the store's single writer; reach
    # the writer by name so every caller (set/reset/legacy import) goes through this guard.
    writer_name = '_config_setting_write'
    original = getattr(store, writer_name, None)
    if original is None:
        return False
    if getattr(original, CLACOTO_SETTINGS_GUARD_MARKER, False):
        return True

    def guarded_write(doc):
        clacoto_settings_guard_check()
        return original(doc)

    setattr(guarded_write, CLACOTO_SETTINGS_GUARD_MARKER, True)
    setattr(store, writer_name, guarded_write)
    return True
