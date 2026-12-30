"""Step `checks`: the profile checks in the worktree — precheck, lint, test, smoke.

Search: run profile checks, precheck lint test smoke, fast test selection, core checks launch.
Documentation: pipeline
"""
import json
import os
import shlex
import sys
import time
from pathlib import Path

from clacoto.deploy_.deploy_baseland import (
    deploy_baseland_depends,
    deploy_baseland_launch,
    deploy_baseland_repo,
)
from clacoto.deploy_.deploy_batch import deploy_batch_docs_only
from clacoto.deploy_.deploy_command import (
    DEPLOY_COMMAND_TAIL,
    deploy_command_step_run,
    deploy_command_step_timeout,
    deploy_command_first_line,
    deploy_command_step_row,
)
from clacoto.deploy_.deploy_git import deploy_git_need
from clacoto.deploy_.deploy_matrix import deploy_matrix_deps, deploy_matrix_deps_run
from clacoto.deploy_.deploy_meta import deploy_meta_layer_src
from clacoto.deploy_.deploy_place import deploy_place, deploy_place_changed
from clacoto.deploy_.deploy_profile import deploy_profile_command, deploy_profile_env
from clacoto.deploy_.deploy_smoke import deploy_smoke_applies
from clacoto.project.project_setup import project_setup_python
from clacoto_tools.config_.config_root import config_root_layer_checkout
from clacoto_tools.tests_.tests_budget import TESTS_BUDGET_FULL_ENV, tests_budget_memory_mib
from clacoto_tools.tests_.tests_lint import TESTS_LINT_FILE, tests_lint_declared
from clacoto.pipeline_.pipeline import PipelineStop

# The per-repo check profile path and the check steps in run order.
DEPLOY_INTEGRATE_PROFILE = '.clacoto/dsh.json'
DEPLOY_INTEGRATE_CHECKS = ('precheck', 'lint', 'test', 'smoke')
# The monorepo's workspace member dir; its `clacoto_tools/` package runs its own pytest.
_TOOLS_MEMBER_DIR = 'clacoto-tools'





def pipeline_step_checks(run) -> str:
    """Run the profile checks in the worktree; the first failure stops the run.

    Search: checks step, precheck lint test smoke.
    """
    if run.checked_tree and deploy_git_need(run.res['worktree'], 'rev-parse', 'HEAD^{tree}') == run.checked_tree:
        deploy_command_step_row(run.res, 'checks', time.monotonic(), 'skip',
             'exactly this state passed the release check')
        run.skip_dependent_downstream = True
        return ''
    try:
        _checks(run.res, run.main, run.profile, run.no_smoke, run.base, run.fast)
    except RuntimeError as err:
        run.stopped = True
        run.error = str(err)
        raise PipelineStop(str(err)) from err
    except Exception as err:  # noqa: BLE001 — a crash propagates, as before
        run.crash = err
        raise PipelineStop(str(err)) from err
    return ''

def _integrate_json_findings(out: str):
    """The last `CLACOTO_JSON:` payload a core check printed, else None."""
    for line in reversed((out or '').splitlines()):
        if line.startswith('CLACOTO_JSON:'):
            try:
                return json.loads(line[len('CLACOTO_JSON:'):])
            except ValueError:
                return None
    return None

def _integrate_core_root(wt: Path, main: Path, profile: dict, base_repo=None):
    """The core checkout whose dev environment runs the integration checks, or None."""
    if base_repo:
        candidate = Path(base_repo)
        if ((candidate / 'src' / 'clacoto' / 'deploy_').is_dir()
                or (candidate / 'hooks' / 'clacoto' / 'deploy_').is_dir()) and (
                candidate / 'pyproject.toml').is_file():
            return candidate.resolve()
    for candidate in (wt, main):
        try:
            if ((candidate / 'src' / 'clacoto' / 'deploy_').is_dir()
                    or (candidate / 'hooks' / 'clacoto' / 'deploy_').is_dir()) and (
                    candidate / 'pyproject.toml').is_file():
                return candidate.resolve()
        except OSError:
            continue
    try:
        found = deploy_baseland_repo(main, profile)
    except Exception:  # noqa: BLE001 — a broken profile falls back to the running layer
        found = None
    if found and ((Path(found) / 'src' / 'clacoto' / 'deploy_').is_dir()
                  or (Path(found) / 'hooks' / 'clacoto' / 'deploy_').is_dir()):
        return Path(found).resolve()
    checkout = config_root_layer_checkout(Path(__file__))
    if checkout and ((Path(checkout) / 'src' / 'clacoto' / 'deploy_').is_dir()
                     or (Path(checkout) / 'hooks' / 'clacoto' / 'deploy_').is_dir()):
        return Path(checkout).resolve()
    return None

