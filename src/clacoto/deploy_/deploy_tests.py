"""One way to run the tests and checks of every repository of the release.

Search: run tests of all repositories, deploy_tests, one launcher, parallel test suites,
all checks one table, group faults by repository.

Each repository is judged by the same launcher (`deploy_baseland_launch`): the interpreter and
environment of a landing, the clean copy of the commit, and the settings-only workers, memory
and distribution. The checks (`precheck`, `lekalo14`, `docs`, `deploy_lint`, `smoke`) and the
suite of every repository land in one table, then all faults are grouped by repository, each
`path:line  what to do`. Every part runs to the end: a stop in one check never hides another
check or the suite. The repositories are the ones the release itself lists — the same function
`deploy_ship_release_roots`, never a second list and never a repository named in this module.

Documentation: deploy_integrate
"""
import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib

from pathlib import Path

from clacoto_tools.config_.config_root import config_root_layer_checkout, config_root_main_root
from clacoto_tools.config_.config_setting import config_setting_get
from clacoto_tools.git_.git_ref import git_ref_default_branch
from clacoto_tools.tests_.tests_budget import (TESTS_BUDGET_FULL_ENV, TESTS_BUDGET_OFF_ENV,
                                               tests_budget_acquire, tests_budget_release,
                                               tests_budget_memory_mib,
                                               tests_budget_workers_setting)

from clacoto.deploy_.deploy_baseland import (DEPLOY_BASELAND_MEMBER, deploy_baseland_launch,
                                              deploy_baseland_repo)
from clacoto.deploy_.deploy_place import deploy_place
from clacoto.deploy_.deploy_workdirs import deploy_workdirs_root, deploy_workdirs_start

DEPLOY_TESTS_CHECKS = ('precheck', 'lekalo14', 'docs', 'deploy_lint', 'smoke')
DEPLOY_TESTS_CHECK_OF = {'lekalo14': 'lekalo14', 'docs': 'docs_lint',
                         'deploy_lint': 'deploy_lint', 'smoke': 'smoke'}
DEPLOY_TESTS_CONFIG_TABLE = ('tool', 'clacoto', 'tests')
DEPLOY_TESTS_CONFIG_FILES = ('dependent_tests', 'tests', 'files')
DEPLOY_TESTS_MEMORY = 'stopped by the memory limit of %s GB (peak %s GB)'
DEPLOY_TESTS_OWN_CHECKS = ('lekalo14', 'docs_lint', 'deploy_lint', 'smoke')
_JSON_MARK = 'CLACOTO_JSON:'
_SUMMARY_RE = re.compile(r'(\d+ (?:passed|failed|errors|error|skipped|xfailed|xpassed))')


def deploy_tests_config(root) -> dict:
    """The repository's `[tool.clacoto.tests]` table: test file names and values, {} when absent.

    Search: per-repository test files, dependent_tests list in pyproject, tests table values.

    `tests` / `dependent_tests` / `files` name the test files the repository contributes to the
    base's dependent check; a bare string is one file, a list is the list. Everything else in
    the table is a value: `memory_mib` and `dist` go to the launcher's settings, `workers` is
    the number of pytest workers the suite wants.
    """
    path = Path(root) / 'pyproject.toml'
    try:
        data = tomllib.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    table = data
    for key in DEPLOY_TESTS_CONFIG_TABLE:
        table = table.get(key) if isinstance(table, dict) else None
    if not isinstance(table, dict):
        return {}
    out = dict(table)
    files = []
    for key in DEPLOY_TESTS_CONFIG_FILES:
        value = table.get(key)
        if isinstance(value, str) and value.strip():
            files.append(value.strip())
        elif isinstance(value, (list, tuple)):
            files.extend(str(one).strip() for one in value if str(one).strip())
        if files:
            break
    out['files'] = files
    return out


