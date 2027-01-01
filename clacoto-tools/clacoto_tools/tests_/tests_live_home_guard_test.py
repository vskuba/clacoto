"""The live-HOME guard proves itself: a decoy home, a deliberate leak, a purge, a restore.

Covers: the audit hook flags a write-open, a destructive rename and a subprocess env without
HOME under the watched home; a read, a sandbox write and an env that carries HOME are silent;
the bytecode-cache exemption (the `__pycache__` dir, a `.pyc.<pid>` temp, the rename into the
final `.pyc`) passes the toolchain's own traffic while everything else inside it stays flagged;
the per-test allowance window of a marked test passes writes through; purge keeps the session
verdict clean of the guard's own demonstrations. Nothing here touches the real home: every
install points at a decoy under `tmp_path` and the guard's real watch is restored in the same
fixture.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from clacoto_tools.tests_ import tests_live_home_guard as live_home_guard


@pytest.fixture
def decoy_home(tmp_path):
    """Point the guard at a decoy HOME for one test, restore the real watch afterwards."""
    home = tmp_path / 'fakehome'
    for one in live_home_guard.TESTS_LIVE_HOME_WATCH:
        candidate = home / one
        if one.endswith('.json'):
            continue
        candidate.mkdir(parents=True)
    live_home_guard.tests_live_home_guard_install(real_home=home)
    live_home_guard.tests_live_home_guard_window_open('decoy')
    try:
        yield home
    finally:
        live_home_guard.tests_live_home_guard_purge('decoy')
        live_home_guard.tests_live_home_guard_window_close()
        live_home_guard.tests_live_home_guard_install()          # back to the real watch


def test_a_write_open_under_the_watched_home_is_flagged(decoy_home):
    """The switch-log shape — an append-open under the decoy `.cache` — lands in the verdict."""
    with open(decoy_home / '.cache' / 'claude-session-switch.log', 'a', encoding='utf-8') as one:
        one.write('planted\n')
    assert any('claude-session-switch.log' in line for line in _mine())


def test_a_read_and_a_write_outside_the_watch_stay_silent(decoy_home):
    """A seed write (flagged, forgotten), then a read and a write beside the decoy: both silent —
    the watch is at the watched subtrees, not at the whole decoy root."""
    target = decoy_home / '.cache' / 'read.me'
    target.write_text('x', encoding='utf-8')                    # flagged — see the test above
    assert any('read.me' in line for line in _mine())
    live_home_guard.tests_live_home_guard_purge('decoy')
    with open(target, encoding='utf-8') as one:
        one.read()
    elsewhere = target.parent.parent / 'sandbox-side'
    elsewhere.write_text('x', encoding='utf-8')                 # the decoy root itself is not watched
    assert not any('sandbox-side' in line for line in _mine())


def test_a_rename_into_the_watched_home_is_flagged_by_its_destination(decoy_home):
    """A move whose DESTINATION lies under the watch is a write there; the source is not enough."""
    src = decoy_home / 'loose'
    src.write_text('x', encoding='utf-8')
    live_home_guard.tests_live_home_guard_purge('decoy')               # the seed write is ours to forget
    os.rename(str(src), str(decoy_home / '.local' / 'moved'))
    assert any('moved' in line for line in _mine())
    live_home_guard.tests_live_home_guard_purge('decoy')
    os.rename(str(decoy_home / '.local' / 'moved'), str(src))
    assert not _mine() or all('moved' not in line for line in _mine())


def test_bytecode_cache_traffic_under_the_watch_is_ignored(decoy_home):
    """The interpreter's and pytest's own compiles — mkdir of `__pycache__`, a `.pyc.<pid>` temp
    open, the rename/replace into the final `.pyc` — are tooling, not a leak: the base's
    dependent step (2026-12-20) runs a plugin suite from the installed copy under the watched
    `.claude` and these exact writes once failed it in "(suite setup)"."""
    cache = decoy_home / '.claude' / 'plugins' / 'pkg' / 'src' / '__pycache__'
    cache.mkdir(parents=True)   # the parent chain is a seeded write, ours to forget
    live_home_guard.tests_live_home_guard_purge('decoy')
    temp = cache / 'module_test.cpython-314-pytest-9.1.1.pyc.3134483'
    with open(str(temp), 'w', encoding='utf-8') as one:
        one.write('bytecode')
    os.rename(str(temp), str(cache / 'module_test.cpython-314-pytest-9.1.1.pyc'))   # pytest's shape
    (cache / 'module.cpython-314.pyc.3134483').write_text('bytecode', encoding='utf-8')
    os.replace(str(cache / 'module.cpython-314.pyc.3134483'), str(cache / 'module.cpython-314.pyc'))
    assert not _mine(), _mine()


def test_mkdir_of_an_existing_folder_is_not_a_write(decoy_home):
    """Python sends `os.mkdir` even when the folder exists; only creating a new one is a write."""
    existing = decoy_home / '.cache' / 'already-there'
    os.mkdir(str(existing))
    assert any('already-there' in line for line in _mine())
    live_home_guard.tests_live_home_guard_purge('decoy')
    with pytest.raises(FileExistsError):
        os.mkdir(str(existing))
    assert not _mine(), _mine()
    fresh = decoy_home / '.cache' / 'brand-new'
    os.mkdir(str(fresh))
    assert any('brand-new' in line for line in _mine())


def test_the_bytecode_exemption_is_narrow(decoy_home):
    """Everything that is not the cache's own shape stays flagged: an ordinary file inside
    `__pycache__`, a `.pyc` written outside one, and a temp not named `.pyc.<digits>`."""
    cache = decoy_home / '.cache' / '__pycache__'
    os.mkdir(str(cache))                                                    # itself exempt (test above)
    (cache / 'switch.log').write_text('planted\n', encoding='utf-8')        # not a .pyc — a leak
    (decoy_home / '.cache' / 'loose.cpython-314.pyc').write_bytes(b'x')     # .pyc, no __pycache__ segment
    (cache / 'evil.pyc.tmp').write_bytes(b'x')                              # not the `.pyc.<pid>` temp shape
    lines = '\n'.join(_mine())
    assert 'switch.log' in lines and 'loose.cpython-314.pyc' in lines and 'evil.pyc.tmp' in lines


def test_real_os_open_touch_and_mkstemp_writes_are_flagged(decoy_home):
    """Real writes through os.open, Path.touch and tempfile.mkstemp arrive as `open` with mode
    None; the guard reads the write flags, not an invented `os.open` event."""
    via_open = decoy_home / '.cache' / 'via-os-open.log'
    fd = os.open(str(via_open), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.close(fd)
    assert any('via-os-open.log' in line for line in _mine())
    live_home_guard.tests_live_home_guard_purge('decoy')

    touched = decoy_home / '.cache' / 'via-touch.log'
    touched.touch()
    assert any('via-touch.log' in line for line in _mine())
    live_home_guard.tests_live_home_guard_purge('decoy')

    fd, name = tempfile.mkstemp(dir=str(decoy_home / '.cache'), prefix='via-mkstemp-')
    os.close(fd)
    assert any(Path(name).name in line for line in _mine())


def test_a_read_only_os_open_is_silent(decoy_home):
    """An os.open with no write flag under the watched home is a read: no violation."""
    target = decoy_home / '.cache' / 'read-only.log'
    target.write_text('x', encoding='utf-8')
    live_home_guard.tests_live_home_guard_purge('decoy')
    fd = os.open(str(target), os.O_RDONLY)
    os.close(fd)
    assert not _mine(), _mine()


def test_the_loader_cache_probe_is_not_a_home_leak(decoy_home):
    """The standard library's `ctypes.util.find_library` runs `ldconfig` with a locale-only
    env; the loader cache reads no home, so that tooling probe stays out of the verdict."""
    line = live_home_guard.tests_live_home_guard_classify(
        'subprocess.Popen', ('/sbin/ldconfig', ['/sbin/ldconfig', '-p'], None, {'LC_ALL': 'C'}))
    assert line == ''


def test_a_subprocess_env_without_home_is_flagged(decoy_home):
    """A child launched with a hand-built env lacking HOME resolves `~` at the passwd entry — leak."""
    done = subprocess.run([sys.executable, '-c', 'pass'],
                          env={'PATH': os.environ.get('PATH', '')}, capture_output=True, timeout=30)
    assert done.returncode == 0
    assert any('without HOME' in line for line in _mine())


def test_a_subprocess_env_with_the_watched_home_is_flagged(decoy_home):
    """Spelling the watched home into the child's env is the same leak — named, too."""
    done = subprocess.run([sys.executable, '-c', 'import os; raise SystemExit(0 if "HOME" in os.environ else 1)'],
                          env={'PATH': os.environ.get('PATH', ''), 'HOME': str(decoy_home)},
                          capture_output=True, timeout=30)
    assert done.returncode == 0
    assert any('is the real home' in line for line in _mine())


