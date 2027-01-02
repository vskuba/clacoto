"""Tests for tests_sandbox: the argv shape, the child env, the fail-closed stop, the auto re-exec.

The proof at the end runs a real plain `python -m pytest` with a fake home as the run's scratch:
the tiny test file writes into the real home and the run must refuse it — the whole mechanism end
to end.
"""
import fcntl
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

import pytest

import clacoto_tools.tests_.tests_sandbox as sandbox
from clacoto_tools.config_.config_root import config_root_layer_checkout

# The member root: a child run imports the layer the way a checkout's suite does.
SRC = Path(__file__).resolve().parents[2]

# The tiny test the proof run collects: it writes into the real home and answers on the result.
TESTS_SANDBOX_PROOF_TEST = '''"""The proof file: a plain pytest run must keep the real home read-only."""
import os
from pathlib import Path


def test_the_sandbox_holds_the_real_home():
    assert os.environ.get('CLACOTO_TESTS_SANDBOX'), 'the marker is absent — no sandbox re-exec'

    fresh = Path(os.environ['HOME'])
    (fresh / 'ok').write_text('y')

    real = Path(os.environ['CLACOTO_TESTS_SANDBOX_REAL_HOME'])
    try:
        (real / 'x').write_text('oops')
    except OSError:
        return
    raise AssertionError('the write into the real home succeeded — it is not read-only')
'''


def test_bwrap_argv_shape():
    """The argv: the whole root bound, the real home re-bound read-only, fresh dev/proc/shm."""
    argv = sandbox.tests_sandbox_bwrap('/home/someone', ['python', '-m', 'pytest', '-q'])

    assert argv[0] == 'bwrap'
    assert argv[1:6] == ['--bind', '/', '/', '--dev', '/dev']
    assert '--proc' in argv and '--tmpfs' in argv and '--die-with-parent' in argv
    ro = argv.index('--ro-bind')
    assert argv[ro + 1:ro + 3] == ['/home/someone', '/home/someone']
    assert argv[argv.index('--') + 1:] == ['python', '-m', 'pytest', '-q']


def test_bwrap_argv_without_a_home_has_no_ro_bind():
    """An empty home — no `--ro-bind`: the shape still runs, only the home bind is absent."""
    argv = sandbox.tests_sandbox_bwrap('', ['true'])

    assert '--ro-bind' not in argv
    assert argv[-2:] == ['--', 'true']


def test_user_site_binds_ro_binds_the_real_user_site(monkeypatch, tmp_path):
    """The user-site ro-bind: the real user site-packages is re-bound under the fresh home."""
    real = tmp_path / 'real-home'
    user_site = real / '.local' / 'lib' / 'python3.14' / 'site-packages'
    user_site.mkdir(parents=True)
    monkeypatch.setattr(sandbox.site, 'getusersitepackages', lambda: str(user_site))

    binds = sandbox._tests_sandbox_user_site_binds(real, str(tmp_path / 'fresh-home'))

    assert binds == ['--ro-bind', str(user_site),
                     str(tmp_path / 'fresh-home' / '.local' / 'lib' / 'python3.14' / 'site-packages')]


def test_user_site_binds_skips_a_user_site_outside_the_home(monkeypatch, tmp_path):
    """A user site outside the real home is not bound — the relative path would fail."""
    outside = tmp_path / 'outside-site'
    outside.mkdir()
    monkeypatch.setattr(sandbox.site, 'getusersitepackages', lambda: str(outside))

    assert sandbox._tests_sandbox_user_site_binds(tmp_path / 'real-home', '/fresh') == []


def test_argv_split_takes_the_flag_before_the_dash():
    """`--no-sandbox`, `--full` and `--fast` before the `--` are the wrapper's own; after it, data."""
    assert sandbox.tests_sandbox_argv(['--no-sandbox', '--', 'pytest', '-q']) == (['pytest', '-q'], True, False, False)
    assert sandbox.tests_sandbox_argv(['pytest', '--no-sandbox']) == (['pytest'], True, False, False)
    assert sandbox.tests_sandbox_argv(['--full', '--', 'pytest', '-q']) == (['pytest', '-q'], False, True, False)
    assert sandbox.tests_sandbox_argv(['--fast', '--', 'pytest', '-q']) == (['pytest', '-q'], False, False, True)
    assert sandbox.tests_sandbox_argv(['--', 'sh', '-c', 'pytest']) == (['sh', '-c', 'pytest'], False, False, False)
    assert sandbox.tests_sandbox_argv([]) == ([], False, False, False)


def test_autorun_plans_the_command_before_re_running_it(monkeypatch):
    """The hook hands the re-exec command through `tests_budget` and runs what the plan returns."""
    monkeypatch.delenv(sandbox.TESTS_SANDBOX_MARKER_ENV, raising=False)
    seen = {}

    def execute(command, run, cwd='', env=None, full=False, out=None):
        seen['command'] = list(command)
        seen['cwd'] = cwd
        return run(list(command) + ['planned'], {'MARK': 'child'})

    monkeypatch.setattr(sandbox.tests_budget, 'tests_budget_execute', execute)
    monkeypatch.setattr(sandbox, 'tests_sandbox_run',
                        lambda argv, cwd=None, env=None, **kw: seen.update(
                            argv=list(argv), env=env) or 4)
    config = types.SimpleNamespace(invocation_params=types.SimpleNamespace(
        args=('-q',), dir=Path('/p')))

    assert sandbox.tests_sandbox_autorun(config) == 4
    assert seen['command'] == [sys.executable, '-m', 'pytest', '-q']
    assert seen['cwd'] == '/p'
    assert seen['argv'][-1] == 'planned' and seen['env'] == {'MARK': 'child'}


def test_child_env_sandboxed_points_home_at_a_fresh_dir():
    """The sandboxed child: the marker, the real home, and a fresh HOME with the XDG dirs."""
    env = sandbox.tests_sandbox_child_env('/home/someone', env={'KEEP': 'me'})

    assert env['KEEP'] == 'me'
    assert env[sandbox.TESTS_SANDBOX_MARKER_ENV] == sandbox.TESTS_SANDBOX_MARKER_BWRAP
    assert env[sandbox.TESTS_SANDBOX_REAL_HOME_ENV] == '/home/someone'
    fresh = Path(env['HOME'])
    assert fresh != Path('/home/someone')
    assert sandbox.TESTS_SANDBOX_FRESH_PREFIX in str(fresh)
    for var, sub in sandbox.TESTS_SANDBOX_XDG_DIRS:
        assert env[var] == str(fresh / sub)
    shutil.rmtree(fresh, ignore_errors=True)


def test_child_env_opt_out_keeps_the_environment():
    """The opt-out child: the marker says the opt-out, the home stays as the caller gave it."""
    env = sandbox.tests_sandbox_child_env('/home/someone', opt_out=True, env={'HOME': '/given'})

    assert env[sandbox.TESTS_SANDBOX_MARKER_ENV] == sandbox.TESTS_SANDBOX_OFF_VALUE
    assert env[sandbox.TESTS_SANDBOX_REAL_HOME_ENV] == '/home/someone'
    assert env['HOME'] == '/given'