def deploy_tests_roots(main=None) -> list:
    """The main checkout and every package root beside it that declares `[tool.clacoto.tests]`.

    Search: repositories of the ecosystem, test every repository, neighbours that declare tests,
    plugin packages beside the core.

    A repository enters by its own `pyproject.toml`, so no list names it. A multi-plugin
    repository has no root packaging marker: its package roots are the children carrying
    `pyproject.toml` or `.claude-plugin/plugin.json`, so they enter individually. A package
    already in a subdirectory of the main repository also sees its sibling packages. Whether
    its plugin is switched on in the assistant changes nothing: a switched-off plugin is still
    a repository whose tests a change of the core can break.
    """
    first = Path(main) if main else config_root_main_root(Path.cwd())
    first = first.resolve()
    found = [first]

    def add(one):
        one = Path(one).resolve()
        if one not in found and (one / 'pyproject.toml').is_file() and deploy_tests_config(one):
            found.append(one)

    place = deploy_place(first)
    if place['subdir']:
        root = Path(place['git_root'])
        for child in sorted(root.iterdir()):
            if child.is_dir() and child.resolve() != first:
                add(child)
    for neighbour in sorted(first.parent.iterdir()):
        try:
            if not neighbour.is_dir() or neighbour.resolve() == first:
                continue
        except OSError:
            continue
        if not (neighbour / '.git').exists():
            continue
        if (neighbour / 'pyproject.toml').is_file():
            add(neighbour)
        for child in sorted(neighbour.iterdir()):
            if child.is_dir() and (child / 'pyproject.toml').is_file():
                add(child)
    return found


def deploy_tests_faults(faults) -> str:
    """Render faults grouped by repository, each line `path:line  what to do`.

    Search: group faults by repository, print all errors in one place, faults format.

    `faults` is a list of rows `{repo, where, what}` (or `{repo, path, line, what}`); the
    grouping keeps the input order of repositories and faults. The same renderer is used by
    the landing (`deploy_integrate`) so both print faults the same way.
    """
    groups = {}
    for one in faults or []:
        repo = str(one.get('repo') or '')
        where = one.get('where') or ''
        if not where and one.get('path'):
            where = f"{one['path']}:{one.get('line', 1)}"
        what = str(one.get('what') or '')
        groups.setdefault(repo, []).append((where, what))
    lines = []
    for repo, rows in groups.items():
        lines.append(f'{repo}:')
        for where, what in rows:
            lines.append(f'  {where or "unknown:1"}  {what}')
    return '\n'.join(lines)


def deploy_tests_report(result: dict) -> str:
    """The one table of checks and tests per repository, then all faults grouped by repository.

    Search: one test table, all repository checks in one table, faults grouped by repository.
    """
    header = ('repository', 'commit', 'precheck', 'lekalo14', 'docs', 'deploy_lint', 'smoke',
              'tests', 'result', 'seconds', 'peak', 'log')
    rows = []
    for one in result.get('repos') or []:
        checks = one.get('checks') or {}
        rows.append([str(one.get('repo', '')), str(one.get('commit', ''))[:12],
                     str(checks.get('precheck', '-')), str(checks.get('lekalo14', '-')),
                     str(checks.get('docs', '-')), str(checks.get('deploy_lint', '-')),
                     str(checks.get('smoke', '-')), str(one.get('tests', '')),
                     str(one.get('result', '')), f'{one.get("seconds", 0):.1f}',
                     str(one.get('peak', '')), str(one.get('log', '') or '-')])
    widths = [max(len(header[i]), *(len(row[i]) for row in rows)) if rows else len(header[i])
              for i in range(len(header))]
    lines = ['  '.join(header[i].ljust(widths[i]) for i in range(len(header)))]
    lines.append('  '.join('-' * widths[i] for i in range(len(header))))
    for row in rows:
        lines.append('  '.join(row[i].ljust(widths[i]) for i in range(len(header))))
    faults = []
    for one in result.get('repos') or []:
        for fault in one.get('faults') or []:
            faults.append({'repo': one.get('repo', ''), **fault})
    dirty = [(one.get('repo', ''), one.get('dirty') or [])
             for one in result.get('repos') or [] if one.get('dirty')]
    if dirty:
        lines.append('')
        lines.append('dirty files (not judged; the clean copy of the commit ran):')
        for repo, names in dirty:
            lines.append(f'  {repo}: ' + ', '.join(str(one) for one in names))
    if faults:
        lines.append('')
        lines.append('Faults:')
        lines.append(deploy_tests_faults(faults))
    return '\n'.join(lines)


