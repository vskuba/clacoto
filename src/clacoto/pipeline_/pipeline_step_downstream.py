"""Step `downstream`: the profile's downstream suites against the candidate build.

Search: downstream suite step, reverse matrix, downstream profile key, candidate build check.
Documentation: pipeline
"""
import os
import time
from pathlib import Path

from clacoto.deploy_.deploy_command import (
    DEPLOY_COMMAND_TAIL,
    deploy_command_check_timeout,
    deploy_command_first_line,
    deploy_command_step_row,
)
from clacoto.deploy_.deploy_git import deploy_git_need
from clacoto.deploy_.deploy_matrix import deploy_matrix_downstream, deploy_matrix_downstream_run
from clacoto.deploy_.deploy_meta import deploy_meta_layer_src
from clacoto.deploy_.deploy_profile import deploy_profile_env
from clacoto.project.project_setup import project_setup_python
from clacoto.deploy_.deploy_command import deploy_command_phase
from clacoto.pipeline_.pipeline import PipelineStop


def pipeline_step_downstream(run) -> str:
    """Run the downstream suites, or skip when the profile names none.

    Search: downstream step, downstream suites against candidate.
    """
    if run.skip_dependent_downstream:
        return ''
    try:
        deploy_command_phase(run.res, 'downstream', _downstream, run.res, run.main, run.profile, run.base)
    except RuntimeError as err:
        run.stopped = True
        run.error = str(err)
        raise PipelineStop(str(err)) from err
    except Exception as err:  # noqa: BLE001 — a crash propagates, as before
        run.crash = err
        raise PipelineStop(str(err)) from err
    return ''


def _downstream(res: dict, main: Path, profile: dict, base: Path) -> None:
    """Run the profile's downstream suites against the candidate build (the reverse matrix).

    Search: downstream suite step, run downstream suite against candidate tools, reverse
    compatibility check on a tools land, downstream profile key.

    The `downstream` profile key lists `{repo, suite}` entries; each suite runs in a clean
    land-owned venv carrying the candidate tree at the integrated HEAD, with the downstream
    checkout's own code and interpreter bridge on the path. The first red downstream stops the
    run like any check, with its log saved and the downstream named. No `downstream` key — the
    step skips with a note.
    """
    started = time.monotonic()
    try:
        specs = deploy_matrix_downstream(main, profile)
    except RuntimeError as err:
        message = str(err)
        deploy_command_step_row(res, 'downstream', started, 'fail', message, reason='downstream',
             error=deploy_command_first_line(message))
        raise RuntimeError(f'downstream matrix failed: {message}') from err
    if not specs:
        deploy_command_step_row(res, 'downstream', started, 'skip', 'not in the profile')
        return
    wt = Path(res['worktree'])
    env = deploy_profile_env()
    bus = Path(f'/run/user/{os.getuid()}/bus')
    if not env.get('DBUS_SESSION_BUS_ADDRESS') and bus.exists():
        env['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={bus}'
    env['CLACOTO_TESTS_TRIGGER'] = 'integrate'
    fill = {'repo': str(main), 'worktree': str(wt), 'base': str(wt),
            'layer_src': deploy_meta_layer_src()}
    try:
        got = deploy_matrix_downstream_run(
            wt, specs, fill=fill, env=env,
            base_sha=(res.get('base_sha')
                      or deploy_git_need(main, 'rev-parse', res['default'])),
            candidate_ref=deploy_git_need(wt, 'rev-parse', 'HEAD'),
            land_root=Path(wt).parent / f'{res["repo"]}-land',
            fallback_python=project_setup_python(str(main)),
            timeout=deploy_command_check_timeout())
    except (RuntimeError, OSError) as err:
        message = str(err)
        deploy_command_step_row(res, 'downstream', started, 'fail', message, reason='downstream',
             error=deploy_command_first_line(message))
        raise RuntimeError(f'downstream matrix failed: {message}') from err
    if not got['ok']:
        log = base / f'{res["repo"]}-integrate-downstream-{time.strftime("%Y%m%d-%H%M%S")}.log'
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(got.get('log') or '', encoding='utf-8')
        res['log'] = str(log)
        tail = '\n'.join((got.get('log') or '').splitlines()[-DEPLOY_COMMAND_TAIL:])
        deploy_command_step_row(res, 'downstream', started, 'fail',
             (got.get('detail') or '') + f'; full output: {log}',
             reason='downstream', error=got.get('error') or deploy_command_first_line(tail))
        raise RuntimeError(f'downstream failed: {got.get("error", "")}\n'
                           f'tail:\n{tail}\nfull output: {log}')
    deploy_command_step_row(res, 'downstream', started, 'ok', got.get('detail', ''))
