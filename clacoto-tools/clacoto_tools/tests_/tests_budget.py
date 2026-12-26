"""What a test run costs: the selection instead of the suite, the slot cap, the worker count.

Search: fast test selection in the sandbox wrapper, machine-wide cap on concurrent full suite
Documentation: tests_sandbox
runs, full-suite slot lock under the run dir, xdist workers from free cores per running slot,
CLACOTO_TESTS_FULL force the whole suite, tests-budget decision line, set the number of
full-suite slots, where the slots setting lives, slot wait seconds of a suite run.

A card's command `python -m pytest -q` runs the WHOLE suite unless the fast lane is asked for:
a bare run with no `--fast`, `CLACOTO_TESTS_FAST=1` or stored `tests.fast` never silently turns
into a selection. When the fast lane is on, both entrances of the test sandbox (`tests_sandbox`:
the wrapper CLI and the isolation plugin's re-exec of a bare pytest) ask this module to plan the
run before it spawns:

* a pytest command with NO explicit paths and no person's filter (`-k`, `-m`, `--lf`, …) is the
  profile's whole-suite command: the plan asks the seam (`tests_seam.tests_seam_select`) for the
  selection against the repo's default branch and APPENDS the selected test files — the decision
  line states `N of M test files selected`, why, and how to run all (`CLACOTO_TESTS_FULL=1`), or
  `FULL — <reasons>`;
* the default FULL run — no fast lane requested — and a FULL run forced by the selector
  (conftest, pytest config, dependencies, the isolation plugin, a hub module, a docs-only
  nothing-affected answer) or CHOSEN (`--full`, `CLACOTO_TESTS_FULL=1`, or a whole-suite intent
  the caller states) takes one of `CLACOTO_TESTS_SLOTS` (default 2) slot locks under the base's
  run dir (`~/.cache/clacoto/runs/full-suite`): ONE machine-wide pool, because clacoto, the
  plugins and the shop all run through this sandbox; a waiting run prints that it waits and for
  whom, and hands the waited seconds to the child (`CLACOTO_TESTS_SLOT_WAIT`) so its `tests.run`
  event carries `slot_wait_s`;
* the slot also bounds the xdist width: a full run that names no `-n` gets `tests.workers`
  (default 8), and an explicit `-n`/`--numprocesses` is capped by that setting and by cores /
  active full runs, so two concurrent suites never ask for 64 workers on 32 cores; a smaller
  explicit number stands — the plan cuts, it never widens;
* a FULL run that names no `--dist` of its own gets `tests.dist` (default `worksteal`): files
  hand over to workers as they free up instead of pinning each file to one worker. A command
  that names its own `--dist` keeps it, and a run that names nothing outside the plan falls to
  the base conftest's `loadfile` — the fallback stands.
* when pytest-xdist is missing, the worker and dist flags are stripped and one line says the run
  is serial; the memory scope wraps a pytest argv with the resolved memory limit — env >
  `tests.memory_limit_mb` setting > repository `[tool.clacoto.tests] memory_mib` in
  pyproject.toml > shared default 3072 MiB — unless a cgroup cap or the command's own
  `MemoryMax=` already holds it. The dry plan prints the winning memory value and its source.

A selected (fast) run takes no slot, stays serial unless the command names `-n` (then the same
cap applies), and marks the child with `CLACOTO_TESTS_FAST=1` so the suite's `tests.run` event
says honestly it was a selected run.
Commands with explicit paths, filtered runs, non-pytest commands, runs already inside a sandbox
(the `CLACOTO_TESTS_SANDBOX` marker — the outer run owns the budget) and trees with no git or no
seam subscriber pass UNTOUCHED: the wrapper stays an OS sandbox, not a trap.
`CLACOTO_TESTS_BUDGET_OFF=1` switches the plan off as a whole — the escape hatch for measuring
the machine or for any run that must not be rewritten.

The slot files follow the layer's lock shape (`clacoto_stats_cache_lock_acquire` is the twin,
core-side): `O_CREAT|O_EXCL` under a 0700 dir, the record inside names the owner (pid, repo,
cwd, branch, start), a dead pid's slot is taken over, and so is one older than the stale window
(a run the check timeout killed). The universal side names no core module (rule 8): the selector
lives behind the seam the core subscribes to.

The CAP itself is a persisted MACHINE setting (`tests_budget_slots_set`, owner's ask 19.12 — the
Tests page shows and changes it): the cap is the `tests.slots` setting of the one settings store
(`~/.config/clacoto/settings.json`, `config_/config_setting.py`); precedence
`CLACOTO_TESTS_SLOTS` env > the stored setting > the default 2; the setter bounds the value into
1..cores, writes it atomically and records a `tests.slots.set` journal event (old→new,
who=dashboard/cli). For one release it also mirrors the cap into the legacy `slots.json` beside
the slot locks (the `{slots, set_ts, who}` record released plugin copies still read) — the store
is the only place a new READ asks; the mirror and its writer go one release after the store
lands (`_tests_budget_slots_mirror`).

    python -m clacoto_tools.tests_.tests_budget            # who holds the full-suite slots now
    python -m clacoto_tools.tests_.tests_budget slots      # the cap, where it comes from, the holders
    python -m clacoto_tools.tests_.tests_budget slots 3    # set the cap (clamped to 1..cores)
    python -m clacoto_tools.tests_.tests_sandbox --full -- pytest -q   # a chosen full run

Search: which tests this change touches before running them, cap the machine's suite runs.
"""
import argparse
import importlib.util
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

from clacoto_tools.config_.config_env import TESTS_SANDBOX_MARKER_ENV
from clacoto_tools.config_.config_setting import (config_setting_get,
                                            config_setting_legacy_import,
                                            config_setting_migrated, config_setting_path,
                                            config_setting_set, config_setting_state)
