"""Cherry-pick a commit with its conflict handling: mechanical hunks resolved, the rest aborted.

Search: cherry-pick with abort and continue, cherry-pick auto-resolve conflict,
Documentation: git_conflict
cherry-pick skip an empty pick, cherry-pick conflict files and hunks.

A cherry-pick that conflicts is not always a human's job: both sides often appended at the same
spot (`git_.git_conflict` resolves those mechanically). This module runs one pick and, on a
conflict, tries the mechanical resolver first — a fully resolved pick is staged and continued
(the author stays the original's, the committer comes from the environment), an unresolved one
is aborted and reported with git's own words and the conflict report. An empty pick (the change
already applied under another sha) is skipped, not failed. The caller keeps the loop, the order
and the report; this module owns the single pick and its abort/continue/skip.

A caller that knows how to regenerate the conflicted content (the integrate loop's generated
docs, `deploy_.deploy_regen`) passes a `regen` callback: when the mechanical resolver cannot
finish the pick, the callback may resolve the rest by regeneration and name the files it
rewrote — those are staged and continued the same way, and the result carries them as
`regenerated`. A callback refusal (None, an empty list, a raised error, or markers left
behind) changes nothing: the pick aborts with the original conflict report.
"""
import os

from pathlib import Path

from clacoto_tools.git_.git_command import git_command_need
from clacoto_tools.git_.git_conflict import git_conflict_format, git_conflict_resolve
from clacoto_tools.git_.git_ref import git_ref_exists


def git_pick_apply(repo, sha, env=None, regen=None) -> dict:
    """Cherry-pick one commit; mechanical conflicts auto-resolved, the rest aborted and reported.

    Search: cherry-pick with abort and continue, cherry-pick auto-resolve a conflict,
    pick a commit onto a branch, cherry-pick skip an empty pick, cherry-pick regenerate
    generated content.

    Args:
        repo: the worktree to pick into.
        sha: the commit to pick.
        env: environment for the pick (the committer identity); None — the process one.
        regen: optional callback(repo) tried when the mechanical resolver cannot finish the
            pick: it resolves the conflicts by regenerating generated content and returns
            the files it rewrote (None/[] — it cannot). The integrate loop passes
            `deploy_.deploy_regen.deploy_regen_conflicts`; without it nothing changes.

    Returns:
        `{'status', 'resolved_hunks', 'regenerated'}` — `status` is `picked` (a clean pick, or
        one the resolver/regeneration finished, `resolved_hunks` then counts the mechanical
        hunks), `empty` (the change was already applied, skipped) or `emptied` (the resolution
        emptied the pick, skipped); `regenerated` lists the files the regen callback rewrote
        (empty when none was used).

    Raises:
        RuntimeError: the pick conflicted beyond the mechanical kinds and regeneration, or a
        continue failed — the pick is aborted and the message carries git's words and the
        conflict report.
    """
    try:
        git_command_need(repo, 'cherry-pick', sha, env=env)
        return {'status': 'picked', 'resolved_hunks': 0, 'regenerated': []}
    except RuntimeError as err:
        if 'empty' in str(err):
            # The same change under another sha (a rebased twin): nothing to apply.
            git_pick_skip(repo)
            return {'status': 'empty', 'resolved_hunks': 0, 'regenerated': []}
        conflicts = git_pick_conflicts(repo)
        resolution = _auto_resolve(repo, conflicts)
        mechanical = resolution is not None and resolution['ok'] and resolution['files']
        regenerated = [] if mechanical else _regen_resolve(repo, regen)
        if regenerated and any(hunks for _, hunks in git_pick_conflicts(repo)):
            regenerated = []                    # markers survived the callback — not resolved
        if not mechanical and not regenerated:
            if git_ref_exists(repo, 'CHERRY_PICK_HEAD'):
                git_pick_abort(repo)
            if resolution is not None:
                report = git_conflict_format(resolution)
            else:
                report = '\n'.join(f'  {file}: {hunks} hunk(s)' for file, hunks in conflicts)
            raise RuntimeError(f'cherry-pick {sha[:12]} failed: {err}'
                               + (f'\n{report}' if report else '')) from err
        git_command_need(repo, 'add', '-u')
        if regenerated:
            git_command_need(repo, 'add', '--', *regenerated)
        try:
            # GIT_EDITOR keeps the original message; the author stays the original's,
            # the committer comes from `env`.
            git_command_need(repo, 'cherry-pick', '--continue',
                             env={**os.environ, **(env or {}), 'GIT_EDITOR': 'true'})
        except RuntimeError as bad:
            if 'empty' in str(bad):
                git_pick_skip(repo)
                return {'status': 'emptied', 'resolved_hunks': 0, 'regenerated': []}
            if git_ref_exists(repo, 'CHERRY_PICK_HEAD'):
                git_pick_abort(repo)
            raise RuntimeError(f'cherry-pick {sha[:12]} continue failed after '
                               f'auto-resolve: {bad}') from bad
        hunks = resolution['resolved_hunks'] if resolution is not None else 0
        return {'status': 'picked', 'resolved_hunks': hunks, 'regenerated': regenerated}


def git_pick_abort(repo) -> None:
    """Abort the cherry-pick in progress, restoring the branch (`cherry-pick --abort`).

    Search: abort a cherry-pick, roll back a conflicted pick.
    """
    git_command_need(repo, 'cherry-pick', '--abort')


def git_pick_continue(repo, env=None) -> None:
    """Continue a cherry-pick whose conflicts are staged (`cherry-pick --continue`).

    Search: continue a cherry-pick, finish a resolved pick.
    """
    git_command_need(repo, 'cherry-pick', '--continue', env=env)


def git_pick_skip(repo) -> None:
    """Skip the current commit of a cherry-pick sequence (`cherry-pick --skip`).

    Search: skip a cherry-pick, drop an empty pick.
    """
    git_command_need(repo, 'cherry-pick', '--skip')


def git_pick_conflicts(repo) -> list:
    """The unmerged files with their conflict-hunk counts, read before an abort erases them.

    Search: cherry-pick conflict files and hunks, unmerged files of a pick, conflict marker count.

    Returns:
        `[(file, hunks)]` — `hunks` counts the `<<<<<<<` markers in the working file.
    """
    out = []
    for file in git_command_need(repo, 'diff', '--name-only', '--diff-filter=U').splitlines():
        try:
            text = (Path(repo) / file).read_text(encoding='utf-8', errors='replace')
        except OSError:
            text = ''
        out.append((file, sum(1 for line in text.splitlines() if line.startswith('<<<<<<<'))))
    return out


def _auto_resolve(repo, conflicts):
    """The mechanical resolver on a conflicted pick; no conflicts or a resolver failure — None.

    A resolver refusal must not replace the pick's own failure report: the caller aborts and
    reports the conflicts it read before the attempt.
    """
    if not conflicts:
        return None
    try:
        return git_conflict_resolve(repo)
    except RuntimeError:
        return None


def _regen_resolve(repo, regen) -> list:
    """The regeneration callback on a pick the mechanical resolver could not finish; [] on refusal.

    A callback error must not replace the pick's own failure report either: the caller aborts
    and reports the conflicts it read before the attempt.
    """
    if regen is None:
        return []
    try:
        return list(regen(repo) or [])
    except (RuntimeError, OSError):
        return []
