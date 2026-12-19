"""The OS-level sandbox a test run lands in: the real home is read-only, the run is planned.

The shared isolation plugin (`tests_isolation`) gives every test a temporary home *inside* the
pytest process — but it only holds while the plugin is loaded and the test code cooperates. This
module is the outer line: it runs a test command under an OS sandbox (bubblewrap), so **whatever
the test code does, and however pytest is launched**, a write into the real home fails with EROFS.
Protection does not depend on the test code, on conftest loading, or on the plugin being active.

Two ways in:

* the wrapper CLI — `python -m clacoto.tests_.tests_sandbox [--no-sandbox] [--full] --
  <command...>` — runs any test command in the sandbox; the profile test commands of the
  ecosystem repos use it;
* the automatic re-exec — a plain `pytest` / `python -m pytest` also lands in the sandbox: the
  isolation plugin's `pytest_cmdline_main` hook sees the sandbox marker absent and re-runs the same
  arguments through `tests_sandbox_run` before the session starts. An xdist worker inherits the
  marker, so it does not re-exec.

Both entrances first ask `tests_budget` to plan the run (the wrapper owns the OS shape, the
budget owns the cost): a bare whole-suite pytest command gets the `code_deps_tests` selection
against the default branch instead of the suite — unless the selector says FULL (conftest,
config, a hub module) or the caller chose `--full` / `CLACOTO_TESTS_FULL=1`, in which case the
run waits for one of the machine's full-suite slots and its `-n` is bounded by the cores and
the active runs (the plan cuts, it never widens). The decision line prints before the child
starts. Runs the plan must not touch
(explicit paths, filters, non-pytest commands, runs already inside a sandbox) go straight
through to the shape below.

The sandbox shape (bubblewrap, unprivileged user namespaces): the whole root stays writable
(`--bind / /` — the repo under test and `/tmp` are the host's, a child process inherits all of
it), the real home is re-mounted read-only on top of it (`--ro-bind`), `/dev`, `/proc` and
`/dev/shm` are fresh mounts, and `HOME` + the four `XDG_*` dirs point at a fresh temp dir made for
the run. When bubblewrap is not available the run **fails closed** (exit `TESTS_SANDBOX_CRASH`)
with the reason named, unless it opts out with `--no-sandbox` / `CLACOTO_TESTS_SANDBOX_OFF=1`.

The fresh home is ephemeral, but the suite's own facts are not: the child's `tests.run` /
`tests.memory` journal lines land in that home (its `HOME` at configure), so before the cleanup
the wrapper hands the home to the universal seam (`tests_seam.tests_seam_relay`) — the core
subscriber moves the suite events into the real machine journal, keeping a person's run live and
a card/probe run synthetic. The real home stays read-only inside the sandbox: the write happens
here, outside, after the child exits. No subscriber — no relay, the cleanup still runs.

The cleanup splits by the exit code: a passed run removes the whole run tree — the sandbox home
with the pytest basetemp inside it (per-test homes, xdist worker dirs); a failed run keeps only
its basetemp, where the failed tests' `tmp_path` dirs stay for inspection, and prints where they
are. A wrapper that died before its cleanup ran left its run root behind: every run root names
its owner in `owner.pid`, and the sweep on the next start removes the roots of dead wrappers
older than `TESTS_SANDBOX_ORPHAN_HOURS` — a live run always holds its own dir.

A run that already carries the marker — a nested re-exec from inside a sandbox — does not wrap
again: it runs directly in the sandbox it is already in, with a fresh home of its own. The sandbox
shape is inherited by child processes, so a nested bwrap is not needed (and, on a machine whose
AppArmor strips capabilities from bwrap children, is not even possible).

Search: OS sandbox for test runs, bubblewrap read-only real home, pytest sandbox wrapper tool,
test sandbox wrapper applies fast test selection, tests_sandbox --full force the whole suite,
pass fail cleanup split remove whole tree keep tmp_path dirs, orphan run root sweep dead
wrapper pid, pytest basetemp under the sandbox home one tree.
"""
import os
import shutil
import site
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional, Sequence, Tuple, Union

# The marker name and the bwrap shape word come from the env registry, not copied here —
# they stand under the module's own names, so readers and tests keep reaching them through
# `tests_sandbox.TESTS_SANDBOX_*`.
from clacoto.config_.config_env import (TESTS_SANDBOX_MARKER_ENV,
                                        TESTS_SANDBOX_MARKER_BWRAP)