def deploy_tests_schedule(needs, run, processors=None, free_mib=None) -> None:
    """Run every repository as soon as its workers and its memory fit beside the running ones.

    Search: deploy_tests scheduling, repositories side by side, workers and memory room.

    `needs` is a list of `(key, workers, memory_mib)`. The biggest starts first. A repository
    waits while its workers do not fit into the free processors or its memory limit into the
    available memory; with nothing running it starts in any case, so a small machine runs
    them one after another.
    """
    processors = int(processors or os.cpu_count() or 1)
    free_mib = free_mib or deploy_tests_free_mib
    waiting = sorted(needs, key=lambda one: -one[1])
    running = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(waiting))) as pool:
        while waiting or running:
            for one in list(waiting):
                key, workers, memory = one
                taken = sum(running.values())
                if running and (taken + workers > processors or free_mib() < memory):
                    continue
                running[pool.submit(run, key)] = workers
                waiting.remove(one)
            done, _ = concurrent.futures.wait(
                running, return_when=concurrent.futures.FIRST_COMPLETED)
            for future in done:
                del running[future]
                future.result()


def deploy_tests_free_mib() -> int:
    """The memory the system can still give, in MiB; a machine without `/proc` answers a lot.

    Search: available memory MiB, MemAvailable, room for one more test run.
    """
    try:
        text = Path('/proc/meminfo').read_text(encoding='utf-8')
        return int(re.search(r'MemAvailable:\s+(\d+)', text).group(1)) // 1024
    except (OSError, AttributeError):
        return 1 << 30


def deploy_tests(folder=None, fast=False, full=False, roots=None, worktree_root='',
                 no_checks=False, jobs=None) -> dict:
    """Run the checks and tests of one repository or of every repository of the release.

    Search: deploy_tests, run all tests one command, check every repository in parallel.

    Args:
        folder: one repository root; None — every repository the release lists.
        fast: run the code_deps_tests selection instead of the whole suite.
        full: run the whole suite (the default; kept as an explicit flag).
        roots: explicit repository roots for a caller that already resolved the release list.
        worktree_root: scratch/cache root; the deploy temp root when empty.
        no_checks: run the suites alone.
        jobs: how many test workers may run at once; the number of processors when None.

    Returns:
        dict: `{'ok', 'repos': [...]}` — each repository row has `repo`, `commit`, `checks`,
        `tests`, `result`, `seconds`, `peak`, `log`, `faults`, `dirty`, `launch`.
    """
    if folder is not None:
        repos = [Path(folder).resolve()]
    elif roots is not None:
        repos = [Path(one).resolve() for one in roots]
    else:
        repos = deploy_tests_roots()
    scratch = Path(worktree_root) if worktree_root else deploy_workdirs_root('')
    deploy_workdirs_start(scratch, tool='deploy_tests')
    rows = [None] * len(repos)
    core = _deploy_tests_core_root(repos)
    checks_launch = {}
    checks_error = ''
    if not no_checks:
        try:
            checks_launch = deploy_baseland_launch(
                core, kind='precheck', land_root=scratch / 'core-checks-land',
                skip=DEPLOY_TESTS_OWN_CHECKS)
        except Exception as bad:  # noqa: BLE001 — one core environment fault shows in every row
            checks_error = f'core checks environment failed: {bad}'

    def one(index, repo):
        rows[index] = _deploy_tests_repo(
            repo, scratch, fast=fast, full=full or not fast, no_checks=no_checks,
            sloted=len(repos) > 1, core=core, checks_launch=checks_launch,
            checks_error=checks_error)

    env = dict(os.environ)
    deploy_tests_schedule(
        [((index, repo),
          tests_budget_workers_setting(env=env, cwd=str(repo)),
          tests_budget_memory_mib(env=env, cwd=str(repo)))
         for index, repo in enumerate(repos)],
        lambda key: one(*key), processors=jobs)
    ok = all(one.get('result') == 'ok' for one in rows if one)
    return {'ok': ok, 'repos': [one for one in rows if one]}


def deploy_tests_main() -> int:
    """The CLI: `python -m clacoto.deploy_.deploy_tests [folder] [--fast] [--no-checks]`.

    Search: deploy_tests command, run every repository tests from the shell.
    """
    parser = argparse.ArgumentParser(description='Run the checks and tests of the release.')
    parser.add_argument('folder', nargs='?', default=None)
    parser.add_argument('--fast', action='store_true', help='only the tests the change touches')
    parser.add_argument('--full', action='store_true', help='the whole suite (the default)')
    parser.add_argument('--no-checks', action='store_true')
    parser.add_argument('--root', default='', help='scratch/cache root')
    ns = parser.parse_args()
    result = deploy_tests(ns.folder, fast=ns.fast, full=ns.full or not ns.fast,
                          worktree_root=ns.root, no_checks=ns.no_checks)
    print(deploy_tests_report(result))
    return 0 if result['ok'] else 1


