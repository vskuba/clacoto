"""What a test run costs: the selection instead of the suite, the slot cap, the worker count.

Search: fast test selection in the sandbox wrapper, machine-wide cap on concurrent full suite
runs, full-suite slot lock under the run dir, xdist workers from free cores per running slot,
CLACOTO_TESTS_FULL force the whole suite, tests-budget decision line.

A card's command `python -m pytest -q -n 8` runs the WHOLE suite while the change touches a
dozen files; four such runs at once starve the machine (measured 19.12: 32 xdist workers on 32
cores, load 71, the DSH host itself left with nothing). The base already answers "which tests
does this change touch" (`clacoto.clacoto.code_.code_deps_tests`, reached through the seam) and
`deploy_integrate --fast` already runs it — what was missing was the DEFAULT. Both entrances of
the test sandbox (`tests_sandbox`: the wrapper CLI and the isolation plugin's re-exec of a bare
pytest) ask this module to plan the run before it spawns:

* a pytest command with NO explicit paths and no person's filter (`-k`, `-m`, `--lf`, …) is the
  profile's whole-suite command: the plan asks the seam (`tests_seam.tests_seam_select`) for the
  selection against the repo's default branch and APPENDS the selected test files — the decision
  line reads `N of M test files selected vs <base>` or `FULL — <reasons>`;
* a FULL run — forced by the selector (conftest, pytest config, dependencies, the isolation
  plugin, a hub module, a docs-only nothing-affected answer) or CHOSEN (`--full`,
  `CLACOTO_TESTS_FULL=1`, or a whole-suite intent the caller states) — takes one of
  `CLACOTO_TESTS_SLOTS` (default 2) slot locks under the base's run dir
  (`~/.cache/clacoto/runs/full-suite`): ONE machine-wide pool, because clacoto, the plugins and
  the cashier all run through this sandbox; a waiting run prints that it waits and for whom;
* the slot also bounds the xdist width: the command's `-n`/`--numprocesses` is narrowed to at
  most cores / active full runs, so two concurrent suites never ask for 64 workers on 32 cores;
  a profile number already smaller (the repo's memory-tuned `-n 8`) stands — the plan cuts,
  it never widens;
* a FULL run that names no `--dist` of its own gets `--dist worksteal`: files hand over to
  workers as they free up instead of pinning each file to one worker (measured −26% wall time
  of the base suite at -n 8, peak inside the same 3G scope). A command that names its own
  `--dist` keeps it, and a run that names nothing outside the plan falls to the base conftest's
  `loadfile` — the fallback stands.

A selected (fast) run takes no slot, keeps its `-n` as given, and marks the child with
`CLACOTO_TESTS_FAST=1` so the suite's `tests.run` event says honestly it was a selected run.
Commands with explicit paths, filtered runs, non-pytest commands, runs already inside a sandbox
(the `CLACOTO_TESTS_SANDBOX` marker — the outer run owns the budget) and trees with no git or no
seam subscriber pass UNTOUCHED: the wrapper stays an OS sandbox, not a trap.
`CLACOTO_TESTS_BUDGET_OFF=1` switches the plan off as a whole — the escape hatch for measuring
the machine or for any run that must not be rewritten.

The slot files follow the layer's lock shape (`clacoto_stats_cache_lock_acquire` is the twin,
core-side): `O_CREAT|O_EXCL` under a 0700 dir, the record inside names the owner (pid, repo,
cwd, start), a dead pid's slot is taken over, and so is one older than the stale window (a run
the check timeout killed). The universal side names no core module (rule 8): the selector lives
behind the seam the core subscribes to.

    python -m clacoto.tests_.tests_budget            # who holds the full-suite slots now
    python -m clacoto.tests_.tests_sandbox --full -- pytest -q -n 8   # a chosen full run

Search: which tests this change touches before running them, cap the machine's suite runs.
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

from clacoto.config_.config_env import TESTS_SANDBOX_MARKER_ENV
from clacoto.git_.git_ref import git_ref_default_branch
from clacoto.tests_ import tests_seam

# The plan kinds: the run as asked / the whole suite (needs a slot) / the selection appended.
TESTS_BUDGET_PLAIN = 'plain'
TESTS_BUDGET_FULL = 'full'
TESTS_BUDGET_SELECTED = 'selected'

# The word the decision lines carry; one prefix for every line of this module's reporting.
TESTS_BUDGET_MARK = 'tests-budget'

# The switches (registered in `config_env`): force the suite / switch the plan off / the cap and
# where it lives. `1` is the on value for the first two, as everywhere in the family.
TESTS_BUDGET_FULL_ENV = 'CLACOTO_TESTS_FULL'
TESTS_BUDGET_OFF_ENV = 'CLACOTO_TESTS_BUDGET_OFF'
TESTS_BUDGET_SLOTS_ENV = 'CLACOTO_TESTS_SLOTS'
TESTS_BUDGET_SLOT_DIR_ENV = 'CLACOTO_TESTS_SLOT_DIR'
TESTS_BUDGET_ON_VALUE = '1'

# The wrapper's CLI flag equivalent to the full-env switch.
TESTS_BUDGET_FULL_FLAG = '--full'

# The xdist dist mode a FULL run gets when it names none: files hand over to workers as they
# free up (measured −26% wall time over `loadfile` at -n 8, peak inside the same 3G scope).
TESTS_BUDGET_FULL_DIST = 'worksteal'

# How many concurrent FULL-suite runs one machine allows when nothing says otherwise.
TESTS_BUDGET_SLOTS = 2

# The slot dir under the base's run dir (`project_run_dir`'s layout, machine-wide by the base's
# name): every repo that runs through the base sandbox contends here for the same slots.
TESTS_BUDGET_SLOT_DIR = '~/.cache/clacoto/runs/full-suite'

# A held slot older than this is a killed run's remains — taken over like a dead pid's.
TESTS_BUDGET_STALE_S = 4 * 3600

# The waiting cadence and the re-announcement period of the holder line.
TESTS_BUDGET_POLL_S = 15.0
TESTS_BUDGET_REPEAT_S = 120.0

# How long an unreadable slot file is trusted as a holder that is mid-write (create and record
# land back to back); older remains of a crashed owner are dropped instead.
TESTS_BUDGET_CORRUPT_S = 120.0

# The child-env marker of a selected run (the registry entry lives in config_env, owner
# `tests_/tests_isolation.py`, which reads it into the tests.run event).
TESTS_BUDGET_FAST_ENV = 'CLACOTO_TESTS_FAST'

# The command words a bare whole-suite run opens with.
_TESTS_BUDGET_PYTEST_WORDS = ('pytest', 'py.test')
_TESTS_BUDGET_INTERPRETER_RE = re.compile(r'(^|[\\/])(python|pypy)[\d.]*$')

# Words that may stand right before the command word as pass-through launchers; anything else
# that is not a flag (`echo pytest`) makes `pytest` an argument, not the run.
_TESTS_BUDGET_LAUNCHERS = frozenset({'env', 'time', 'exec', 'sudo', 'nohup', 'command'})

# Options that NARROW the run by expression, not by path: the command is already the person's
# own selection, planning it further would change its meaning — leave the run as typed.
_TESTS_BUDGET_FILTER_FLAGS = frozenset({
    '-k', '--keyword', '--keywords', '-m', '-M', '--markers', '--mark',
    '--lf', '--last-failed', '--nf', '--new-first', '--co', '--collect-only',
    '--deselect', '--ignore', '--ignore-glob', '--pyargs', '--testmon'})

# Options that carry their value in the NEXT token: that token is a value, not a test path.
# An unknown option followed by a bare token counts as a path too — the conservative side.
_TESTS_BUDGET_VALUE_FLAGS = frozenset({
    '-p', '--plugin', '-n', '--numprocesses', '--dist', '-r', '-o', '--override-ini',
    '--tb', '--capture', '--assert', '--color', '--maxfail', '--timeout',
    '-W', '--pythonwarnings', '--junitxml', '--rootdir', '--basetemp', '-c',
    '--config-file', '--result-log', '--distmode'})


def tests_budget_pytest_span(command) -> int:
    """Where pytest starts inside the argv: the index of the `pytest` word, -1 when it does not run.

    Search: detect a pytest command in argv, find the pytest word under systemd-run or python -m.

    A profile command carries launchers before the tool (`systemd-run --user --scope ... python
    -m pytest -q`); what matters is the pytest INVOCATION: the word `pytest`/`py.test` standing
    as a command (bare, or after an interpreter's `-m`), not a plugin value (`-p pytest-cov`)
    and not a substring of a longer word.
    """
    for i, tok in enumerate(command):
        word = str(tok).rsplit('/', 1)[-1]
        if word not in _TESTS_BUDGET_PYTEST_WORDS:
            continue
        if i and str(command[i - 1]) == '-m':
            exe = str(command[i - 2]) if i >= 2 else ''
            if _TESTS_BUDGET_INTERPRETER_RE.search(exe):
                return i
            continue
        if not i:
            return i                         # the argv opens with pytest itself
        prev = str(command[i - 1])
        if prev.startswith('-') or prev not in _TESTS_BUDGET_LAUNCHERS:
            continue                         # an option's value or a word's argument, not a run
        return i
    return -1


def tests_budget_bare_suite(command, span) -> bool:
    """Whether the pytest span runs the whole suite: no path arguments, no person's filter.

    Search: is this the profile full pytest run, distinguish a bare pytest from a path run.

    Anything positional (a file, a directory, a `file::test` id) means the caller already said
    WHAT to run — the plan must keep such a command byte for byte. The narrowing options
    (`-k`, `-m`, `--lf`, …) say the same in another channel: the person chose a subset of the
    whole collection, adding paths would shrink it below what was typed. An option not in the
    known tables counts against the run: a stray token could be a path, a stray value could be
    an unknown option's — the conservative answer is "leave it as asked".
    """
    expect_value = False
    for tok in [str(one) for one in command[span + 1:]]:
        if expect_value:
            if tok.startswith('-'):
                return False                   # a flag stands where the value should be
            expect_value = False
            continue
        if not tok.startswith('-'):
            return False                       # a positional: an explicit path (or a stray value)
        name = tok.split('=', 1)[0]
        if name in _TESTS_BUDGET_FILTER_FLAGS:
            return False
        if '=' not in tok and tok in _TESTS_BUDGET_VALUE_FLAGS:
            expect_value = True
    return not expect_value                    # a dangling value-taking option is not our shape


def tests_budget_plan(command, cwd='', env=None, full=False) -> dict:
    """Decide what this command costs: the plan (kind, new command, lines, fast marker).

    Search: plan a sandbox test run, fast selection vs full suite decision, budget off switch.

    Pure with respect to the machine: no slot is taken and nothing is printed here — the caller
    (`tests_budget_execute`) prints the lines and holds the slot across the run. The order of
    gates is the escape hatch's: `CLACOTO_TESTS_BUDGET_OFF=1` first, then the sandbox marker (an
    inner run does not double-plan), then the shape of the command.

    Args:
        command: the argv to run (the wrapper's `--` tail, or pytest's own args re-built).
        cwd: the tree under test; empty — the process's current directory.
        env: the environment to read; empty — `os.environ`.
        full: the CLI `--full` flag (choosing the suite even when a selection exists).

    Returns:
        dict: `{'kind', 'command', 'lines', 'fast', 'reason'}` — `kind` is `plain` (untouched),
        `full` (the whole suite: slot and worker rewrite apply) or `selected` (paths appended);
        `lines` are the decision lines to print before the run; `fast` marks a selected run.
    """
    env = os.environ if env is None else env
    out = {'kind': TESTS_BUDGET_PLAIN, 'command': [str(one) for one in command],
           'lines': [], 'fast': False, 'reason': ''}
    if env.get(TESTS_BUDGET_OFF_ENV) == TESTS_BUDGET_ON_VALUE:
        return out
    if env.get(TESTS_SANDBOX_MARKER_ENV):
        return out                             # inside a sandbox: the outer run owns the budget
    span = tests_budget_pytest_span(command)
    if span < 0 or not tests_budget_bare_suite(command, span):
        return out
    if full or env.get(TESTS_BUDGET_FULL_ENV) == TESTS_BUDGET_ON_VALUE:
        why = TESTS_BUDGET_FULL_FLAG if full else f'{TESTS_BUDGET_FULL_ENV}=1'
        out.update(kind=TESTS_BUDGET_FULL, reason=f'full suite chosen ({why})')
        out['lines'].append(f'{TESTS_BUDGET_MARK}: FULL — {out["reason"]}')
        return out
    decision = _tests_budget_select(cwd or os.getcwd())
    if not decision:
        return out
    if decision.get('full'):
        reasons = [str(one) for one in decision.get('reasons') or []]
        out.update(kind=TESTS_BUDGET_FULL, reason='; '.join(reasons) or 'the selector forced it')
        out['lines'].append(f'{TESTS_BUDGET_MARK}: FULL ({len(reasons)} reason(s)) — '
                            + '; '.join(reasons))
        return out
    tests = [str(one) for one in decision.get('tests') or []]
    if not tests:
        out.update(kind=TESTS_BUDGET_FULL,
                   reason='the selection found no affected test files — the suite runs as asked')
        out['lines'].append(f'{TESTS_BUDGET_MARK}: FULL — {out["reason"]}')
        return out
    total = int(decision.get('test_files') or 0)
    changed = len(decision.get('changed') or [])
    base = str(decision.get('base') or '')
    out.update(kind=TESTS_BUDGET_SELECTED, fast=True,
               command=[str(one) for one in command] + tests)
    of = f' of {total}' if total else ''
    out['lines'].append(f'{TESTS_BUDGET_MARK}: {len(tests)}{of} test files selected vs '
                        f'{base or "the working tree"} ({changed} changed file(s)) — '
                        f'no full-suite slot taken')
    return out


def tests_budget_execute(command, run, cwd='', env=None, full=False, out=None) -> int:
    """Plan the command, hold the slot across `run(argv, env)`, release after; the wrapper's body.

    Search: run the test command with its budget applied, slot around the sandboxed run.

    `tests_sandbox` calls this from both entrances. A FULL run waits for a slot (the wait and
    the holders are printed), then gets its `-n` rewritten to cores / active runs; the marker
    for a selected run (`CLACOTO_TESTS_FAST=1`) is set in the child environment, never in the
    caller's. Slot troubles never stop the run: an unwritable slot dir runs the suite
    unscheduled with a note — the cap is a courtesy, a locked-out machine is a bug.

    Args:
        command: the argv to run.
        run: `run(argv, env)` — spawns the command and returns its exit code.
        cwd: the tree under test.
        env: the environment to read and extend; empty — `os.environ`.
        full: the CLI `--full` flag.
        out: the stream for the plan's lines; empty — stdout.

    Returns:
        int: the command's exit code.
    """
    env_map = dict(os.environ if env is None else env)
    plan = tests_budget_plan(command, cwd=cwd, env=env_map, full=full)
    stream = out if out is not None else sys.stdout
    for line in plan['lines']:
        print(line, file=stream, flush=True)
    child = dict(env_map)
    if plan['fast']:
        child[TESTS_BUDGET_FAST_ENV] = TESTS_BUDGET_ON_VALUE
    argv = plan['command']
    slot = None
    if plan['kind'] == TESTS_BUDGET_FULL:
        # The dist shape of a full run stands on its own, slot or no slot: worksteal unless the
        # command already names a dist of its own.
        argv = tests_budget_dist_apply(argv)
        slot = tests_budget_acquire(cwd=cwd, env=env_map, out=stream)
        if slot:
            active = max(1, int(slot.get('active') or 1))
            width = tests_budget_workers(active)
            argv = tests_budget_workers_apply(argv, width)
            print(f'{TESTS_BUDGET_MARK}: full-suite slot {slot["index"]} of {slot["count"]} — '
                  f'{active} run(s) active, -n ≤ {width} ({tests_budget_cores()} cores '
                  f'/ {active} run(s))', file=stream, flush=True)
    try:
        return run(argv, child)
    finally:
        tests_budget_release(slot)


def tests_budget_slot_dir(env=None) -> str:
    """The directory of the full-suite slot locks: the env override, else under the base run dir.

    Search: where the full-suite slot locks live, the slot dir default.

    Returns:
        str: the absolute dir; it may not exist yet — the acquirer creates it (0700).
    """
    env = os.environ if env is None else env
    raw = env.get(TESTS_BUDGET_SLOT_DIR_ENV) or TESTS_BUDGET_SLOT_DIR
    return os.path.abspath(os.path.expanduser(raw))


def tests_budget_slot_count(env=None) -> int:
    """How many full-suite runs a machine allows at once: `CLACOTO_TESTS_SLOTS`, else the default.

    Search: how many full suite runs at once, slot cap override from the environment.
    """
    env = os.environ if env is None else env
    try:
        got = int(env.get(TESTS_BUDGET_SLOTS_ENV) or TESTS_BUDGET_SLOTS)
    except ValueError:
        got = TESTS_BUDGET_SLOTS
    return max(1, got)


def tests_budget_holders(env=None, now=None) -> list:
    """The live slot holders: `[{'index', 'record', 'age'}]`, oldest first; dead owners skipped.

    Search: who holds the full-suite slots, list the running suite owners.
    """
    env = os.environ if env is None else env
    now = float(now if now is not None else time.time())
    out = []
    for idx, path in _tests_budget_slot_paths(tests_budget_slot_dir(env),
                                              tests_budget_slot_count(env)):
        rec = _tests_budget_slot_read(path, now)
        if rec is not None:
            out.append({'index': idx, 'record': rec, 'age': now - float(rec.get('started') or 0)})
    return sorted(out, key=lambda one: one['age'], reverse=True)


def tests_budget_acquire(cwd='', env=None, out=None, sleep=None, deadline=None) -> dict:
    """Take one full-suite slot, waiting (and saying so) when every slot is held; None on trouble.

    Search: acquire a full-suite slot lock, wait for a free suite slot and say for whom.

    `O_CREAT|O_EXCL` per slot file, the record inside naming the owner (pid, repo, cwd, start,
    why). A fresh lock owned by another is left alone; a dead pid's or one older than the stale
    window is dropped and retaken — the run that left it is gone. When every slot stands held,
    the wait is announced once with its holders and repeated on the announcement period, then
    the poll resumes. `deadline` bounds the wait for tests; None means "until a slot frees".

    Args:
        cwd: the tree whose run takes the slot (names the holder).
        env: the environment carrying the dir/count overrides; empty — `os.environ`.
        out: the stream the wait lines print to.
        sleep: a `time.sleep` replacement (tests stand in their own clock).
        deadline: seconds to wait before answering None; None — wait forever.

    Returns:
        dict or None: `{'path', 'index', 'count', 'active'}` for the held slot, or None when the
        wait ended on the deadline or the slot dir is unwritable (the caller then runs
        unscheduled — the cap never holds a machine hostage).
    """
    env = os.environ if env is None else env
    out = out if out is not None else sys.stderr
    nap = sleep if sleep is not None else time.sleep
    folder = tests_budget_slot_dir(env)
    count = tests_budget_slot_count(env)
    label = Path(str(cwd or os.getcwd())).name or 'repo'
    started = time.monotonic()
    announced = last_note = 0.0
    while True:
        now = time.time()
        paths = _tests_budget_slot_paths(folder, count)
        holders, dropped = [], False
        for idx, path in paths:
            try:
                os.makedirs(folder, mode=0o700, exist_ok=True)
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                rec = _tests_budget_slot_read(path, now)
                if rec is None:
                    try:
                        path.unlink(missing_ok=True)
                        dropped = True
                    except OSError:
                        pass
                    continue
                holders.append((idx, rec))
                continue
            except OSError as err:
                print(f'{TESTS_BUDGET_MARK}: the slot dir {folder} is unwritable ({err}) — '
                      f'the full-suite cap does not apply to this run', file=out, flush=True)
                return None
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                json.dump({'pid': os.getpid(), 'repo': label, 'cwd': str(cwd or os.getcwd()),
                           'started': now}, handle)
            return {'path': str(path), 'index': idx, 'count': count, 'active': len(holders) + 1}
        if dropped:
            continue                           # a dead owner's slot just freed — retry at once
        if deadline is not None and time.monotonic() - started >= deadline:
            return None
        if not announced:
            announced = 1.0
            last_note = time.monotonic()
            print(f'{TESTS_BUDGET_MARK}: waiting for a full-suite slot — '
                  f'{len(holders)} of {count} held: {_tests_budget_holders_line(holders)}',
                  file=out, flush=True)
        elif time.monotonic() - last_note >= TESTS_BUDGET_REPEAT_S:
            last_note = time.monotonic()
            print(f'{TESTS_BUDGET_MARK}: still waiting — '
                  f'{len(holders)} of {count} held: {_tests_budget_holders_line(holders)}',
                  file=out, flush=True)
        nap(TESTS_BUDGET_POLL_S)


def tests_budget_release(slot) -> None:
    """Give the slot back when this process owns it; failure-soft, a foreign lock stays.

    Search: release the full-suite slot, remove own slot lock only.
    """
    if not slot:
        return
    path = Path(str(slot.get('path') or ''))
    if not path.is_file():
        return
    rec = _tests_budget_slot_raw(path)
    if rec is not None and int(rec.get('pid') or -1) != os.getpid():
        return                                 # another run took this file meanwhile
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass                                   # it will go stale; nothing to escalate


def tests_budget_cores() -> int:
    """The cores a run may spread over: the affinity mask, else the machine's count, else 1.

    Search: free cores for xdist workers, sched_getaffinity cpu count fallback.
    """
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return max(1, os.cpu_count() or 1)


def tests_budget_workers(active: int) -> int:
    """The xdist width for a full run: cores divided by the full runs active now (at least 1).

    Search: derive pytest xdist workers from free cores and running slots.

    Args:
        active: how many FULL-suite runs hold a slot right now (this one included).

    Returns:
        int: workers for one run, so N runs together never exceed the cores.
    """
    return max(1, tests_budget_cores() // max(1, int(active or 1)))


def tests_budget_dist_apply(command) -> list:
    """Name `--dist worksteal` on a full run that does not name a dist of its own.

    Search: full-suite xdist dist mode, worksteal for whole-suite runs.

    A full suite hands files to workers as they free up (`worksteal`) instead of pinning each
    file to one worker (`loadfile`, xdist's default and the base conftest's forcing): the
    measured wall time of the base suite at -n 8 fell by a quarter, the memory peak stayed
    inside the same 3G scope. A command that names its own `--dist` keeps it — the repository's
    own choice stands, `loadfile` among them. The naming stands only when a worker count is
    asked: a serial full run has no workers to distribute, and a bare pytest without xdist
    would not know the flag at all.
    """
    argv = [str(one) for one in command]
    span = tests_budget_pytest_span(argv)
    if span < 0:
        return argv
    workers_named = False
    for tok in argv[span + 1:]:
        tok = str(tok)
        if tok.split('=', 1)[0] == '--dist':
            return argv
        if (tok in ('-n', '--numprocesses')
                or (tok.startswith('-n') and len(tok) > 2 and not tok.startswith('--'))
                or tok.startswith('--numprocesses=')):
            workers_named = True
    if not workers_named:
        return argv
    argv.insert(span + 1, '--dist')
    argv.insert(span + 2, TESTS_BUDGET_FULL_DIST)
    return argv


def tests_budget_workers_apply(command, workers: int) -> list:
    """Narrow the pytest span's `-n`/`--numprocesses` to `workers`; a smaller asked number stands.

    Search: rewrite xdist -n value in argv, numprocesses attached or separate form, cap auto.

    The plan caps the parallel, it does not invent or widen it: a run without `-n` stays serial,
    and a profile number already below the derived one stays — it is the repository's own
    memory-tuned ceiling (the clacoto suite fits its 3G scope at `-n 8`; doubling workers would
    not). An `auto`-like request carries no number to respect and takes the derived width.
    All four spellings (`-n 8`, `-n8`, `--numprocesses 8`, `--numprocesses=auto`) fold in; only
    the first occurrence is the worker count.
    """
    argv = [str(one) for one in command]
    span = tests_budget_pytest_span(argv)
    if span < 0:
        return argv
    for i in range(span + 1, len(argv)):
        tok = argv[i]
        if tok in ('-n', '--numprocesses') and i + 1 < len(argv):
            argv[i + 1] = _tests_budget_narrow(argv[i + 1], workers)
            return argv
        if tok.startswith('-n') and len(tok) > 2 and not tok.startswith('--'):
            argv[i] = '-n' + _tests_budget_narrow(tok[2:], workers)
            return argv
        if tok.startswith('--numprocesses='):
            argv[i] = '--numprocesses=' + _tests_budget_narrow(tok.split('=', 1)[1], workers)
            return argv
    return argv


def tests_budget_summary(env=None) -> str:
    """One line answering 'what does the machine allow and who stands in it' (the CLI body).

    Search: show full-suite slot holders, tests budget status line.
    """
    holders = tests_budget_holders(env)
    pool = f'{tests_budget_slot_count(env)} slot(s) at {tests_budget_slot_dir(env)}'
    if not holders:
        return f'{TESTS_BUDGET_MARK}: the machine is quiet — {pool}'
    return f'{TESTS_BUDGET_MARK}: {pool} — ' + _tests_budget_holders_line(
        [(one['index'], one['record']) for one in holders])


def _tests_budget_select(cwd):
    """The seam's selection for this tree against its default branch; None when nothing answers.

    Search: which tests the change touches via the seam, default branch of the tree under test.

    No git, no default branch, no subscriber or a subscriber that fails — the tree cannot be
    judged, so the run is left exactly as asked (a full suite someone already typed, outside
    the slot pool). Judging a run the caller never chose to schedule is not this module's right.
    """
    try:
        base = git_ref_default_branch(cwd)
    except (RuntimeError, OSError):
        return None
    try:
        decision = tests_seam.tests_seam_select(cwd, base)
    except Exception:                               # noqa: BLE001 — a broken seam is no answer
        return None
    if not isinstance(decision, dict) or 'tests' not in decision:
        return None
    decision.setdefault('base', base)
    return decision or None


def _tests_budget_narrow(asked, workers: int) -> str:
    """The worker count for a run: the asked number when it is already smaller, else derived."""
    try:
        return str(min(int(asked), max(1, int(workers))))
    except ValueError:
        return str(max(1, int(workers)))       # `auto` and friends: no number to respect


def _tests_budget_slot_paths(folder, count) -> list:
    """`[(index, path)]` for the pool of `count` slots under `folder`."""
    return [(i, Path(folder) / f'full-{i}.json') for i in range(1, max(1, int(count)) + 1)]


def _tests_budget_slot_raw(path: Path):
    """A slot file's record; None when it cannot be read or parsed."""
    try:
        rec = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def _tests_budget_slot_read(path: Path, now: float):
    """A slot's record when the holder is alive and young; None when the slot is freeable.

    Search: is a suite slot stale, dead pid slot takeover, half-written lock grace.

    A pid that no longer answers is a killed run's remains; a holder older than the stale window
    is a run the check timeout left behind even if its pid was reused. An unreadable file that
    just appeared is trusted for a short grace (the owner is mid-write), an old one dropped.
    """
    rec = _tests_budget_slot_raw(path)
    if rec is None:
        try:
            age = now - path.stat().st_mtime
        except OSError:
            return None                        # the file vanished between the looks: free
        if age <= TESTS_BUDGET_CORRUPT_S:
            return {'pid': 0, 'repo': path.stem, 'started': now - age}
        return None                            # an unreadable old remains — freeable
    if now - float(rec.get('started') or 0) > TESTS_BUDGET_STALE_S:
        return None
    return rec if _tests_budget_pid_alive(int(rec.get('pid') or 0)) else None


def _tests_budget_pid_alive(pid: int) -> bool:
    """Whether this machine still runs `pid`; a permission refusal counts as alive (another uid)."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _tests_budget_holders_line(holders) -> str:
    """The holders in words: `repo (pid N, M min)`, comma-joined — the 'for whom' of the wait."""
    bits = []
    for _idx, rec in holders:
        age = max(0, int(time.time() - float(rec.get('started') or time.time())))
        bits.append(f'{rec.get("repo") or "?"} (pid {rec.get("pid") or "?"}, '
                    f'{age // 60} min)')
    return ', '.join(bits) if bits else 'no live holder at the last look'


def _main(argv=None) -> int:
    """CLI: who holds the full-suite slots right now."""
    ap = argparse.ArgumentParser(
        prog='tests_budget',
        description='The test-run budget: show which full-suite slots of this machine are held.')
    ap.parse_args(argv)
    print(tests_budget_summary())
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