from clacoto.tests_ import tests_budget  # the run's cost: selection, slots, workers (`--full` forces)
from clacoto.tests_ import tests_seam  # the universal seam: the core relays the suite events out

# The marker the wrapper sets in the sandboxed process. The isolation plugin reads it and does not
# re-exec again — a nested run would otherwise re-exec forever. The value names the shape
# (`TESTS_SANDBOX_MARKER_BWRAP`); Chrome's own sandbox cannot live inside that shape, and the
# Chrome argv builders read the same marker for their `--no-sandbox` decision.
TESTS_SANDBOX_BWRAP = 'bwrap'  # the bubblewrap binary itself, not the marker word

# The explicit opt-out: the run happens without the sandbox, the marker still says "the wrapper saw
# this run" so the plugin does not re-exec. Set in the environment, or `--no-sandbox` on the CLI.
TESTS_SANDBOX_OFF_ENV = 'CLACOTO_TESTS_SANDBOX_OFF'
TESTS_SANDBOX_OFF_FLAG = '--no-sandbox'
TESTS_SANDBOX_OFF_VALUE = '1'

# The real home inside the sandbox: a proof test or a curious child reads it to know what the write
# must fail on. Set in both modes.
TESTS_SANDBOX_REAL_HOME_ENV = 'CLACOTO_TESTS_SANDBOX_REAL_HOME'

# The exit code of a fail-closed stop — EX_SOFTWARE, the same the layer classifies a crash by.
TESTS_SANDBOX_CRASH = 70

# The usage line of the wrapper CLI, printed when no command is given.
TESTS_SANDBOX_USAGE = ('usage: python -m clacoto.tests_.tests_sandbox '
                       '[--no-sandbox] [--full] -- <command...>')

# The XDG dirs a fresh home carries, under their standard names.
TESTS_SANDBOX_XDG_DIRS = (('XDG_CACHE_HOME', '.cache'), ('XDG_CONFIG_HOME', '.config'),
                          ('XDG_DATA_HOME', '.local/share'), ('XDG_STATE_HOME', '.local/state'))

# The prefix of the fresh temp home made for one run.
TESTS_SANDBOX_FRESH_PREFIX = 'clacoto-tests-sandbox-'

# The run's pytest basetemp lives inside the fresh home under this name — the isolation plugin
# points `config.option.basetemp` at it, so the whole tmp tree of a sandboxed run (per-test homes,
# xdist worker dirs, the neutral cwd stand) is one directory the wrapper can remove when the run
# passes, and keep (minus the rest of the home) when it fails.
TESTS_SANDBOX_BASETEMP_NAME = 'basetemp'

# The pid file inside a run root: the wrapper's own process id. The orphan sweep reads it — a run
# root whose pid names a dead process is a wrapper that died before its cleanup ran.
TESTS_SANDBOX_PID_NAME = 'owner.pid'

# A run root older than this whose owner pid is dead is an orphan: the sweep on the next start
# removes it. A live run holds its own dir however old it gets — the sweep never touches it.
TESTS_SANDBOX_ORPHAN_HOURS = 6

# The availability answers, cached per real home: the suite pays the probe once, not per run.
_TESTS_SANDBOX_AVAIL: dict = {}


def tests_sandbox_home(home: Union[str, Path, None] = None) -> Path:
    """The real home the sandbox protects: the argument, else `HOME`, else the user's home.

    Search: resolve the real home for the sandbox, HOME env fallback for the test sandbox.

    Args:
        home: an explicit home path; empty — `HOME` from the environment, else the user's home.

    Returns:
        Path: the resolved real home — the path mounted read-only in the sandbox.
    """
    raw = str(home or os.environ.get('HOME') or '')
    if not raw:
        return Path.home().resolve()
    return Path(raw).expanduser().resolve()