def deploy_tests_memory_stop(rc, out: str, mib) -> str:
    """The sender's words when a run died at its memory limit, else ''.

    Search: memory limit stopped message, killed at memory cap, rc 143 explanation.
    """
    return _memory_message(mib) if _memory_killed(rc, out) else ''



def deploy_tests_kill_cause(done: dict, mib, wrapped=False, unit_result='', unit_peak=None) -> str:
    """The sentence naming why a run stopped: timeout, memory limit, or a person's signal.

    Search: test run killed cause, timeout or memory or person sentence, why tests stopped.

    The cause is read, not guessed: `Result=oom-kill` from the memory scope names the limit
    (with its `MemoryPeak`); any other answered `Result` with a signal names a person; a
    scope that never answered leaves the signal unnamed: `stopped by signal 15, the cause
    is unknown`.
    """
    out = str((done or {}).get('out') or '')
    rc = (done or {}).get('rc')
    if (done or {}).get('timed_out'):
        return f'stopped by the test timeout after {_timeout():g} s'
    if unit_result == 'oom-kill':
        if unit_peak:
            return DEPLOY_TESTS_MEMORY % (_gb(mib), _gb_bytes(unit_peak))
        return _memory_message(mib)
    if rc in (-2, -15, -9, 130, 137, 143) or 'KeyboardInterrupt' in out:
        signal = abs(int(rc)) if isinstance(rc, int) and rc < 0 else (9 if rc == 137 else 15)
        if not unit_result and wrapped and rc in (-15, -9, 137, 143):
            return f'stopped by signal {signal}, the cause is unknown'
        return f'stopped by a person (signal {signal})'
    if _memory_killed(rc, out, wrapped):
        return _memory_message(mib)
    return ''


def _deploy_tests_core_root(repos) -> Path:
    """The core checkout whose environment runs every repository's checks."""
    for repo in repos:
        if (repo / 'src' / 'clacoto' / 'deploy_').is_dir() or (repo / 'hooks' / 'clacoto' / 'deploy_').is_dir():
            return repo
    for repo in repos:
        try:
            found = deploy_baseland_repo(repo)
        except Exception:  # noqa: BLE001 — a broken profile falls back to the running layer
            found = None
        if found and ((Path(found) / 'src' / 'clacoto' / 'deploy_').is_dir()
                  or (Path(found) / 'hooks' / 'clacoto' / 'deploy_').is_dir()):
            return Path(found).resolve()
    checkout = config_root_layer_checkout(Path(__file__))
    return Path(checkout).resolve() if checkout else Path.cwd()


def _deploy_tests_check_code(only, skip) -> str:
    """The `-c` program for one precheck column, with its own checks left out of the precheck."""
    return ('import json; from clacoto.deploy_.deploy_precheck import deploy_precheck; '
            'print("CLACOTO_JSON:" + json.dumps('
            f'deploy_precheck(".", only={tuple(only)!r}, skip={tuple(skip)!r})))')


def _deploy_tests_checks(clean: Path, core_launch: dict, name='') -> dict:
    """Run each check column with the core's interpreter and environment in the target's clean copy."""
    python = str(core_launch.get('python') or sys.executable)
    env = dict(core_launch.get('env') or {})
    env['CLACOTO_TESTS_TRIGGER'] = 'deploy_tests'
    found = {}
    for check in DEPLOY_TESTS_CHECKS:
        if check == 'precheck':
            key, only, skip = 'precheck', (), DEPLOY_TESTS_OWN_CHECKS
        else:
            key = DEPLOY_TESTS_CHECK_OF[check]
            only, skip = (key,), ()
        done = _run([python, '-c', _deploy_tests_check_code(only, skip)], clean, env,
                    timeout=_timeout())
        rows = _json_answer(done['out'])
        if not isinstance(rows, list):
            rows = [{'check': key, 'level': 'stop', 'where': f'{check}:1',
                     'what': f'{check} did not answer: {done["out"].strip()[-300:]}'}]
        elif done['rc'] != 0 and not any(one.get('level') == 'stop' for one in rows):
            rows.append({'check': key, 'level': 'stop', 'where': f'{check}:1',
                         'what': f'{check} exited {done["rc"]}: {done["out"].strip()[-300:]}'})
        found[key] = rows
    return found


