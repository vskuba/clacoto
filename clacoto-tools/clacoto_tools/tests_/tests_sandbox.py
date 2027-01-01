"""The OS-level sandbox a test run lands in: the real home is read-only, the run is planned.

The shared isolation plugin (`tests_isolation`) gives every test a temporary home *inside* the
pytest process — but it only holds while the plugin is loaded and the test code cooperates. This
module is the outer line: it runs a test command under an OS sandbox (bubblewrap), so **whatever
the test code does, and however pytest is launched**, a write into the real home fails with EROFS.
Protection does not depend on the test code, on conftest loading, or on the plugin being active.

Two ways in:

* the wrapper CLI — `python -m clacoto_tools.tests_.tests_sandbox [--no-sandbox] [--full] [--fast] --
  <command...>` — runs any test command in the sandbox; the profile test commands of the
  ecosystem repos use it;
* the automatic re-exec — a plain `pytest` / `python -m pytest` also lands in the sandbox: the
  isolation plugin's `pytest_cmdline_main` hook sees the sandbox marker absent and re-runs the same
  arguments through `tests_sandbox_run` before the session starts. An xdist worker inherits the
  marker, so it does not re-exec.

Both entrances first ask `tests_budget` to plan the run (the wrapper owns the OS shape, the
budget owns the cost): a bare whole-suite pytest command runs the whole suite by default and
waits for one of the machine's full-suite slots; only when the caller asks for the fast lane
(`--fast`, `CLACOTO_TESTS_FAST=1` or the `tests.fast` setting) does it get the
`code_deps_tests` selection against the default branch — unless the selector says FULL
(conftest, config, a hub module) or the caller chose `--full` / `CLACOTO_TESTS_FULL=1`, in which
case the run waits for a slot and its `-n` is bounded by the cores and the active runs (the plan
cuts, it never widens). The decision line prints before the child starts. Runs the plan must
not touch (explicit paths, filters, non-pytest commands, runs already inside a sandbox) go
straight through to the shape below.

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
are. Retained trees are bounded, and the bound is an AND: every run root names its owner in
`owner.pid`, and on every start the wrapper sweeps its OWN family (`clacoto-tests-sandbox-*` dirs
whose own marker — a `.runlock` or an `owner.pid` — says this tool made them, and whose wrapper is
gone) — of those trees it keeps the `TESTS_SANDBOX_KEEP_FAILED` most recent (setting
`tests.sandbox_keep_failed`, env `CLACOTO_TESTS_SANDBOX_KEEP`) that are not older than
`TESTS_SANDBOX_MAX_AGE_HOURS` (setting `tests.sandbox_keep_max_age_hours`, env
`CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS`): a tree stays only when both bounds let it, the rest goes —
the cap alone lets yesterday's failures pile up forever. A hard guard sits in
front: when the temp dir's filesystem is low on space (free inodes below `TESTS_SANDBOX_GUARD_INODE_RATIO`,
free bytes below `TESTS_SANDBOX_GUARD_FREE_BYTES`) the sweep goes down to one kept tree and says so
on stderr. A live run always holds its own dir: the wrapper takes an exclusive flock on the root the
moment it exists and the sweep try-locks before touching anything — a lock is a fact across
pid namespaces and pid reuse, a pid is not. Nothing outside the family prefix is ever touched — including pytest's own `/tmp/pytest-of-<user>`: the wrapper points
`PYTEST_DEBUG_TEMPROOT` at its fresh home, so even a run without the plugin's basetemp routing
(an opt-out run) lands inside the family.

A run that already carries the marker — a nested re-exec from inside a sandbox — does not wrap
again: it runs directly in the sandbox it is already in, with a fresh home of its own. The sandbox
shape is inherited by child processes, so a nested bwrap is not needed (and, on a machine whose
AppArmor strips capabilities from bwrap children, is not even possible).

Search: OS sandbox for test runs, bubblewrap read-only real home, pytest sandbox wrapper tool,
Documentation: tests_sandbox
test sandbox wrapper applies fast test selection, tests_sandbox --full force the whole suite,
pass fail cleanup split remove whole tree keep tmp_path dirs, orphan run root sweep dead
wrapper pid, pytest basetemp under the sandbox home one tree, sandbox retention cap keep N most
recent failed run trees, low free inodes guard sweep family to one kept tree, route
pytest-of-user temp root into the sandbox family, live run flock on the root sweep try-locks,
pid lies across namespaces pid reuse lock is the proof.
"""
import fcntl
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
from clacoto_tools.config_.config_env import (TESTS_SANDBOX_MARKER_ENV,
                                        TESTS_SANDBOX_MARKER_BWRAP)