def tests_sandbox_bwrap(home: Union[str, Path], command: Sequence, extra: Sequence = ()) -> list:
    """The bwrap argv that runs `command` with the real home read-only.

    Search: build bubblewrap argv for test sandbox, read-only home bind argv.

    The shape: the whole root stays writable (`--bind / /` — a child process inherits the shape),
    the real home is re-mounted read-only on top of it (`--ro-bind` — a write fails with EROFS, and
    a home on its own mount is covered too), `/dev`, `/proc` and `/dev/shm` are fresh mounts. The
    repo/worktree of the run stays writable: when it lives under the real home the caller binds it
    back on top of the read-only home through `extra` (`--bind <repo> <repo>`). The child's env
    carries the fresh HOME and the XDG dirs (`tests_sandbox_child_env`); bwrap inherits the
    environment of the caller.

    Args:
        home: the real home — the path mounted read-only; empty — no home bind.
        command: the command to run — an argv sequence.
        extra: extra bwrap options, placed before the command — the repo/worktree bind goes here.

    Returns:
        list: the argv, starting with `bwrap` and ending with `-- <command...>`.
    """
    args = [TESTS_SANDBOX_BWRAP, '--bind', '/', '/', '--dev', '/dev', '--proc', '/proc',
            '--tmpfs', '/dev/shm', '--die-with-parent']
    if home:
        args += ['--ro-bind', str(home), str(home)]
    args += [str(one) for one in extra]
    args += ['--', *[str(part) for part in command]]
    return args


def tests_sandbox_available(home: Union[str, Path, None] = None, timeout: int = 30) -> bool:
    """Is the sandbox shape runnable here: a sandbox is present, or `bwrap` can make one.

    Search: check bubblewrap availability for test sandbox, probe user namespace sandbox.

    A run that already carries the marker is inside a sandbox — the shape is present (inherited by
    the process), so the answer is True without a probe. Otherwise the probe is the real shape with a
    trivial command — a machine that has `bwrap` but refuses unprivileged user namespaces answers
    `False` too. The answer is cached per real home.

    Args:
        home: the real home to probe with; empty — `tests_sandbox_home`.
        timeout: the seconds a probe run may take.

    Returns:
        bool: True — a sandboxed run is possible here.
    """
    real = str(tests_sandbox_home(home))
    cached = _TESTS_SANDBOX_AVAIL.get(real)
    if cached is not None:
        return cached
    if os.environ.get(TESTS_SANDBOX_MARKER_ENV):
        _TESTS_SANDBOX_AVAIL[real] = True
        return True
    found = shutil.which(TESTS_SANDBOX_BWRAP) is not None
    if found:
        try:
            done = subprocess.run(tests_sandbox_bwrap(real, ['true']), timeout=timeout,
                                  capture_output=True)
            found = done.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            found = False
    _TESTS_SANDBOX_AVAIL[real] = found
    return found


def tests_sandbox_child_env(real_home: Union[str, Path], opt_out: bool = False,
                            env: Optional[dict] = None) -> dict:
    """The child's environment: the marker, the real home, and the fresh HOME the run gets.

    Search: sandbox child environment, fresh temp home for the test run env.

    Both modes carry the marker (the plugin sees it and does not re-exec) and the real home path
    (a proof reads it). The sandboxed mode points `HOME` and the four XDG dirs at a fresh temp dir
    under `/tmp` — the run's own state; the opt-out mode keeps the environment as it is.

    Args:
        real_home: the real home the run must not write to.
        opt_out: run without the sandbox — the environment is kept as given.
        env: the base environment; empty — `os.environ`.

    Returns:
        dict: the child's environment.
    """
    child = dict(os.environ if env is None else env)
    child[TESTS_SANDBOX_MARKER_ENV] = (TESTS_SANDBOX_OFF_VALUE if opt_out
                                       else TESTS_SANDBOX_MARKER_BWRAP)
    child[TESTS_SANDBOX_REAL_HOME_ENV] = str(tests_sandbox_home(real_home))
    if not opt_out:
        fresh = _tests_sandbox_fresh_home()
        child['HOME'] = fresh
        for var, sub in TESTS_SANDBOX_XDG_DIRS:
            child[var] = os.path.join(fresh, sub)
    return child