def _deploy_tests_repo(repo: Path, scratch: Path, fast=False, full=True,
                       no_checks=False, sloted=False, core=None, checks_launch=None,
                       checks_error='') -> dict:
    """One repository: precheck checks first, then its suite; every part reaches its end."""
    started = time.monotonic()
    name = repo.name
    commit = _git_line(repo, 'rev-parse', 'HEAD')
    land_root = scratch / f'{name}-tests-land'
    row = {'repo': name, 'root': str(repo), 'commit': commit, 'checks': {},
           'tests': '', 'result': 'ok', 'seconds': 0.0, 'peak': '', 'log': '',
           'faults': [], 'dirty': [], 'launch': {}}
    try:
        test_launch = deploy_baseland_launch(repo, land_root=land_root)
        row['launch'] = {key: test_launch.get(key) for key in
                         ('argv', 'cwd', 'base_sha', 'mode', 'workers', 'memory_mib',
                          'dist', 'dirty')}
        row['dirty'] = test_launch.get('dirty', [])
        if not no_checks:
            findings_by = {}
            if checks_error:
                findings_by['precheck'] = [{
                    'check': 'precheck', 'level': 'stop', 'where': 'precheck:1',
                    'what': checks_error}]
            else:
                findings_by = _deploy_tests_checks(
                    Path(test_launch['cwd']), checks_launch,
                    'precheck' if core and repo.resolve() == core.resolve() else name)
            stops = []
            for check in DEPLOY_TESTS_CHECKS:
                key = check if check == 'precheck' else DEPLOY_TESTS_CHECK_OF[check]
                got = findings_by.get(key, [])
                real = [one for one in got if one.get('level')]
                stops_here = [one for one in real if one.get('level') == 'stop']
                if stops_here:
                    row['checks'][check] = f'{len(stops_here)} stop'
                elif got and not real:
                    row['checks'][check] = 'skip'
                else:
                    row['checks'][check] = 'ok'
                stops += stops_here
            for one in stops:
                row['faults'].append({'where': _where(one),
                                      'what': str(one.get('what') or '')})
            if stops:
                row['result'] = 'fail'
        selection = None
        fast_selected = False
        full_run = bool(full) or not fast
        if fast and not full:
            decision = _deploy_tests_select(repo, test_launch, row.get('commit', ''))
            if decision.get('skip'):
                row['tests'] = str(decision.get('reason') or 'no affected tests')
                if row['result'] != 'fail':
                    row['result'] = 'ok'
                row['seconds'] = round(time.monotonic() - started, 1)
                return row
            if decision.get('full'):
                selection = None
                full_run = True
            else:
                selection = decision.get('tests') or []
                if not selection:
                    row['tests'] = 'no affected tests'
                    if row['result'] != 'fail':
                        row['result'] = 'ok'
                    row['seconds'] = round(time.monotonic() - started, 1)
                    return row
                test_launch = deploy_baseland_launch(
                    repo, selection=selection, land_root=land_root)
                row['launch']['argv'] = test_launch['argv']
                fast_selected = True
                full_run = False
        if selection is not None:
            test_launch = deploy_baseland_launch(
                repo, selection=selection, land_root=land_root)
            row['launch']['argv'] = test_launch['argv']
            row['launch']['selection'] = selection
        marks = {TESTS_BUDGET_OFF_ENV: '1'}
        if full_run:
            marks[TESTS_BUDGET_FULL_ENV] = '1'
        if fast_selected:
            marks['CLACOTO_TESTS_FAST'] = '1'
        slot = None
        try:
            if sloted:
                slot = tests_budget_acquire(cwd=str(repo))
            for suite in test_launch['suites']:
                _deploy_tests_suite(row, suite, {**suite['env'], **marks}, scratch,
                                    test_launch.get('memory_mib', 3072))
        finally:
            tests_budget_release(slot)
    except Exception as bad:  # noqa: BLE001 — a launch failure is a row fault, not a crash
        row['result'] = 'fail'
        row['faults'].append({'where': f'{name}:1',
                              'what': f'the test launcher failed: {bad}'})
    row['seconds'] = round(time.monotonic() - started, 1)
    return row