from clacoto_tools.git_.git_ref import git_ref_branch, git_ref_default_branch
from clacoto_tools.tests_ import tests_seam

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
# The wrapper's CLI flag asking for the fast selection even when the setting is off.
TESTS_BUDGET_FAST_FLAG = '--fast'

# The setting keys the budget reads through the one settings store (env > setting > default).
TESTS_BUDGET_WORKERS_SETTING = 'tests.workers'
TESTS_BUDGET_MEMORY_SETTING = 'tests.memory_limit_mb'
TESTS_BUDGET_DIST_SETTING = 'tests.dist'
TESTS_BUDGET_FAST_SETTING = 'tests.fast'

# The per-repository memory need: `[tool.clacoto.tests] memory_mib = 4096` in pyproject.toml.
# The explicit owner setting (env or stored) still wins, the shared default stays 3072.
TESTS_BUDGET_MEMORY_REPO_TABLE = 'tool.clacoto.tests'
TESTS_BUDGET_MEMORY_REPO_KEY = 'memory_mib'
TESTS_BUDGET_MEMORY_REPO_KEYS = ('memory_mib', 'memory_limit_mb')
TESTS_BUDGET_MEMORY_ENV = 'CLACOTO_TESTS_MEMORY_LIMIT_MB'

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

# The LEGACY home of the cap: `slots.json`, kept beside the slot locks for one release after the
# settings store (config_/config_setting.py, key `tests.slots`) took over — the store reads it
# ONCE on first sight (the migration marker in the store remembers), and the setter keeps writing
# it as a compatibility MIRROR for released plugin copies that still read the old record; a new
# read asks the store only. The mirror and its writer (`_tests_budget_slots_mirror`) are REMOVED
# one release after the store lands. Precedence stays the law: the env `CLACOTO_TESTS_SLOTS` >
# the stored setting > the default 2; the setter bounds the value into 1..cores (the machine's
# cores, tighter than the row's 1..64) and one `tests.slots.set` event records the change.
TESTS_BUDGET_SLOTS_FILE = 'slots.json'

# The child-env marker of the slot wait (registered in config_env): the seconds a FULL run spent
# waiting in `tests_budget_acquire`; the isolation plugin reads it into the tests.run event.
TESTS_BUDGET_SLOT_WAIT_ENV = 'CLACOTO_TESTS_SLOT_WAIT'

# The child-env marker of a selected run (the registry entry lives in config_env, owner
# `tests_/tests_isolation.py`, which reads it into the tests.run event).
TESTS_BUDGET_FAST_ENV = 'CLACOTO_TESTS_FAST'

# The land quarantine: on a FULL run that carries land's trigger the plan appends this filter,
# so land's suite is the suite minus the `e2e`-marked tests (the marker is registered in
# `pyproject.toml`). A command that names its own `-m` never reaches it — the bare-suite check
# leaves such a command alone — so this filter never merges with a person's expression.
TESTS_BUDGET_E2E_ARGS = ['-m', 'not e2e']

# The trigger value `deploy_integrate` exports into its check steps for the integration run;
# the plan reads the env name from `tests_isolation`, the value is deploy_integrate's word.
TESTS_BUDGET_TRIGGER_INTEGRATE = 'integrate'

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