def tests_sandbox_run(command: Sequence, home: Union[str, Path, None] = None, cwd: Optional[str] = None,
                      opt_out: bool = False, env: Optional[dict] = None) -> int:
    """Run `command` in the sandbox and return its exit code; fail closed when bwrap is missing.

    Search: run a command in the test sandbox, bubblewrap run with exit code, fail closed sandbox.

    The sandboxed mode: a fresh temp home for the run (`HOME` and the XDG dirs point at it), the
    real home read-only, the command's exit code passed through as it is; the suite events the child
    wrote into that home are relayed to the real journal through the seam, then the cleanup runs.
    A run that already carries the marker is already inside a sandbox: the command
    runs directly — it inherits the sandbox's mounts, the real home is already read-only — and still
    gets a fresh home of its own (its suite events relay into the enclosing run's journal, which the
    outermost wrapper persists). The opt-out mode: the command runs in the environment as given —
    the marker and the real home are still set, so a nested plugin sees the run was seen.

    The cleanup splits by the exit code: a passed run (or a crash before the child started — no run
    to inspect) removes the whole run tree, the sandbox home with the pytest basetemp inside it; a
    failed run keeps only its basetemp — the failed tests' `tmp_path` dirs stay for inspection — and
    prints where they are (`_tests_sandbox_cleanup`). Before anything else the sweep removes the run
    roots of wrappers that died before their cleanup ran (`tests_sandbox_sweep_orphans`).

    Args:
        command: the command to run — an argv sequence (a bare string would be one word).
        home: the real home to protect; empty — `tests_sandbox_home`.
        cwd: the working directory of the command; empty — inherited.
        opt_out: run without the sandbox (the explicit opt-out); the environment carrying
            `CLACOTO_TESTS_SANDBOX_OFF=1` is the same opt-out and counts from any entrance.
        env: the base environment; empty — `os.environ`.

    Returns:
        int: the command's exit code, or `TESTS_SANDBOX_CRASH` when the sandbox cannot start.
    """
    base = env if env is not None else os.environ
    # The env opt-out weighs the same as the CLI flag (`docs/tests_sandbox.md` § 6), and the
    # check lives here so every entrance — the wrapper CLI and the autorun hook — honours it.
    opt_out = opt_out or base.get(TESTS_SANDBOX_OFF_ENV) == TESTS_SANDBOX_OFF_VALUE
    # Before anything else: the run roots of wrappers that died before their cleanup are swept.
    tests_sandbox_sweep_orphans()
    real = tests_sandbox_home(home)
    child = tests_sandbox_child_env(real, opt_out=opt_out, env=env)
    if opt_out:
        return _tests_sandbox_spawn(command, child, cwd)
    fresh = child['HOME']
    # The run root names its owner: the orphan sweep on a later start reads this pid.
    _tests_sandbox_write_pid(fresh)
    code = TESTS_SANDBOX_CRASH
    try:
        if os.environ.get(TESTS_SANDBOX_MARKER_ENV):
            code = _tests_sandbox_spawn(command, child, cwd)
        elif not tests_sandbox_available(real):
            print(_tests_sandbox_unavailable(real), file=sys.stderr)
            code = TESTS_SANDBOX_CRASH
        else:
            # The repo/worktree stays writable even when it lives under the real home: bind it back on
            # top of the read-only home, so a test may write its cache and artifacts there.
            run_cwd = str(Path(cwd or os.getcwd()).resolve())
            extra = ['--bind', run_cwd, run_cwd]
            # The real user site-packages stay readable under the fresh home: a child python whose HOME
            # is the fresh temp dir still finds the third-party packages the user installed there.
            extra += _tests_sandbox_user_site_binds(real, fresh)
            code = _tests_sandbox_spawn(
                tests_sandbox_bwrap(real, command, extra), child, cwd)
        return code
    finally:
        # The suite events the child wrote into its ephemeral home journal must survive the
        # cleanup: the seam's core subscriber moves them into the real machine journal (the
        # write happens here, OUTSIDE the sandbox — the real home stays read-only within it).
        # Failure-soft: no subscriber or a broken relay never blocks the cleanup.
        tests_seam.tests_seam_relay(fresh, {'home': str(real),
                                            'cwd': str(Path(cwd or os.getcwd()).resolve())})
        _tests_sandbox_cleanup(fresh, code)


def tests_sandbox_argv(argv: Sequence) -> Tuple[list, bool, bool]:
    """Split the wrapper's CLI argv: the opt-out flag, the full-suite flag and the command to run.

    Search: parse sandbox wrapper CLI argv, no-sandbox flag and command split, --full flag.

    `--no-sandbox` before the `--` opts the run out of the sandbox; `--full` before it chooses the
    whole suite over the `tests_budget` selection (the same choice as `CLACOTO_TESTS_FULL=1`);
    everything after `--` is the command, flags included. A command may be empty — the caller
    answers with the usage.

    Args:
        argv: the arguments after the tool name.

    Returns:
        tuple: (command argv list, opt-out flag, full-suite flag).
    """
    command, opt_out, full, seen = [], False, False, False
    for arg in argv:
        if not seen and arg == '--':
            seen = True
            continue
        if not seen and arg == TESTS_SANDBOX_OFF_FLAG:
            opt_out = True
            continue
        if not seen and arg == tests_budget.TESTS_BUDGET_FULL_FLAG:
            full = True
            continue
        command.append(arg)
    return command, opt_out, full