def test_home_falls_back_to_the_environment_and_the_user_dir(monkeypatch):
    """The real home: the argument, else HOME, else the user's home — always a resolved path."""
    monkeypatch.setenv('HOME', '/env/home')
    assert sandbox.tests_sandbox_home() == Path('/env/home')
    monkeypatch.delenv('HOME', raising=False)
    home = sandbox.tests_sandbox_home()
    assert home.is_absolute() and home.exists()
    assert sandbox.tests_sandbox_home('/arg/home') == Path('/arg/home')


def test_available_is_false_when_bwrap_is_missing(monkeypatch):
    """No `bwrap` on the path — the probe answers false without spawning anything."""
    monkeypatch.delenv(sandbox.TESTS_SANDBOX_MARKER_ENV, raising=False)  # isolate the probe path
    monkeypatch.setattr(sandbox, '_TESTS_SANDBOX_AVAIL', {})
    monkeypatch.setattr(sandbox.shutil, 'which', lambda name: None)

    assert sandbox.tests_sandbox_available('/home/someone') is False


def test_available_caches_the_answer_per_home(monkeypatch):
    """The probe is paid once per real home: the second call does not spawn again."""
    monkeypatch.delenv(sandbox.TESTS_SANDBOX_MARKER_ENV, raising=False)  # isolate the probe path
    monkeypatch.setattr(sandbox, '_TESTS_SANDBOX_AVAIL', {})
    calls = []
    monkeypatch.setattr(sandbox.shutil, 'which', lambda name: calls.append(name) or '/usr/bin/bwrap')
    monkeypatch.setattr(sandbox, 'tests_sandbox_bwrap', lambda home, command: ['/bin/true'])
    monkeypatch.setattr(sandbox.subprocess, 'run', lambda argv, **kw: types.SimpleNamespace(returncode=0))

    assert sandbox.tests_sandbox_available('/home/a') is True
    assert sandbox.tests_sandbox_available('/home/a') is True
    assert len(calls) == 1


def test_run_fails_closed_when_bwrap_is_missing(monkeypatch, capsys):
    """No bubblewrap here — the run stops with the reason on stderr and the crash code."""
    monkeypatch.delenv(sandbox.TESTS_SANDBOX_MARKER_ENV, raising=False)  # isolate the probe path
    monkeypatch.setattr(sandbox, '_TESTS_SANDBOX_AVAIL', {})
    monkeypatch.setattr(sandbox.shutil, 'which', lambda name: None)

    code = sandbox.tests_sandbox_run(['pytest'], home='/home/someone')

    assert code == sandbox.TESTS_SANDBOX_CRASH
    err = capsys.readouterr().err
    assert 'bubblewrap' in err and sandbox.TESTS_SANDBOX_OFF_FLAG in err


def test_run_opt_out_spawns_the_command_directly(capfd):
    """The opt-out: the command runs in the given environment, the marker still says the opt-out."""
    code = sandbox.tests_sandbox_run(
        [sys.executable, '-c', 'import os, sys; print(os.environ["CLACOTO_TESTS_SANDBOX"]); sys.exit(3)'],
        home='/home/someone', opt_out=True)

    assert code == 3
    assert sandbox.TESTS_SANDBOX_OFF_VALUE in capfd.readouterr().out


def test_run_sandboxed_gives_the_child_a_fresh_home_and_cleans_it(capfd):
    """The sandboxed run: the child's HOME is the fresh dir; after the run the dir is gone."""
    if not sandbox.tests_sandbox_available():
        pytest.skip('bubblewrap is not available here')

    code = sandbox.tests_sandbox_run(
        [sys.executable, '-c', 'import os; print(os.environ["HOME"])'])
    out = capfd.readouterr().out.strip()

    assert code == 0
    fresh = Path(out)
    assert sandbox.TESTS_SANDBOX_FRESH_PREFIX in str(fresh)
    assert not fresh.exists(), 'the fresh home survived the run — the cleanup did not happen'


def test_run_relays_the_child_home_before_cleanup(monkeypatch, tmp_path):
    """The seam's relay sees the fresh home WHILE it still stands, with the real home and the
    launch cwd as context — the suite events must leave the ephemeral home before it dies."""
    monkeypatch.setenv(sandbox.TESTS_SANDBOX_MARKER_ENV, sandbox.TESTS_SANDBOX_MARKER_BWRAP)
    seen = {}

    def relay(child_home, context):
        seen['child_home'] = child_home
        seen['context'] = context
        seen['existed'] = Path(child_home).is_dir()

    monkeypatch.setattr(sandbox.tests_seam, 'tests_seam_relay', relay)
    code = sandbox.tests_sandbox_run(
        [sys.executable, '-c', 'import os; print(os.environ["HOME"])'],
        home=str(tmp_path / 'real'), cwd=str(tmp_path))

    assert code == 0
    assert seen['existed'] is True, 'the relay ran after the cleanup — the events were already gone'
    assert sandbox.TESTS_SANDBOX_FRESH_PREFIX in seen['child_home']
    assert seen['context']['home'] == str((tmp_path / 'real').resolve())
    assert seen['context']['cwd'] == str(tmp_path.resolve())
    assert not Path(seen['child_home']).exists(), 'the fresh home survived the run'


def test_run_opt_out_does_not_relay(monkeypatch, tmp_path):
    """The opt-out keeps the environment as given — the child writes its journal directly, there
    is no ephemeral home to relay."""
    def refuse(*args):
        raise AssertionError('the opt-out run has no ephemeral home to relay')

    monkeypatch.setattr(sandbox.tests_seam, 'tests_seam_relay', refuse)
    code = sandbox.tests_sandbox_run([sys.executable, '-c', 'pass'],
                                     home=str(tmp_path), opt_out=True)
    assert code == 0


def test_run_cleanup_survives_a_broken_relay_subscriber(monkeypatch, tmp_path):
    """A subscriber whose relay raises never blocks the wrapper: the seam swallows it, the fresh
    home is still removed and the run's exit code stands."""
    monkeypatch.setenv(sandbox.TESTS_SANDBOX_MARKER_ENV, sandbox.TESTS_SANDBOX_MARKER_BWRAP)

    def boom(*args):
        raise RuntimeError('relay subscriber broke')

    monkeypatch.setattr(sandbox.tests_seam, '_TESTS_SEAM_SUBSCRIPTIONS', [{'relay': boom}])
    code = sandbox.tests_sandbox_run(
        [sys.executable, '-c', 'import os; print(os.environ["HOME"])'],
        home=str(tmp_path / 'real'), cwd=str(tmp_path))
    assert code == 0