from clacoto_tools.config_.config_setting import config_setting_get  # the knobs: env > setting > default
from clacoto_tools.tests_ import tests_budget  # the run's cost: selection, slots, workers (`--full` forces)
from clacoto_tools.tests_ import tests_seam  # the universal seam: the core relays the suite events out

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
TESTS_SANDBOX_USAGE = ('usage: python -m clacoto_tools.tests_.tests_sandbox '
                       '[--no-sandbox] [--full] [--fast] -- <command...>')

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

# How many dead-owner run trees the sweep keeps at most, newest first — the retained basetemps of
# failed runs are disk (inodes) that someone pays for, and a tmpfs `/tmp` runs out of inodes long
# before it runs out of bytes. The age bound below caps the same trees by time: a tree stays only
# when both bounds let it. `tests.sandbox_keep_failed` (setting `config_/config_setting.py`) or
# `CLACOTO_TESTS_SANDBOX_KEEP` overrides it for one machine.
TESTS_SANDBOX_KEEP_FAILED = 3
TESTS_SANDBOX_KEEP_FAILED_ENV = 'CLACOTO_TESTS_SANDBOX_KEEP'
TESTS_SANDBOX_KEEP_FAILED_SETTING = 'tests.sandbox_keep_failed'

# The other half of the same bound: a dead-owner tree older than these hours goes even when the
# cap has room for it. A cap without an age bound keeps whatever the newest N trees happen to be —
# an afternoon of failing runs piled gigabytes of hours-old trees nobody would open again.
# `tests.sandbox_keep_max_age_hours` or `CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS` overrides it.
TESTS_SANDBOX_MAX_AGE_HOURS = 24.0
TESTS_SANDBOX_MAX_AGE_HOURS_ENV = 'CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS'
TESTS_SANDBOX_MAX_AGE_SETTING = 'tests.sandbox_keep_max_age_hours'

# The hard guard, checked before every run: a tmpfs /tmp full of inodes breaks the run itself (a
# `__pycache__` write fails with ENOSPC while the bytes look fine), so when the temp dir's
# filesystem drops below either floor the sweep keeps exactly one tree and says so on stderr.
TESTS_SANDBOX_GUARD_KEEP = 1
TESTS_SANDBOX_GUARD_INODE_RATIO = 0.10
TESTS_SANDBOX_GUARD_FREE_BYTES = 2 * 1024 ** 3

# The env pytest reads for the root of its own `pytest-of-<user>` tree; the wrapper points it at
# the run home so a run whose basetemp is not routed by the plugin (an opt-out run, a nested bare
# pytest without it) still lands inside the family the sweep owns.
TESTS_SANDBOX_TEMPROOT_ENV = 'PYTEST_DEBUG_TEMPROOT'

# The run root's lock: taken exclusively by the wrapper the moment the root exists and closed
# after its cleanup, so for the whole life of the run the lock IS the run. The sweep try-locks
# a root before touching it: a lock is a fact across pid namespaces and pid reuse, a pid is not.
TESTS_SANDBOX_LOCK_NAME = '.runlock'