def tests_sandbox_autorun(config) -> Optional[int]:
    """The pytest hook body: the run is planned and lands in the sandbox unless the marker says so.

    Search: auto sandbox re-exec for plain pytest, pytest cmdline main sandbox hook, budget plan
    for a bare pytest command.

    A plain `pytest` / `python -m pytest` carries no wrapper: the hook re-runs the same arguments
    through `tests_sandbox_run` before the session starts — the pytest process becomes the parent
    of the sandboxed one and answers with its exit code. A run that already carries the marker
    (the wrapper's own child, an xdist worker) returns None: the hook falls through to pytest.
    Before the re-exec the arguments go through `tests_budget` (the same plan the wrapper CLI
    applies): a bare whole-suite command runs the selection instead, a FULL run waits for a
    full-suite slot and gets its worker count from the machine. The env opt-out
    (`CLACOTO_TESTS_SANDBOX_OFF=1`) counts here too — `tests_sandbox_run` sees it in the
    environment and runs the command unwrapped, the marker telling the child it was seen.

    Args:
        config: the pytest config — `invocation_params.args` are the run's own arguments.

    Returns:
        int or None: the sandboxed run's exit code, or None when the run is already sandboxed.
    """
    if os.environ.get(TESTS_SANDBOX_MARKER_ENV):
        return None
    params = getattr(config, 'invocation_params', None)
    args = tuple(getattr(params, 'args', ()) or ())
    cwd = getattr(params, 'dir', None)
    workdir = str(cwd) if cwd else None
    command = [sys.executable, '-m', 'pytest', *args]
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        return tests_budget.tests_budget_execute(
            command,
            lambda argv, child_env: tests_sandbox_run(argv, cwd=workdir, env=child_env),
            cwd=workdir or '')
    except OSError as err:
        print(f'{TESTS_SANDBOX_MARKER_ENV}: the sandbox run could not start: {err}', file=sys.stderr)
        return TESTS_SANDBOX_CRASH


def tests_sandbox_sweep_orphans(root=None, hours=None) -> list:
    """Remove the orphaned run roots of dead wrappers from the temp dir.

    Search: sandbox orphan sweep, dead wrapper run root cleanup, stale sandbox temp dirs.

    A run root older than `hours` whose `owner.pid` names a dead process — or that carries no pid
    at all — is a wrapper that died before its cleanup ran; its tree is removed. A live wrapper's
    pid always holds its own dir, however old the run: the sweep never removes what a live run
    still owns. Only dirs carrying `TESTS_SANDBOX_FRESH_PREFIX` are considered — nothing else in
    the temp dir is the wrapper's to remove.

    Args:
        root: the temp dir to sweep; empty — `tempfile.gettempdir`.
        hours: the age threshold; empty — `TESTS_SANDBOX_ORPHAN_HOURS`.

    Returns:
        list: the paths removed, in directory order.
    """
    root = Path(root or tempfile.gettempdir())
    hours = TESTS_SANDBOX_ORPHAN_HOURS if hours is None else hours
    now = time.time()
    removed = []
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return removed
    for entry in entries:
        if not entry.name.startswith(TESTS_SANDBOX_FRESH_PREFIX) or not entry.is_dir():
            continue
        try:
            if now - entry.stat().st_mtime <= hours * 3600:
                continue
        except OSError:
            continue
        if not _tests_sandbox_pid_dead(entry / TESTS_SANDBOX_PID_NAME):
            continue
        shutil.rmtree(entry, ignore_errors=True)
        removed.append(str(entry))
    return removed


def _tests_sandbox_write_pid(fresh: str) -> None:
    """Record the wrapper's pid inside its run root — the orphan sweep reads it.

    Search: sandbox run owner pid file, orphan detection of dead wrapper processes.

    A run root whose pid names a dead process (or that carries no pid at all) is the work of a
    wrapper that died before its cleanup ran; the sweep on the next start removes it once it is
    older than `TESTS_SANDBOX_ORPHAN_HOURS`. Failure-soft: a missing pid file only weakens the
    sweep's liveness check, it never breaks the run.
    """
    try:
        Path(fresh, TESTS_SANDBOX_PID_NAME).write_text(f'{os.getpid()}\n')
    except OSError:
        pass