def test_autorun_returns_none_when_the_marker_is_set(monkeypatch):
    """A run that already carries the marker falls through: the hook returns None, no re-exec."""
    monkeypatch.setenv(sandbox.TESTS_SANDBOX_MARKER_ENV, sandbox.TESTS_SANDBOX_MARKER_BWRAP)

    def refuse(*args, **kwargs):
        raise AssertionError('autorun re-executed a sandboxed run')

    monkeypatch.setattr(sandbox, 'tests_sandbox_run', refuse)
    config = types.SimpleNamespace(invocation_params=types.SimpleNamespace(args=('-q',), dir=Path('/p')))

    assert sandbox.tests_sandbox_autorun(config) is None


def test_autorun_reruns_the_same_arguments_through_the_wrapper(monkeypatch):
    """A plain run: the hook re-executes the same arguments under the wrapper and answers with its code."""
    monkeypatch.delenv(sandbox.TESTS_SANDBOX_MARKER_ENV, raising=False)
    seen = {}

    def record(command, home=None, cwd=None, opt_out=False, env=None):
        seen['command'] = command
        seen['cwd'] = cwd
        return 7

    monkeypatch.setattr(sandbox, 'tests_sandbox_run', record)
    config = types.SimpleNamespace(invocation_params=types.SimpleNamespace(args=('-q', 'src'), dir=Path('/p')))

    assert sandbox.tests_sandbox_autorun(config) == 7
    assert seen['command'][:3] == [sys.executable, '-m', 'pytest']
    assert seen['command'][3:] == ['-q', 'src']
    assert seen['cwd'] == '/p'


def test_autorun_honours_the_env_opt_out(monkeypatch):
    """`CLACOTO_TESTS_SANDBOX_OFF=1` without the marker: the plain run is re-run UNWRAPPED,
    the opt-out marker tells the child it was seen — the env weighs as the CLI flag does."""
    monkeypatch.delenv(sandbox.TESTS_SANDBOX_MARKER_ENV, raising=False)
    monkeypatch.setenv(sandbox.TESTS_SANDBOX_OFF_ENV, sandbox.TESTS_SANDBOX_OFF_VALUE)
    seen = {}

    def record(argv, env, cwd):
        seen['argv'] = list(argv)
        seen['marker'] = env[sandbox.TESTS_SANDBOX_MARKER_ENV]
        return 9

    monkeypatch.setattr(sandbox, '_tests_sandbox_spawn', record)
    config = types.SimpleNamespace(invocation_params=types.SimpleNamespace(args=('-q',), dir=Path('/p')))

    assert sandbox.tests_sandbox_autorun(config) == 9
    assert seen['marker'] == sandbox.TESTS_SANDBOX_OFF_VALUE
    assert seen['argv'][:3] == [sys.executable, '-m', 'pytest']   # the command as is, no bwrap around it


def test_env_opt_out_other_value_still_wraps(monkeypatch):
    """Another value of the opt-out env is not the opt-out: the plain run still goes through bwrap."""
    monkeypatch.delenv(sandbox.TESTS_SANDBOX_MARKER_ENV, raising=False)
    monkeypatch.setenv(sandbox.TESTS_SANDBOX_OFF_ENV, '0')
    monkeypatch.setattr(sandbox, 'tests_sandbox_available', lambda home=None: True)
    seen = {}

    def record(argv, env, cwd):
        seen['argv'] = list(argv)
        return 0

    monkeypatch.setattr(sandbox, '_tests_sandbox_spawn', record)
    config = types.SimpleNamespace(invocation_params=types.SimpleNamespace(args=('-q',), dir=Path('/p')))

    assert sandbox.tests_sandbox_autorun(config) == 0
    assert '--bind' in seen['argv']        # the bwrap shape, not the bare command


def test_env_opt_out_frees_the_run_from_failing_closed(monkeypatch):
    """No bubblewrap, the env says off — the command runs directly instead of the crash code (§ 4)."""
    monkeypatch.delenv(sandbox.TESTS_SANDBOX_MARKER_ENV, raising=False)
    monkeypatch.setenv(sandbox.TESTS_SANDBOX_OFF_ENV, sandbox.TESTS_SANDBOX_OFF_VALUE)
    monkeypatch.setattr(sandbox, '_TESTS_SANDBOX_AVAIL', {})
    monkeypatch.setattr(sandbox.shutil, 'which', lambda name: None)
    seen = {}

    def record(argv, env, cwd):
        seen['argv'] = list(argv)
        return 0

    monkeypatch.setattr(sandbox, '_tests_sandbox_spawn', record)

    assert sandbox.tests_sandbox_run(['pytest'], home='/home/someone') == 0
    assert seen['argv'] == ['pytest']


def test_a_run_root_under_the_real_home_is_bound_back_writable(monkeypatch, tmp_path):
    """A session whose `TMPDIR` is its private scratch: mkdtemp puts the fresh home under the
    read-only home bind, so the run binds its own tree back writable on top of the home."""
    monkeypatch.delenv(sandbox.TESTS_SANDBOX_MARKER_ENV, raising=False)
    monkeypatch.setattr(sandbox, 'tests_sandbox_available', lambda home=None: True)
    scratch = tmp_path / 'real-home' / 'tmp'
    monkeypatch.setenv('TMPDIR', str(scratch))
    fresh = scratch / 'clacoto-tests-sandbox-fixed'
    monkeypatch.setattr(sandbox, '_tests_sandbox_fresh_home',
                        lambda: (fresh.mkdir(parents=True, exist_ok=True), str(fresh))[1])
    seen = {}

    def record(argv, env, cwd):
        seen['argv'] = list(argv)
        seen['temproot'] = env[sandbox.TESTS_SANDBOX_TEMPROOT_ENV]
        return 0

    monkeypatch.setattr(sandbox, '_tests_sandbox_spawn', record)

    assert sandbox.tests_sandbox_run(['pytest'], home=tmp_path / 'real-home') == 0
    argv = seen['argv']
    pairs = [i for i, one in enumerate(argv)
             if one == '--bind' and argv[i + 1:i + 3] == [str(fresh)] * 2]
    assert pairs, argv
    assert pairs[0] > argv.index('--ro-bind')     # on top of the read-only home
    assert seen['temproot'].startswith(str(fresh))    # pytest's temp tree stays inside the root


def test_wrapper_cli_runs_the_command_and_answers_with_its_code():
    """The CLI: `-- <command>` runs the command, its exit code is the wrapper's."""
    root = config_root_layer_checkout(__file__)
    assert root is not None, 'the test runs from a wheel — the CLI check needs the checkout'
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join([str(root / 'src'), os.environ.get('PYTHONPATH', '')])}

    done = subprocess.run([sys.executable, '-m', 'clacoto_tools.tests_.tests_sandbox', '--no-sandbox', '--',
                           sys.executable, '-c', 'import sys; sys.exit(5)'],
                          cwd=str(root), env=env, capture_output=True, text=True, timeout=60)

    assert done.returncode == 5