# A root younger than this is not judged in any mode: it may be a root whose wrapper is between
# `mkdtemp` and its first lock — a window the low-space guard (freshness off) must never race.
TESTS_SANDBOX_STALE_FLOOR = 300.0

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
                            env: Optional[dict] = None,
                            fresh: Optional[str] = None) -> dict:
    """The child's environment: the marker, the real home, and the fresh HOME the run gets.

    Search: sandbox child environment, fresh temp home for the test run env, pytest-of-user temp
    root routed into the sandbox family.

    Both modes carry the marker (the plugin sees it and does not re-exec) and the real home path
    (a proof reads it). The sandboxed mode points `HOME` and the four XDG dirs at a fresh run
    root — under the session's temp root — and points the temp trio `TMPDIR`/`TEMP`/`TMP` at it
    too, the run's own state; the opt-out mode keeps the environment as it is. Both
    point `PYTEST_DEBUG_TEMPROOT` at `basetemp` inside the run root, so even a pytest the plugin
    does not route (an opt-out run, a nested bare pytest without it) keeps its numbered temp tree
    inside the family the sweep owns instead of the global `/tmp/pytest-of-<user>`.

    Args:
        real_home: the real home the run must not write to.
        opt_out: run without the sandbox — the environment is kept as given.
        env: the base environment; empty — `os.environ`.
        fresh: the run root the caller made; empty — the sandboxed mode makes one itself
            (the opt-out mode then sets no temp root).

    Returns:
        dict: the child's environment.
    """
    child = dict(os.environ if env is None else env)
    child[TESTS_SANDBOX_MARKER_ENV] = (TESTS_SANDBOX_OFF_VALUE if opt_out
                                       else TESTS_SANDBOX_MARKER_BWRAP)
    child[TESTS_SANDBOX_REAL_HOME_ENV] = str(tests_sandbox_home(real_home))
    if not opt_out:
        fresh = fresh or _tests_sandbox_fresh_home()
        child['HOME'] = fresh
        # The run root is the child's temp root too: a session may hand in a `TMPDIR` living
        # under the real home — read-only inside the sandbox — and a stale value would send the
        # child's temp files to some root outside the run's tree; the run's own root is
        # writable in the namespace and disposable by contract.
        child['TMPDIR'] = child['TEMP'] = child['TMP'] = fresh
        for var, sub in TESTS_SANDBOX_XDG_DIRS:
            child[var] = os.path.join(fresh, sub)
    if fresh:
        child[TESTS_SANDBOX_TEMPROOT_ENV] = os.path.join(fresh, TESTS_SANDBOX_BASETEMP_NAME)
    return child


