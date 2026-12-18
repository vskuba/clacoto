"""Tests for tests_sandbox: the argv shape, the child env, the fail-closed stop, the auto re-exec.

The proof at the end runs a real plain `python -m pytest` with a fake home as the run's scratch:
the tiny test file writes into the real home and the run must refuse it — the whole mechanism end
to end.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

import pytest

import clacoto.tests_.tests_sandbox as sandbox
from clacoto.config_.config_root import config_root_layer_checkout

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
    """`--no-sandbox` before `--` opts out; a flag after `--` is command data."""
    assert sandbox.tests_sandbox_argv(['--no-sandbox', '--', 'pytest', '-q']) == (['pytest', '-q'], True)
    assert sandbox.tests_sandbox_argv(['pytest', '--no-sandbox']) == (['pytest'], True)
    assert sandbox.tests_sandbox_argv(['--', 'sh', '-c', 'pytest']) == (['sh', '-c', 'pytest'], False)
    assert sandbox.tests_sandbox_argv([]) == ([], False)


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


def test_wrapper_cli_runs_the_command_and_answers_with_its_code():
    """The CLI: `-- <command>` runs the command, its exit code is the wrapper's."""
    root = config_root_layer_checkout(__file__)
    assert root is not None, 'the test runs from a wheel — the CLI check needs the checkout'
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join([str(root / 'src'), os.environ.get('PYTHONPATH', '')])}

    done = subprocess.run([sys.executable, '-m', 'clacoto.tests_.tests_sandbox', '--no-sandbox', '--',
                           sys.executable, '-c', 'import sys; sys.exit(5)'],
                          cwd=str(root), env=env, capture_output=True, text=True, timeout=60)

    assert done.returncode == 5


def test_wrapper_cli_answers_the_usage_without_a_command():
    """The CLI without a command answers the usage line with the usage exit code."""
    root = config_root_layer_checkout(__file__)
    assert root is not None, 'the test runs from a wheel — the CLI check needs the checkout'
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join([str(root / 'src'), os.environ.get('PYTHONPATH', '')])}

    done = subprocess.run([sys.executable, '-m', 'clacoto.tests_.tests_sandbox'],
                          cwd=str(root), env=env, capture_output=True, text=True, timeout=60)

    assert done.returncode == 2
    assert 'usage' in done.stderr


def test_plain_pytest_run_refuses_a_real_home_write(tmp_path):
    """The proof: a plain `python -m pytest` run keeps the real home read-only.

    The outer run spawns a real pytest that inherits the sandbox marker, so it runs inside the
    sandbox without re-exec; the tiny test writes into the real home and must be refused with EROFS.
    A fake home directory stands in for the run's own scratch state — nothing lands in the user's.
    """
    if not sandbox.tests_sandbox_available():
        pytest.skip('bubblewrap is not available here — the sandbox shape cannot be proven')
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
    from clacoto.tests_ import tests_isolation as iso
    sandbox_home = Path(tempfile.gettempdir()) / 'clacoto-tests-sandbox-x' / 'home'
    child_home = Path(tempfile.gettempdir()) / 'pytest-of-x' / 'pytest-1' / 'test_0' / 'home'
    monkeypatch.setenv(sandbox.TESTS_SANDBOX_MARKER_ENV, sandbox.TESTS_SANDBOX_MARKER_BWRAP)
    assert not iso._clacoto_tests_synthetic_home(sandbox_home)
    assert iso._clacoto_tests_synthetic_home(child_home)
    monkeypatch.delenv(sandbox.TESTS_SANDBOX_MARKER_ENV, raising=False)
    assert iso._clacoto_tests_synthetic_home(sandbox_home)