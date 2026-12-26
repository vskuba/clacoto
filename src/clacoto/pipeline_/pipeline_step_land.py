"""Step `land`: fast-forward the default branch of the main checkout, when it is safe.

Search: fast forward default branch, land integration branch, dirty main checkout, default moved.
Documentation: pipeline
"""
import time
from pathlib import Path

from clacoto.deploy_.deploy_command import deploy_command_step_row
from clacoto_tools.git_.git_command import git_command_ask
from clacoto_tools.git_.git_ref import git_ref_branch, git_ref_fast_forward, git_ref_rev_parse
from clacoto.deploy_.deploy_git import deploy_git_need
from clacoto.deploy_.deploy_command import deploy_command_phase
from clacoto.pipeline_.pipeline import PipelineStop


def pipeline_step_land(run) -> str:
    """Fast-forward the default branch when the main checkout is clean and unmoved.

    Search: land step, fast-forward default branch.
    """
    if not run.land:
        run.res['head'] = deploy_git_need(run.res['worktree'], 'rev-parse', 'HEAD')
        deploy_command_step_row(run.res, 'land', time.monotonic(), 'skip',
             f'not requested; {run.res["branch"]} at {run.res["head"][:12]}')
        return ''
    try:
        deploy_command_phase(run.res, 'land', _land, run.res, run.main, run.base_tip)
    except RuntimeError as err:
        run.stopped = True
        run.error = str(err)
        raise PipelineStop(str(err)) from err
    except Exception as err:  # noqa: BLE001 — a crash propagates, as before
        run.crash = err
        raise PipelineStop(str(err)) from err
    return ''


def _land(res: dict, main: Path, base_tip: str) -> None:
    """Fast-forward the default branch of the MAIN checkout — only when it is safe.

    Dirty means TRACKED changes only: an ff-only merge does not touch untracked files
    (another session's notes, a stray worktree directory), and git itself refuses the
    merge when an untracked file would be overwritten.
    """
    started = time.monotonic()
    if git_command_ask(main, 'status', '--porcelain', '--untracked-files=no'):
        raise RuntimeError(f'the main checkout {main} is dirty (tracked changes) — refusing to land')
    here = git_ref_branch(main)
    if here != res['default']:
        raise RuntimeError(f'the main checkout is on {here!r}, not {res["default"]!r} — refusing to land')
    now = git_ref_rev_parse(main, res['default'])
    if now != base_tip:
        raise RuntimeError(f'{res["default"]} moved during the run '
                           f'({base_tip[:12]} -> {now[:12]}) — refusing to land')
    git_ref_fast_forward(main, res['branch'])
    res['head'] = git_ref_rev_parse(main, 'HEAD')
    ahead = res.get('ahead') or []
    detail = (f'landed {len(ahead)} commit(s): ' + '; '.join(ahead) + '; ' if ahead else 'landed; ')
    deploy_command_step_row(res, 'land', started, 'ok', f'{detail}HEAD {res["head"][:12]}')