def tests_sandbox_run(command: Sequence, home: Union[str, Path, None] = None, cwd: Optional[str] = None,
                      opt_out: bool = False, env: Optional[dict] = None) -> int:
    """Run `command` in the sandbox and return its exit code; fail closed when bwrap is missing.

    Search: run a command in the test sandbox, bubblewrap run with exit code, fail closed sandbox,
    run python tests in a sandbox, run the test suite of a branch in the sandbox, run the test suite of a repository in the shared sandbox, run a repository test suite in the sandbox, run pytest in the shared test sandbox

    The sandboxed mode: a fresh temp home for the run (`HOME` and the XDG dirs point at it), the
    real home read-only, the command's exit code passed through as it is; the suite events the child
    wrote into that home are relayed to the real journal through the seam, then the cleanup runs.
    A run that already carries the marker is already inside a sandbox: the command
    runs directly — it inherits the sandbox's mounts, the real home is already read-only — and still
    gets a fresh home of its own (its suite events relay into the enclosing run's journal, which the
    outermost wrapper persists). The opt-out mode: the command runs in the environment as given —
    the marker and the real home are still set, so a nested plugin sees the run was seen; pytest's
    temp root is still pointed inside the run root, so its numbered tmp tree lands in the family.
    The run locks its root (`.runlock`, `_tests_sandbox_hold_lock`) for its whole life: the
    sweep asks the lock, not the pid, whether a tree is live.

    Both modes make a run root inside the family: the sandboxed one uses it as the fresh home, the
    opt-out one only as the temp root pytest is pointed at. The cleanup splits by the exit code: a
    passed run (or a crash before the child started — no run to inspect) removes the whole run tree,
    the sandbox home with the pytest basetemp inside it; a failed run keeps only its basetemp — the
    failed tests' `tmp_path` dirs stay for inspection — and prints where they are
    (`_tests_sandbox_cleanup`). Before anything else the sweep bounds the family: it keeps the
    newest dead-owner trees inside the cap and the age bound, and removes the rest
    (`tests_sandbox_sweep`).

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
    # The env opt-out weighs the same as the CLI flag (`clacoto-tools/docs/tool/tests_sandbox.md` § 7), and the
    # check lives here so every entrance — the wrapper CLI and the autorun hook — honours it.
    opt_out = opt_out or base.get(TESTS_SANDBOX_OFF_ENV) == TESTS_SANDBOX_OFF_VALUE
    # Before anything else: the family is swept down to the retention cap (tests_sandbox_sweep).
    tests_sandbox_sweep()
    real = tests_sandbox_home(home)
    # The run root is the family's in both modes: the sandboxed one gets it as HOME, the opt-out
    # one keeps its environment but points pytest's temp root inside it. The root is locked for
    # the run's whole life and names its owner in `owner.pid`: a wrapper that dies mid-run
    # leaves a free lock, and the sweep's is its tree on the next start.
    fresh = _tests_sandbox_fresh_home()
    # The lock goes on before anything else is written into the root: from the first moment
    # the root exists, every sweep on the machine reads it as live.
    lock_fd = _tests_sandbox_hold_lock(fresh)
    try:
        (Path(fresh) / TESTS_SANDBOX_BASETEMP_NAME).mkdir(exist_ok=True)
    except OSError:
        pass
    child = tests_sandbox_child_env(real, opt_out=opt_out, env=env, fresh=fresh)
    _tests_sandbox_write_pid(fresh)
    code = TESTS_SANDBOX_CRASH
    try:
        nested = bool(os.environ.get(TESTS_SANDBOX_MARKER_ENV))
        if opt_out or nested:
            spawn = command if nested else tests_budget.tests_budget_memory_argv(
                command, env=child, cwd=cwd or os.getcwd())
            code = _tests_sandbox_spawn(spawn, child, cwd)
        elif not tests_sandbox_available(real):
            print(_tests_sandbox_unavailable(real), file=sys.stderr)
            code = TESTS_SANDBOX_CRASH
        else:
            # The repo/worktree stays writable even when it lives under the real home: bind it back on
            # top of the read-only home, so a test may write its cache and artifacts there.
            run_cwd = str(Path(cwd or os.getcwd()).resolve())
            extra = ['--bind', run_cwd, run_cwd]
            # The run root stays writable in the namespace even when the temp root lives under
            # the real home — a session whose `TMPDIR` is its private scratch, so mkdtemp puts
            # the fresh home there: the run's own tree is bound back on top of the read-only
            # home; it is this run's tree, and this run is the one that removes it.
            extra += ['--bind', fresh, fresh]
            # The real user site-packages stay readable under the fresh home: a child python whose HOME
            # is the fresh temp dir still finds the third-party packages the user installed there.
            extra += _tests_sandbox_user_site_binds(real, fresh)
            spawn = tests_sandbox_bwrap(real, command, extra)
            spawn = tests_budget.tests_budget_memory_argv(
                spawn, env=child, cwd=cwd or os.getcwd())
            code = _tests_sandbox_spawn(spawn, child, cwd)
        return code
    finally:
        # The suite events the child wrote into its ephemeral home journal must survive the
        # cleanup: the seam's core subscriber moves them into the real machine journal (the
        # write happens here, OUTSIDE the sandbox — the real home stays read-only within it).
        # The opt-out child journals into the real home already; no relay for it.
        # Failure-soft: no subscriber or a broken relay never blocks the cleanup.
        if not opt_out:
            tests_seam.tests_seam_relay(fresh, {'home': str(real),
                                                'cwd': str(Path(cwd or os.getcwd()).resolve())})
        _tests_sandbox_cleanup(fresh, code)
        if lock_fd is not None:
            try:
                os.close(lock_fd)
            except OSError:
                pass


def tests_sandbox_argv(argv: Sequence) -> Tuple[list, bool, bool, bool]:
    """Split the wrapper's CLI argv: the opt-out flag, the full-suite flag and the command to run.

    Search: parse sandbox wrapper CLI argv, no-sandbox flag and command split, --full and --fast flags.

    `--no-sandbox` before the `--` opts the run out of the sandbox; `--full` before it chooses the
    whole suite over the `tests_budget` selection (the same choice as `CLACOTO_TESTS_FULL=1`);
    `--fast` asks for the fast lane even when the setting is off. Everything after `--` is the
    command, flags included. A command may be empty — the caller answers with the usage.

    Args:
        argv: the arguments after the tool name.

    Returns:
        tuple: (command argv list, opt-out flag, full-suite flag, fast-lane flag).
    """
    command, opt_out, full, fast, seen = [], False, False, False, False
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
        if not seen and arg == tests_budget.TESTS_BUDGET_FAST_FLAG:
            fast = True
            continue
        command.append(arg)
    return command, opt_out, full, fast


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


def tests_sandbox_sweep(root=None, statvfs=None, env: Optional[dict] = None) -> dict:
    """The retention sweep of the family: the newest kept trees stay, the rest of the dead go.

    Search: sandbox orphan sweep, dead wrapper run root cleanup, stale sandbox temp dirs,
    retention cap keep N most recent failed run trees, low free inodes guard sweep to one tree,
    sweep try-locks the run root lock live check, pid namespace lies flock proves.

    A family root (`TESTS_SANDBOX_FRESH_PREFIX`) whose OWN marker — `.runlock` or `owner.pid` —
    says this tool made it, and no wrapper holds it, is a candidate: where the root carries
    `.runlock` the LOCK is the authority (`_tests_sandbox_run_live`) — held means live, free means
    gone, whatever the pid file claims; roots made before the lock answer by their pid as they
    always have; a family-named dir carrying neither marker is not this tool's to remove and is
    left standing. A live run's dir is never a candidate, never kept in the
    count, never removed; a root younger than `TESTS_SANDBOX_STALE_FLOOR` is not judged at all. Of the candidates the sweep keeps the
    newest `keep` trees that are not older than `max_age_hours` — a tree stays only when BOTH
    bounds let it, and the rest goes: the retained basetemps of failed runs are inodes someone
    pays for, a tmpfs `/tmp` dies of inodes long before bytes, and a cap without an age bound
    keeps yesterday's failures forever. The cap is `TESTS_SANDBOX_KEEP_FAILED` (setting
    `tests.sandbox_keep_failed`, env `CLACOTO_TESTS_SANDBOX_KEEP`), the age bound is
    `TESTS_SANDBOX_MAX_AGE_HOURS` (setting `tests.sandbox_keep_max_age_hours`, env
    `CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS`); the hard guard goes
    first: when the filesystem of the temp dir is low on space (`_tests_sandbox_low_space`) the
    sweep keeps a single tree and says so on stderr. Nothing outside the prefix is ever touched:
    a symlink under the name is skipped, the rest of the temp dir is not the wrapper's to remove.
    The result prints in one line when it removed anything or the guard fired.

    Args:
        root: the temp dir to sweep; empty — `tempfile.gettempdir`.
        statvfs: the space probe of the root's filesystem; empty — `os.statvfs`.
        env: the environment the retention bounds are read from; empty — `os.environ`.

    Returns:
        dict: {'kept': trees left in place, 'removed': paths removed, 'bytes': bytes freed,
            'inodes': inodes freed, 'low': whether the guard fired}.
    """
    root = Path(root or tempfile.gettempdir())
    low, reason = _tests_sandbox_low_space(root, statvfs)
    keep = TESTS_SANDBOX_GUARD_KEEP if low else _tests_sandbox_keep(env)
    max_age_hours = _tests_sandbox_max_age_hours(env)
    if low:
        print(f'sandbox: low space on {root} ({reason}) — sweeping the family down to '
              f'{TESTS_SANDBOX_GUARD_KEEP} kept tree', file=sys.stderr)
    now = time.time()
    candidates = []
    try:
        entries = sorted(root.iterdir())
    except OSError:
        entries = []
    for entry in entries:
        if not entry.name.startswith(TESTS_SANDBOX_FRESH_PREFIX):
            continue
        try:
            # A symlink is not the family's to remove, however it is named.
            if entry.is_symlink() or not entry.is_dir():
                continue
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        if now - mtime < TESTS_SANDBOX_STALE_FLOOR:
            continue  # too young to judge: it may be a root between mkdtemp and its first lock
        # A live run's own root never enters the list: its held lock says so across any
        # namespace; the roots made before the lock answer by their pid, however old they get.
        # A dir with neither marker is not ours to judge: the sweep walks past it.
        if _tests_sandbox_run_live(entry):
            continue
        candidates.append((mtime, entry))
    kept, removed, freed_bytes, freed_inodes = 0, 0, 0, 0
    for rank, (mtime, entry) in enumerate(
            sorted(candidates, key=lambda pair: (-pair[0], str(pair[1])))):
        if rank < keep and now - mtime <= max_age_hours * 3600:
            kept += 1
            continue
        _entries, inodes, size = _tests_sandbox_tree_cost(entry)
        shutil.rmtree(entry, ignore_errors=True)
        if not entry.exists():
            removed += 1
            freed_inodes += inodes
            freed_bytes += size
    if removed or low:
        trees = 'trees' if kept != 1 else 'tree'
        print(f'sandbox: kept {kept} failed {trees}, removed {removed} '
              f'({_tests_sandbox_human_bytes(freed_bytes)}, '
              f'{_tests_sandbox_human_inodes(freed_inodes)} inodes)', file=sys.stderr)
    return {'kept': kept, 'removed': removed, 'bytes': freed_bytes, 'inodes': freed_inodes,
            'low': low}


def _tests_sandbox_keep(env: Optional[dict] = None) -> int:
    """The keep cap: env, then the stored setting, then the module default; never below zero.

    Search: sandbox keep failed trees env override, CLACOTO_TESTS_SANDBOX_KEEP, tests.sandbox_keep_failed.
    """
    raw = config_setting_get(TESTS_SANDBOX_KEEP_FAILED_SETTING,
                             env=os.environ if env is None else env)
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return TESTS_SANDBOX_KEEP_FAILED


def _tests_sandbox_max_age_hours(env: Optional[dict] = None) -> float:
    """The age bound of the same sweep: env, then the stored setting, then the default; >= 0.

    Search: sandbox max age of kept failed trees, CLACOTO_TESTS_SANDBOX_MAX_AGE_HOURS,
    tests.sandbox_keep_max_age_hours.
    """
    raw = config_setting_get(TESTS_SANDBOX_MAX_AGE_SETTING,
                             env=os.environ if env is None else env)
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        return TESTS_SANDBOX_MAX_AGE_HOURS


def _tests_sandbox_low_space(root: Path, statvfs=None) -> Tuple[bool, str]:
    """Is the filesystem under the temp dir too low to run into: the guard in front of the sweep.

    Search: tmpfs free inodes guard before a test run, free space floor sandbox sweep.

    A tmpfs `/tmp` at 100 % inodes breaks the run itself — the first `__pycache__` write answers
    ENOSPC while the bytes look fine — so free inodes below `TESTS_SANDBOX_GUARD_INODE_RATIO`,
    or free bytes below `TESTS_SANDBOX_GUARD_FREE_BYTES`, drop the sweep to a single kept tree.
    A filesystem that reports no inode table (f_files 0) passes the inode check; a failing probe
    is read as enough space.

    Returns:
        tuple: (True and the reason for the stderr line) or (False, '').
    """
    try:
        probe = (statvfs or os.statvfs)(str(root))
    except OSError:
        return False, ''
    total, avail = getattr(probe, 'f_files', 0), getattr(probe, 'f_favail', 0)
    if total and avail < total * TESTS_SANDBOX_GUARD_INODE_RATIO:
        return True, f'free inodes {avail * 100 // total} % of {total}'
    free = getattr(probe, 'f_bavail', 0) * getattr(probe, 'f_frsize', 0)
    if free < TESTS_SANDBOX_GUARD_FREE_BYTES:
        return True, f'free bytes {_tests_sandbox_human_bytes(free)}'
    return False, ''


def _tests_sandbox_tree_cost(path: Path) -> Tuple[int, int, int]:
    """What one tree costs the filesystem: (entries, inodes, bytes), counted on the way out.

    One scandir walk, counted before the removal: on a tmpfs every entry is an inode, and the
    bytes are the blocks actually held (`st_blocks`), not the apparent size.
    """
    entries, inodes, size = 1, 1, 0
    stack = [str(path)]
    while stack:
        try:
            with os.scandir(stack.pop()) as walk:
                for child in walk:
                    entries += 1
                    inodes += 1
                    try:
                        size += child.stat(follow_symlinks=False).st_blocks * 512
                    except OSError:
                        pass
                    if child.is_dir(follow_symlinks=False):
                        stack.append(child.path)
        except OSError:
            pass
    return entries, inodes, size


def _tests_sandbox_human_bytes(count: int) -> str:
    """Bytes for the sweep line: the largest whole unit that still fits, one decimal."""
    for unit, floor in (('T', 2 ** 40), ('G', 2 ** 30), ('M', 2 ** 20), ('K', 2 ** 10)):
        if count >= floor:
            return f'{count / floor:.1f} {unit}'
    return f'{count} B'


def _tests_sandbox_human_inodes(count: int) -> str:
    """Inodes for the sweep line: thousands with the k, plain numbers below a thousand."""
    return f'{count / 1000:.0f}k' if count >= 1000 else str(count)


def _tests_sandbox_write_pid(fresh: str) -> None:
    """Record the wrapper's pid inside its run root — the orphan sweep reads it.

    Search: sandbox run owner pid file, orphan detection of dead wrapper processes.

    A run root whose pid names a dead process is the work of a wrapper that died before its
    cleanup ran; the sweep on the next start folds it into the retention rule. A family-named dir
    carrying no marker at all — neither this file nor `.runlock` — is not this tool's work as far
    as the sweep can tell, and stands. Since `TESTS_SANDBOX_LOCK_NAME` the lock, not this
    file, is the liveness proof — the pid answers for the roots made before the lock and for
    a run whose lock could not be taken. Failure-soft: a missing pid file only weakens that
    fallback, it never breaks the run.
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