def test_an_env_that_carries_a_sandbox_home_is_silent(decoy_home):
    """The discipline the suite already keeps — HOME set outside the watch — passes."""
    done = subprocess.run([sys.executable, '-c', 'pass'],
                          env={'PATH': os.environ.get('PATH', ''),
                               'HOME': str(decoy_home.parent)}, capture_output=True, timeout=30)
    assert done.returncode == 0
    assert not _mine()


def test_the_allowance_window_of_a_marked_test_passes_writes_through(decoy_home):
    """A `clacoto_real_env` window is the documented opt-out: nothing is recorded, the write lands."""
    live_home_guard.tests_live_home_guard_window_open('decoy', allows_real=True)
    try:
        (decoy_home / '.cache' / 'marked.write').write_text('x', encoding='utf-8')
        assert not _mine()
    finally:
        live_home_guard.tests_live_home_guard_window_close()
    # the window is closed: re-attribute to the decoy so this demonstration is purged, too
    live_home_guard.tests_live_home_guard_window_open('decoy')
    (decoy_home / '.cache' / 'after.write').write_text('x', encoding='utf-8')
    assert any('after.write' in line for line in _mine())


def test_install_is_idempotent_and_purge_keeps_foreign_lines(decoy_home):
    """Re-installing never stacks hooks, and purge removes only what the caller attributed."""
    live_home_guard.tests_live_home_guard_install(real_home=decoy_home)
    (decoy_home / '.config' / 'mine').write_text('x', encoding='utf-8')
    with live_home_guard._lock:  # a foreign line, as another test would have left it
        live_home_guard._state['violations'].append('someone-else: open({\'w\'}) x')
    purged = live_home_guard.tests_live_home_guard_purge('decoy')
    assert purged and all(line.startswith('decoy') for line in purged)
    assert any(line.startswith('someone-else') for line in _mine())
    live_home_guard.tests_live_home_guard_purge('someone-else')


