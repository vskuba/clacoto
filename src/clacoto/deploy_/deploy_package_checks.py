"""Run package working checks and the old-reads-new data proof before the release switch.

Search: package checks in release, old version reads new data, temporary home data copy,
no baseline yet release check.

The package declarations are read in the new environment. Every check runs from the new
environment in its own temporary home, in parallel, under its own time limit. Every data
declaration is copied from the real store into a temporary home, written by the new
environment and read by the previous environment (`venvs/current` before the switch); the
copy is removed afterwards and its values never enter a message or the release list.

Documentation: deploy_ship
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from clacoto.deploy_.deploy_command import (

    deploy_command_run,

    deploy_command_tail,

)
from clacoto.deploy_.deploy_profile import deploy_profile_env
from clacoto_tools.check_.checks_record import (
    CheckRecord,
    DataRecord,
    checks_record_from_dict,
)

_SHIP_PACKAGE_RECORD_DISCOVER = (
    "import json\n"
    "try:\n"
    "    from clacoto_tools.check_.checks_record import (checks_record_package_discover,\n"
    "                                                  checks_record_package_dict)\n"
    "except ModuleNotFoundError as bad:\n"
    "    if bad.name not in ('clacoto_tools', 'clacoto_tools.check_',\n"
    "                         'clacoto_tools.check_.checks_record'):\n"
    "        raise\n"
    "    print(json.dumps({'checks': [], 'data': [], 'errors': []}))\n"
    "else:\n"
    "    print(json.dumps(checks_record_package_dict(checks_record_package_discover()),\n"
    "                     ensure_ascii=True))\n"
)

_ENV_DROP_NAMES = frozenset((
    'VIRTUAL_ENV', 'PYTHONPATH', 'PYTHONHOME', 'PYTHONSTARTUP', 'PYTHONUSERBASE',
    'CLAUDE_CONFIG_DIR', 'CLAUDE_PLUGIN_ROOT', 'CLAUDE_PLUGIN_DATA',
    'TOOL_USAGE_FILE', 'TOOL_USAGE_OFF', 'TOOL_FIND_CACHE_DIR', 'TOOL_FIND_JOURNAL_FILE',
    'TOOL_FIND_MEMORY', 'CLACOTO_SETTINGS_FILE', 'CLACOTO_JOURNAL_DIR',
    'CLACOTO_JOURNAL_FILE', 'CLACOTO_MEMORY_POOL_DIR', 'CLACOTO_PROJECT_ROOT',
    'CLACOTO_PATH_ROOT', 'CLACOTO_ROOT', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME',
    'XDG_DATA_HOME', 'TMPDIR', 'TMP', 'TEMP', 'TMUX', 'TMUX_PANE',
))
_ENV_DROP_PREFIXES = ('CLACOTO_', 'TOOL_USAGE_', 'TOOL_FIND_', 'CLAUDE_PLUGIN_', 'PYTEST_',
                      'PYTHON')

# A command that did not answer in its time; the word every reader of the answer looks for.
# And: the program is there and does not know the subcommand: argparse answers so.
PACKAGE_TIMED_OUT = 'timed out after'
PACKAGE_COMMAND_UNKNOWN = 'exit code 2: that version does not know the command'


def deploy_package_checks_record_discover(env_python, timeout, log=None) -> dict:
    """Read checks and data declarations through the environment's installed entry points.

    Search: discover package checks in release environment, read package data declarations.

    Returns:
        dict: `{checks, data, errors, error}`; commands/records are JSON-safe rows, `error`
        is a safe sentence naming the failing environment operation or ''.
    """
    empty = {'checks': [], 'data': [], 'errors': [], 'error': ''}
    if not env_python:
        return {**empty, 'error': 'no environment interpreter to read package declarations'}
    runtime = Path(env_python).parent.parent
    done = deploy_command_run(
        [env_python, '-c', _SHIP_PACKAGE_RECORD_DISCOVER], cwd=runtime,
        env=deploy_profile_env(), timeout=timeout, log=log,
        display='discover package checks and data')
    if done['timeout']:
        return {**empty, 'error': f'package declaration discovery timed out after {timeout:g} s'}
    if done['rc'] != 0:
        tail = deploy_command_tail(done['out'], 1) or f'rc {done["rc"]}'
        return {**empty, 'error': f'package declaration discovery failed: {tail}'}
    lines = [one for one in (done.get('out') or '').splitlines() if one.strip()]
    try:
        got = json.loads(lines[-1]) if lines else None
    except ValueError:
        got = None
    if not isinstance(got, dict):
        return {**empty, 'error': 'package declaration discovery returned no JSON'}
    return {
        'checks': list(got.get('checks') or []) if isinstance(got.get('checks'), list) else [],
        'data': list(got.get('data') or []) if isinstance(got.get('data'), list) else [],
        'errors': list(got.get('errors') or []) if isinstance(got.get('errors'), list) else [],
        'error': '',
    }


def deploy_package_checks_step(new_python, old_python, project_dir, profile_timeout,
                              log=None) -> dict:
    """Discover and run every package check and data proof; return a safe summary.

    Search: run package working checks before switch, prove old environment reads new data.

    Args:
        new_python: the newly built environment's interpreter.
        old_python: the previous environment's interpreter (`venvs/current` before switch),
            or '' when there is no previous generation.
        project_dir: the project root holding project-scoped declared data.
        profile_timeout: the release check timeout, seconds.
        log: the release log, or None.

    Returns:
        dict: `{error, checks, data, no_baseline, sec}`. `error` is '' or a safe sentence
        naming package and check/data; `no_baseline` names data records once.
    """
    started = time.monotonic()
    result = {'error': '', 'checks': [], 'data': [], 'no_baseline': [],
              'sec': round(time.monotonic() - started, 2)}
    discovered = deploy_package_checks_record_discover(new_python, profile_timeout, log)
    if discovered['error']:
        result['error'] = discovered['error']
        result['sec'] = round(time.monotonic() - started, 2)
        return result
    errors = discovered.get('errors') or []
    if errors:
        bits = [f'{one.get("package", "?")}: {one.get("reason", "?")}'
                for one in errors if isinstance(one, dict)]
        result['error'] = 'package declarations cannot be read: ' + '; '.join(bits or ['unknown error'])
        result['sec'] = round(time.monotonic() - started, 2)
        return result
    try:
        checks = [_coerce_record('check', one) for one in discovered['checks']]
        data = [_coerce_record('data', one) for one in discovered['data']]
    except ValueError as bad:
        result['error'] = f'package declaration is invalid: {bad}'
        result['sec'] = round(time.monotonic() - started, 2)
        return result
    old_data = []
    if old_python and Path(old_python).is_file():
        previous = deploy_package_checks_record_discover(old_python, profile_timeout, None)
        if not previous['error'] and not previous.get('errors'):
            for row in previous.get('data') or []:
                try:
                    old_data.append(_coerce_record('data', row))
                except ValueError:
                    continue
    ran = deploy_package_checks_run(checks, data, new_python, old_python,
                                    project_dir, old_data)
    result.update(ran)
    result['sec'] = round(time.monotonic() - started, 2)
    return result


def deploy_package_checks_run(checks, data, new_python, old_python, project_dir='',
                              old_data=()) -> dict:
    """Run check and data records in parallel against the real stores, read-only.

    Search: execute package checks parallel, copy declared data temporary, old read command.

    The real stores are only read. Each task gets its own temporary home; data copies are
    removed in a finally block and command output is never returned in a message.
    """
    started = time.monotonic()
    out = {'error': '', 'checks': [], 'data': [], 'no_baseline': [],
           'sec': round(time.monotonic() - started, 2)}
    checks = [_coerce_record('check', one) for one in checks or []]
    data = [_coerce_record('data', one) for one in data or []]
    tasks = [('check', one) for one in checks] + [('data', one) for one in data]
    if not tasks:
        return out
    project = str(Path(project_dir).resolve()) if str(project_dir or '').strip() \
        else str(Path.cwd())
    real_home = Path.home()
    results = {}

    def one_task(kind, record):
        if kind == 'check':
            return _package_check_one(record, new_python)
        return _package_data_one(record, new_python, old_python, project, real_home, list(old_data))

    with ThreadPoolExecutor(max_workers=min(8, len(tasks))) as pool:
        futures = {}
        for index, (kind, record) in enumerate(tasks):
            futures[pool.submit(one_task, kind, record)] = (index, kind, record)
        for future in futures:
            index, kind, record = futures[future]
            try:
                results[index] = future.result()
            except Exception as bad:                   # noqa: BLE001 — a task crash is evidence
                results[index] = {
                    'error': f'package {record.package or "?"} {kind} {record.name} failed: '
                             f'{type(bad).__name__}',
                    'label': f'{record.package or "?"} {record.name}',
                    'no_baseline': '',
                }
    # The checks run side by side, so a slow answer may only mean a busy machine: it gets a second
    # try alone, and only a command that is slow by itself stops the release.
    for index, (kind, record) in enumerate(tasks):
        if PACKAGE_TIMED_OUT in str((results.get(index) or {}).get('error') or ''):
            results[index] = one_task(kind, record)
    errors = []
    for index in range(len(tasks)):
        one = results.get(index) or {}
        if one.get('error'):
            errors.append(one['error'])
        if one.get('no_baseline') and one['no_baseline'] not in out['no_baseline']:
            out['no_baseline'].append(one['no_baseline'])
        if one.get('ok') and one.get('kind') == 'check':
            out['checks'].append(one.get('label') or '')
        if one.get('ok') and one.get('kind') == 'data':
            out['data'].append(one.get('label') or '')
    if errors:
        out['error'] = '; '.join(errors)
    out['sec'] = round(time.monotonic() - started, 2)
    return out


def _package_check_one(record: CheckRecord, new_python) -> dict:
    label = f'{record.package or "?"} {record.name}'
    home = Path(tempfile.mkdtemp(prefix='clacoto-ship-check-'))
    try:
        _prepare_home(home)
        why = _run_package_command(
            new_python, record.command, home=home, cwd=home, stdin=record.stdin,
            timeout=record.timeout, exit_code=record.exit_code, expect=record.expect,
            stderr_absent=record.stderr_absent)
        if why:
            return {'ok': False, 'kind': 'check', 'label': label,
                    'error': f'package {record.package or "?"} check {record.name} failed: {why}'}
        return {'ok': True, 'kind': 'check', 'label': label, 'error': ''}
    finally:
        shutil.rmtree(home, ignore_errors=True)


def _package_data_one(record: DataRecord, new_python, old_python, project_dir,
                      real_home, old_data) -> dict:
    label = f'{record.package or "?"} {record.name}'
    home = Path(tempfile.mkdtemp(prefix='clacoto-ship-check-'))
    try:
        _prepare_home(home)
        source_root = real_home if record.root == 'home' else Path(project_dir)
        why = _copy_package_data(source_root, home, record.paths)
        if why:
            return {'ok': False, 'kind': 'data', 'label': label,
                    'error': f'package {record.package or "?"} data {record.name}: {why}'}
        why = _run_package_command(
            new_python, record.write, home=home, cwd=home, timeout=record.timeout,
            expect=record.write_expect)
        if why:
            return {'ok': False, 'kind': 'data', 'label': label,
                    'error': f'package {record.package or "?"} data {record.name} write failed: '
                             f'{why}'}
        old_record = _find_old_data(record, old_data)
        if old_record is not None:
            read_command, read_expect = old_record.read, old_record.read_expect
        elif old_python and Path(old_python).is_file() \
                and _package_command_available(old_python, record.read):
            read_command, read_expect = record.read, record.read_expect
        else:
            return {'ok': False, 'kind': 'data', 'label': label, 'error': '',
                    'no_baseline': label}
        why = _run_package_command(
            old_python, read_command, home=home, cwd=home, timeout=record.timeout,
            expect=read_expect)
        if old_record is None and why == PACKAGE_COMMAND_UNKNOWN:
            return {'ok': False, 'kind': 'data', 'label': label, 'error': '',
                    'no_baseline': label}          # the read command is younger than that release
        if why.startswith(PACKAGE_TIMED_OUT):
            return {'ok': False, 'kind': 'data', 'label': label,
                    'error': f'package {record.package or "?"} data {record.name}: the previous '
                             f'environment did not answer in time ({why}); it says nothing about '
                             f'the data, repeat the release when the machine is less busy'}
        if why:
            return {'ok': False, 'kind': 'data', 'label': label,
                    'error': f'package {record.package or "?"} data {record.name}: the previous '
                             f'environment cannot read it ({why}); the change must go in two '
                             f'releases'}
        return {'ok': True, 'kind': 'data', 'label': label, 'error': ''}
    finally:
        shutil.rmtree(home, ignore_errors=True)


def _find_old_data(record: DataRecord, old_data):
    """The declaration of the same data in the previous environment, or None.

    A package that renamed its import folder declares the same files under another package name:
    the record with the same name and the same paths is still the same data, and the previous
    version reads it by its own command.
    """
    same = [one for one in old_data or [] if one.name == record.name]
    for one in same:
        if not one.package or not record.package or one.package == record.package:
            return one
    moved = [one for one in same if tuple(one.paths) == tuple(record.paths) and one.root == record.root]
    return moved[0] if len(moved) == 1 else None


def _prepare_home(home: Path) -> None:
    for relative in ('.clacoto', '.claude', '.config', '.cache', '.local/share', 'tmp'):
        (home / relative).mkdir(parents=True, exist_ok=True)


def _copy_package_data(source_root: Path, home: Path, paths) -> str:
    """Copy the declared files; a missing one starts empty, one that cannot be copied is a stop."""
    for relative in paths:
        source = Path(source_root) / relative
        target = home / relative
        try:
            if source.is_dir():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(source, target, dirs_exist_ok=True)
            elif source.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        except (OSError, shutil.Error) as bad:
            return f'{relative} cannot be copied ({type(bad).__name__})'
    return ''


def _package_command_available(python_path, command) -> bool:
    try:
        parts = shlex.split(command)
    except ValueError:
        return False
    if not parts:
        return False
    return (Path(python_path).parent / parts[0]).is_file()


def _check_env(python_path, home: Path) -> dict:
    env = deploy_profile_env()
    for key in list(env):
        if key in _ENV_DROP_NAMES or any(key.startswith(prefix) for prefix in _ENV_DROP_PREFIXES):
            env.pop(key, None)
    bin_dir = str(Path(python_path).parent)
    env.update({
        'HOME': str(home),
        'PATH': bin_dir + os.pathsep + str(env.get('PATH') or ''),
        'CLAUDE_CONFIG_DIR': str(home / '.claude'),
        'CLAUDE_PLUGIN_DATA': str(home / '.claude' / 'plugins' / 'data' / 'clacoto-clacoto'),
        'CLACOTO_PROJECT_ROOT': str(home),
        'XDG_CONFIG_HOME': str(home / '.config'),
        'XDG_CACHE_HOME': str(home / '.cache'),
        'XDG_DATA_HOME': str(home / '.local' / 'share'),
        'TMPDIR': str(home / 'tmp'),
        'TMP': str(home / 'tmp'),
        'TEMP': str(home / 'tmp'),
        # tmux finds its server by this folder: a check never talks to the person's own one.
        'TMUX_TMPDIR': str(home / 'tmp'),
        # The background statistics outlive the command and would write into the removed home again.
        'CLACOTO_STATS_REFRESH': '0',
    })
    return env


def _run_package_command(python_path, command, *, home, cwd, timeout, stdin='',
                         exit_code=0, expect='', stderr_absent='') -> str:
    try:
        parts = shlex.split(command)
    except ValueError:
        return 'command is not readable'
    if not parts:
        return 'command is empty'
    executable = Path(python_path).parent / parts[0]
    if not executable.is_file():
        return f'command {parts[0]!r} is not installed in that environment'
    env = _check_env(python_path, home)
    try:
        proc = subprocess.Popen(
            [str(executable), *parts[1:]], cwd=str(cwd), env=env, text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=(os.name == 'posix'))
    except OSError:
        return f'command {parts[0]!r} could not start'
    try:
        stdout, stderr = proc.communicate(input=stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_process_group(proc)
        return f'{PACKAGE_TIMED_OUT} {timeout:g} s'
    if proc.returncode != exit_code:
        if proc.returncode == 2 and 'invalid choice:' in (stderr or ''):
            return PACKAGE_COMMAND_UNKNOWN
        return f'exit code {proc.returncode} (expected {exit_code})'
    if expect and expect not in (stdout or ''):
        return 'answer did not contain the expected text'
    if stderr_absent and stderr_absent in (stderr or ''):
        return 'answer reported a broken check'
    return ''


def _kill_process_group(proc) -> None:
    try:
        if os.name == 'posix':
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.communicate(timeout=5)
    except (subprocess.TimeoutExpired, OSError):
        pass


def _coerce_record(kind: str, row):
    if isinstance(row, (CheckRecord, DataRecord)):
        return row
    return checks_record_from_dict(kind, row)
