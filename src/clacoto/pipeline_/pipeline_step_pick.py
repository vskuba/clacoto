"""Step `pick`: cherry-pick the resolved commits onto the integration branch.

Search: cherry-pick onto integration branch, pick conflict auto-resolve, counters merge pick.
Documentation: pipeline
"""
import time
from pathlib import Path

from clacoto.deploy_.deploy_command import deploy_command_step_row
from clacoto.deploy_.deploy_counters import deploy_counters_merge
from clacoto.deploy_.deploy_git import deploy_git_pick_env
from clacoto.project.project_setup import project_setup_python
from clacoto_tools.git_.git_commit import git_commit_patch_id, git_commit_patch_ids
from clacoto_tools.git_.git_pick import git_pick_apply
from clacoto_tools.git_.git_ref import git_ref_is_ancestor
from clacoto.deploy_.deploy_command import deploy_command_phase
from clacoto.pipeline_.pipeline import PipelineStop




def pipeline_step_pick(run) -> str:
    """Cherry-pick the resolved commits onto the integration branch.

    Search: pick step, cherry-pick resolved commits.
    """
    try:
        deploy_command_phase(run.res, 'pick', _pick, run.res, run.main, run.shas, run.notes, run.profile)
    except RuntimeError as err:
        run.stopped = True
        run.error = str(err)
        raise PipelineStop(str(err)) from err
    except Exception as err:  # noqa: BLE001 — a crash propagates, as before
        run.crash = err
        raise PipelineStop(str(err)) from err
    return ''


def _pick(res: dict, main: Path, shas: list, notes: list, profile: dict) -> None:
    """Cherry-pick the resolved commits onto the integration branch; the picks a failed run left
    on the branch are recognised by patch-id and skipped, mechanical conflicts are
    auto-resolved, shared-counter conflicts are merged by rule, conflicts wholly in generated
    docs are regenerated, the rest abort and are reported."""
    started = time.monotonic()
    wt = res['worktree']
    kept_ids = {one for one in git_commit_patch_ids(wt, res['kept']).values() if one}
    env = deploy_git_pick_env(wt, profile)
    python = project_setup_python(str(main))
    picked = []
    for sha in shas:
        got = _pick_one(res, wt, sha, kept_ids, env, python, notes)
        if got:
            picked.append(sha)
    res['picked'] = picked
    deploy_command_step_row(res, 'pick', started, 'ok',
         '; '.join([f'{len(picked)} commit(s) onto {res["branch"]}', *notes]))

def _pick_one(res: dict, wt, sha, kept_ids, env, python, notes) -> bool:
    """One commit onto the integration branch; True when it became a new commit there.

    Already-in-branch and already-picked twins skip with a note; a conflict goes through the
    mechanical resolver, then the shared-counter rules and the generated-docs regeneration
    (`deploy_.deploy_counters` wraps `deploy_.deploy_regen`); anything left raises with the
    conflict report — the caller decides (single mode stops, a batch skips its branch).
    """
    if git_ref_is_ancestor(wt, sha):
        where = (f'already in {res["default"]}' if git_ref_is_ancestor(wt, sha, res['default'])
                 else f'already on {res["branch"]} (ahead of {res["default"]})')
        notes.append(f'{sha[:12]}: {where} — skipped')
        return False
    if kept_ids and git_commit_patch_id(wt, sha) in kept_ids:
        # The worktree step kept this ref's twin ahead of the default — re-picking it would
        # only conflict with it.
        notes.append(f'{sha[:12]}: already picked on {res["branch"]} '
                     f'(ahead of {res["default"]}) — skipped')
        return False
    merged = {}

    def _resolve(repo):
        got = deploy_counters_merge(repo, python=python)
        merged['notes'] = got['merged']
        return got['files'] if got['ok'] else None

    got = git_pick_apply(wt, sha, env=env, regen=_resolve)
    if got['status'] == 'empty':
        notes.append(f'{sha[:12]}: already applied — skipped')
        return False
    if got['status'] == 'emptied':
        notes.append(f'{sha[:12]}: already applied — skipped (the union emptied the pick)')
        return False
    for one in merged.get('notes') or []:
        notes.append(f'{sha[:12]}: counters: {one["what"]}')
    if got['resolved_hunks']:
        notes.append(f'{sha[:12]}: auto-resolved {got["resolved_hunks"]} hunk(s)')
    if got.get('regenerated'):
        notes.append(f'{sha[:12]}: regenerated: {", ".join(got["regenerated"])}')
    return True
