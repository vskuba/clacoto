"""Step `worktree`: reuse or create the stable integration worktree and align its scratch.

Search: integration worktree, reuse worktree, align scratch branch, kept picks patch-id.
Documentation: pipeline
"""
import time
from pathlib import Path

from clacoto.deploy_.deploy_command import deploy_command_step_row
from clacoto.deploy_.deploy_counters import DEPLOY_COUNTERS_COMMIT_MARK
from clacoto.deploy_.deploy_git import deploy_git_need, deploy_git_pick_env
from clacoto.deploy_.deploy_place import deploy_place
from clacoto_tools.git_.git_command import git_command_ask, git_command_run
from clacoto_tools.git_.git_commit import git_commit_patch_ids
from clacoto_tools.git_.git_ref import (
    git_ref_ahead_shas,
    git_ref_fast_forward,
    git_ref_is_ancestor,
    git_ref_reset_hard,
)
from clacoto_tools.git_.git_worktree import git_worktree_create, git_worktree_reuse
from clacoto.deploy_.deploy_command import deploy_command_phase
from clacoto.pipeline_.pipeline import PipelineStop




def pipeline_step_worktree(run) -> str:
    """Reuse or create the stable integration worktree and align its scratch branch.

    Search: worktree step, integration worktree.
    """
    try:
        deploy_command_phase(run.res, 'worktree', _worktree, run.res, run.main, run.base_tip, run.shas, run.profile)
    except RuntimeError as err:
        run.stopped = True
        run.error = str(err)
        raise PipelineStop(str(err)) from err
    except Exception as err:  # noqa: BLE001 — a crash propagates, as before
        run.crash = err
        raise PipelineStop(str(err)) from err
    return ''


def _worktree(res: dict, main: Path, base_tip: str, shas: list, profile: dict) -> None:
    """Reuse or create the stable integration worktree and align its scratch branch."""
    started = time.monotonic()
    wt = Path(res['worktree'])
    git_root = Path(deploy_place(main)['git_root'])
    if wt.exists():
        detail = git_worktree_reuse(git_root, wt, res['branch'])
    else:
        git_worktree_create(git_root, wt, res['branch'], res['default'])
        detail = 'created'
    if deploy_git_need(wt, 'rev-parse', 'HEAD') == base_tip:
        detail += f', at {res["default"]} {base_tip[:12]}'
    else:
        detail += ', ' + _align_scratch(res, wt, base_tip, shas, profile)
    deploy_command_step_row(res, 'worktree', started, 'ok', detail)

def _align_scratch(res: dict, wt: Path, base_tip: str, shas: list, profile: dict) -> str:
    """Tell the branch's commits ahead of the default: keep this run's own picks, drop the rest.

    A rerun after a failed run must neither pick the same change twice nor conflict with it:
    an ahead commit whose patch-id equals a requested ref's patch-id is KEPT (`res['kept']`,
    the pick step recognises it by the same id), while any OTHER commit ahead belongs to an
    older unrelated run: the scratch branch is reset to the default and the note lists what was
    dropped — those commits still live in their source branches. The loop's own `counters`
    commit (`DEPLOY_COUNTERS_COMMIT_MARK`) is not a requested ref but is this work's: it is
    kept along the picks (the repair pass recognises its own result and skips), and never
    counts as a leftover. Returns the row's note.
    """
    ahead = git_ref_ahead_shas(wt, res['default'])
    if not ahead:                       # the branch is only behind — a plain fast-forward
        git_ref_fast_forward(wt, res['default'])
        return f'fast-forwarded to {res["default"]} {base_tip[:12]}'
    own = [one for one in ahead
           if deploy_git_need(wt, 'show', '-s', '--format=%s', one).startswith(DEPLOY_COUNTERS_COMMIT_MARK)]
    foreign = [one for one in ahead if one not in own]
    ids = git_commit_patch_ids(wt, [*ahead, *shas])
    want = {ids[one] for one in shas if ids.get(one)}
    kept = [one for one in foreign if ids.get(one) and ids[one] in want]
    if len(kept) < len(foreign):
        note = _commits_note(wt, ahead)                  # read it before the reset buries it
        git_ref_reset_hard(wt, res['default'])
        res['kept'] = []
        return (f'reset to {res["default"]} {base_tip[:12]} — dropped {len(ahead)} leftover '
                f'commit(s) of earlier runs (they still live in their source branches): {note}')
    if not git_ref_is_ancestor(wt, res['default']):
        # The default moved under the kept picks — replay them onto its new tip; a replay that
        # conflicts is not worth arguing about: reset, the pick step redoes them in order.
        fork = deploy_git_need(wt, 'merge-base', res['default'], 'HEAD')
        rc, _, _ = git_command_run(wt, 'rebase', '--onto', base_tip, fork,
                                   env=deploy_git_pick_env(wt, profile))
        if rc != 0:
            git_command_ask(wt, 'rebase', '--abort')
            git_ref_reset_hard(wt, res['default'])
            res['kept'] = []
            return (f'reset to {res["default"]} {base_tip[:12]} — the already-picked commits '
                    'did not replay onto the moved branch, they are picked again')
        res['kept'] = [one for one in git_ref_ahead_shas(wt, res['default']) if one not in own]
        return (f'kept {len(kept)} already-picked commit(s), replayed onto '
                f'{res["default"]} {base_tip[:12]}')
    res['kept'] = kept
    note = f'kept {len(kept)} already-picked commit(s) ahead of {res["default"]}'
    return note + (f', kept {len(own)} counters commit(s)' if own else '')

def _commits_note(wt, shas) -> str:
    """The commits as `'<sha> <subject>'`, joined — what a reset dropped, named one by one."""
    return '; '.join(deploy_git_need(wt, 'show', '-s', '--format=%h %s', one)[:90] for one in shas)