def test_wrapper_cli_answers_the_usage_without_a_command():
    """The CLI without a command answers the usage line with the usage exit code."""
    root = config_root_layer_checkout(__file__)
    assert root is not None, 'the test runs from a wheel — the CLI check needs the checkout'
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join([str(root / 'src'), os.environ.get('PYTHONPATH', '')])}

    done = subprocess.run([sys.executable, '-m', 'clacoto_tools.tests_.tests_sandbox'],
                          cwd=str(root), env=env, capture_output=True, text=True, timeout=60)

    assert done.returncode == 2
    assert 'usage' in done.stderr


def test_wrapper_cli_full_holds_and_frees_a_slot(tmp_path):
    """`--full` on the wrapper: the chosen suite holds a full-suite slot across the child run;
    the slot pool is empty again when the child is done, and the decision was printed."""
    root = config_root_layer_checkout(__file__)
    assert root is not None, 'the test runs from a wheel — the CLI check needs the checkout'
    slots = tmp_path / 'slots'
    # the outer suite carries the sandbox marker; an empty one means "not inside yet", which is
    # exactly the state a card's terminal is in when it invokes the wrapper
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join([str(root / 'src'), os.environ.get('PYTHONPATH', '')]),
           'CLACOTO_TESTS_SLOT_DIR': str(slots), 'CLACOTO_TESTS_BUDGET_OFF': '',
           'CLACOTO_TESTS_SANDBOX': ''}

    done = subprocess.run(
        [sys.executable, '-m', 'clacoto_tools.tests_.tests_sandbox', '--no-sandbox', '--full', '--',
         sys.executable, '-m', 'pytest', '-q', '--version'],
        cwd=str(root), env=env, capture_output=True, text=True, timeout=120)

    assert done.returncode == 0, done.stdout + done.stderr
    assert 'tests-budget: FULL — full suite chosen (--full)' in done.stdout
    assert 'full-suite slot 1 of' in done.stdout
    assert not list(slots.glob('full-*.json')), 'the slot survived the finished run'