def _deploy_tests_suite(row: dict, suite: dict, env: dict, scratch: Path, memory: int) -> None:
    """Run one suite of a repository and add its counts, its faults and its log to the row."""
    done = _run(suite['argv'], Path(suite['cwd']), env, timeout=_timeout(), unit=suite['unit'])
    peak = (_gb_bytes(done['unit_peak']) + ' GB' if done.get('unit_peak') else _peak(done['out']))
    row['peak'] = max(row['peak'], peak, key=_peak_mib)
    said, counts = _tests_summary(done['out'], done['rc'])
    wrapped = any(str(one) == 'systemd-run' for one in suite['argv'])
    stop = {'unit_result': done.get('unit_result', ''), 'unit_peak': done.get('unit_peak')}
    _deploy_tests_keep_sandbox(done['out'], scratch, row['repo'])
    if done['rc'] != 0:
        label = '-'.join(one for one in (row['repo'], suite['name']) if one)
        row['log'] = _save_log(scratch, label, 'test', done['out'])
        faults = _test_faults(done['out'], done['rc'], memory,
                              timed_out=done.get('timed_out', False), wrapped=wrapped, **stop)
        faults += _deploy_tests_failure_faults(env['CLACOTO_TESTS_FAILURES_FILE'], faults)
        prefix = suite['name'] + '/' if suite['name'] else ''
        row['faults'] += [{**one, 'where': prefix + str(one['where'])} for one in faults]
        said = deploy_tests_kill_cause(done, memory, wrapped, **stop) or said
    if done['rc'] != 0 or counts.get('failed') or counts.get('error'):
        row['result'] = 'fail'
    row['tests'] = ' + '.join(one for one in (row['tests'], said) if one)


