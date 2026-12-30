"""Step `counters`: the drift pass after the picks — counters, generated docs, goldens.

Search: repair shared counters after picks, counter drift commit, regenerated docs on integrate.
Documentation: pipeline
"""
import time
from pathlib import Path

from clacoto.deploy_.deploy_command import DEPLOY_COMMAND_GIT_TIMEOUT, deploy_command_first_line, deploy_command_step_row
from clacoto.deploy_.deploy_counters import DEPLOY_COUNTERS_COMMIT_MARK, deploy_counters_repair
from clacoto.deploy_.deploy_git import deploy_git_commit_env
from clacoto_tools.git_.git_ref import git_ref_ahead, git_ref_ahead_shas, git_ref_exists
from clacoto.project.project_setup import project_setup_python
from clacoto_tools.git_.git_command import git_command_ask, git_command_need, git_command_run
from clacoto.deploy_.deploy_command import deploy_command_phase
from clacoto.pipeline_.pipeline import PipelineStop


def pipeline_step_counters(run) -> str:
    """Repair the shared counters after the picks, committing the drift as one commit.

    Search: counters step, drift pass after picks.
    """
    try:
        deploy_command_phase(run.res, 'counters', _counters_phase, run.res, run.main, run.profile, _refs_tips(run.main, run.res['default'], run.refs))
        # What a landing would bring, set before the checks and the bump read it.
        run.res['ahead'] = git_ref_ahead(run.res['worktree'], run.res['default'])
    except RuntimeError as err:
        run.stopped = True
        run.error = str(err)
        raise PipelineStop(str(err)) from err
    except Exception as err:  # noqa: BLE001 — a crash propagates, as before
        run.crash = err
        raise PipelineStop(str(err)) from err
    return ''


def _counters_phase(res: dict, main: Path, profile: dict, sides: list) -> None:
    """The drift pass after the picks: counters, generated docs, goldens — one commit.

    Search: repair shared counters after picks, commit regenerated docs on integrate, golden
    regeneration step, counter drift commit.

    `deploy_.deploy_counters.deploy_counters_repair` applies the drift rules to the merged
    tree (level follows the names union, version follows the default branch, the generated
    pages/blocks/About copies re-render, the profile's `regen_goldens` command runs). What
    moved is committed as ONE `chore: shared counters resolved for the integrated set`
    commit with the profile identity, so the checks that follow, the identity step and the
    landing all see the same tree; the next run's scratch alignment recognises the commit by
    its subject and keeps it. A golden-command failure is this step's failure — the batch
    treats it as a red cycle; nothing is half-committed.
    """
    started = time.monotonic()
    wt = Path(res['worktree'])
    subdir = str(res.get('subdir') or '')
    work = (wt / subdir) if subdir else wt
    python = project_setup_python(str(main))
    # The worktree's OWN profile goes to the golden step (the `profile` above is the main
    # checkout's, for the commit identity): the counters read it here, never import back.
    from clacoto.deploy_.deploy_integrate import deploy_integrate_profile  # noqa: PLC0415
    got = deploy_counters_repair(work, base=res['default'], python=python, sides=sides,
                                 profile=deploy_integrate_profile(work))
    if got['error']:
        deploy_command_step_row(res, 'counters', started, 'fail', got['error'],
             reason='counters', error=deploy_command_first_line(got['error']))
        raise RuntimeError(f'counters step failed: {got["error"]}')
    dirty = bool(git_command_ask(wt, 'status', '--porcelain'))
    if not (got['changes'] or got['regenerated'] or dirty):
        deploy_command_step_row(res, 'counters', started, 'skip', 'the counters agree with the default branch')
        return
    env = deploy_git_commit_env(wt, profile)
    git_command_need(wt, 'add', '-A', env=env)
    commit = ''
    if git_command_run(wt, 'diff', '--cached', '--quiet', env=env,
                       timeout=DEPLOY_COMMAND_GIT_TIMEOUT)[0] != 0:
        git_command_need(wt, 'commit', '-q', '-m', DEPLOY_COUNTERS_COMMIT_MARK, env=env)
        commit = git_command_ask(wt, 'rev-parse', '--short', 'HEAD')
    bits = [f'{one["file"]}: {one["what"]}' for one in got['changes']]
    if got['regenerated']:
        bits.append('regenerated: ' + ', '.join(got['regenerated']))
    if commit:
        bits.append(f'committed {commit}')
    deploy_command_step_row(res, 'counters', started, 'ok', '; '.join(bits) or 'the tree was refreshed')


def _refs_tips(main: Path, default: str, refs: list) -> list:
    """The tip commit of each ref: the side states the counter drift rules compare against.

    A branch's side is its newest commit ahead of the default (a branch that already merged
    contributes nothing — its names are the default's own); a bare sha is its own side.
    """
    out = []
    for ref in refs:
        if git_ref_exists(main, f'refs/heads/{ref}'):
            ahead = git_ref_ahead_shas(main, default, ref)
            if ahead:
                out.append(ahead[-1])
        else:
            sha = git_command_ask(main, 'rev-parse', '--verify', f'{ref}^{{commit}}')
            if sha:
                out.append(sha)
    return out