def _tests_sandbox_hold_lock(fresh: str) -> Optional[int]:
    """Take the run root's exclusive lock for the run's lifetime; None when it cannot be taken.

    Search: sandbox run root flock hold, live run marker namespace proof, run lock file.

    The wrapper locks `.runlock` inside its own fresh root the moment the root exists and closes
    the fd after the cleanup — for the whole time the root is the run's, the lock names the run.
    A pid file cannot say that across pid namespaces or after pid reuse; an flock lives on the
    open file description, so any sweep that can open the file can ask the kernel who is home.
    Failure-soft: a lock the wrapper cannot take leaves the pid file as the liveness marker.
    """
    try:
        fd = os.open(os.path.join(fresh, TESTS_SANDBOX_LOCK_NAME),
                     os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def _tests_sandbox_run_live(run_root: Path) -> bool:
    """Whether a wrapper holds the run root: the lock first, the legacy pid file as the fallback.

    Search: sandbox sweep live run check, flock try lock sweep, pid file fallback legacy root,
    family dir without an owner marker is not ours to sweep.

    A root that carries the lock file answers by the lock alone: held — live, whoever the pid
    file names; free — the wrapper is gone, however the pid reads (a recycled pid looks alive
    forever, a pid from another namespace looks dead forever). A root made before the lock answers
    by its pid, as it always has. A root the sweep cannot open belongs to someone else: live —
    doubt keeps a tree, it is the rule of this whole module. A dir wearing the family name with
    NEITHER marker is not this tool's work either: live, left standing.
    """
    lock = run_root / TESTS_SANDBOX_LOCK_NAME
    try:
        fd = os.open(lock, os.O_RDWR | os.O_CLOEXEC)
    except FileNotFoundError:
        pid_file = run_root / TESTS_SANDBOX_PID_NAME
        if not pid_file.is_file():
            return True  # no marker at all: the family name alone never proves the dir is ours
        return not _tests_sandbox_pid_dead(pid_file)
    except OSError:
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        held = False
    except OSError:
        held = True
    os.close(fd)  # the probe releases what it took: the sweep holds nothing anywhere
    return held


def _tests_sandbox_cleanup(fresh: str, code: int) -> None:
    """The run's cleanup: a passed run leaves nothing, a failed run keeps only its pytest dirs.

    Search: sandbox run cleanup pass remove fail keep tmp_path dirs, print kept dirs location.

    A passed run (exit 0) removes the whole run tree — the sandbox home with the pytest basetemp
    inside it (per-test homes, xdist worker dirs, the neutral cwd stand). A crash before the child
    started (no run to inspect) does the same. A failed child that materialized a non-empty
    basetemp keeps only the basetemp — the failed tests' `tmp_path` dirs, where pytest's strict
    retention policy leaves them — and prints where they are; the rest of the run home (XDG seeds,
    the pid file) is removed. The root's free `.runlock` stays beside the basetemp: the mark the
    sweep reads as "no wrapper lives here". A failed run that never reached pytest leaves nothing to inspect:
    the wrapper made the basetemp dir before the spawn, so an empty one means no tmp tree ever
    lived there — the tree goes.
    """
    root = Path(fresh)
    keep = root / TESTS_SANDBOX_BASETEMP_NAME
    filled = keep.is_dir()
    if filled:
        try:
            filled = any(True for _ in keep.iterdir())
        except OSError:
            filled = False
    if code not in (0, TESTS_SANDBOX_CRASH) and filled:
        try:
            entries = sorted(root.iterdir())
        except OSError:
            entries = []
        for entry in entries:
            if entry == keep or entry.name == TESTS_SANDBOX_LOCK_NAME:
                continue  # the free lock stays as the root's mark: the sweep reads it as dead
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
            f'Or run once without it: `python -m clacoto_tools.tests_.tests_sandbox '
            f'{TESTS_SANDBOX_OFF_FLAG} -- <command>` or set {TESTS_SANDBOX_OFF_ENV}={TESTS_SANDBOX_OFF_VALUE} '
            f'in the environment.')


if __name__ == '__main__':
    command, opt_out, full, fast = tests_sandbox_argv(sys.argv[1:])
    if not command:
        print(TESTS_SANDBOX_USAGE, file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(tests_budget.tests_budget_execute(
        command,
        lambda argv, child_env: tests_sandbox_run(argv, opt_out=opt_out, env=child_env),
        cwd=os.getcwd(), full=full))