def _deploy_tests_select(repo: Path, launch: dict, commit: str) -> dict:
    """The fast selection of the repository's change, or a full/skip decision with the reason."""
    try:
        base = git_ref_default_branch(repo)
    except Exception as bad:  # noqa: BLE001 — no base, no selection: full
        return {'full': True, 'reason': f'no default branch: {bad}'}
    if not commit or _git_line(repo, 'rev-parse', base) == commit:
        return {'skip': True, 'reason': 'fast: no change ahead of the default branch'}
    layer = config_root_layer_checkout(Path(__file__))
    layer_src = str(Path(layer) / 'src') if layer else ''
    clean = Path(launch.get('cwd') or repo)
    paths = [str(clean / 'src'), str(clean), str(clean / 'scripts'), str(clean / 'hooks'),
             str(clean / DEPLOY_BASELAND_MEMBER), layer_src]
    env = dict(launch.get('env') or {})
    env['PYTHONPATH'] = os.pathsep.join(one for one in paths if one)
    argv = [sys.executable, '-m', 'clacoto.clacoto.code_.code_deps_tests', str(clean),
            '--base', base, '--json']
    done = _run(argv, clean, env, timeout=_timeout())
    if done['rc'] != 0:
        reason = next((line for line in reversed(done['out'].splitlines()) if line.strip()), '')
        return {'full': True, 'reason': f'selector unavailable: {reason[:200]}'}
    try:
        got = json.loads(done['out'].strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {'full': True, 'reason': 'selector answer was not JSON'}
    if got.get('mode') == 'full':
        return {'full': True, 'reason': '; '.join(got.get('reasons') or []) or 'FULL decision'}
    tests = [str(one) for one in got.get('tests') or []]
    return {'tests': tests, 'scope': got.get('scope', ''), 'mode': got.get('mode', '')}


def _run(argv, cwd: Path, env: dict, timeout=None, unit='') -> dict:
    """Run one child command; rc is None and timed_out is True when the ceiling hit.

    With a `unit` (the memory scope's name) the run is polled while it lives: `MemoryPeak`
    is read from systemd before the scope deactivates and `Result` after it, so the caller
    knows the peak and whether the kernel stopped the run at its limit.
    """
    if not unit:
        try:
            done = subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, text=True,
                                  timeout=timeout, check=False)
            return {'rc': done.returncode, 'out': (done.stdout or '') + (done.stderr or ''),
                    'timed_out': False}
        except subprocess.TimeoutExpired as bad:
            out = bad.stdout or ''
            if isinstance(out, bytes):
                out = out.decode(errors='replace')
            err = bad.stderr or ''
            if isinstance(err, bytes):
                err = err.decode(errors='replace')
            return {'rc': None, 'out': (out or '') + (err or ''), 'timed_out': True}
        except OSError as bad:
            return {'rc': 127, 'out': f'cannot start {argv[0]}: {bad}', 'timed_out': False}
    proc = subprocess.Popen(argv, cwd=str(cwd), env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    deadline = None if not timeout else time.monotonic() + timeout
    peak = None
    result = ''
    while True:
        try:
            out, err = proc.communicate(timeout=0.25)
            break
        except subprocess.TimeoutExpired:
            state = _systemd_unit_state(unit)
            if state.get('peak') is not None:
                peak = max(peak or 0, state['peak'])
            if state.get('result'):
                result = state['result']
            if deadline is not None and time.monotonic() >= deadline:
                proc.kill()
                out, err = proc.communicate()
                return {'rc': None, 'out': (out or '') + (err or ''), 'timed_out': True,
                        'unit_peak': peak, 'unit_result': result}
    state = _systemd_unit_state(unit)
    if state.get('peak') is not None:
        peak = max(peak or 0, state['peak'])
    if state.get('result'):
        result = state['result']
    return {'rc': proc.returncode, 'out': (out or '') + (err or ''), 'timed_out': False,
            'unit_peak': peak, 'unit_result': result}


def _systemd_unit_state(unit: str) -> dict:
    """`{'peak', 'result'}` of a memory scope from `systemctl --user show`, {} when unknown.

    Search: systemd scope result memory peak, Result oom-kill, unit state after run.
    """
    if not unit:
        return {}
    try:
        done = subprocess.run(['systemctl', '--user', 'show', f'{unit}.scope', '-p', 'Result',
                               '-p', 'MemoryPeak', '--value'], capture_output=True, text=True,
                              timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    values = done.stdout.splitlines()
    if not values:
        return {}
    state = {}
    if values[0].strip():
        state['result'] = values[0].strip()
    if len(values) > 1 and values[1].strip().isdigit():
        state['peak'] = int(values[1].strip())
    return state


def _json_answer(out: str):
    """The last `CLACOTO_JSON:` payload of a check subprocess, else None."""
    for line in reversed((out or '').splitlines()):
        if line.startswith(_JSON_MARK):
            try:
                return json.loads(line[len(_JSON_MARK):])
            except ValueError:
                return None
    return None


def _where(one: dict) -> str:
    """The finding's `path:line`, defaulting to a check name and line 1."""
    where = str(one.get('where') or '').strip()
    if where:
        return where
    return f"{one.get('check') or 'check'}:1"


def _tests_summary(out: str, rc) -> tuple:
    """`('640 passed, 1 failed', counts)` from the last pytest summary line."""
    counts = {}
    for line in reversed((out or '').splitlines()):
        found = _SUMMARY_RE.findall(line)
        if not found:
            continue
        for one in found:
            count, kind = one.split(' ', 1)
            counts[kind.rstrip('s') if kind != 'passed' else 'passed'] = int(count)
        break
    parts = []
    for kind in ('passed', 'failed', 'error', 'skipped', 'xfailed', 'xpassed'):
        if counts.get(kind):
            label = 'errors' if kind == 'error' and counts[kind] != 1 else kind
            parts.append(f'{counts[kind]} {label}')
    if rc not in (0, None) and not parts:
        parts.append(f'rc {rc}')
    return (', '.join(parts) or ('ok' if rc == 0 else f'rc {rc}')), counts


def _peak(out: str) -> str:
    """The highest per-worker peak RSS printed by the isolation plugin, as 'X MiB'."""
    values = []
    for line in (out or '').splitlines():
        match = re.search(r'(\d+(?:\.\d+)?)\s+(MiB|GiB)\s+\S+', line)
        if match:
            value = float(match.group(1)) * (1024 if match.group(2) == 'GiB' else 1)
            values.append(value)
    if not values:
        return ''
    top = max(values)
    return f'{top:.0f} MiB' if top >= 100 else f'{top:.1f} MiB'


def _peak_mib(text: str) -> float:
    """The number behind a peak text such as `1.3 GB` or `640 MiB`, in MiB; 0 for an empty one."""
    value, _, unit = (text or '0 MiB').partition(' ')
    return float(value) * (1024 if unit == 'GB' else 1)


def _memory_killed(rc, out: str, wrapped=False) -> bool:
    """Whether a run was stopped by the memory scope: pg kill, systemd 137/143, or its words.

    A `systemd-run --scope -p MemoryMax=` launch reports a scope kill as SIGTERM/SIGKILL
    (-15/-9), not the shell's 143/137; the wrapper flag turns that signal into the limit.
    """
    if rc in (137, 143) or 'Terminated' in (out or ''):
        return True
    if wrapped and rc in (-9, -15):
        return True
    return 'memory limit' in (out or '').lower() and 'stopped' in (out or '').lower()


def _gb(mib) -> str:
    """MiB as GB: 3072 -> '3', 5120 -> '5', 3500 -> '3.4'."""
    return f'{mib / 1024:.1f}'.rstrip('0').rstrip('.')


def _gb_bytes(nbytes) -> str:
    """Bytes as GB: 6442450944 -> '6', 3500 * 1048576 -> '3.4'."""
    return f'{nbytes / 1073741824:.1f}'.rstrip('0').rstrip('.')


def _memory_message(mib) -> str:
    """The sentence a memory-killed run reports: its limit and the peak (the limit it hit)."""
    return DEPLOY_TESTS_MEMORY % (_gb(mib), f'{mib / 1024:.1f}')


def _test_faults(out: str, rc, mib, timed_out=False, wrapped=False,
                 unit_result='', unit_peak=None) -> list:
    """Pytest short-summary failures as `path:line  what to do` rows."""
    rows = []
    cause = deploy_tests_kill_cause({'rc': rc, 'out': out, 'timed_out': timed_out}, mib, wrapped,
                                    unit_result=unit_result, unit_peak=unit_peak)
    if cause:
        rows.append({'where': 'tests:1', 'what': cause})
    for line in (out or '').splitlines():
        text = line.strip()
        if not (text.startswith('FAILED ') or text.startswith('ERROR ')):
            continue
        rest = text.split(' ', 1)[1]
        node, _, message = rest.partition(' - ')
        path = node.split('::', 1)[0]
        rows.append({'where': f'{path}:1',
                     'what': (message.strip() or node)[:240]})
    if rc != 0 and not rows:
        tail = next((line.strip() for line in reversed((out or '').splitlines())
                     if line.strip()), '')
        rows.append({'where': 'tests:1', 'what': tail[:240] or f'rc {rc}'})
    return rows


def _deploy_tests_failure_faults(path: str, already: list) -> list:
    """Nodeids from the isolation plugin's failure file, deduped against the summary rows.

    Search: failed tests before the summary, failure file rows, killed run faults.
    """
    if not path:
        return []
    try:
        names = [line.strip() for line in Path(path).read_text(encoding='utf-8').splitlines()
                 if line.strip()]
    except OSError:
        return []
    seen = {str(one.get('where', '')).rsplit(':', 1)[0] for one in already}
    rows = []
    for node in names:
        file = node.split('::', 1)[0]
        if file in seen:
            continue
        seen.add(file)
        rows.append({'where': f'{file}:1', 'what': node})
    return rows


def _deploy_tests_keep_sandbox(out: str, scratch: Path, name: str) -> str:
    """Move a failed run's kept basetemp out of `/tmp` into the scratch, capped at 200 MB.

    Search: kept failed basetemp moved to scratch, sandbox folder cleared after run.
    """
    match = re.search(r'kept their tmp_path dirs at (\S+)', out or '')
    if not match:
        return ''
    source = Path(match.group(1))
    if not source.is_dir():
        return ''
    dest = scratch / 'sandbox' / f'{name}-{time.strftime("%Y%m%d-%H%M%S")}'
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(dest))
        _deploy_tests_cap_tree(dest, 200 * 1024 * 1024)
        return str(dest)
    except OSError:
        return ''


def _deploy_tests_cap_tree(root: Path, cap: int) -> None:
    """Trim a kept basetemp tree to `cap` bytes, oldest files first."""
    entries = []
    for path in root.rglob('*'):
        try:
            if path.is_file():
                entries.append((path.stat().st_mtime, path.stat().st_size, path))
        except OSError:
            pass
    total = sum(size for _mtime, size, _path in entries)
    for _mtime, size, path in sorted(entries):
        if total <= cap:
            return
        try:
            path.unlink()
            total -= size
        except OSError:
            pass


def _save_log(scratch: Path, name: str, kind: str, out: str) -> str:
    """Save the failed run's output under the scratch root and return its path."""
    folder = scratch / 'logs'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{name}-{kind}-{time.strftime("%Y%m%d-%H%M%S")}.log'
    path.write_text(out or '', encoding='utf-8')
    return str(path)


def _timeout() -> float:
    """The check command ceiling in seconds from the settings."""
    return max(1.0, float(config_setting_get('tests.check_timeout_s')))


def _git_line(repo: Path, *args) -> str:
    """One line of git's answer for a repository, '' when git is absent or refuses."""
    try:
        done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                              check=False)
        return done.stdout.strip().splitlines()[0] if done.returncode == 0 and done.stdout else ''
    except OSError:
        return ''


if __name__ == '__main__':
    raise SystemExit(deploy_tests_main())