def _tests_sandbox_pid_dead(pid_path) -> bool:
    """True when the pid file names a dead process — or carries no readable pid at all.

    Search: pid liveness check for the orphan sweep, dead process detection by pid file.
    """
    try:
        pid = int(pid_path.read_text().strip())
    except (OSError, ValueError):
        return True  # no pid recorded: an old root with no owner is a dead wrapper's
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False  # the pid exists but is not ours to signal — treat it as alive
    return False


def _tests_sandbox_cleanup(fresh: str, code: int) -> None:
    """The run's cleanup: a passed run leaves nothing, a failed run keeps only its pytest dirs.

    Search: sandbox run cleanup pass remove fail keep tmp_path dirs, print kept dirs location.

    A passed run (exit 0) removes the whole run tree — the sandbox home with the pytest basetemp
    inside it (per-test homes, xdist worker dirs, the neutral cwd stand). A crash before the child
    started (no run to inspect) does the same. A failed child that materialized its basetemp keeps
    only the basetemp — the failed tests' `tmp_path` dirs, where pytest's strict retention policy
    leaves them — and prints where they are; the rest of the run home (XDG seeds, the pid file) is
    removed. A failed run that never reached pytest leaves nothing to inspect — the tree goes.
    """
    root = Path(fresh)
    keep = root / TESTS_SANDBOX_BASETEMP_NAME
    if code not in (0, TESTS_SANDBOX_CRASH) and keep.is_dir():
        try:
            entries = sorted(root.iterdir())
        except OSError:
            entries = []
        for entry in entries:
            if entry == keep:
                continue
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
        print(f'{TESTS_SANDBOX_MARKER_ENV}: the run failed (exit {code}) — the failed tests kept '
              f'their tmp_path dirs at {keep}', file=sys.stderr)
        return
    shutil.rmtree(fresh, ignore_errors=True)


def _tests_sandbox_fresh_home() -> str:
    """A fresh temp dir for the run's own home; the caller removes it after the run, by the
    pass/fail split of `_tests_sandbox_cleanup`.

    Search: make a fresh temp home for one sandboxed run.
    """
    return tempfile.mkdtemp(prefix=TESTS_SANDBOX_FRESH_PREFIX)


def _tests_sandbox_user_site_binds(real_home: Path, fresh_home: str) -> list:
    """The ro-bind keeping the real user site-packages readable under the fresh home.

    Search: ro-bind the real user site-packages into the fresh sandbox home.
    """
    try:
        raw = site.getusersitepackages()
    except AttributeError:
        return []
    if not raw:
        return []
    user_site = Path(raw).resolve()
    if not user_site.is_dir():
        return []
    try:
        relative = user_site.relative_to(real_home)
    except ValueError:
        return []
    return ['--ro-bind', str(user_site), str(Path(fresh_home) / relative)]


def _tests_sandbox_spawn(command: Sequence, env: dict, cwd: Optional[str]) -> int:
    """Run the argv in the environment and return its exit code; a spawn failure is a crash.

    Search: spawn the sandboxed command and return its exit code.
    """
    try:
        return subprocess.run([str(part) for part in command], env=env, cwd=cwd).returncode
    except OSError as err:
        print(f'{TESTS_SANDBOX_MARKER_ENV}: the sandboxed command could not start: {err}',
              file=sys.stderr)
        return TESTS_SANDBOX_CRASH


def _tests_sandbox_unavailable(real_home: Union[str, Path]) -> str:
    """The fail-closed message: what is missing and the two ways out.

    Search: fail closed message when bubblewrap is missing, sandbox unavailable hint text.
    """
    return (f'{TESTS_SANDBOX_MARKER_ENV}: bubblewrap (bwrap) is not available here, so the '
            f'sandboxed test run cannot start — a test run would write into the real home '
            f'({real_home}) unchecked.\n'
            f'Put the sandbox in place: install bubblewrap (e.g. `sudo apt install bubblewrap`) '
            f'and allow unprivileged user namespaces (the usual default on a modern desktop).\n'
            f'Or run once without it: `python -m clacoto.tests_.tests_sandbox '
            f'{TESTS_SANDBOX_OFF_FLAG} -- <command>` or set {TESTS_SANDBOX_OFF_ENV}={TESTS_SANDBOX_OFF_VALUE} '
            f'in the environment.')


if __name__ == '__main__':
    command, opt_out, full = tests_sandbox_argv(sys.argv[1:])
    if not command:
        print(TESTS_SANDBOX_USAGE, file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(tests_budget.tests_budget_execute(
        command,
        lambda argv, child_env: tests_sandbox_run(argv, opt_out=opt_out, env=child_env),
        cwd=os.getcwd(), full=full))