def test_the_watch_anchors_at_the_passwd_home_not_the_redirected_env():
    """While the isolation runs, `$HOME` points at a temp dir — the guard must watch the real one."""
    real = live_home_guard.tests_live_home_guard_real_home()
    assert real and os.path.isabs(real)
    # the same fact read straight from the OS (a tautology would prove nothing): the passwd entry,
    # not the environment — and while the isolation is on, the environment lives elsewhere.
    assert real == str(Path(_person_home()).resolve())
    assert Path(os.environ['HOME']) != Path(real)


def test_the_verdict_keeps_exactly_two_hundred_violations(decoy_home):
    """200 violations fit whole: the kept list holds all of them, the overflow stays zero."""
    _seed_violations(decoy_home, 200)
    assert len(_mine()) == 200
    assert live_home_guard.tests_live_home_guard_overflow() == 0


def test_the_two_hundred_and_first_violation_becomes_the_count(decoy_home):
    """201 violations: the first 200 stay whole, the 201st is only counted."""
    _seed_violations(decoy_home, 201)
    assert len(_mine()) == 200
    assert live_home_guard.tests_live_home_guard_overflow() == 1


def test_a_huge_run_keeps_the_list_at_two_hundred(decoy_home):
    """100000 violations: the list never grows past 200, the rest are one count."""
    _seed_violations(decoy_home, 100000)
    assert len(_mine()) == 200
    assert live_home_guard.tests_live_home_guard_overflow() == 100000 - 200


def _seed_violations(decoy_home, count):
    """Drive the audit hook `count` times with a write under the decoy home; fresh state first."""
    live_home_guard.tests_live_home_guard_reset()
    live_home_guard.tests_live_home_guard_window_open('decoy')
    try:
        path = str(decoy_home / '.cache' / 'seeded.write')
        for _ in range(count):
            live_home_guard._live_home_guard_audit('open', (path, 'w', None, None, None))
    finally:
        live_home_guard.tests_live_home_guard_window_close()
    # the fixture's teardown purges the 'decoy' lines; the overflow resets with the next seed


def test_the_summary_counts_all_and_names_the_first_five_paths(decoy_home):
    """count is every violation (kept plus overflow); paths are the first five distinct,
    `~`-relative — a repeated path counts once, a pathless line counts only."""
    live_home_guard.tests_live_home_guard_reset()
    live_home_guard.tests_live_home_guard_window_open('decoy')
    try:
        with live_home_guard._lock:
            home = str(decoy_home)
            lines = [f"deco: open('w') {home}/.cache/first.log",
                     f'deco: os.rename -> {home}/.local/second.log',
                     f"deco: subprocess python: HOME={home!r} is the real home",
                     f"deco: open('w') {home}/.cache/first.log",
                     'deco: subprocess python: an env without HOME (the child resolves ~ at the real home)',
                     f"deco: open('w') {home}/.config/third.log",
                     f"deco: open('w') {home}/.cache/fourth.log",
                     f"deco: open('w') {home}/.cache/fifth.log",
                     f"deco: open('w') {home}/.cache/sixth.log"]
            live_home_guard._state['violations'] = lines
            live_home_guard._state['overflow'] = 7
        summary = live_home_guard.tests_live_home_guard_summary()
        assert summary['count'] == 16
        assert summary['paths'] == ['~/.cache/first.log', '~/.local/second.log', '~',
                                    '~/.config/third.log', '~/.cache/fourth.log']
    finally:
        live_home_guard.tests_live_home_guard_reset()
        live_home_guard.tests_live_home_guard_window_close()


def test_the_summary_of_a_clean_run_is_zero(decoy_home):
    """No violations: count 0 and no paths — the session emits no `tests.home_write` row."""
    live_home_guard.tests_live_home_guard_reset()
    try:
        assert live_home_guard.tests_live_home_guard_summary() == {'count': 0, 'paths': []}
    finally:
        live_home_guard.tests_live_home_guard_reset()


def _person_home():
    import pwd
    return pwd.getpwuid(os.getuid()).pw_dir


def _mine():
    return live_home_guard.tests_live_home_guard_violations()