def _integrate_checks_launch(core_root: Path, checks_land: Path,
                             base_repo=None, base_sha=None) -> dict:
    """The environment of the core checks: a clean copy of the core with its own packages."""
    extra = {}
    if base_repo is not None:
        extra['base_repo'] = base_repo
    if base_sha is not None:
        extra['base_sha'] = base_sha
    return deploy_baseland_launch(
        core_root, kind='precheck', land_root=checks_land,
        fallback_python=sys.executable, skip=('deploy_lint', 'smoke'), **extra)

def _integrate_check_program(kind: str, skip=()) -> str:
    """The `-c` program for one core check (precheck or smoke)."""
    if kind == 'precheck':
        call = f'deploy_precheck(".", skip={tuple(skip)!r})'
        return ('import json; from clacoto.deploy_.deploy_precheck import deploy_precheck; '
                f'print("CLACOTO_JSON:" + json.dumps({call}))')
    return ('import json; from clacoto.deploy_.deploy_smoke import deploy_smoke; '
            'print("CLACOTO_JSON:" + json.dumps(deploy_smoke(".")))')

def _integrate_work_dir(res: dict) -> Path:
    """The package working directory inside the integration worktree (the subdirectory, if any)."""
    wt = Path(res['worktree'])
    subdir = str(res.get('subdir') or '')
    return (wt / subdir) if subdir else wt