def test_plain_pytest_run_refuses_a_real_home_write(tmp_path):
    """The proof: a plain `python -m pytest` run keeps the real home read-only.

    The outer run spawns a real pytest that inherits the sandbox marker, so it runs inside the
    sandbox without re-exec; the tiny test writes into the real home and must be refused with EROFS.
    A fake home directory stands in for the run's own scratch state — nothing lands in the user's.
    """
    if not sandbox.tests_sandbox_available():
        pytest.skip('bubblewrap is not available here — the sandbox shape cannot be proven')
    if os.environ.get(sandbox.TESTS_SANDBOX_MARKER_ENV) != sandbox.TESTS_SANDBOX_MARKER_BWRAP:
        pytest.skip('this run has no sandbox: the proof would write into the real home')
    # A fake home stands in for the run's scratch state — the run's own writes land here.
    scratch = tmp_path / 'fake-home'
    (scratch / '.claude').mkdir(parents=True)
    settings = scratch / '.claude' / 'settings.json'
    settings.write_text('{"keep": true}\n')

    root = config_root_layer_checkout(__file__)
    assert root is not None, 'the test runs from a wheel — the proof needs the checkout'
    tiny = Path(tempfile.mkdtemp(prefix='tests-sandbox-proof-', dir=tmp_path))
    env = dict(os.environ)  # inherit: the marker keeps the run inside this sandbox
    env['HOME'] = str(scratch)  # the run's scratch home is the fake dir
    try:
        (tiny / 'tiny_test.py').write_text(TESTS_SANDBOX_PROOF_TEST)
        done = subprocess.run(
            [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', str(tiny / 'tiny_test.py')],
            cwd=str(root), env=env, capture_output=True, text=True, timeout=300)
    finally:
        shutil.rmtree(tiny, ignore_errors=True)

    assert done.returncode == 0, done.stdout + done.stderr
    # The refused write left no file in the real home.
    real = Path(os.environ[sandbox.TESTS_SANDBOX_REAL_HOME_ENV])
    assert not (real / 'x').exists(), 'the write into the real home landed — the sandbox did not hold'
    assert settings.read_text() == '{"keep": true}\n'


def test_synthetic_home_rule_inside_the_sandbox(monkeypatch):
    """Inside the sandbox marker the session's own temp home is not synthetic; a fixture child is.

    Search: synthetic home under sandbox marker, tests run event inside sandbox skip.
    """
    from clacoto_tools.tests_ import tests_isolation as iso
    sandbox_home = Path(tempfile.gettempdir()) / 'clacoto-tests-sandbox-x' / 'home'
    child_home = Path(tempfile.gettempdir()) / 'pytest-of-x' / 'pytest-1' / 'test_0' / 'home'
    monkeypatch.setenv(sandbox.TESTS_SANDBOX_MARKER_ENV, sandbox.TESTS_SANDBOX_MARKER_BWRAP)
    assert not iso._clacoto_tests_synthetic_home(sandbox_home)
    assert iso._clacoto_tests_synthetic_home(child_home)
    monkeypatch.delenv(sandbox.TESTS_SANDBOX_MARKER_ENV, raising=False)
    assert iso._clacoto_tests_synthetic_home(sandbox_home)


# ── cleanup and the family retention sweep ──

@pytest.fixture(autouse=True)
def sweep_on_a_temp_root(monkeypatch, tmp_path):
    """The run tests never sweep the real temp dir: the sweep is proven on its own root below.
    The settings store is a scratch file too, so the sweep reads the module defaults wherever the
    test does not store a value itself — never this machine's stored knobs.

    Search: hermetic sweep in run tests, temp root for the retention sweep fixture, settings
    store for the sandbox sweep tests.
    """
    real = sandbox.tests_sandbox_sweep

    def sweep(root=None, **kw):
        return real(root or tmp_path / 'sweep-root', **kw)

    monkeypatch.setattr(sandbox, 'tests_sandbox_sweep', sweep)
    from clacoto_tools.config_.config_setting import CLACOTO_SETTINGS_FILE_ENV
    monkeypatch.setenv(CLACOTO_SETTINGS_FILE_ENV, str(tmp_path / 'sweep-settings.json'))


def test_write_pid_records_the_wrapper_pid(tmp_path):
    """Every run root names its owner: the pid file carries the wrapper's process id.

    Search: run root owner pid file, wrapper pid recorded for the sweep.
    """
    fresh = tmp_path / (sandbox.TESTS_SANDBOX_FRESH_PREFIX + 'owner')
    fresh.mkdir()
    sandbox._tests_sandbox_write_pid(str(fresh))
    assert (fresh / sandbox.TESTS_SANDBOX_PID_NAME).read_text().strip() == str(os.getpid())


def test_sweep_removes_an_old_orphan_with_a_dead_pid(tmp_path, capsys):
    """An old run root whose owner pid is dead is a wrapper that died before its cleanup: past
    the cap (here: keep nothing) the sweep removes it, and only it.

    Search: orphan sweep removes dead pid run root, stale sandbox dir cleanup proof.
    """
    root = tmp_path / 'tmp'
    root.mkdir()
    orphan = _dead_tree(root, 'dead-owner', sandbox.TESTS_SANDBOX_MAX_AGE_HOURS + 1)
    stats = sandbox.tests_sandbox_sweep(root=root,
                                        env={sandbox.TESTS_SANDBOX_KEEP_FAILED_ENV: '0'},
                                        statvfs=_healthy_statvfs)
    assert not orphan.exists()
    assert stats['removed'] == 1 and stats['kept'] == 0 and not stats['low']
    assert stats['inodes'] >= 1 and stats['bytes'] >= 0
    assert f'sandbox: kept 0 failed trees, removed 1 (' in capsys.readouterr().err


def test_sweep_keeps_the_newest_cap_and_removes_the_rest(tmp_path, capsys):
    """The retention cap: of the dead-owner trees the newest `TESTS_SANDBOX_KEEP_FAILED` stay,
    everything past the cap goes.

    Search: retention cap keeps three newest failed trees removes the rest.
    """
    root = tmp_path / 'tmp'
    root.mkdir()
    trees = [_dead_tree(root, f'old{i}', 2 + i, files=2) for i in range(8)]  # old0 newest
    stats = sandbox.tests_sandbox_sweep(root=root, statvfs=_healthy_statvfs)
    assert stats['kept'] == sandbox.TESTS_SANDBOX_KEEP_FAILED
    assert stats['removed'] == 8 - sandbox.TESTS_SANDBOX_KEEP_FAILED
    assert all(one.is_dir() for one in trees[:sandbox.TESTS_SANDBOX_KEEP_FAILED])
    assert all(not one.exists() for one in trees[sandbox.TESTS_SANDBOX_KEEP_FAILED:])
    err = capsys.readouterr().err
    assert (f'sandbox: kept {sandbox.TESTS_SANDBOX_KEEP_FAILED} failed trees, '
            f'removed {8 - sandbox.TESTS_SANDBOX_KEEP_FAILED} (') in err
    assert 'inodes)' in err


def test_sweep_keeps_only_the_cap_even_when_all_are_young(tmp_path):
    """The two bounds intersect, they do not union: youth no longer protects a tree the cap has
    no place for — the cap counts, and nothing else keeps a tree standing.

    Search: sweep cap wins over youth, keep N newest even when every tree is fresh.
    """
    root = tmp_path / 'tmp'
    root.mkdir()
    youngest = _dead_tree(root, 'a-youngest', 0.2)         # rank 0: the cap's one place is its
    young = _dead_tree(root, 'b-young', 0.7)              # inside the old fresh hour, past the cap
    older = _dead_tree(root, 'c-older', 2)                # past the cap
    stats = sandbox.tests_sandbox_sweep(
        root=root, env={sandbox.TESTS_SANDBOX_KEEP_FAILED_ENV: '1'},
        statvfs=_healthy_statvfs)
    assert stats['kept'] == 1 and stats['removed'] == 2
    assert youngest.is_dir() and not young.exists() and not older.exists()


def test_sweep_removes_a_tree_older_than_the_age_bound_even_inside_the_cap(tmp_path, capsys):
    """The age bound bites inside the cap: being among the newest N is not enough — a tree past
    `TESTS_SANDBOX_MAX_AGE_HOURS` goes, and the env bound moves the wall.

    Search: sweep removes yesterday failed tree inside keep cap, max age hours env override.
    """
    root = tmp_path / 'tmp'
    root.mkdir()
    yesterday = _dead_tree(root, 'a-yesterday', sandbox.TESTS_SANDBOX_MAX_AGE_HOURS + 6)  # past 24 h
    today = _dead_tree(root, 'b-today', 20)               # rank 0: inside the cap and the bound
    stats = sandbox.tests_sandbox_sweep(root=root,
                                        env={sandbox.TESTS_SANDBOX_KEEP_FAILED_ENV: '5'},
                                        statvfs=_healthy_statvfs)
    assert stats['kept'] == 1 and stats['removed'] == 1
    assert not yesterday.exists() and today.is_dir()
    assert 'sandbox: kept 1 failed tree, removed 1 (' in capsys.readouterr().err
    # a roomier age bound stands: a 30-h tree inside the moved wall stays.
    again = _dead_tree(root, 'c-again', sandbox.TESTS_SANDBOX_MAX_AGE_HOURS + 6)
    stats = sandbox.tests_sandbox_sweep(
        root=root, env={sandbox.TESTS_SANDBOX_MAX_AGE_HOURS_ENV: '48'},
        statvfs=_healthy_statvfs)
    assert stats['kept'] == 2 and stats['removed'] == 0
    assert again.is_dir() and today.is_dir()


def test_sweep_spares_live_runs_and_unmarked_dirs(tmp_path, capsys):
    """The sweep never removes what a live run owns, and a family-named dir whose own markers do
    not say the tool made it is not the sweep's either: a live pid holds its dir however old it
    is, a dir without `.runlock` or `owner.pid` stands untouched, and a dir without the family
    prefix never was the wrapper's.

    Search: sweep spares live pid dir, family dir without an owner marker left standing, foreign
    dir untouched.
    """
    root = tmp_path / 'tmp'
    root.mkdir()
    live = _dead_tree(root, 'live-owner', sandbox.TESTS_SANDBOX_MAX_AGE_HOURS + 1, pid=os.getpid())
    unmarked = _dead_tree(root, 'no-marker', sandbox.TESTS_SANDBOX_MAX_AGE_HOURS + 1, pid=None)
    foreign = root / 'someone-elses-dir'
    foreign.mkdir()                                       # no prefix: not the wrapper's
    stats = sandbox.tests_sandbox_sweep(root=root,
                                        env={sandbox.TESTS_SANDBOX_KEEP_FAILED_ENV: '0'},
                                        statvfs=_healthy_statvfs)
    assert stats['removed'] == 0 and stats['kept'] == 0
    assert live.is_dir() and unmarked.is_dir() and foreign.is_dir()
    assert capsys.readouterr().err == ''                  # nothing removed, nothing to say


def test_sweep_spares_a_live_run_holding_its_lock(tmp_path, capsys):
    """A root whose lock is held is live: however old it is, however its pid reads, never swept.

    Search: flock held live run survives sweep, live lock proof namespace independent.
    """
    root = tmp_path / 'tmp'
    root.mkdir()
    live = _dead_tree(root, 'lock-held', sandbox.TESTS_SANDBOX_MAX_AGE_HOURS + 1)
    fd = os.open(live / sandbox.TESTS_SANDBOX_LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)  # the pid file says dead; the lock says the run is home
    try:
        stats = sandbox.tests_sandbox_sweep(root=root,
                                            env={sandbox.TESTS_SANDBOX_KEEP_FAILED_ENV: '0'},
                                            statvfs=_healthy_statvfs)
    finally:
        os.close(fd)
    assert stats['removed'] == 0 and stats['kept'] == 0
    assert live.is_dir()
    assert capsys.readouterr().err == ''


def test_sweep_removes_a_dead_root_whose_lock_is_free(tmp_path):
    """The lock beats the pid: a root nobody holds is dead even when its owner pid still reads
    alive — a recycled pid would otherwise keep the garbage around forever.

    Search: free lock dead root recycled pid, lock authority over pid sweep.
    """
    root = tmp_path / 'tmp'
    root.mkdir()
    recycled = _dead_tree(root, 'recycled-pid', sandbox.TESTS_SANDBOX_MAX_AGE_HOURS + 1,
                          pid=os.getpid(), lock=True)
    stats = sandbox.tests_sandbox_sweep(root=root,
                                        env={sandbox.TESTS_SANDBOX_KEEP_FAILED_ENV: '0'},
                                        statvfs=_healthy_statvfs)
    assert stats['removed'] == 1 and not recycled.exists()


def test_sweep_spares_a_legacy_root_with_a_live_pid(tmp_path):
    """A root made before the lock file answers by its pid, as it always has: the live pid is a
    live run and the sweep walks past it.

    Search: legacy root without lock file pid fallback sweep.
    """
    root = tmp_path / 'tmp'
    root.mkdir()
    legacy = _dead_tree(root, 'no-lock-file', sandbox.TESTS_SANDBOX_MAX_AGE_HOURS + 1,
                        pid=os.getpid())
    stats = sandbox.tests_sandbox_sweep(root=root,
                                        env={sandbox.TESTS_SANDBOX_KEEP_FAILED_ENV: '0'},
                                        statvfs=_healthy_statvfs)
    assert stats['removed'] == 0 and legacy.is_dir()


def test_run_holds_its_lock_while_the_child_runs(tmp_path, monkeypatch):
    """The wrapper's lock is on for the child's whole life: mid-spawn, the root's flock answers
    every try-lock with "held" — a sweep asking at any moment reads the tree as live.

    Search: wrapper flock held during spawn proof, root lock lifetime of a run.
    """
    asked = {}

    def fake_spawn(command, child, cwd):
        lock = Path(child[sandbox.TESTS_SANDBOX_TEMPROOT_ENV]).parent \
            / sandbox.TESTS_SANDBOX_LOCK_NAME
        fd = os.open(lock, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            asked['held'] = False
        except OSError:
            asked['held'] = True
        finally:
            os.close(fd)
        return 0

    monkeypatch.setattr(sandbox, '_tests_sandbox_spawn', fake_spawn)
    code = sandbox.tests_sandbox_run(['true'], home=tmp_path / 'real-home', opt_out=True)
    assert code == 0 and asked['held'] is True


def test_sweep_skips_a_symlink_named_like_a_run(tmp_path):
    """A symlink wearing the family name is not the wrapper's to remove: the sweep walks past it.

    Search: sweep skips symlink sandbox family, never touch outside the family.
    """
    root = tmp_path / 'tmp'
    root.mkdir()
    elsewhere = root / 'somewhere-else'
    elsewhere.mkdir()
    link = root / (sandbox.TESTS_SANDBOX_FRESH_PREFIX + 'link')
    link.symlink_to(elsewhere)
    stats = sandbox.tests_sandbox_sweep(root=root, statvfs=_healthy_statvfs)
    assert stats['removed'] == 0
    assert link.is_symlink() and elsewhere.is_dir()


def test_guard_low_inodes_sweeps_down_to_one_tree(tmp_path, capsys):
    """The hard guard: with the temp dir's filesystem out of inodes the sweep keeps a single
    tree, says so on stderr, and a live run's dir is still never touched.

    Search: low free inodes guard sweeps sandbox family to one kept tree.
    """
    root = tmp_path / 'tmp'
    root.mkdir()
    stale = [_dead_tree(root, f'old{i}', 2 + i) for i in range(3)]
    live = _dead_tree(root, 'live-owner', 5, pid=os.getpid())
    probe = types.SimpleNamespace(f_files=1_000_000, f_favail=50_000,        # 5 % free inodes
                                  f_bavail=1_000_000, f_frsize=4096)         # bytes are fine
    stats = sandbox.tests_sandbox_sweep(root=root, statvfs=lambda one: probe)
    assert stats['low'] and stats['kept'] == sandbox.TESTS_SANDBOX_GUARD_KEEP
    assert stats['removed'] == 2
    assert live.is_dir() and sum(one.is_dir() for one in stale) == 1
    err = capsys.readouterr().err
    assert 'sandbox: low space on' in err and 'down to 1 kept tree' in err
    assert 'sandbox: kept 1 failed tree, removed 2 (' in err


def test_guard_low_bytes_sweeps_down_to_one_tree(tmp_path, capsys):
    """The other floor: free bytes below the guard floor sweep the family down to one tree,
    even while the inodes look healthy.

    Search: low free bytes guard sweeps sandbox family to one kept tree.
    """
    root = tmp_path / 'tmp'
    root.mkdir()
    first = _dead_tree(root, 'a-newest', 2)
    second = _dead_tree(root, 'b-older', 3)
    probe = types.SimpleNamespace(f_files=1_000_000, f_favail=900_000,       # inodes fine
                                  f_bavail=400_000, f_frsize=4096)           # 1.5 G free bytes
    stats = sandbox.tests_sandbox_sweep(root=root, statvfs=lambda one: probe)
    assert stats['low'] and stats['kept'] == 1 and stats['removed'] == 1
    assert first.is_dir() and not second.exists()
    assert 'free bytes' in capsys.readouterr().err


def test_guard_enough_space_keeps_the_default_cap(tmp_path, capsys):
    """A healthy filesystem leaves the guard asleep: the default cap stands, and a sweep that
    removes nothing says nothing.

    Search: statvfs healthy guard no message, sweep silent when nothing removed.
    """
    root = tmp_path / 'tmp'
    root.mkdir()
    trees = [_dead_tree(root, f'ok{i}', 2 + i) for i in range(3)]
    probe = types.SimpleNamespace(f_files=1_000_000, f_favail=900_000,
                                  f_bavail=20_000_000, f_frsize=4096)        # 80 G free
    stats = sandbox.tests_sandbox_sweep(root=root, statvfs=lambda one: probe)
    assert not stats['low'] and stats['kept'] == 3 and stats['removed'] == 0
    assert all(one.is_dir() for one in trees)
    assert capsys.readouterr().err == ''


def test_keep_env_override_parses(tmp_path):
    """`CLACOTO_TESTS_SANDBOX_KEEP` sets the cap; a value that is not a number is ignored.

    Search: sandbox keep failed env override parse.
    """
    assert sandbox._tests_sandbox_keep({'CLACOTO_TESTS_SANDBOX_KEEP': '1'}) == 1
    assert sandbox._tests_sandbox_keep({'CLACOTO_TESTS_SANDBOX_KEEP': 'x'}) == \
        sandbox.TESTS_SANDBOX_KEEP_FAILED
    assert sandbox._tests_sandbox_keep({'CLACOTO_TESTS_SANDBOX_KEEP': '-2'}) == 0


def test_max_age_env_override_parses(tmp_path):
    """`CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS` sets the age bound; not-a-number falls to the default.

    Search: sandbox max age hours env override parse.
    """
    assert sandbox._tests_sandbox_max_age_hours({'CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS': '6'}) == 6.0
    assert sandbox._tests_sandbox_max_age_hours({'CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS': 'x'}) == \
        sandbox.TESTS_SANDBOX_MAX_AGE_HOURS
    assert sandbox._tests_sandbox_max_age_hours({'CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS': '-1'}) == 0.0


def test_the_retention_bounds_follow_the_stored_setting(tmp_path):
    """Both bounds read through the settings store: a stored value answers where the env says
    nothing, the env still shadows it, and the sweep honors what the store says.

    Search: sandbox retention bounds stored setting, tests.sandbox_keep_failed,
    tests.sandbox_keep_max_age_hours.
    """
    from clacoto_tools.config_.config_setting import config_setting_set
    answer = config_setting_set({sandbox.TESTS_SANDBOX_KEEP_FAILED_SETTING: 1,
                                 sandbox.TESTS_SANDBOX_MAX_AGE_SETTING: 6.0}, who='test')
    assert answer['ok'], answer
    assert sandbox._tests_sandbox_keep({}) == 1
    assert sandbox._tests_sandbox_max_age_hours({}) == 6.0
    assert sandbox._tests_sandbox_keep(
        {sandbox.TESTS_SANDBOX_KEEP_FAILED_ENV: '4'}) == 4          # the env shadows the store
    root = tmp_path / 'tmp'
    root.mkdir()
    inside_default = _dead_tree(root, 'a-day-young', 12)  # inside the module day, past the stored 6 h
    stats = sandbox.tests_sandbox_sweep(root=root, env={}, statvfs=_healthy_statvfs)
    assert stats['removed'] == 1 and not inside_default.exists()


def test_sweep_line_formats_bytes_and_inodes():
    """The one-line report reads in whole units: `2.1 G`, `410k inodes`.

    Search: sandbox sweep report line human bytes inodes format.
    """
    assert sandbox._tests_sandbox_human_bytes(2_100_000_000) == '2.0 G'
    assert sandbox._tests_sandbox_human_bytes(900) == '900 B'
    assert sandbox._tests_sandbox_human_inodes(410_900) == '411k'
    assert sandbox._tests_sandbox_human_inodes(900) == '900'


def test_child_env_routes_the_temp_root_into_the_run_root(tmp_path):
    """Both modes point `PYTEST_DEBUG_TEMPROOT` at `basetemp` inside the run root, so pytest's
    own `pytest-of-<user>` tree lands inside the family; the opt-out mode keeps `HOME` as given.

    Search: pytest-of-user routed into the sandbox family, PYTEST_DEBUG_TEMPROOT run root.
    """
    fresh = str(tmp_path / 'run-root')
    env = sandbox.tests_sandbox_child_env('/home/someone', env={'HOME': '/home/someone'},
                                          fresh=fresh)
    assert env[sandbox.TESTS_SANDBOX_TEMPROOT_ENV] == os.path.join(
        fresh, sandbox.TESTS_SANDBOX_BASETEMP_NAME)
    assert env['HOME'] == fresh                                       # sandboxed: fresh home
    for key in ('TMPDIR', 'TEMP', 'TMP'):                             # and its temp trio
        assert env[key] == fresh, key
    off = sandbox.tests_sandbox_child_env('/home/someone', opt_out=True,
                                          env={'HOME': '/home/someone'}, fresh=fresh)
    assert off['HOME'] == '/home/someone'                             # opt-out: environment kept
    assert 'TMPDIR' not in off                                        # kept as given, not pointed
    assert off[sandbox.TESTS_SANDBOX_TEMPROOT_ENV] == os.path.join(
        fresh, sandbox.TESTS_SANDBOX_BASETEMP_NAME)
    bare = sandbox.tests_sandbox_child_env('/home/someone', opt_out=True, env={'HOME': '/h'})
    assert sandbox.TESTS_SANDBOX_TEMPROOT_ENV not in bare           # no run root: no temp root


def test_run_opt_out_keeps_pytest_temp_tree_inside_the_family(tmp_path, capsys, monkeypatch):
    """An opt-out run leaves nothing in the global `/tmp/pytest-of-<user>`: its numbered temp
    tree lives under the run root's basetemp, which the cleanup keeps on a failure and prints.

    Search: opt-out run pytest temp tree inside the family, cleanup keeps pytest-of tree.
    """
    proof = tmp_path / 'proof'
    proof.mkdir()
    env = {**os.environ, 'HOME': str(tmp_path / 'real-home')}
    code = sandbox.tests_sandbox_run(
        [sys.executable, '-c',
         'import os, pathlib\n'
         'root = pathlib.Path(os.environ["PYTEST_DEBUG_TEMPROOT"])\n'
         '(root / "pytest-of-x" / "pytest-1").mkdir(parents=True)\n'
         '(root / "pytest-of-x" / "pytest-1" / "f").write_text("kept")\n'
         'raise SystemExit(1)'],
        env=env)
    assert code == 1
    err = capsys.readouterr().err
    kept = re.search(r'tmp_path dirs at (\S+)/basetemp\n', err)
    assert kept, err
    tree = Path(kept.group(1))
    assert tree.name.startswith(sandbox.TESTS_SANDBOX_FRESH_PREFIX)
    assert (tree / sandbox.TESTS_SANDBOX_BASETEMP_NAME / 'pytest-of-x' / 'pytest-1'
            / 'f').read_text() == 'kept'
    shutil.rmtree(tree, ignore_errors=True)


def test_cleanup_keeps_only_the_basetemp_of_a_failed_run(tmp_path):
    """A passed run leaves nothing; a failed run keeps only its basetemp — the failed tests'
    dirs — and prints where they are; a crash before the child started removes the whole tree.

    Search: cleanup pass removes whole tree, failed run keeps basetemp only, crash removes tree.
    """
    passed = tmp_path / (sandbox.TESTS_SANDBOX_FRESH_PREFIX + 'passed')
    passed.mkdir()
    (passed / sandbox.TESTS_SANDBOX_BASETEMP_NAME / 'test_a').mkdir(parents=True)
    sandbox._tests_sandbox_cleanup(str(passed), 0)
    assert not passed.exists()                                # a passed run leaves nothing

    failed = tmp_path / (sandbox.TESTS_SANDBOX_FRESH_PREFIX + 'failed')
    failed.mkdir()
    (failed / sandbox.TESTS_SANDBOX_PID_NAME).write_text('1\n')
    (failed / '.cache').mkdir()
    kept = failed / sandbox.TESTS_SANDBOX_BASETEMP_NAME / 'test_failed'
    kept.mkdir(parents=True)
    sandbox._tests_sandbox_cleanup(str(failed), 1)
    assert kept.is_dir()                                      # the failed tests' dir stays
    assert [p.name for p in failed.iterdir()] == [sandbox.TESTS_SANDBOX_BASETEMP_NAME]

    crashed = tmp_path / (sandbox.TESTS_SANDBOX_FRESH_PREFIX + 'crashed')
    crashed.mkdir()
    (crashed / sandbox.TESTS_SANDBOX_BASETEMP_NAME / 'test_a').mkdir(parents=True)
    sandbox._tests_sandbox_cleanup(str(crashed), sandbox.TESTS_SANDBOX_CRASH)
    assert not crashed.exists()                               # a crash before the run removes all


def test_run_failing_child_keeps_its_basetemp_and_prints_it(monkeypatch, tmp_path, capsys):
    """A failing sandboxed run keeps the failed tests' dirs and prints where they are: the run
    tree survives with only the basetemp inside, the rest of the home is removed.

    Search: failing run keeps tmp_path dirs and prints location, sandbox run cleanup end to end.
    """
    monkeypatch.setenv(sandbox.TESTS_SANDBOX_MARKER_ENV, sandbox.TESTS_SANDBOX_MARKER_BWRAP)
    proof = tmp_path / 'where.txt'
    env = {**os.environ, 'CLACOTO_KEEP_PROOF': str(proof)}
    code = sandbox.tests_sandbox_run(
        [sys.executable, '-c',
         'import os, pathlib\n'
         'home = pathlib.Path(os.environ["HOME"])\n'
         f'(home / "{sandbox.TESTS_SANDBOX_BASETEMP_NAME}" / "test_failed").mkdir(parents=True)\n'
         '(home / ".cache").mkdir()\n'
         'pathlib.Path(os.environ["CLACOTO_KEEP_PROOF"]).write_text(str(home))\n'
         'raise SystemExit(1)'],
        env=env)
    assert code == 1
    home = Path(proof.read_text())
    keep = home / sandbox.TESTS_SANDBOX_BASETEMP_NAME
    assert (keep / 'test_failed').is_dir()                    # the failed tests' dir stayed
    assert sorted(p.name for p in home.iterdir()) == sorted(
        (sandbox.TESTS_SANDBOX_BASETEMP_NAME, sandbox.TESTS_SANDBOX_LOCK_NAME))
    err = capsys.readouterr().err
    assert f'the run failed (exit 1)' in err
    assert str(keep) in err                                   # where they are, printed


def _healthy_statvfs(one):
    """A filesystem with room to spare: the low-space guard must not fire on the test's own cap."""
    return types.SimpleNamespace(f_files=1_000_000, f_favail=900_000,
                                 f_bavail=20_000_000, f_frsize=4096)


def _dead_tree(root, name, age_hours, files=1, pid='dead', lock=False):
    """One retained family tree the sweep may take: an owner pid, a basetemp with `files` dirs.

    `age_hours` older than now; `pid` 'dead' names a process that exited, 'live' this one, None
    leaves the root without an owner file; `lock` puts a FREE `.runlock` in the root — the
    mark of a wrapper that came and went: the lock, not the pid, is then the authority.
    """
    tree = root / (sandbox.TESTS_SANDBOX_FRESH_PREFIX + name)
    (tree / sandbox.TESTS_SANDBOX_BASETEMP_NAME).mkdir(parents=True)
    for one in range(files):
        (tree / sandbox.TESTS_SANDBOX_BASETEMP_NAME / f'test_{one}').mkdir()
    if pid is not None:
        dead = subprocess.Popen([sys.executable, '-c', 'pass'])
        dead.wait()                                        # its pid is dead by the time we name it
        (tree / sandbox.TESTS_SANDBOX_PID_NAME).write_text(f'{dead.pid if pid == "dead" else pid}\n')
    if lock:
        (tree / sandbox.TESTS_SANDBOX_LOCK_NAME).write_text('')
    stamp = time.time() - age_hours * 3600
    os.utime(tree, (stamp, stamp))
    return tree


# ── the wrapper isolates a suite that declares nothing ──

TESTS_SANDBOX_SILENT_CHILD = '''"""A suite of a project that adopted nothing: no conftest, no `-p`, no entry point."""
import os
from pathlib import Path


def test_the_run_home_is_a_fresh_dir_of_its_own():
    fresh = Path(os.environ['HOME'])
    real = Path(os.environ['CLACOTO_TESTS_SANDBOX_REAL_HOME'])
    assert fresh != real and not fresh.is_relative_to(real), (str(fresh), str(real))
    (fresh / 'written-by-a-silent-suite').write_text('landed in the run home')
'''


def test_the_wrapper_isolates_a_suite_that_declares_nothing(tmp_path):
    """The OS line holds on its own: a foreign project with no conftest, no declaration, and our
    plugin blocked, still runs in a fresh home and leaves the home it was launched from alone.

    Search: sandbox isolates a suite without a conftest, wrapper holds without the plugin, real home
    untouched by a silent suite

    This is the half the plugin used to cover silently: a suite that never adopted the isolation got
    a temporary home because the entry point loaded the plugin. With the entry point gone the
    protection must not go with it — it does not, because it was never the plugin's: the wrapper
    points `HOME` at the run's own tree and keeps the launched home out of reach of the child.
    """
    if not sandbox.tests_sandbox_available():
        pytest.skip('bubblewrap is not available here — the sandbox shape cannot be proven')
    real = tmp_path / 'launched-home'
    (real / '.cache').mkdir(parents=True)
    (real / '.cache' / 'settings.json').write_text('{"keep": true}\n', encoding='utf-8')
    before = {one.name: one.stat().st_mtime_ns for one in real.rglob('*')}
    project = tmp_path / 'silent-service'        # no conftest.py anywhere in it
    project.mkdir()
    (project / 'test_silent.py').write_text(TESTS_SANDBOX_SILENT_CHILD, encoding='utf-8')
    env = {key: value for key, value in os.environ.items() if key in ('PATH', 'HOME')}
    env.update(HOME=str(real), PYTHONPATH=str(SRC), PYTHONDONTWRITEBYTECODE='1')
    code = sandbox.tests_sandbox_run(
        [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
         '-p', 'no:clacoto_tools.tests_.tests_isolation', str(project / 'test_silent.py')],
        home=real, cwd=str(project), env=env)
    assert code == 0, f'the silent suite did not run: exit {code}'
    assert not (real / 'written-by-a-silent-suite').exists(), 'the write landed in the launched home'
    assert not (real / '.cache' / 'written-by-a-silent-suite').exists()
    assert (real / '.cache' / 'settings.json').read_text(encoding='utf-8') == '{"keep": true}\n'
    after = {one.name: one.stat().st_mtime_ns for one in real.rglob('*')}
    assert after == before, 'the launched home changed under a suite that declares nothing'