def tests_budget_plan(command, cwd='', env=None, full=False, fast=False) -> dict:
    """Decide what this command costs: the plan (kind, new command, lines, fast marker).

    Search: plan a sandbox test run, fast selection vs full suite decision, budget off switch.

    Pure with respect to the machine: no slot is taken and nothing is printed here — the caller
    (`tests_budget_execute`) prints the lines and holds the slot across the run. The order of
    checks is the escape hatch's: `CLACOTO_TESTS_BUDGET_OFF=1` first, then the sandbox marker (an
    inner run does not double-plan), then the shape of the command.

    Args:
        command: the argv to run (the wrapper's `--` tail, or pytest's own args re-built).
        cwd: the tree under test; empty — the process's current directory.
        env: the environment to read; empty — `os.environ`.
        full: the CLI `--full` flag (choosing the suite even when a selection exists).
        fast: the CLI `--fast` flag (choosing the selection even when the setting is off).

    Returns:
        dict: `{'kind', 'command', 'lines', 'fast', 'reason', 'memory'}` — `kind` is `plain`
        (untouched), `full` (the whole suite: slot and worker rewrite apply) or `selected`
        (paths appended); `lines` are the decision lines to print before the run; `fast` marks
        a selected run; `memory` is the resolved memory state (`mib`, `source`, `path`).
    """
    env = os.environ if env is None else env
    out = {'kind': TESTS_BUDGET_PLAIN, 'command': [str(one) for one in command],
           'lines': [], 'fast': False, 'reason': '', 'memory': None}
    if env.get(TESTS_BUDGET_OFF_ENV) == TESTS_BUDGET_ON_VALUE:
        return out
    if env.get(TESTS_SANDBOX_MARKER_ENV):
        return out                             # inside a sandbox: the outer run owns the budget
    span = tests_budget_pytest_span(command)
    if span < 0 or not tests_budget_bare_suite(command, span):
        return out
    out['memory'] = tests_budget_memory_state(cwd=cwd or os.getcwd(), env=env)
    memory_line = _tests_budget_memory_line(out['memory'])
    if full or env.get(TESTS_BUDGET_FULL_ENV) == TESTS_BUDGET_ON_VALUE:
        why = TESTS_BUDGET_FULL_FLAG if full else f'{TESTS_BUDGET_FULL_ENV}=1'
        out.update(kind=TESTS_BUDGET_FULL, reason=f'full suite chosen ({why})')
        out['lines'].append(f'{TESTS_BUDGET_MARK}: FULL — {out["reason"]}')
        _tests_budget_e2e_quarantine(out, env)
        out['lines'].append(memory_line)
        return out
    if not _tests_budget_fast_requested(env=env, fast=fast):
        out.update(kind=TESTS_BUDGET_FULL,
                   reason='whole suite chosen — the fast lane was not requested')
        out['lines'].append(f'{TESTS_BUDGET_MARK}: FULL — {out["reason"]}')
        _tests_budget_e2e_quarantine(out, env)
        out['lines'].append(memory_line)
        return out
    decision = _tests_budget_select(cwd or os.getcwd())
    if not decision:
        return out
    if decision.get('full'):
        reasons = [str(one) for one in decision.get('reasons') or []]
        out.update(kind=TESTS_BUDGET_FULL, reason='; '.join(reasons) or 'the selector forced it')
        out['lines'].append(f'{TESTS_BUDGET_MARK}: FULL ({len(reasons)} reason(s)) — '
                            + '; '.join(reasons))
        _tests_budget_e2e_quarantine(out, env)
        out['lines'].append(memory_line)
        return out
    tests = [str(one) for one in decision.get('tests') or []]
    if not tests:
        out.update(kind=TESTS_BUDGET_FULL,
                   reason='the selection found no affected test files — the suite runs as asked')
        out['lines'].append(f'{TESTS_BUDGET_MARK}: FULL — {out["reason"]}')
        _tests_budget_e2e_quarantine(out, env)
        out['lines'].append(memory_line)
        return out
    total = int(decision.get('test_files') or 0)
    changed_paths = [str(one) for one in decision.get('changed') or []]
    base = str(decision.get('base') or '')
    out.update(kind=TESTS_BUDGET_SELECTED, fast=True,
               command=[str(one) for one in command] + tests)
    changed_why = f'{len(changed_paths)} changed file(s)'
    if changed_paths:
        shown = ', '.join(changed_paths[:3])
        changed_why += f': {shown}' + ('…' if len(changed_paths) > 3 else '')
    out['lines'].append(
        f'{TESTS_BUDGET_MARK}: fast selection {len(tests)} of {total} test files selected vs '
        f'{base or "the working tree"} — {changed_why}; '
        f'run all with {TESTS_BUDGET_FULL_ENV}=1 (or {TESTS_BUDGET_FULL_FLAG}); '
        f'no full-suite slot taken')
    out['lines'].append(memory_line)
    return out


