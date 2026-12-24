"""Tests for tests_budget: the pytest span, the bare-suite shape, the plan, the slot pool, the -n rewrite.

Everything lands in `tmp_path`: the slot pool is a temp dir via `CLACOTO_TESTS_SLOT_DIR` (never
the real run dir), waits are driven with a standing-in sleeper and a deadline, and the seam
answer is monkey-patched — the selector itself belongs to `code_deps_tests_test`.
"""
import io
import json
import os
import time
from pathlib import Path

import pytest

import clacoto_tools.tests_.tests_budget as tb

# The profile-shape command of the clacoto layer: the thing cards run bare.
FULL_CMD = ['python', '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '-n', '6']


@pytest.fixture(autouse=True)
def _own_budget(monkeypatch):
    """The marks and limits of the run that carries these tests are not theirs."""
    for name in [one for one in os.environ if one.startswith('CLACOTO_TESTS_')
                 and not one.startswith('CLACOTO_TESTS_SANDBOX')]:
        monkeypatch.delenv(name)


# ————— the pytest span and the bare-suite shape —————

def test_pytest_span_finds_the_invocation_behind_launchers():
    """The span is the pytest command word: bare, after an interpreter's -m, after systemd-run."""
    assert tb.tests_budget_pytest_span(['pytest', '-q']) == 0
    assert tb.tests_budget_pytest_span(FULL_CMD) == 2
    cmd = ['systemd-run', '--user', '--scope', '-q', '-p', 'MemoryMax=2G', '-p',
           'MemorySwapMax=0', '/venv/bin/python', '-m', 'pytest', '-q']
    assert tb.tests_budget_pytest_span(cmd) == 10


def test_pytest_span_is_not_a_value_or_a_shell_string():
    """A plugin value (`-p pytest-cov`) and a `bash -c` string are not the pytest invocation."""
    assert tb.tests_budget_pytest_span(['python', '-m', 'pytest', '-p', 'pytest-cov']) == 2
    assert tb.tests_budget_pytest_span(['bash', '-c', 'pytest -q']) == -1
    assert tb.tests_budget_pytest_span(['node', 'scripts/run-tests.mjs']) == -1
    assert tb.tests_budget_pytest_span(['echo', 'pytest']) == -1   # `pytest` after a non-flag word


def test_bare_suite_only_when_no_paths_and_no_filters():
    """Flags and their values are the profile's shape; a path, a `-k`, a dangling option are not."""
    assert tb.tests_budget_bare_suite(FULL_CMD, 2) is True
    assert tb.tests_budget_bare_suite(['python', '-m', 'pytest', '--tb=short', '-x'], 2) is True
    assert tb.tests_budget_bare_suite(['python', '-m', 'pytest', '-q', 'src'], 2) is False
    assert tb.tests_budget_bare_suite(['python', '-m', 'pytest', '-q', 'a_test.py::test_x'], 2) is False
    assert tb.tests_budget_bare_suite(['python', '-m', 'pytest', '-q', '-k', 'budget'], 2) is False
    assert tb.tests_budget_bare_suite(['python', '-m', 'pytest', '-q', '-m', 'not slow'], 2) is False
    assert tb.tests_budget_bare_suite(['python', '-m', 'pytest', '-q', '--lf'], 2) is False
    assert tb.tests_budget_bare_suite(['python', '-m', 'pytest', '-q', '-n'], 2) is False


# ————— the dist rewrite —————

def test_dist_apply_names_worksteal_when_workers_are_asked():
    """A FULL run with a worker count and no dist gets `--dist worksteal` right after the
    pytest word: files hand over to workers as they free up instead of pinning each file to
    one. Attached (`-n8`) spellings count as a worker count too."""
    assert tb.tests_budget_dist_apply(FULL_CMD) == \
        ['python', '-m', 'pytest', '--dist', 'worksteal', '-q', '-p',
         'no:cacheprovider', '-n', '6']
    assert tb.tests_budget_dist_apply(['python', '-m', 'pytest', '-n8', '-q']) == \
        ['python', '-m', 'pytest', '--dist', 'worksteal', '-n8', '-q']


def test_dist_apply_leaves_a_serial_full_run_alone():
    """A FULL run that asks no workers stays serial: no workers to distribute, and a bare
    pytest without xdist would not know the flag at all."""
    assert tb.tests_budget_dist_apply(['python', '-m', 'pytest', '-q']) == \
        ['python', '-m', 'pytest', '-q']


def test_dist_apply_keeps_an_own_dist():
    """A command that names its own dist — both spellings — keeps its say."""
    assert tb.tests_budget_dist_apply(['python', '-m', 'pytest', '-n', '4', '--dist',
                                       'loadgroup', '-q']) == \
        ['python', '-m', 'pytest', '-n', '4', '--dist', 'loadgroup', '-q']
    assert tb.tests_budget_dist_apply(['python', '-m', 'pytest', '-n', 'auto',
                                       '--dist=loadscope']) == \
        ['python', '-m', 'pytest', '-n', 'auto', '--dist=loadscope']


def test_dist_apply_leaves_a_non_pytest_command_alone():
    """No pytest word: nothing to rewrite."""
    cmd = ['make', 'check']
    assert tb.tests_budget_dist_apply(cmd) == cmd


def test_dist_apply_is_idempotent():
    """Applying it twice adds the dist once — `--dist` is a value flag the bare shape keeps."""
    once = tb.tests_budget_dist_apply(FULL_CMD)
    assert tb.tests_budget_dist_apply(once) == once


# ————— the plan —————

def test_plan_passes_untouched_runs_through(monkeypatch):
    """Non-pytest, an explicit path, a filter and the budget-off switch all answer `plain`."""
    monkeypatch.delenv(tb.TESTS_BUDGET_OFF_ENV, raising=False)
    monkeypatch.delenv(tb.TESTS_BUDGET_FULL_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)

    def boom(*args, **kwargs):
        raise AssertionError('the plan must not consult the seam for these commands')

    monkeypatch.setattr(tb, '_tests_budget_select', boom)
    assert tb.tests_budget_plan(['make', 'check'])['kind'] == tb.TESTS_BUDGET_PLAIN
    assert tb.tests_budget_plan(['python', '-m', 'pytest', '-q', 'src/x_test.py'])['kind'] \
        == tb.TESTS_BUDGET_PLAIN
    assert tb.tests_budget_plan(['python', '-m', 'pytest', '-q', '-k', 'x'])['kind'] \
        == tb.TESTS_BUDGET_PLAIN
    monkeypatch.setenv(tb.TESTS_BUDGET_OFF_ENV, '1')
    assert tb.tests_budget_plan(FULL_CMD)['kind'] == tb.TESTS_BUDGET_PLAIN


def test_plan_inside_a_sandbox_does_not_double_plan(monkeypatch):
    """The marker set: the inner run is the outer run's — the budget belongs to the outer side."""
    monkeypatch.setenv('CLACOTO_TESTS_SANDBOX', 'bwrap')

    def boom(*args, **kwargs):
        raise AssertionError('a sandboxed child must not re-plan its budget')

    monkeypatch.setattr(tb, '_tests_budget_select', boom)
    assert tb.tests_budget_plan(FULL_CMD)['kind'] == tb.TESTS_BUDGET_PLAIN


def test_plan_selected_appends_the_paths_and_reports_the_counts(monkeypatch):
    """A selection answer: the paths land on the command, the line says `N of M test files`."""
    monkeypatch.delenv(tb.TESTS_BUDGET_FULL_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.setattr(tb, '_tests_budget_select',
                        lambda cwd: _dec(tests=['a_test.py', 'dir/b_test.py']))

    plan = tb.tests_budget_plan(FULL_CMD, cwd='/repo', fast=True)

    assert plan['kind'] == tb.TESTS_BUDGET_SELECTED and plan['fast'] is True
    assert plan['command'] == FULL_CMD + ['a_test.py', 'dir/b_test.py']
    line = plan['lines'][0]
    assert 'fast selection 2 of 40 test files selected vs master' in line
    assert 'run all with CLACOTO_TESTS_FULL=1' in line
    assert 'changed file(s)' in line and 'no full-suite slot taken' in line


def test_plan_full_decision_carries_the_reasons_and_takes_the_suite(monkeypatch):
    """The selector's FULL: the command is kept whole, the reasons are on the line."""
    monkeypatch.delenv(tb.TESTS_BUDGET_FULL_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_TRIGGER', raising=False)
    monkeypatch.setattr(tb, '_tests_budget_select', lambda cwd: _dec(
        full=True, reasons=['conftest.py: conftest fixtures apply to the whole suite']))

    plan = tb.tests_budget_plan(FULL_CMD, cwd='/repo', fast=True)

    assert plan['kind'] == tb.TESTS_BUDGET_FULL and plan['command'] == FULL_CMD
    assert 'FULL' in plan['lines'][0] and 'conftest fixtures' in plan['lines'][0]


def test_plan_empty_selection_still_runs_the_suite(monkeypatch):
    """No affected tests: a bare suite command is a request for the whole suite, not for nothing."""
    monkeypatch.delenv(tb.TESTS_BUDGET_FULL_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_TRIGGER', raising=False)
    monkeypatch.setattr(tb, '_tests_budget_select', lambda cwd: _dec())

    plan = tb.tests_budget_plan(FULL_CMD, cwd='/repo', fast=True)

    assert plan['kind'] == tb.TESTS_BUDGET_FULL
    assert 'no affected test files' in plan['lines'][0]


def test_plan_chosen_full_skips_the_selector(monkeypatch):
    """`--full` (the flag or the env): the suite is chosen, the seam is never asked."""
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_TRIGGER', raising=False)

    def boom(*args, **kwargs):
        raise AssertionError('a chosen full run has nothing to select')

    monkeypatch.setattr(tb, '_tests_budget_select', boom)
    monkeypatch.delenv(tb.TESTS_BUDGET_FULL_ENV, raising=False)
    assert tb.tests_budget_plan(FULL_CMD, full=True)['kind'] == tb.TESTS_BUDGET_FULL
    monkeypatch.setenv(tb.TESTS_BUDGET_FULL_ENV, '1')
    plan = tb.tests_budget_plan(FULL_CMD)
    assert plan['kind'] == tb.TESTS_BUDGET_FULL and 'CLACOTO_TESTS_FULL=1' in plan['lines'][0]


def test_plan_land_full_adds_the_e2e_filter(monkeypatch):
    """Land's trigger on a FULL plan (both ways in): pytest learns `-m "not e2e"`, a line says why."""
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.setenv('CLACOTO_TESTS_TRIGGER', 'integrate')
    monkeypatch.delenv(tb.TESTS_BUDGET_FULL_ENV, raising=False)
    monkeypatch.setattr(tb, '_tests_budget_select',
                        lambda cwd: _dec(full=True, reasons=['conftest.py changed']))

    plan = tb.tests_budget_plan(FULL_CMD, cwd='/repo', fast=True)

    assert plan['kind'] == tb.TESTS_BUDGET_FULL
    assert plan['command'] == FULL_CMD + ['-m', 'not e2e']
    assert any('e2e' in one for one in plan['lines'])

    monkeypatch.setenv(tb.TESTS_BUDGET_FULL_ENV, '1')
    assert tb.tests_budget_plan(FULL_CMD)['command'] == FULL_CMD + ['-m', 'not e2e']


def test_plan_full_without_the_land_trigger_keeps_e2e(monkeypatch):
    """The suite outside land — a card's, a person's, the nightly's — stays whole: no trigger, no filter."""
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_TRIGGER', raising=False)
    monkeypatch.setattr(tb, '_tests_budget_select', lambda cwd: _dec(full=True, reasons=['x']))

    assert tb.tests_budget_plan(FULL_CMD, cwd='/repo', fast=True)['command'] == FULL_CMD


def test_plan_without_a_selector_answer_leaves_the_run_as_asked(monkeypatch):
    """No git, no seam, a broken subscriber — no judgment: the command passes through plain."""
    monkeypatch.delenv(tb.TESTS_BUDGET_FULL_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.setattr(tb, '_tests_budget_select', lambda cwd: None)

    assert tb.tests_budget_plan(FULL_CMD, cwd='/repo', fast=True)['kind'] == tb.TESTS_BUDGET_PLAIN


def test_plan_defaults_to_the_whole_suite_without_a_fast_request(monkeypatch, tmp_path):
    """No flag or setting: a bare suite is FULL and the selector is never asked."""
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(tmp_path / 'settings.json'))
    for name in ('CLACOTO_TESTS_FULL', 'CLACOTO_TESTS_FAST', 'CLACOTO_TESTS_FAST_DEFAULT',
                 'CLACOTO_TESTS_SANDBOX'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(tb, '_tests_budget_select',
                        lambda cwd: (_ for _ in ()).throw(AssertionError('not asked')))

    plan = tb.tests_budget_plan(FULL_CMD, cwd=str(tmp_path), env={})

    assert plan['kind'] == tb.TESTS_BUDGET_FULL and plan['fast'] is False
    assert plan['command'] == FULL_CMD
    assert 'whole suite chosen' in plan['lines'][0]
    assert plan['memory']['source'] == 'default'


def test_plan_reads_the_tests_fast_setting(monkeypatch, tmp_path):
    """tests.fast on makes a bare run select; an explicit full run still wins."""
    from clacoto_tools.config_ import config_setting as cs
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(tmp_path / 'settings.json'))
    for name in ('CLACOTO_TESTS_FULL', 'CLACOTO_TESTS_FAST', 'CLACOTO_TESTS_FAST_DEFAULT',
                 'CLACOTO_TESTS_SANDBOX'):
        monkeypatch.delenv(name, raising=False)
    cs.config_setting_set({'tests.fast': True}, env={})
    monkeypatch.setattr(tb, '_tests_budget_select', lambda cwd: _dec(tests=['a_test.py']))

    plan = tb.tests_budget_plan(FULL_CMD, cwd='/repo', env={})
    assert plan['kind'] == tb.TESTS_BUDGET_SELECTED and plan['fast'] is True
    assert 'a_test.py' in plan['command']
    assert tb.tests_budget_plan(FULL_CMD, cwd='/repo', full=True, env={})['kind'] \
        == tb.TESTS_BUDGET_FULL


def test_memory_repo_need_wins_over_the_shared_default_and_shows_in_the_plan(
        monkeypatch, tmp_path):
    """A repo's [tool.clacoto.tests] memory_mib outranks 3072 and the dry plan names its source."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    (repo / 'pyproject.toml').write_text(
        '[tool.clacoto.tests]\nlints = ["docs"]\nmemory_mib = 4096\n', encoding='utf-8')
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(tmp_path / 'settings.json'))
    monkeypatch.delenv('CLACOTO_TESTS_MEMORY_LIMIT_MB', raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_FULL', raising=False)

    state = tb.tests_budget_memory_state(cwd=str(repo), env={})
    assert state['mib'] == 4096 and state['source'] == 'repo'
    plan = tb.tests_budget_plan(FULL_CMD, cwd=str(repo), env={})
    assert plan['kind'] == tb.TESTS_BUDGET_FULL and plan['memory']['source'] == 'repo'
    assert any('memory cap 4096 MiB' in line and 'pyproject.toml' in line
               for line in plan['lines'])


def test_memory_precedence_is_env_then_setting_then_repo_then_default(monkeypatch, tmp_path):
    """The owner's explicit value (env or stored) beats the repo need; otherwise repo then 3072."""
    from clacoto_tools.config_ import config_setting as cs
    repo = tmp_path / 'repo'
    repo.mkdir()
    (repo / 'pyproject.toml').write_text('[tool.clacoto.tests]\nmemory_mib = 4096\n',
                                         encoding='utf-8')
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(tmp_path / 'settings.json'))
    monkeypatch.delenv('CLACOTO_TESTS_MEMORY_LIMIT_MB', raising=False)

    assert tb.tests_budget_memory_state(cwd=str(repo), env={})['source'] == 'repo'
    cs.config_setting_set({'tests.memory_limit_mb': 2560}, env={})
    state = tb.tests_budget_memory_state(cwd=str(repo), env={})
    assert state['mib'] == 2560 and state['source'] == 'setting'
    monkeypatch.setenv('CLACOTO_TESTS_MEMORY_LIMIT_MB', '2048')
    state = tb.tests_budget_memory_state(cwd=str(repo), env=os.environ)
    assert state['mib'] == 2048 and state['source'] == 'env'
    monkeypatch.delenv('CLACOTO_TESTS_MEMORY_LIMIT_MB')
    cs.config_setting_set({'tests.memory_limit_mb': None}, env={})
    plain = tmp_path / 'plain'
    plain.mkdir()
    assert tb.tests_budget_memory_state(cwd=str(plain), env={})['source'] == 'default'
    assert tb.tests_budget_memory_state(cwd=str(plain), env={})['mib'] == 3072


def test_memory_argv_reads_the_repository_need(monkeypatch, tmp_path):
    """A repo need reaches the systemd-run scope; an explicit MemoryMax still wins."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    (repo / 'pyproject.toml').write_text('[tool.clacoto.tests]\nmemory_mib = 4096\n',
                                         encoding='utf-8')
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(tmp_path / 'settings.json'))
    monkeypatch.delenv('CLACOTO_TESTS_MEMORY_LIMIT_MB', raising=False)
    monkeypatch.setattr(tb, 'tests_budget_memory_cap_mib', lambda: 0.0)
    monkeypatch.setattr(tb.shutil, 'which', lambda *a, **k: '/usr/bin/systemd-run')
    monkeypatch.setenv('DBUS_SESSION_BUS_ADDRESS', 'unix:path=/run/user/1/bus')

    got = tb.tests_budget_memory_argv(['python', '-m', 'pytest', '-q'], env=os.environ,
                                      cwd=str(repo))
    assert 'MemoryMax=4096M' in got and 'MemorySwapMax=0' in got
    assert tb.tests_budget_memory_argv(
        ['python', '-m', 'pytest', '-p', 'MemoryMax=2G'], env=os.environ,
        cwd=str(repo)) == ['python', '-m', 'pytest', '-p', 'MemoryMax=2G']


# ————— the slot pool —————

def test_slots_cap_holds_and_the_wait_names_the_holders(monkeypatch, tmp_path):
    """Two slots, two holders: the third waits, its line names whom it waits for; a free slot
    is taken by the next poll."""
    _slot_env(monkeypatch, tmp_path)
    first = tb.tests_budget_acquire(cwd='/x/clacoto')
    second = tb.tests_budget_acquire(cwd='/y/shop')
    assert (first['index'], second['index']) == (1, 2)
    assert second['active'] == 2 and first['active'] == 1

    class Nap:
        """A sleeper that stands in for the poll: the third acquirer frees a slot after one nap."""

        def __init__(self):
            self.naps = 0

        def __call__(self, seconds):
            self.naps += 1
            if self.naps == 1:
                tb.tests_budget_release(second)

    out = io.StringIO()
    third = tb.tests_budget_acquire(cwd='/z/plugin', out=out, sleep=Nap())
    line = out.getvalue()

    assert third['index'] == 2 and third['active'] == 2
    assert 'waiting for a full-suite slot' in line and 'clacoto (pid' in line
    assert 'shop (pid' in line
    tb.tests_budget_release(first)
    tb.tests_budget_release(third)
    assert tb.tests_budget_holders() == []


def test_slot_of_a_dead_owner_is_taken_over(monkeypatch, tmp_path):
    """A record whose pid answers to nothing is a crashed run's remains — the slot frees."""
    _slot_env(monkeypatch, tmp_path, slots='1')
    folder = tmp_path / 'slots'
    folder.mkdir(parents=True)
    dead = next(pid for pid in range(999_000, 999_999) if not _pid_exists(pid))
    (folder / 'full-1.json').write_text(json.dumps(
        {'pid': dead, 'repo': 'ghost', 'cwd': '/g', 'started': time.time()}), encoding='utf-8')

    slot = tb.tests_budget_acquire(cwd='/x/now')

    assert slot['index'] == 1 and slot['active'] == 1
    tb.tests_budget_release(slot)


def test_slot_release_touches_only_its_own_lock(monkeypatch, tmp_path):
    """A file another run took meanwhile is not this run's to delete."""
    _slot_env(monkeypatch, tmp_path, slots='1')
    slot = tb.tests_budget_acquire(cwd='/x/mine')
    Path(slot['path']).write_text(json.dumps(
        {'pid': os.getpid() + 7, 'repo': 'other', 'cwd': '/o', 'started': time.time()}),
        encoding='utf-8')

    tb.tests_budget_release(slot)

    assert Path(slot['path']).is_file(), 'a foreign lock was deleted by the release'


def test_slot_dir_unwritable_runs_unscheduled(monkeypatch, tmp_path):
    """The cap never holds a machine hostage: no slot folder — acquire answers None, no crash."""
    blocked = tmp_path / 'blocked'
    blocked.write_text('not a folder', encoding='utf-8')
    monkeypatch.setenv(tb.TESTS_BUDGET_SLOT_DIR_ENV, str(blocked / 'slots'))

    assert tb.tests_budget_acquire(cwd='/x/any', deadline=0.05, sleep=lambda s: None) is None


# ————— the workers —————

def test_workers_derive_from_cores_over_active_runs(monkeypatch):
    """32 cores, two active full runs: 16 workers each — the setting can lower that, not raise it."""
    monkeypatch.setattr(tb, 'tests_budget_cores', lambda: 32)
    monkeypatch.setenv('CLACOTO_TESTS_WORKERS', '32')

    assert tb.tests_budget_workers(2) == 16
    assert tb.tests_budget_workers(1) == 32
    assert tb.tests_budget_workers(64) == 1          # a tiny machine still runs one worker


def test_workers_come_from_the_repository(tmp_path, monkeypatch):
    """A repository says how many workers its suite wants; the owner's own value still wins."""
    (tmp_path / 'pyproject.toml').write_text('[tool.clacoto.tests]\nworkers = 2\n')
    plain = tb.tests_budget_workers_setting(env={})
    monkeypatch.setattr(tb, 'tests_budget_cores', lambda: 32)
    assert tb.tests_budget_workers_setting(env={}, cwd=str(tmp_path)) == 2
    assert tb.tests_budget_workers_setting(env={}) == plain != 2
    assert tb.tests_budget_workers_setting(env={'CLACOTO_TESTS_WORKERS': '5'},
                                           cwd=str(tmp_path)) == 5
    monkeypatch.setattr(tb, 'tests_budget_cores', lambda: 4)
    assert tb.tests_budget_workers_setting(env={}, cwd=str(tmp_path)) == 1


def test_workers_default_and_setting_bounds(monkeypatch):
    """The full run asks for the setting's workers (8 default), and the machine's cores / active
    runs can still lower it; the env override outranks a stored value."""
    from clacoto_tools.config_ import config_setting as cs
    monkeypatch.setattr(tb, 'tests_budget_cores', lambda: 32)
    monkeypatch.delenv('CLACOTO_TESTS_WORKERS', raising=False)
    assert tb.tests_budget_workers_setting() == 8
    assert tb.tests_budget_workers(1) == 8
    cs.config_setting_set({'tests.workers': 4}, env={})
    assert tb.tests_budget_workers_setting() == 4
    assert tb.tests_budget_workers(1) == 4
    monkeypatch.setenv('CLACOTO_TESTS_WORKERS', '6')
    assert tb.tests_budget_workers_setting() == 6
    assert tb.tests_budget_workers(2) == 6
    monkeypatch.setenv('CLACOTO_TESTS_WORKERS', '64')
    assert tb.tests_budget_workers(2) == 16          # cores / active runs still caps it
    cs.config_setting_set({'tests.workers': 8}, env={})  # leave the stored default for later tests


def test_workers_apply_caps_and_names_the_width(monkeypatch):
    """An explicit smaller number stands, a larger one falls; `auto` takes the width; a run
    without `-n` stays serial unless `add` names the configured value; xdist flags can be
    stripped for a missing xdist."""
    assert tb.tests_budget_workers_apply(FULL_CMD, 16) == FULL_CMD   # asked 8, allowed 16: 8
    assert tb.tests_budget_workers_apply(FULL_CMD, 4)[-1] == '4'     # allowed 4: the ask falls
    assert tb.tests_budget_workers_apply(['python', '-m', 'pytest', '-n', '3'], 8)[-1] == '3'
    assert tb.tests_budget_workers_apply(['python', '-m', 'pytest', '-n8'], 4)[-1] == '-n4'
    assert tb.tests_budget_workers_apply(['pytest', '--numprocesses=auto'], 6) == \
        ['pytest', '--numprocesses=6']
    assert tb.tests_budget_workers_apply(['pytest', '--numprocesses', 'auto'], 6) == \
        ['pytest', '--numprocesses', '6']
    assert tb.tests_budget_workers_apply(['python', '-m', 'pytest', '-q'], 16) == \
        ['python', '-m', 'pytest', '-q']
    assert tb.tests_budget_workers_apply(['python', '-m', 'pytest', '-q'], 6, add=True) == \
        ['python', '-m', 'pytest', '-n', '6', '-q']
    assert tb.tests_budget_workers_strip(['python', '-m', 'pytest', '-n', '6', '--dist',
                                          'worksteal', '-q']) == \
        ['python', '-m', 'pytest', '-q']


def test_memory_setting_and_scope_prefix(monkeypatch):
    """The memory limit comes from `tests.memory_limit_mb` (env over setting over default);
    the scope wrapper names it and stands down for an explicit MemoryMax or a live cgroup cap."""
    from clacoto_tools.config_ import config_setting as cs
    monkeypatch.setenv('CLACOTO_TESTS_MEMORY_LIMIT_MB', '2048')
    assert tb.tests_budget_memory_mib() == 2048
    monkeypatch.delenv('CLACOTO_TESTS_MEMORY_LIMIT_MB')
    cs.config_setting_set({'tests.memory_limit_mb': 4096}, env={})
    assert tb.tests_budget_memory_mib() == 4096
    monkeypatch.setattr(tb, 'tests_budget_memory_cap_mib', lambda: 0.0)
    monkeypatch.setattr(tb.shutil, 'which', lambda *a, **k: '/usr/bin/systemd-run')
    monkeypatch.setenv('DBUS_SESSION_BUS_ADDRESS', 'unix:path=/run/user/1/bus')
    prefixed = tb.tests_budget_memory_argv(['python', '-m', 'pytest', '-q'])
    assert prefixed[:4] == ['systemd-run', '--user', '--scope', '-q']
    assert 'MemoryMax=4096M' in prefixed and 'MemorySwapMax=0' in prefixed
    assert tb.tests_budget_memory_argv(['python', '-m', 'pytest', '-p', 'MemoryMax=2G']) == \
        ['python', '-m', 'pytest', '-p', 'MemoryMax=2G']
    monkeypatch.setattr(tb, 'tests_budget_memory_cap_mib', lambda: 3072.0)
    assert tb.tests_budget_memory_argv(['python', '-m', 'pytest', '-q']) == \
        ['python', '-m', 'pytest', '-q']


def test_cores_reads_the_affinity_mask():
    """The cores count is the mask this process may run on, at least one."""
    assert tb.tests_budget_cores() >= 1


# ————— execute: the seam between the plan, the pool and the run —————

def test_execute_selected_marks_the_child_and_skips_the_pool(monkeypatch, tmp_path):
    """A selected run: paths on the argv, CLACOTO_TESTS_FAST in the child env, no slot taken."""
    _slot_env(monkeypatch, tmp_path)
    monkeypatch.delenv(tb.TESTS_BUDGET_FULL_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.setattr(tb, '_tests_budget_select',
                        lambda cwd: _dec(tests=['a_test.py']))
    seen = {}

    def run(argv, env):
        seen['argv'] = argv
        seen['env'] = env
        return 0

    assert tb.tests_budget_execute(FULL_CMD, run, cwd='/repo', fast=True,
                                   out=io.StringIO()) == 0
    assert seen['argv'][-1] == 'a_test.py'
    assert seen['env']['CLACOTO_TESTS_FAST'] == '1'
    assert tb.tests_budget_holders() == []


def test_execute_full_holds_a_slot_and_bounds_n(monkeypatch, tmp_path):
    """A FULL run: the slot is held across the child, the dist names worksteal of its own,
    `-n` stays within the machine, released."""
    _slot_env(monkeypatch, tmp_path)
    monkeypatch.delenv(tb.TESTS_BUDGET_FULL_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.setattr(tb, '_tests_budget_select',
                        lambda cwd: _dec(full=True, reasons=['hub module']))
    monkeypatch.setattr(tb, 'tests_budget_cores', lambda: 8)   # 8 cores / 1 run = 8: the profile's `-n 6` stands
    inside = {}

    def run(argv, env):
        # while the child runs, the pool shows exactly this run as a holder
        inside['holders'] = [one['record']['repo'] for one in tb.tests_budget_holders()]
        inside['argv'] = argv
        return 3

    out = io.StringIO()
    assert tb.tests_budget_execute(FULL_CMD, run, cwd='/repo/clacoto', fast=True,
                                   out=out) == 3

    assert inside['holders'] == ['clacoto']
    # the FULL run names the dist of its own; `-n 6` stands (8 cores / 1 run, not widened)
    assert inside['argv'] == ['python', '-m', 'pytest', '--dist', 'worksteal',
                              *FULL_CMD[3:]]
    assert 'FULL (1 reason' in out.getvalue()
    assert 'full-suite slot 1 of 2' in out.getvalue()
    assert tb.tests_budget_holders() == []


def test_execute_full_narrows_the_profile_number_under_contention(monkeypatch, tmp_path):
    """Two active runs on 8 cores allow 4 each: the profile's `-n 6` is cut to `-n 4`."""
    _slot_env(monkeypatch, tmp_path)
    monkeypatch.delenv(tb.TESTS_BUDGET_FULL_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.setattr(tb, '_tests_budget_select',
                        lambda cwd: _dec(full=True, reasons=['hub module']))
    monkeypatch.setattr(tb, 'tests_budget_cores', lambda: 8)
    taken = tb.tests_budget_acquire(cwd='/repo/other')         # the neighbour holds one slot
    seen = {}

    def run(argv, env):
        seen['argv'] = argv
        return 0

    tb.tests_budget_execute(FULL_CMD, run, cwd='/repo/clacoto', fast=True,
                            out=io.StringIO())
    tb.tests_budget_release(taken)

    assert seen['argv'][-1] == '4'                            # 8 cores / 2 runs = 4


def test_execute_full_defaults_workers_from_the_setting(monkeypatch, tmp_path):
    """A full run that names no `-n` gets the setting's workers; the dist mode comes from the
    setting too, and the env override outranks the stored value."""
    _slot_env(monkeypatch, tmp_path)
    monkeypatch.delenv(tb.TESTS_BUDGET_FULL_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_WORKERS', raising=False)
    monkeypatch.setattr(tb, '_tests_budget_select',
                        lambda cwd: _dec(full=True, reasons=['hub module']))
    monkeypatch.setattr(tb, 'tests_budget_cores', lambda: 32)
    monkeypatch.setenv('CLACOTO_TESTS_DIST', 'loadfile')
    from clacoto_tools.config_ import config_setting as cs
    cs.config_setting_set({'tests.workers': 5}, env={})
    seen = {}

    def run(argv, env):
        seen['argv'] = argv
        return 0

    assert tb.tests_budget_execute(['python', '-m', 'pytest', '-q'], run,
                                   cwd='/repo/clacoto', fast=True, out=io.StringIO()) == 0
    argv = seen['argv']
    assert argv[argv.index('-n') + 1] == '5'
    assert argv[argv.index('--dist') + 1] == 'loadfile'
    cs.config_setting_set({'tests.workers': 8}, env={})  # leave the stored default for later tests


def test_execute_missing_xdist_runs_serially_with_one_line(monkeypatch, tmp_path):
    """No pytest-xdist: the worker flags are dropped and one line says why, still under a slot."""
    _slot_env(monkeypatch, tmp_path)
    monkeypatch.delenv(tb.TESTS_BUDGET_FULL_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.setattr(tb, '_tests_budget_select',
                        lambda cwd: _dec(full=True, reasons=['hub module']))
    monkeypatch.setattr(tb, 'tests_budget_cores', lambda: 8)
    monkeypatch.setattr(tb, 'tests_budget_xdist_available', lambda: False)
    seen = {}

    def run(argv, env):
        seen['argv'] = argv
        return 0

    out = io.StringIO()
    assert tb.tests_budget_execute(FULL_CMD, run, cwd='/repo/clacoto', fast=True,
                                   out=out) == 0
    assert '-n' not in seen['argv'] and not any(one.startswith('-n') for one in seen['argv'])
    assert '--dist' not in seen['argv']
    assert out.getvalue().count('pytest-xdist is not installed') == 1


# ————— the machine setting of the cap (persisted, bounded, journaled) —————

def test_slots_setting_precedence_env_over_stored_over_default(monkeypatch, tmp_path):
    """`CLACOTO_TESTS_SLOTS` > the file beside the locks > the default 2 — and the env release
    falls back to the stored setting, not to the default."""
    monkeypatch.delenv(tb.TESTS_BUDGET_SLOTS_ENV, raising=False)
    monkeypatch.setenv(tb.TESTS_BUDGET_SLOT_DIR_ENV, str(tmp_path / 'slots'))
    assert tb.tests_budget_slot_count() == tb.TESTS_BUDGET_SLOTS
    assert tb.tests_budget_slots_state()['source'] == 'default'
    tb.tests_budget_slots_set(3, who='cli')
    assert tb.tests_budget_slot_count() == 3 and tb.tests_budget_slots_state()['source'] == 'setting'
    monkeypatch.setenv(tb.TESTS_BUDGET_SLOTS_ENV, '5')
    state = tb.tests_budget_slots_state()
    assert state['source'] == 'env' and state['count'] == 5 and state['stored'] == 3
    monkeypatch.delenv(tb.TESTS_BUDGET_SLOTS_ENV)
    assert tb.tests_budget_slot_count() == 3


def test_slots_set_bounds_reject_junk_and_write_atomically(monkeypatch, tmp_path):
    """Bounds 1..cores (a value outside is clamped, the answer says so); a non-number is refused;
    the string spelling lands; the legacy `slots.json` mirror is one whole JSON record and no temp
    sibling survives the write; a value equal to the default stores nothing in the settings store
    (sparse) — the mirror still lands, as old readers expect."""
    monkeypatch.delenv(tb.TESTS_BUDGET_SLOTS_ENV, raising=False)
    monkeypatch.setenv(tb.TESTS_BUDGET_SLOT_DIR_ENV, str(tmp_path / 'slots'))
    monkeypatch.setattr(tb, 'tests_budget_cores', lambda: 8)
    assert tb.tests_budget_slots_set(0)['new'] == 1
    assert tb.tests_budget_slots_set(99)['new'] == 8
    bad = tb.tests_budget_slots_set('two')
    assert bad['ok'] is False and tb.tests_budget_slot_count() == 8
    assert tb.tests_budget_slots_set('2')['new'] == 2      # the string spelling is the page's form
    raw = json.loads(Path(tb.tests_budget_slots_path()).read_text(encoding='utf-8'))
    assert raw['slots'] == 2 and raw['who'] == 'cli'       # the one-release legacy mirror
    assert [one.name for one in (tmp_path / 'slots').iterdir()] == ['slots.json']
    assert tb.tests_budget_slots_state()['stored'] is None  # 2 is the default: nothing stored
    assert tb.tests_budget_slot_count() == 2


def test_slots_set_journals_old_new_who(monkeypatch, tmp_path):
    """Every stored cap lands ONE `tests.slots.set` event: old→new effective, requested, who."""
    from clacoto_tools.tests_ import tests_seam
    if not tests_seam.tests_seam_discover():
        pytest.skip('the journal subscriber is core-side; a tools-only run has none')
    monkeypatch.delenv(tb.TESTS_BUDGET_SLOTS_ENV, raising=False)
    monkeypatch.setenv(tb.TESTS_BUDGET_SLOT_DIR_ENV, str(tmp_path / 'slots'))
    jot = tmp_path / 'journal.jsonl'
    tb.tests_budget_slots_set(4, who='dashboard', journal_path=str(jot))
    tb.tests_budget_slots_set(2, who='dashboard', journal_path=str(jot))
    events = [json.loads(one) for one in jot.read_text(encoding='utf-8').splitlines()]
    assert [e['kind'] for e in events] == ['tests.slots.set'] * 2
    first, second = events[0]['payload'], events[1]['payload']
    assert (first['old'], first['new'], first['who']) == (2, 4, 'dashboard')
    assert (second['old'], second['new'], second['stored']) == (4, 2, 2)


def test_slots_set_under_an_env_override_stands_shadowed(monkeypatch, tmp_path):
    """The write lands even while the env shadows it — the answer says the env is in force."""
    monkeypatch.setenv(tb.TESTS_BUDGET_SLOT_DIR_ENV, str(tmp_path / 'slots'))
    monkeypatch.setenv(tb.TESTS_BUDGET_SLOTS_ENV, '6')
    answer = tb.tests_budget_slots_set(1, who='dashboard')
    assert answer['ok'] and answer['shadowed'] and answer['new'] == 6
    assert 'outranks' in answer['message']
    raw = json.loads(Path(tb.tests_budget_slots_path()).read_text(encoding='utf-8'))
    assert raw['slots'] == 1 and raw['who'] == 'dashboard'   # the mirror keeps the old record shape
    assert tb.tests_budget_slots_state()['stored'] == 1


def test_the_legacy_mirror_never_outranks_the_store_and_a_reset_stays_default(monkeypatch, tmp_path):
    """Released plugin copies still read the legacy `slots.json` the setter mirrors; a new read
    asks the settings store first — a tampered mirror changes nothing and a reset returns the
    default instead of re-importing the mirror's value."""
    from clacoto_tools.config_ import config_setting as cs
    monkeypatch.delenv(tb.TESTS_BUDGET_SLOTS_ENV, raising=False)
    monkeypatch.setenv(tb.TESTS_BUDGET_SLOT_DIR_ENV, str(tmp_path / 'slots'))
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(tmp_path / 'settings.json'))
    assert tb.tests_budget_slots_set(4, who='dashboard')['new'] == 4
    mirror = Path(tb.tests_budget_slots_path())
    assert json.loads(mirror.read_text(encoding='utf-8'))['slots'] == 4
    mirror.write_text(json.dumps({'slots': 9, 'who': 'someone'}), encoding='utf-8')  # the mirror lies
    assert tb.tests_budget_slot_count() == 4
    assert tb.tests_budget_slots_state()['source'] == 'setting'
    cs.config_setting_reset('tests.slots', env={})
    assert tb.tests_budget_slot_count() == tb.TESTS_BUDGET_SLOTS
    assert tb.tests_budget_slots_state()['source'] == 'default'


def test_a_legacy_slots_file_is_imported_once_and_reads_go_to_the_store(monkeypatch, tmp_path):
    """A machine upgrading from the old base: the old `slots.json` lands in the settings store
    once, the next read answers the setting (a second look at the file is too late), and a reset
    keeps the default instead of resurrecting the file."""
    from clacoto_tools.config_ import config_setting as cs
    monkeypatch.delenv(tb.TESTS_BUDGET_SLOTS_ENV, raising=False)
    monkeypatch.setenv(tb.TESTS_BUDGET_SLOT_DIR_ENV, str(tmp_path / 'slots'))
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(tmp_path / 'settings.json'))
    folder = tmp_path / 'slots'
    folder.mkdir(parents=True)
    (folder / 'slots.json').write_text(json.dumps({'slots': 5, 'who': 'owner'}), encoding='utf-8')
    state = tb.tests_budget_slots_state()
    assert state['count'] == 5 and state['source'] == 'setting'
    (folder / 'slots.json').write_text(json.dumps({'slots': 7}), encoding='utf-8')  # too late
    assert tb.tests_budget_slot_count() == 5
    cs.config_setting_reset('tests.slots', env={})
    assert tb.tests_budget_slot_count() == tb.TESTS_BUDGET_SLOTS
    assert tb.tests_budget_slots_state()['source'] == 'default'


def test_acquire_records_branch_and_reports_the_wait(monkeypatch, tmp_path):
    """The lock names the holder's branch; an immediate take reports waited 0."""
    _slot_env(monkeypatch, tmp_path)
    monkeypatch.setattr(tb, 'git_ref_branch', lambda repo: 'dsh/card-7')
    slot = tb.tests_budget_acquire(cwd='/repo/card')
    raw = json.loads(Path(slot['path']).read_text(encoding='utf-8'))
    assert raw['branch'] == 'dsh/card-7' and raw['repo'] == 'card'
    assert float(slot['waited']) < 5
    tb.tests_budget_release(slot)


def test_holders_include_locks_beyond_a_shrunk_cap(monkeypatch, tmp_path):
    """The cap went down while a bigger pool ran — the extra holder still shows as busy."""
    _slot_env(monkeypatch, tmp_path, slots='1')
    folder = tmp_path / 'slots'
    folder.mkdir(parents=True)
    for idx in (1, 2):
        (folder / f'full-{idx}.json').write_text(json.dumps(
            {'pid': os.getpid(), 'repo': f'r{idx}', 'cwd': '/x', 'branch': 'b',
             'started': time.time()}), encoding='utf-8')
    assert sorted(one['index'] for one in tb.tests_budget_holders()) == [1, 2]


def test_execute_marks_the_child_with_the_slot_wait(monkeypatch, tmp_path):
    """A FULL run that waited hands `CLACOTO_TESTS_SLOT_WAIT` to the child and says so."""
    _slot_env(monkeypatch, tmp_path)
    monkeypatch.delenv(tb.TESTS_BUDGET_FULL_ENV, raising=False)
    monkeypatch.delenv('CLACOTO_TESTS_SANDBOX', raising=False)
    monkeypatch.setattr(tb, '_tests_budget_select',
                        lambda cwd: _dec(full=True, reasons=['hub module']))
    monkeypatch.setattr(tb, 'tests_budget_acquire', lambda **kw: {
        'path': str(tmp_path / 'slots' / 'full-1.json'), 'index': 1, 'count': 2, 'active': 1,
        'waited': 42.3})
    seen = {}

    def run(argv, env):
        seen['env'] = env
        return 0

    out = io.StringIO()
    tb.tests_budget_execute(FULL_CMD, run, cwd='/repo', fast=True, out=out)
    assert seen['env']['CLACOTO_TESTS_SLOT_WAIT'] == '42.3'
    assert 'waited 42 s' in out.getvalue()


def test_slots_cli_reads_stores_and_refuses_junk(monkeypatch, tmp_path, capsys):
    """`slots` prints the cap with its source; `slots N` stores; a junk N answers exit 1."""
    monkeypatch.delenv(tb.TESTS_BUDGET_SLOTS_ENV, raising=False)
    monkeypatch.setenv(tb.TESTS_BUDGET_SLOT_DIR_ENV, str(tmp_path / 'slots'))
    assert tb._main(['slots', '3']) == 0
    assert tb.tests_budget_slot_count() == 3
    assert tb._main(['slots']) == 0
    assert 'from setting' in capsys.readouterr().out
    assert tb._main(['slots', 'nope']) == 1


def _pid_exists(pid: int) -> bool:
    """Whether this machine runs the pid — the test's own liveness probe for the ghost owner."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _slot_env(monkeypatch, tmp_path, slots='2'):
    """Point the pool at the test's own temp dir; the real home and run dir stay untouched."""
    monkeypatch.setenv(tb.TESTS_BUDGET_SLOT_DIR_ENV, str(tmp_path / 'slots'))
    monkeypatch.setenv(tb.TESTS_BUDGET_SLOTS_ENV, slots)
    # a land run of this very file exports its trigger into every test process — the argv
    # asserted here is the non-land shape unless a test sets the trigger itself
    monkeypatch.delenv('CLACOTO_TESTS_TRIGGER', raising=False)


def _dec(tests=None, full=False, reasons=()):
    """A seam decision dict in the shape `code_deps_tests_select` answers with."""
    return {'mode': 'full' if full else ('selected' if tests else 'none'), 'full': full,
            'reasons': list(reasons), 'tests': list(tests or []), 'changed': ['a.py'],
            'test_files': 40, 'base': 'master'}