def _checks(res: dict, main: Path, profile: dict, no_smoke: bool, base: Path,
            fast: bool = False, base_repo=None, base_sha=None) -> None:
    """Run the profile's checks in the integration worktree; the first failure stops the run.

    The environment is sanitized (`deploy_profile_env`): inherited `PYTHONPATH`, `PYTHONHOME`,
    `VIRTUAL_ENV`, `PYTEST_*` and the launching project's own settings never reach a check
    unless the command sets them itself.
    With `fast`, the test step runs the `code_deps_tests` selection instead of the whole
    suite — a FULL decision or a command that cannot take paths falls back, with a note.
    """
    wt = Path(res['worktree'])
    work = _integrate_work_dir(res)
    layer = deploy_smoke_applies(work)
    if not (main / DEPLOY_INTEGRATE_PROFILE).is_file() and not layer:
        message = (f'no checks to run: {main / DEPLOY_INTEGRATE_PROFILE} is missing and '
                   f'{main.name} is not a clacoto-layer checkout — write the profile '
                   f'(keys: {", ".join(DEPLOY_INTEGRATE_CHECKS)})')
        deploy_command_step_row(res, 'checks', time.monotonic(), 'fail', message,
         reason='no_profile', error=deploy_command_first_line(message))
        raise RuntimeError(message)
    python = project_setup_python(str(main))
    env = deploy_profile_env()
    bus = Path(f'/run/user/{os.getuid()}/bus')
    if not env.get('DBUS_SESSION_BUS_ADDRESS') and bus.exists():
        env['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={bus}'
    # The suite-run trigger: a pytest launched inside the integration loop is an 'integrate' run
    # (the isolation plugin reads this marker; a bare `pytest` reads 'manual'). Set after the
    # sanitization so it reaches the test step — it is a launcher marker, not a project setting.
    env['CLACOTO_TESTS_TRIGGER'] = 'integrate'
    core_root = _integrate_core_root(work, main, profile, base_repo=base_repo)
    checks_launch = {}
    checks_error = ''
    checks_land = Path(wt).parent / f'{res["repo"]}-checks-land'
    if core_root is not None:
        try:
            launch_args = {}
            if base_repo is not None:
                launch_args['base_repo'] = base_repo
            if base_sha is not None:
                launch_args['base_sha'] = base_sha
            checks_launch = _integrate_checks_launch(core_root, checks_land, **launch_args)
        except (RuntimeError, OSError) as err:
            checks_error = f'core checks environment failed: {err}'
    else:
        checks_error = 'no core checkout found for the checks environment'
    # The layer's src for `{layer_src}` in the profile commands: the holder of the
    # running `clacoto` package (see `_deploy_integrate_layer_src`).
    fill = {'python': python, 'repo': str(main), 'worktree': str(work),
            'layer_src': deploy_meta_layer_src(),
            'memory_max': f'{_deploy_integrate_memory_mib(str(work))}M'}
    base_dep = deploy_baseland_depends(main, profile)
    ignored = [name for name in DEPLOY_INTEGRATE_CHECKS if profile.get(name)]
    if ignored:
        res['ignored_profile_commands'] = ignored
        res.setdefault('notes', []).append(
            'ignored profile commands (the launcher runs the checks): ' + ', '.join(ignored))
    for name in DEPLOY_INTEGRATE_CHECKS:
        started = time.monotonic()
        if name == 'smoke' and no_smoke:
            deploy_command_step_row(res, name, started, 'skip', '--no-smoke')
            continue
        note = ''
        fast_run = False
        selection = None
        scope = ''
        full_run = name == 'test'
        if name == 'test' and fast:
            place = deploy_place(work)
            changed = deploy_place_changed(
                place, deploy_git_need(wt, 'diff', '--name-only', f'{res["default"]}..HEAD').splitlines())
            docs_only = deploy_batch_docs_only(changed)
            if docs_only and not _declared_lints(work):
                # The fast lane's end: a docs/assets-only change has nothing for the suite to
                # execute; the precheck's docs/env/alias checks and `regen_goldens` hold it.
                deploy_command_step_row(res, name, started, 'skip',
                     'fast: docs/assets-only change — the suite adds nothing')
                continue
            decision = {'tests': _declared_lints(work)} if docs_only else _fast_select(
                work, res['default'], python)
            reason = decision.get('unavailable')
            if reason:
                note = f'fast: selector unavailable in the worktree — {reason}; full suite'
                full_run = True
            elif decision.get('full'):
                note = 'fast: full run — ' + '; '.join(decision.get('reasons') or [])
                full_run = True
                scope = str(decision.get('scope') or '')
            else:
                selection = [str(one) for one in decision.get('tests') or []]
                if not selection:
                    selection = [str(one) for one in _declared_lints(work)]
                if not selection:
                    deploy_command_step_row(res, name, started, 'skip', 'fast: no affected tests — step skipped')
                    continue
                note = f'fast: {len(selection)} selected test file(s)'
                fast_run = True
                full_run = False
        # The launcher knows every repository: the interpreter/env/argv are built here from the
        # landing environment and the settings, never from a profile command.
        target_land = (checks_land if core_root is not None
                       and core_root == work.resolve()
                       else Path(wt).parent / f'{res["repo"]}-land')
        try:
            extra = {}
            if base_repo is not None:
                extra['base_repo'] = base_repo
            if base_sha is not None:
                extra['base_sha'] = base_sha
            launch = deploy_baseland_launch(
                work, selection=selection, full=full_run, kind=name, scope=scope,
                land_root=target_land, profile=profile, **extra)
        except (RuntimeError, OSError) as err:
            message = str(err)
            deploy_command_step_row(res, name, started, 'fail', message, reason='launcher',
                 error=deploy_command_first_line(message))
            raise RuntimeError(f'the {name} launcher failed: {message}') from err
        argv = launch['argv']
        if name != 'test':
            if checks_error:
                message = checks_error
                deploy_command_step_row(res, name, started, 'fail', message, reason='launcher',
                     error=deploy_command_first_line(message))
                raise RuntimeError(f'the {name} checks environment failed: {message}')
            checks_python = str(checks_launch['python'])
            if name == 'lint':
                argv = [checks_python, '-m', 'clacoto.deploy_.deploy_lint', '.',
                        '--stage', 'land']
            else:
                skip = ('deploy_lint', 'smoke') if name == 'precheck' else ()
                argv = [checks_python, '-c', _integrate_check_program(name, skip)]
            launch = {**launch, 'argv': argv, 'python': checks_python,
                      'env': checks_launch.get('env') or launch['env']}
        step_env = dict(launch['env'])
        if name == 'test' and full_run:
            step_env[TESTS_BUDGET_FULL_ENV] = '1'
        if name == 'test' and fast_run:
            step_env['CLACOTO_TESTS_FAST'] = '1'
            # The marker rides in from the launching full run's env; a fast run is not full.
            step_env.pop(TESTS_BUDGET_FULL_ENV, None)
        matrix_result = None
        if name == 'test' and deploy_matrix_deps(work, profile):
            # A declared matrix dep runs the profile's test command at its floor and
            # newest clean venvs instead of the single land run.
            matrix_result = deploy_matrix_deps_run(
                work, profile, profile.get('test') or '{python} -m pytest -q',
                fill=fill, env=step_env,
                base_sha=res.get('base_sha') or deploy_git_need(main, 'rev-parse', res['default']),
                land_root=Path(wt).parent / f'{res["repo"]}-land',
                fallback_python=launch['python'], timeout=deploy_command_step_timeout())
            rc = 0 if matrix_result['ok'] else 1
            out = matrix_result.get('log') or ''
        elif name == 'test' and profile.get('test') and not fast_run and not (fast and full_run):
            # A named profile test command runs in the launch environment; the launcher
            # pytest argv is for fast/full selections and profile-less repos.
            rc, out = deploy_command_step_run(deploy_profile_command(profile['test'], fill),
                                 Path(launch['cwd']), step_env)
        elif name == 'test':
            out = ''
            for suite in launch['suites']:
                marks = {key: value for key, value in step_env.items()
                         if launch['env'].get(key) != value}
                env_one = {**suite['env'], **marks}
                if fast_run:
                    env_one.pop(TESTS_BUDGET_FULL_ENV, None)
                rc, said = deploy_command_step_run(suite['argv'], Path(suite['cwd']), env_one)
                out += said
                if rc != 0:
                    break
        else:
            rc, out = deploy_command_step_run(launch['argv'], Path(launch['cwd']), step_env)
        check_note = ''
        if name in ('precheck', 'smoke'):
            findings = _integrate_json_findings(out)
            if isinstance(findings, list):
                stops = [one for one in findings if str(one.get('level') or '') == 'stop']
                notes = [str(one.get('what') or '') for one in findings
                         if one.get('what') and not one.get('level')]
                if stops:
                    rc = 1
                    first_stop = stops[0]
                    check_note = (f'{len(stops)} stop: '
                                  f'{first_stop.get("where", "")} '
                                  f'{first_stop.get("what", "")}').strip()
                elif notes:
                    check_note = '; '.join(notes)
        base_note = ''
        if name == 'test' and base_dep and launch.get('base_sha'):
            base_repo = Path(launch['base_repo'])
            base_branch = deploy_git_need(base_repo, 'rev-parse', '--abbrev-ref', 'HEAD') or 'HEAD'
            res['base_sha'] = launch['base_sha']
            res['base_branch'] = base_branch
            res['base_repo'] = str(base_repo)
            base_note = f'base {base_repo.name} @ {launch["base_sha"]}'
            if launch.get('lock_sha'):
                res['base_lock'] = launch['lock_sha']
                base_note += f' lock {launch["lock_sha"][:12]}'
        argv = launch['argv']
        from clacoto.deploy_.deploy_tests import deploy_tests_memory_stop  # noqa: PLC0415
        memory_stop = deploy_tests_memory_stop(rc, out, launch.get('memory_mib', 3072))
        last = check_note or next((line for line in reversed(out.splitlines()) if line.strip()), '')
        # The test step journals pytest's machine summary ('8204 passed … in 112 s') — counts and
        # duration only, the backfill source for suite-run history. The recognizer checks it: any
        # other output (people's test talk) stays out of the journal, only the log path is kept.
        summary = ''
        if name == 'test':
            from clacoto.tool_.tool_stats_tests import tool_stats_tests_summary_line  # noqa: PLC0415
            summary = tool_stats_tests_summary_line(last)
        if rc != 0:
            log = base / f'{res["repo"]}-integrate-{name}-{time.strftime("%Y%m%d-%H%M%S")}.log'
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(out, encoding='utf-8')
            res['log'] = str(log)
            tail = '\n'.join(out.splitlines()[-DEPLOY_COMMAND_TAIL:])
            matrix_detail = (matrix_result.get('detail', '') + '; '
                             if matrix_result else '')
            deploy_command_step_row(res, name, started, 'fail',
                 matrix_detail + (base_note + '; ' if base_note else '')
                 + (memory_stop + '; ' if memory_stop else '')
                 + f'rc {rc}; full output: {log}',
                 reason=('timeout' if rc is None else
                         'matrix' if matrix_result else 'check_failed'),
                 error=(matrix_result.get('error') if matrix_result else '')
                 or memory_stop or last or deploy_command_first_line(tail))
            if summary:
                res['steps'][-1]['summary'] = summary
            if name == 'test' and fast_run:
                res['steps'][-1]['fast'] = True
            matrix_error = (matrix_result.get('error', '') + '; ' if matrix_result else '')
            raise RuntimeError(f'{name} failed (rc {rc if rc is not None else "timeout"}), '
                               f'{matrix_error}command: {" ".join(argv)}\ntail:\n{tail}\n'
                               f'full output: {log}')
        if matrix_result:
            deploy_command_step_row(res, name, started, 'ok',
                 (note + '; ' if note else '') + matrix_result.get('detail', ''))
        else:
            deploy_command_step_row(res, name, started, 'ok', (note + '; ' if note else '') +
                 (base_note + '; ' if base_note else '') + last[:120])
        if summary:
            res['steps'][-1]['summary'] = summary
        if name == 'test' and fast_run:
            res['steps'][-1]['fast'] = True

def _deploy_integrate_memory_mib(cwd='') -> int:
    """The full-run memory limit in MiB: env > setting > repo pyproject > default."""
    return max(1, int(tests_budget_memory_mib(cwd=cwd)))

def _fast_select_reason(out: str) -> str:
    """The selector's failure reason: its first error line, or the exception after a traceback.

    `_check_run` folds stdout and stderr into one string. A Python failure opens with
    `Traceback (most recent call last):` and puts the useful error last; anything else
    reports its first non-empty line.
    """
    lines = [line.strip() for line in (out or '').splitlines() if line.strip()]
    if not lines:
        return 'no output'
    if lines[0].startswith('Traceback (most recent call last):'):
        return lines[-1]
    return lines[0]

def _fast_select(wt: Path, default: str, python: str):
    """The test selection for the picked change, from the worktree's own `code_deps_tests`.

    The selector runs on the worktree's code (`PYTHONPATH` over its floors) against the
    default branch; a worktree without the module, or a broken answer, is an `unavailable`
    decision carrying its first error line — the caller falls back to the full suite and
    says why.

    ⚠ The selector imports `clacoto` itself, so the path carries the layer's src — the
    checkout or install this integration runs with — beside the worktree's own floors:
    a plugin repository has no `clacoto` under its own floors, and without the layer on
    the path every plugin's selection answers "selector unavailable" and the full suite
    runs. The plugin's own floors (`scripts`, `hooks`) stand in front, so the dependency
    walk resolves the plugin's modules the way its suite imports them.

    ⚠ The selector also imports `clacoto_tools`, which the configured project interpreter
    may not carry: under the Claude plugin environment `CLAUDE_PLUGIN_OPTION_PYTHON` can
    point at a bare system Python while the layer's own interpreter has the tools. A run
    that fails with the missing `clacoto_tools` is therefore retried once on the
    interpreter running this integration (`sys.executable`), which imports the tools. In a
    monorepo worktree the member dir stands on the path in front of the layer, so the
    selector reads the checkout's own tools, not an installed copy.
    """
    paths = [str(wt / 'src'), str(wt), str(wt / 'scripts'), str(wt / 'hooks'),
             str(wt / _TOOLS_MEMBER_DIR), deploy_meta_layer_src()]
    env = {**deploy_profile_env(), 'PYTHONPATH': ':'.join(paths)}
    argv = [python, '-m', 'clacoto.clacoto.code_.code_deps_tests',
            str(wt), '--base', default, '--json']
    rc, out = deploy_command_step_run(argv, wt, env)
    if rc != 0 and python != sys.executable and "No module named 'clacoto_tools" in out:
        rc, out = deploy_command_step_run([sys.executable, *argv[1:]], wt, env)
    if rc != 0:
        return {'unavailable': _fast_select_reason(out)}
    try:
        res = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {'unavailable': _fast_select_reason(out)}
    if not (isinstance(res, dict) and 'tests' in res):
        return {'unavailable': 'the selector answer has no tests'}
    return res

def _fast_test_command(cmd, decision, wt=None):
    """The test command under `--fast`: (command or None to skip, the note for the row, applied).

    The selected paths are appended to the profile command — a shell string gets them
    quoted, an argv list as they stand. A command without `pytest` in it cannot take
    paths: the full suite runs instead, with a note. A FULL decision keeps the command
    and carries the selector's reasons; an empty selection skips the step. In a monorepo
    the selector's `scope` sends the run: a `tools` decision runs the member's own pytest
    inside `clacoto-tools/` (paths member-relative), a `both` decision chains the two
    suites with `&&`. `applied` is True only when the paths actually reached the command —
    the caller marks the subprocess with `CLACOTO_TESTS_FAST` from it, so the run's
    `tests.run` event says honestly whether it was a selected run or a fallback of the
    full suite.
    """
    if decision is None:
        return cmd, 'fast: selector unavailable in the worktree — full suite', False
    reason = decision.get('unavailable')
    if reason:
        return cmd, (f'fast: selector unavailable in the worktree — {reason}; full suite'), False
    scope = decision.get('scope') or 'core'
    member = (Path(wt) / _TOOLS_MEMBER_DIR) if wt and scope in ('tools', 'both') else None
    if member is None or not (member / 'clacoto_tools').is_dir():
        scope = 'core'                             # not a monorepo worktree — the old behaviour

    if decision.get('full'):
        note = 'fast: full run — ' + '; '.join(decision.get('reasons') or [])
        if scope == 'tools':
            return (_member_test_command(cmd, member), f'{note} (tools suite only)', False)
        if scope == 'both':
            return (_core_and_tools_command(cmd, member, ''), f'{note} (both suites)', False)
        return cmd, note, False

    parts = [cmd] if isinstance(cmd, str) else [str(one) for one in cmd]
    tests = decision.get('tests') or _declared_lints(wt)
    if not tests:
        return None, 'fast: no affected tests — step skipped', False
    if not any('pytest' in one for one in parts):
        return cmd, 'fast: the profile test command cannot take paths — full suite', False
    core_tests = [one for one in tests if not one.startswith(f'{_TOOLS_MEMBER_DIR}/')]
    tools_tests = [one[len(_TOOLS_MEMBER_DIR) + 1:] for one in tests
                   if one.startswith(f'{_TOOLS_MEMBER_DIR}/')]
    halves, said = [], []
    if core_tests:
        quoted = ' '.join(shlex.quote(one) for one in core_tests)
        halves.append(f'{cmd} {quoted}' if isinstance(cmd, str) else [*cmd, *core_tests])
        said.append(f'{len(core_tests)} selected test file(s)')
    if tools_tests:
        halves.append(_member_test_command(cmd, member, paths=tools_tests))
        said.append(f'{len(tools_tests)} tools test file(s) in the member suite')
    note = 'fast: ' + '; '.join(said)
    if scope == 'tools':
        return halves[-1], note, True
    if len(halves) == 2 and isinstance(halves[0], str):
        return f'{halves[0]} && {halves[1]}', note, True
    return halves[0], note, True

def _declared_lints(wt) -> list:
    """The one path that runs only the repository's own lints; empty when it declares none."""
    return [TESTS_LINT_FILE] if wt and tests_lint_declared(wt) else []

def _core_and_tools_command(cmd, member: Path, paths: str) -> str:
    """One string running the core suite and then the whole tools suite, `&&`-chained."""
    return f'{cmd} && {_member_test_command(cmd, member, paths=paths)}'

def _member_test_command(cmd, member: Path, paths=''):
    """The profile test command moved into the workspace member: its own pytest config runs.

    `cd` into the member makes it the pytest rootdir (its `[tool.pytest]` wins over the
    root's), and `$PWD` in front of `PYTHONPATH` puts the member's `clacoto_tools` ahead of
    anything the interpreter carries — the member's suite tests the checkout's own tools.
    """
    parts = [str(one) for one in cmd] if not isinstance(cmd, str) else [cmd]
    line = ' '.join(parts)
    start = line.find('pytest')
    if start < 0:
        return f'cd {shlex.quote(str(member))} && {line}'
    run = line[:start].rstrip() + ' ' if line[:start].rstrip() else ''
    rest = line[start:]
    if paths:
        rest += ' ' + ' '.join(shlex.quote(one) for one in paths)
    return (f'cd {shlex.quote(str(member))} && PYTHONPATH="$PWD{os.pathsep}${{PYTHONPATH:-}}" '
            f'{run}{rest}')