def tests_budget_execute(command, run, cwd='', env=None, full=False, fast=False, out=None) -> int:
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
        fast: the CLI `--fast` flag.
        out: the stream for the plan's lines; empty — stdout.

    Returns:
        int: the command's exit code.
    """
    env_map = dict(os.environ if env is None else env)
    plan = tests_budget_plan(command, cwd=cwd, env=env_map, full=full, fast=fast)
    stream = out if out is not None else sys.stdout
    for line in plan['lines']:
        print(line, file=stream, flush=True)
    child = dict(env_map)
    if plan['fast']:
        child[TESTS_BUDGET_FAST_ENV] = TESTS_BUDGET_ON_VALUE
    argv = plan['command']
    xdist_ok = True
    if tests_budget_pytest_span(argv) >= 0 and not tests_budget_xdist_available():
        xdist_ok = False
        argv = tests_budget_workers_strip(argv)
        print(f'{TESTS_BUDGET_MARK}: pytest-xdist is not installed — running serially '
              f'(no worker count)', file=stream, flush=True)
    slot = None
    if plan['kind'] == TESTS_BUDGET_FULL:
        slot = tests_budget_acquire(cwd=cwd, env=env_map, out=stream)
        active = max(1, int(slot.get('active') or 1)) if slot else 1
        width = tests_budget_workers(active, env=env_map)
        if xdist_ok:
            argv = tests_budget_workers_apply(argv, width, add=True)
            argv = tests_budget_dist_apply(argv, env=env_map)
        if slot:
            waited = float(slot.get('waited') or 0)
            if waited > 0:
                child[TESTS_BUDGET_SLOT_WAIT_ENV] = f'{waited:.1f}'
            workers_line = (f'-n ≤ {width} ({tests_budget_cores()} cores / {active} run(s))'
                            if xdist_ok else 'serial (pytest-xdist missing)')
            print(f'{TESTS_BUDGET_MARK}: full-suite slot {slot["index"]} of {slot["count"]} — '
                  f'{active} run(s) active, {workers_line}'
                  + (f', waited {waited:.0f} s for the slot' if waited > 0 else ''),
                  file=stream, flush=True)
    elif plan['kind'] == TESTS_BUDGET_SELECTED and xdist_ok:
        # A small targeted run stays serial: the plan adds no worker count to a selection, and
        # an explicit one is capped by the setting and the cores like any other ask.
        argv = tests_budget_workers_apply(argv, tests_budget_workers(1, env=env_map))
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


def tests_budget_slots_path(env=None) -> str:
    """The LEGACY setting file: `slots.json`, kept beside the slot locks for one release.

    Search: where the slots setting file lives, full-suite slots.json path, legacy slots file.

    The settings store (`tests.slots`) owns the cap now; this locator stays for the one-time
    import and for the one-release compatibility mirror the setter writes
    (`_tests_budget_slots_mirror`) — a released plugin copy still reads that record. The dir is
    the one `tests_budget_slot_dir` answers (env `CLACOTO_TESTS_SLOT_DIR` included), so a scratch
    dir redirects the locks and the legacy file together.
    """
    return os.path.join(tests_budget_slot_dir(env), TESTS_BUDGET_SLOTS_FILE)


def tests_budget_slots_state(env=None) -> dict:
    """The cap as it stands for this machine, and where it comes from.

    Search: effective full-suite slot cap and its source, slots env vs setting vs default.

    Returns:
        dict: `{'count', 'source', 'env_raw', 'stored', 'cores', 'dir', 'path'}` — `source` is
        `env` (CLACOTO_TESTS_SLOTS shadows everything), `setting` (the stored setting) or
        `default`; `env_raw`/`stored` are the raw values or None, `cores` bounds what the setter
        may store, `path` names the settings store file the cap lives in now.
    """
    env = os.environ if env is None else env
    row = _tests_budget_slots_row(env)
    cores = tests_budget_cores()
    stored = row['stored']
    stored = min(max(1, stored), max(1, cores)) \
        if isinstance(stored, int) and stored >= 1 else None
    try:
        env_raw = int(str(row['env_raw']).strip())            # the old shape: a number, else raw
    except (TypeError, ValueError):
        env_raw = row['env_raw']                              # present but not a number, or None
    home = {'cores': cores, 'dir': tests_budget_slot_dir(env), 'path': str(config_setting_path()),
            'stored': stored, 'env_raw': env_raw}
    if isinstance(env_raw, int) and env_raw >= 1:
        return {'count': env_raw, 'source': 'env', **home}
    if stored:
        return {'count': stored, 'source': 'setting', **home}
    return {'count': max(1, TESTS_BUDGET_SLOTS), 'source': 'default', **home}


def tests_budget_slots_set(n, who: str = '', journal_path: str = '', env=None) -> dict:
    """Persist the machine-wide cap on concurrent FULL-suite runs; the answer names what happened.

    Search: set the full-suite slots number, persist slots cap, tests.slots.set journal event slots.

    The cap lands in the settings store (key `tests.slots`, `config_/config_setting.py`): the
    bounds there are 1..64, the machine's cores bound it tighter (1..cores — a value outside is
    clamped, the answer says so), and one `tests.slots.set` event (`old`→`new`, `who` =
    dashboard/cli) records the move through the tests seam — the store write is atomic and
    locked, a journal that cannot be written never cancels the setting. The env
    `CLACOTO_TESTS_SLOTS` keeps precedence: a stored setting under an env override lands but
    stays shadowed — the answer names it (`shadowed`) so the caller (the Tests page) can say so
    honestly.

    While the store is the only place a read asks (`tests_budget_slots_state`), the setter also
    writes the LEGACY `slots.json` mirror (`_tests_budget_slots_mirror`, `{slots, set_ts, who}`
    beside the slot locks): released plugin copies still read that record in their own dependent
    tests, so the mirror stays for ONE RELEASE and is removed together with its writer then. The
    mirror is written best-effort after the store landed — a legacy write that fails never
    reports the stored change as lost.

    Args:
        n: the requested number of slots (an int or its string spelling).
        who: who asked — `dashboard` / `cli`; empty — `cli` (the module's own entrance).
        journal_path: the journal file for the event; empty — the default layout.
        env: the environment to read the override from; empty — `os.environ`.

    Returns:
        dict: `{ok, message, path, old, new, stored, who, shadowed}` — `old`/`new` are the
        EFFECTIVE caps before and after, `path` names the settings store file; a non-number
        answers `{ok: False, message}` without touching anything.
    """
    env = os.environ if env is None else env
    before = tests_budget_slots_state(env)
    who = str(who or 'cli')
    try:
        asked = int(str(n).strip())
    except (TypeError, ValueError):
        return {'ok': False, 'path': before['path'], 'old': before['count'],
                'new': before['count'], 'who': who, 'shadowed': before['source'] == 'env',
                'message': f'not a number of slots: {n!r}'}
    value = min(max(1, asked), max(1, before['cores']))       # the machine bounds the row
    answer = config_setting_set({'tests.slots': value}, who=who, env=env)
    if not answer['ok']:
        return {'ok': False, 'path': before['path'], 'old': before['count'],
                'new': before['count'], 'who': who, 'shadowed': before['source'] == 'env',
                'message': str(answer['errors'].get('tests.slots')
                               or 'the settings store refused the change')}
    config_setting_legacy_import('tests.slots', None)   # the store owns the cap now: the marker
    # stands, so the legacy mirror below is never imported back after a reset
    os.makedirs(tests_budget_slot_dir(env), mode=0o700, exist_ok=True)  # the cap file lived beside
    # the slot locks — setting the cap keeps the pool directory standing, as the setter always did
    _tests_budget_slots_mirror(env, value, who)        # ONE-RELEASE legacy mirror for old readers
    after = tests_budget_slots_state(env)
    if answer['changed']:                                   # one event per real change
        _tests_budget_slots_journal(before, after, value, asked, who, journal_path)
    note = '' if value == asked else f' (clamped to {value}: the bounds are 1..{before["cores"]} cores)'
    if after['source'] == 'env':
        note += (f' — CLACOTO_TESTS_SLOTS={after["env_raw"]} still outranks the stored setting'
                 ' and is in force until it is cleared')
    return {'ok': True, 'path': after['path'], 'old': before['count'], 'new': after['count'],
            'stored': value, 'who': who, 'shadowed': after['source'] == 'env',
            'message': f'the machine-wide full-suite slot cap is stored as {value}{note}'}


def tests_budget_slot_count(env=None) -> int:
    """How many full-suite runs a machine allows at once: env > the stored setting > default.

    Search: how many full suite runs at once, slot cap override from the environment,
    persisted slots setting precedence.
    """
    env = os.environ if env is None else env
    return tests_budget_slots_state(env)['count']


def tests_budget_holders(env=None, now=None) -> list:
    """The live slot holders: `[{'index', 'record', 'age'}]`, oldest first; dead owners skipped.

    Search: who holds the full-suite slots, list the running suite owners.

    The walk covers every `full-*.json` in the slot dir — not only the current pool — so a holder
    left over from a bigger cap (the cap was lowered while its run was live) still shows up.
    """
    env = os.environ if env is None else env
    now = float(now if now is not None else time.time())
    folder = tests_budget_slot_dir(env)
    paths = {idx: path for idx, path in _tests_budget_slot_paths(
        folder, tests_budget_slot_count(env))}
    try:
        for spot in Path(folder).glob('full-*.json'):
            m = re.fullmatch(r'full-(\d+)\.json', spot.name)
            if m:
                paths.setdefault(int(m.group(1)), spot)
    except OSError:
        pass                                   # no dir yet: nothing is held
    out = []
    for idx, path in sorted(paths.items()):
        rec = _tests_budget_slot_read(path, now)
        if rec is not None:
            out.append({'index': idx, 'record': rec, 'age': now - float(rec.get('started') or 0)})
    return sorted(out, key=lambda one: one['age'], reverse=True)


def tests_budget_acquire(cwd='', env=None, out=None, sleep=None, deadline=None) -> dict:
    """Take one full-suite slot, waiting (and saying so) when every slot is held; None on trouble.

    Search: acquire a full-suite slot lock, wait for a free suite slot and say for whom.

    `O_CREAT|O_EXCL` per slot file, the record inside naming the owner (pid, repo, cwd, branch,
    start, why). A fresh lock owned by another is left alone; a dead pid's or one older than the
    stale window is dropped and retaken — the run that left it is gone. When every slot stands
    held, the wait is announced once with its holders and repeated on the announcement period,
    then the poll resumes. `deadline` bounds the wait for tests; None means "until a slot frees".

    Args:
        cwd: the tree whose run takes the slot (names the holder).
        env: the environment carrying the dir/count overrides; empty — `os.environ`.
        out: the stream the wait lines print to.
        sleep: a `time.sleep` replacement (tests stand in their own clock).
        deadline: seconds to wait before answering None; None — wait forever.

    Returns:
        dict or None: `{'path', 'index', 'count', 'active', 'waited'}` for the held slot — `waited`
        is the seconds spent in the loop — or None when the wait ended on the deadline or the slot
        dir is unwritable (the caller then runs unscheduled — the cap never holds a machine
        hostage).
    """
    env = os.environ if env is None else env
    out = out if out is not None else sys.stderr
    nap = sleep if sleep is not None else time.sleep
    folder = tests_budget_slot_dir(env)
    count = tests_budget_slot_count(env)
    label = Path(str(cwd or os.getcwd())).name or 'repo'
    branch = _tests_budget_branch(cwd or os.getcwd())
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
                           'branch': branch, 'started': now}, handle)
            return {'path': str(path), 'index': idx, 'count': count, 'active': len(holders) + 1,
                    'waited': round(time.monotonic() - started, 1)}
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


def tests_budget_workers_setting(env=None, cwd='') -> int:
    """The workers of one test run (env > setting > repo > default), at least one.

    Search: workers of one full test run setting, tests.workers read, pyproject workers.

    A repository with a heavy suite names its own number in `pyproject.toml` under
    `[tool.clacoto.tests]` (`workers`). It is read only when `cwd` is given and is never more
    than a third of the processors: the same declaration serves a small machine.
    """
    env_map = os.environ if env is None else env
    row = config_setting_state(env=env_map)['rows'].get(TESTS_BUDGET_WORKERS_SETTING) or {}
    if cwd and row.get('source') not in ('env', 'setting'):
        repo = _tests_budget_repo_number(cwd, ('workers',), 1, 256)
        if repo is not None:
            return min(repo['value'], max(1, tests_budget_cores() // 3))
    return max(1, int(config_setting_get(TESTS_BUDGET_WORKERS_SETTING, env=env)))


def tests_budget_memory_state(cwd='', env=None) -> dict:
    """The full-run memory limit and where it came from: env, setting, repo or default.

    Search: memory limit source, per-repository test memory, tests.memory_limit_mb precedence.

    A repository states its own need in `pyproject.toml` under `[tool.clacoto.tests]`
    (`memory_mib`); an explicit owner value — the env override or a stored setting — still wins
    over it. The shared default stays 3072 MiB.

    Returns:
        dict: `{'mib', 'source', 'path'}` — `source` is `env`, `setting`, `repo` or `default`;
        `path` names the pyproject.toml when the repository's value won, else empty.
    """
    env_map = os.environ if env is None else env
    row = config_setting_state(env=env_map)['rows'].get(TESTS_BUDGET_MEMORY_SETTING)
    if row is not None and row.get('source') in ('env', 'setting'):
        return {'mib': max(1, int(row['value'])), 'source': row['source'], 'path': ''}
    repo = _tests_budget_repo_number(cwd, TESTS_BUDGET_MEMORY_REPO_KEYS, 256, 65536)
    if repo is not None:
        return {'mib': repo['value'], 'source': 'repo', 'path': str(repo['path'])}
    value = row['value'] if row is not None else config_setting_get(
        TESTS_BUDGET_MEMORY_SETTING, env=env_map)
    return {'mib': max(1, int(value)), 'source': 'default', 'path': ''}


def tests_budget_memory_mib(env=None, cwd='') -> int:
    """The effective full-run memory limit in MiB (env > setting > repo > default).

    Search: memory limit of one full test run setting, tests.memory_limit_mb read.
    """
    return tests_budget_memory_state(cwd=cwd, env=env)['mib']


def tests_budget_dist_mode(env=None) -> str:
    """The persisted `tests.dist` xdist mode (env > setting > default).

    Search: full-run xdist dist mode setting, tests.dist read.
    """
    return str(config_setting_get(TESTS_BUDGET_DIST_SETTING, env=env))


def tests_budget_xdist_available() -> bool:
    """Whether pytest-xdist is importable in this interpreter.

    Search: pytest-xdist present check, xdist missing fall back serial.
    """
    try:
        return importlib.util.find_spec('xdist') is not None
    except (ImportError, ValueError):
        return False


def tests_budget_workers(active: int, env=None) -> int:
    """The xdist width for a full run: the setting, bounded by cores over active runs.

    Search: derive pytest xdist workers from free cores and running slots, tests.workers cap.

    Args:
        active: how many FULL-suite runs hold a slot right now (this one included).
        env: the environment to read the env override from; None — `os.environ`.

    Returns:
        int: workers for one run, never above the setting and never above its share of cores.
    """
    capacity = max(1, tests_budget_cores() // max(1, int(active or 1)))
    return max(1, min(tests_budget_workers_setting(env), capacity))


def tests_budget_dist_apply(command, env=None) -> list:
    """Name the configured dist mode on a full run that does not name a dist of its own.

    Search: full-suite xdist dist mode, worksteal for whole-suite runs, tests.dist setting.

    A command that names its own `--dist` keeps it — the repository's own choice stands. The
    naming stands only when a worker count is asked: a serial full run has no workers to
    distribute, and a bare pytest without xdist would not know the flag at all.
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
    argv.insert(span + 2, tests_budget_dist_mode(env))
    return argv


def tests_budget_workers_apply(command, workers: int, add: bool = False) -> list:
    """Cap the pytest span's `-n`/`--numprocesses` to `workers`; optionally name one.

    Search: rewrite xdist -n value in argv, numprocesses attached or separate form, cap auto,
    add the configured worker count to a run that names none.

    A smaller asked number stands; a bigger one falls to `workers`. With `add`, a run without a
    worker count gets `-n <workers>` (the setting's value is the default of a full run); without
    it, a run that names none stays serial. An `auto`-like request takes `workers`. All four
    spellings (`-n N`, `-nN`, `--numprocesses N`, `--numprocesses=auto`) fold in; only the
    first occurrence is the worker count.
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
    if add:
        argv.insert(span + 1, '-n')
        argv.insert(span + 2, str(max(1, int(workers))))
    return argv


def tests_budget_workers_strip(command) -> list:
    """Drop the xdist worker flags from a pytest argv so a missing xdist runs serially.

    Search: remove -n and --dist when pytest-xdist is missing, serial fallback argv.

    The worker value forms (`-n N`, `-nN`, `--numprocesses N`, `--numprocesses=N`) and the dist
    forms (`--dist MODE`, `--dist=MODE`) are removed together; a non-pytest command is returned
    as it stands.
    """
    argv = [str(one) for one in command]
    span = tests_budget_pytest_span(argv)
    if span < 0:
        return argv
    out = argv[:span + 1]
    i = span + 1
    while i < len(argv):
        tok = argv[i]
        if tok in ('-n', '--numprocesses', '--dist'):
            i += 2
            continue
        if ((tok.startswith('-n') and len(tok) > 2 and not tok.startswith('--'))
                or tok.startswith('--numprocesses=') or tok.startswith('--dist=')):
            i += 1
            continue
        out.append(tok)
        i += 1
    return out


def tests_budget_memory_cap_mib(proc='/proc/self/cgroup', base='/sys/fs/cgroup') -> float:
    """The memory ceiling this process already runs under, MiB; 0 — no ceiling.

    Search: current cgroup memory limit, already inside a systemd memory scope.

    Reads this process's own cgroup2 `memory.max`; an unrestricted cgroup, a foreign hierarchy or
    a denied read answers 0 (no cap known). A cap already in force means the launch that started
    us owns the memory limit, so the test mechanism does not wrap a second scope around it.
    """
    try:
        rel = ''
        with open(proc, encoding='utf-8') as handle:
            for line in handle:
                parts = line.rstrip('\n').split(':', 2)
                if len(parts) == 3 and parts[0] == '0' and parts[2].startswith('/'):
                    rel = parts[2]
        if not rel:
            return 0.0
        raw = (Path(base) / rel.lstrip('/') / 'memory.max').read_text(encoding='utf-8').strip()
    except (OSError, ValueError):
        return 0.0
    if raw in ('', 'max'):
        return 0.0
    try:
        return round(int(raw) / 1048576.0, 1)
    except ValueError:
        return 0.0


def tests_budget_memory_argv(command, env=None, cwd='', unit='') -> list:
    """Run a pytest argv under the configured memory scope unless one is already in force.

    Search: apply tests.memory_limit_mb to a test run, systemd-run MemoryMax wrapper.

    The command's own `MemoryMax=` wins; a process already inside a memory-limited cgroup does
    not get a second scope; no `systemd-run`, no user bus or a non-pytest command — the argv is
    returned unchanged. The scope names the resolved MiB value (env > setting > repository
    pyproject > default) and forbids swap, the shape the layer's test command carried as a
    literal before the settings took it over. A `unit` names the scope (`--unit`), so the caller
    can ask systemd for its `Result` and `MemoryPeak` after the run.
    """
    argv = [str(one) for one in command]
    if tests_budget_pytest_span(argv) < 0:
        return argv
    if any('MemoryMax=' in tok for tok in argv):
        return argv
    if tests_budget_memory_cap_mib() > 0:
        return argv
    env_map = os.environ if env is None else env
    if not shutil.which('systemd-run', path=env_map.get('PATH')):
        return argv
    if not (env_map.get('DBUS_SESSION_BUS_ADDRESS')
            or Path(f'/run/user/{os.getuid()}/bus').exists()):
        return argv
    mib = tests_budget_memory_state(cwd=cwd, env=env_map)['mib']
    prefix = ['systemd-run', '--user', '--scope']
    if unit:
        prefix.append(f'--unit={unit}')
    return [*prefix, '-q', '-p', f'MemoryMax={mib}M',
            '-p', 'MemorySwapMax=0', *argv]


def tests_budget_summary(env=None) -> str:
    """One line answering 'what does the machine allow, where from, and who stands in it' (the CLI body).

    Search: show full-suite slot holders, tests budget status line, slots cap source.
    """
    env = os.environ if env is None else env
    state = tests_budget_slots_state(env)
    holders = tests_budget_holders(env)
    pool = (f'{state["count"]} slot(s) at {state["dir"]} '
            f'(from {state["source"]}; bounds 1..{state["cores"]} cores)')
    if not holders:
        return f'{TESTS_BUDGET_MARK}: the machine is quiet — {pool}'
    return f'{TESTS_BUDGET_MARK}: {pool} — ' + _tests_budget_holders_line(
        [(one['index'], one['record']) for one in holders])


def _tests_budget_fast_requested(env: dict, fast: bool = False) -> bool:
    """Whether this run asked for the fast lane: the flag, the env or the tests.fast setting."""
    if bool(fast) or env.get(TESTS_BUDGET_FAST_ENV) == TESTS_BUDGET_ON_VALUE:
        return True
    return bool(config_setting_get(TESTS_BUDGET_FAST_SETTING, env=env))


def _tests_budget_repo_number(cwd, keys, low: int, high: int):
    """A whole number the repository declares about its tests: `{'value', 'path'}` or None.

    Reads the nearest `pyproject.toml` that carries `[tool.clacoto.tests]` with one of `keys`; a
    malformed or out-of-range value is ignored so a typo never breaks a test run.
    """
    start = Path(cwd or os.getcwd()).resolve()
    if start.is_file():
        start = start.parent
    for root in (start, *start.parents):
        manifest = root / 'pyproject.toml'
        if not manifest.is_file():
            continue
        try:
            text = manifest.read_text(encoding='utf-8')
        except OSError:
            continue
        if '[tool.clacoto.tests]' not in text:
            continue
        try:
            import tomllib                       # noqa: PLC0415 — stdlib from 3.11
            table = tomllib.loads(text).get('tool', {}).get('clacoto', {}).get('tests', {})
        except (ImportError, ValueError, AttributeError):
            continue
        if not isinstance(table, dict):
            continue
        for key in keys:
            value = table.get(key)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, int):
                break
            if low <= value <= high:
                return {'value': value, 'path': manifest}
            break
    return None


def _tests_budget_memory_line(state: dict) -> str:
    """One dry-plan line: the memory cap and the source that won."""
    source = state.get('source')
    if source == 'env':
        why = f'env {TESTS_BUDGET_MEMORY_ENV}'
    elif source == 'setting':
        why = f'setting {TESTS_BUDGET_MEMORY_SETTING}'
    elif source == 'repo':
        why = f'repository pyproject.toml [{TESTS_BUDGET_MEMORY_REPO_TABLE}]'
    else:
        why = 'default'
    return f'{TESTS_BUDGET_MARK}: memory cap {state.get("mib")} MiB ({why})'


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


def _tests_budget_branch(cwd) -> str:
    """The checkout's current branch for a slot record — what card runs hold the pool; '' on trouble.

    Search: branch of the repo holding a suite slot, slot record card name.

    A detached HEAD, no git or a git that will not answer leaves the field empty: the record still
    names the repo and the cwd, which is the worktree the DSH card lives in. Failure-soft: the
    branch is a label on the lock, never a reason to skip taking it.
    """
    try:
        return git_ref_branch(str(cwd or os.getcwd())) or ''
    except (RuntimeError, OSError):
        return ''


def _tests_budget_slots_migrate(env=None) -> None:
    """Bring the old `slots.json` cap into the settings store — the §5 migration, once.

    Search: slots.json migration into the settings store, one-time import of the slots cap.

    The store's marker says whether the file was already consulted; a missing file marks nothing
    (a rolled-back build may leave a fresh one — the next read tries again), a junk file marks
    without landing. A machine that already set the cap online keeps its answer.
    """
    env = os.environ if env is None else env
    if config_setting_migrated('tests.slots'):
        return
    path = Path(tests_budget_slots_path(env))
    if not path.exists():
        return
    try:
        got = int(json.loads(path.read_text(encoding='utf-8')).get('slots'))
    except (OSError, ValueError, TypeError, AttributeError):
        got = None
    config_setting_legacy_import('tests.slots', max(1, got) if got else None)


def _tests_budget_slots_row(env=None) -> dict:
    """The store row of the cap, with the one-time import of the legacy file behind it.

    Search: slots cap settings store row, tests.slots row state.
    """
    env = os.environ if env is None else env
    _tests_budget_slots_migrate(env)
    return config_setting_state(('tests.slots',), env=env)['rows']['tests.slots']


def _tests_budget_slots_stored(env=None):
    """The stored cap as an int; None when nothing is stored or the stored value is unusable.

    Search: read the stored slots setting, settings store tests.slots stored value.

    A value outside 1..cores (a bigger cap stored when the machine had more cores) is clamped,
    not dropped — the setting says what the owner asked for; the cores bound says what today's
    machine can honour.
    """
    env = os.environ if env is None else env
    got = _tests_budget_slots_row(env)['stored']
    if not isinstance(got, int) or got < 1:
        return None
    return min(got, max(1, tests_budget_cores()))


def _tests_budget_slots_mirror(env, value, who) -> None:
    """Write the LEGACY `slots.json` mirror beside the slot locks — ONE RELEASE, for old readers.

    Search: legacy slots.json mirror write, slots cap file for old plugin copies, compatibility
    mirror of the stored cap.

    The settings store (`tests.slots`, `config_/config_setting.py`) owns the cap and is the only
    place a read asks; this mirror keeps the record shape released dashboard plugin copies still
    read in their own dependent tests (`{'slots', 'set_ts', 'who'}`, atomic, 0600, in a 0700
    dir). REMOVAL: delete this helper and its call in `tests_budget_slots_set` one release after
    the store lands — nothing in the base reads the file back (the store's migration marker
    stands, so a reset keeps the default). Best-effort: the store already holds the cap, a
    mirror that cannot be written is history, not a failed setting.
    """
    from clacoto_tools.file_.file_write_atomic import file_write_atomic  # noqa: PLC0415 — the shared writer
    path = tests_budget_slots_path(env)
    raw = {'slots': value, 'set_ts': round(time.time(), 3), 'who': who}
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        file_write_atomic(path, json.dumps(raw) + '\n', mode=0o600)
        os.chmod(path, 0o600)
    except OSError:
        pass                            # history, not a check — the store already holds the cap


def _tests_budget_slots_journal(before, after, value, asked, who, journal_path) -> None:
    """One `tests.slots.set` event for a stored cap: old→new effective, requested, who.

    Search: tests.slots.set journal event slots, journal slot cap change old new who.

    The write goes through the seam (rule 8 — the universal side names no core module): the core
    subscriber journals it, honoring the off switch, the pytest guard and the live target. The
    kind is the slots doorway's own legacy `tests.slots.set` (the store's settings facade writes
    `setting.set`; the journal merges both kinds in the change log) — kept for ONE RELEASE so
    released dashboard plugin copies see the event they assert in their dependent suite. The
    payload keeps the slots fields (requested, stored, source, env_raw, shadowed). A missing
    subscriber or a journal that cannot be written never cancels the setting. `journal_path`,
    when given, is the explicit target (tests).
    """
    try:
        tests_seam.tests_seam_emit('tests.slots.set',
                                   {'repo': 'clacoto', 'old': before['count'],
                                    'new': after['count'], 'requested': asked,
                                    'stored': value, 'who': who, 'source': after['source'],
                                    'env_raw': after['env_raw'],
                                    'shadowed': after['source'] == 'env'},
                                   {'home': str(Path.home()), 'cwd': os.getcwd(),
                                    'journal': str(journal_path or '')})
    except Exception:                               # noqa: BLE001 — history, not a check
        pass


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


def _tests_budget_e2e_quarantine(out: dict, env: dict) -> None:
    """Land's FULL plan learns to skip the `e2e` tests; every other plan is untouched.

    Search: land deselects e2e tests, where the -m not e2e comes from, e2e quarantine.

    The check is the trigger `deploy_integrate` exports into its check steps, so the same
    `--full` run means two things: land's is the suite minus the end-to-end ones (real
    packaging, the live smoke, real git subprocesses — minutes of CPU the `smoke` step and
    the full runs outside land already pay), any other — a card's, a person's, the nightly —
    is the whole suite, e2e included. The one documented way to run everything stays the
    suite outside land; nothing extra to remember. A command with its own `-m` never comes
    here — the bare-suite check left it plain — so this filter never merges with a person's.
    """
    from clacoto_tools.tests_.tests_isolation import TESTS_RUN_TRIGGER_ENV  # noqa: PLC0415 — late: isolation loads the sandbox that loads this module
    if out['kind'] != TESTS_BUDGET_FULL:
        return
    if env.get(TESTS_RUN_TRIGGER_ENV) != TESTS_BUDGET_TRIGGER_INTEGRATE:
        return
    out['command'] = out['command'] + TESTS_BUDGET_E2E_ARGS
    out['lines'].append(f'{TESTS_BUDGET_MARK}: land run — `-m "{TESTS_BUDGET_E2E_ARGS[1]}"` '
                        'added, the e2e-marked tests are deselected '
                        '(full runs outside land keep them)')


def _main(argv=None) -> int:
    """CLI: who holds the full-suite slots now; `slots [N]` reads or sets the machine cap.

    Search: tests budget cli, cct tests_.tests_budget slots command, show or set slot cap.
    """
    ap = argparse.ArgumentParser(
        prog='tests_budget',
        description='The test-run budget: show which full-suite slots of this machine are held, '
                    'read or set the machine-wide cap (1..cores, stored next to the slot locks).')
    ap.add_argument('command', nargs='?', default='status', choices=('status', 'slots'),
                    help='status (default): the holders line; slots: the cap and where it comes '
                         'from; slots N: persist the cap (CLACOTO_TESTS_SLOTS keeps precedence)')
    ap.add_argument('value', nargs='?', default='',
                    help='the number of slots to store (with `slots`)')
    ns = ap.parse_args(argv)
    if ns.command == 'slots' and str(ns.value or '') != '':
        answer = tests_budget_slots_set(ns.value, who='cli')
        print(f'{TESTS_BUDGET_MARK}: {answer["message"]}')
        print(tests_budget_summary())
        return 0 if answer['ok'] else 1
    print(tests_budget_summary())
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
