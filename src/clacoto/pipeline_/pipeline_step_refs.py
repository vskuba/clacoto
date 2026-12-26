"""Step `refs`: expand refs to commits and refuse merge commits before any work.

Search: expand refs to commits, merge commit guard, refs tips, unknown ref.
Documentation: pipeline
"""
from pathlib import Path

from clacoto_tools.git_.git_command import git_command_ask
from clacoto_tools.git_.git_ref import git_ref_ahead_shas, git_ref_default_branch, git_ref_exists
import time
from clacoto.deploy_.deploy_command import deploy_command_first_line, deploy_command_step_row
from clacoto.pipeline_.pipeline import PipelineStop




def _merge_commit_guard(main: Path, refs: list) -> None:
    """Refuse a ref carrying a merge commit before any work, with the way out.

    git cherry-pick cannot pick a merge commit (it answers `is a merge but no -m option was
    given` only after the worktree and the picks started). The branch must be linearized
    first; the way out is named at once, in the first second of the run.
    """
    default = git_ref_default_branch(main)
    for ref in refs:
        merges = []
        if git_ref_exists(main, f'refs/heads/{ref}'):
            merges = [one for one in (git_command_ask(
                main, 'rev-list', '--merges', f'{default}..{ref}') or '').split() if one]
        else:
            sha = git_command_ask(main, 'rev-parse', '--verify', f'{ref}^{{commit}}') or ''
            parents = (git_command_ask(main, 'rev-list', '--parents', '-n', '1', sha) or '').split()
            if sha and len(parents) > 2:
                merges = [sha]
        if not merges:
            continue
        short = merges[0][:12]
        raise RuntimeError(
            f'{ref}: commit {short} is a merge commit — git cherry-pick cannot pick a merge '
            f'commit. Linearize the branch first: git rebase --onto {default} '
            f'$(git merge-base {default} {ref}) {ref}, or pass the non-merge commits '
            f'(git log --no-merges --reverse --format=%H {default}..{ref})')

def pipeline_step_refs(run) -> str:
    """Expand the refs to commits, oldest first; an unknown ref stops the run.

    Search: refs step, expand refs.
    """
    try:
        run.shas, run.notes = _expand_refs(run.main, run.res['default'], run.refs)
    except RuntimeError as err:
        deploy_command_step_row(run.res, 'pick', time.monotonic(), 'fail', str(err),
             reason='ref_expand', error=deploy_command_first_line(str(err)))
        run.stopped = True
        run.error = str(err)
        raise PipelineStop(str(err)) from err
    return ''


def _expand_refs(main: Path, default: str, refs: list) -> tuple:
    """The refs as commits, oldest first: a local branch becomes its commits ahead of the default.

    Returns:
        `([sha], [note])` — the note per branch that carried nothing; an unknown ref raises.
    """
    shas, notes = [], []
    for ref in refs:
        if git_ref_exists(main, f'refs/heads/{ref}'):
            ahead = git_ref_ahead_shas(main, default, ref)
            if not ahead:
                notes.append(f'{ref}: nothing ahead of {default}')
            shas += ahead
        else:
            sha = git_command_ask(main, 'rev-parse', '--verify', f'{ref}^{{commit}}')
            if not sha:
                raise RuntimeError(f'unknown ref {ref!r} in {main}')
            shas.append(sha)
    return shas, notes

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
