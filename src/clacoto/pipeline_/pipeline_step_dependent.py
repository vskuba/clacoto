"""Step `dependent`: extension tests against the integrated base.

Search: dependent tests step, extension tests against worktree, clacoto base dependent.
Documentation: pipeline
"""
import os
import time
from pathlib import Path

from clacoto.deploy_.deploy_baseland import deploy_baseland_launch
from clacoto.deploy_.deploy_command import (
    DEPLOY_COMMAND_TAIL,
    deploy_command_step_run,
    deploy_command_first_line,
    deploy_command_step_row,
)
from clacoto.deploy_.deploy_dependent import deploy_dependent_plans  # noqa: F401 — the tests patch it
from clacoto.deploy_.deploy_git import deploy_git_need
from clacoto.deploy_.deploy_profile import deploy_profile_env
from clacoto.deploy_.deploy_command import deploy_command_phase
from clacoto.pipeline_.pipeline import PipelineStop


def pipeline_step_dependent(run) -> str:
    """Run the dependent extension tests, or skip when none are declared.

    Search: dependent step, extension tests against integrated base.
    """
    if run.skip_dependent_downstream:
        return ''
    try:
        deploy_command_phase(run.res, 'dependent', _dependent, run.res, run.main, run.base)
    except RuntimeError as err:
        run.stopped = True
        run.error = str(err)
        raise PipelineStop(str(err)) from err
    except Exception as err:  # noqa: BLE001 — a crash propagates, as before
        run.crash = err
        raise PipelineStop(str(err)) from err
    return ''


def _dependent(res: dict, main: Path, base: Path, skip_roots=None) -> None:
    """Run the dependent tests the discovered extensions declare, against the integrated worktree.

    Search: integration dependent tests step, run extension dependent tests against the worktree,
    catch an extension contract break before landing.

    The repositories are the neighbours of the base that declare `[tool.clacoto.tests]`
    (`deploy_tests_roots`), each with the files it lists under `dependent_tests`. They run in an
    environment the landing builds: the repository's pinned dependencies with the integrated
    worktree in front, never the installed snapshot. Nobody declares files — the step skips with
    a note. The first red repository stops the run with its saved log.
    """
    if not (main / 'src' / 'clacoto' / 'clacoto').is_dir():
        # Dependent tests pin an extension against the BASE; integrating any other repo (an
        # extension, a project) cannot break that contract, so the step stays out of its way.
        deploy_command_step_row(res, 'dependent', time.monotonic(), 'skip', 'not the clacoto base: no dependent tests')
        return
    from clacoto.deploy_.deploy_tests import (  # noqa: PLC0415
        deploy_tests_config, deploy_tests_roots)
    roots = deploy_tests_roots(main)[1:]
    skip = {str(Path(one).resolve()) for one in skip_roots or ()}
    skip_names = {Path(one).name for one in skip_roots or ()}
    declared = [(root, deploy_tests_config(root).get('files') or []) for root in roots
                if str(root.resolve()) not in skip and root.name not in skip_names]
    declared = [(root, files) for root, files in declared if files]
    if not declared:
        deploy_command_step_row(res, 'dependent', time.monotonic(), 'skip',
             'no extension names test files in [tool.clacoto.tests]')
        return
    wt = Path(res['worktree'])
    base_sha = deploy_git_need(wt, 'rev-parse', 'HEAD')
    env = deploy_profile_env()
    bus = Path(f'/run/user/{os.getuid()}/bus')
    if not env.get('DBUS_SESSION_BUS_ADDRESS') and bus.exists():
        env['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={bus}'
    env['CLACOTO_TESTS_TRIGGER'] = 'integrate'
    ran = 0
    for root, files in declared:
        started = time.monotonic()
        try:
            launch = deploy_baseland_launch(
                root, selection=files, base_repo=wt, base_sha=base_sha,
                land_root=base / f'{root.name}-land', profile=None)
        except (RuntimeError, OSError) as err:
            message = str(err)
            deploy_command_step_row(res, 'dependent', started, 'fail', f'{root.name}: {message}',
                 reason='base_dependency', error=deploy_command_first_line(message))
            raise RuntimeError(f'land environment for dependent tests of {root.name} failed: '
                               f'{message}') from err
        ran += 1
        step_env = dict(launch['env'])
        rc, out = deploy_command_step_run(launch['argv'], Path(launch['cwd']), step_env)
        last = next((line for line in reversed(out.splitlines()) if line.strip()), '')
        if rc != 0:
            log = base / f'{res["repo"]}-integrate-dependent-{root.name}-' \
                       f'{time.strftime("%Y%m%d-%H%M%S")}.log'
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(out, encoding='utf-8')
            res['log'] = str(log)
            tail = '\n'.join(out.splitlines()[-DEPLOY_COMMAND_TAIL:])
            deploy_command_step_row(res, 'dependent', started, 'fail', f'{root.name}: rc {rc}; full output: {log}',
                 reason='timeout' if rc is None else 'dependent',
                 error=last or deploy_command_first_line(tail))
            raise RuntimeError(f'dependent tests of {root.name} failed '
                               f'(rc {rc if rc is not None else "timeout"}), '
                               f'command: {" ".join(launch["argv"])}\ntail:\n{tail}\n'
                               f'full output: {log}')
        deploy_command_step_row(res, 'dependent', started, 'ok', f'{root.name}: {last[:100]}')
    if not ran:
        deploy_command_step_row(res, 'dependent', time.monotonic(), 'skip',
             'no extension provided test files in [tool.clacoto.tests]')
