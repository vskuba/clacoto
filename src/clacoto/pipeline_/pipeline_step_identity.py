"""Step `identity`: every new commit's author and committer match the profile.

Search: identity mismatch, commit author committer identity, profile identity_email.
Documentation: pipeline
"""
import time

from clacoto.deploy_.deploy_command import deploy_command_step_row
from clacoto_tools.git_.git_commit import git_commit_ahead
from clacoto.deploy_.deploy_command import deploy_command_phase
from clacoto.pipeline_.pipeline import PipelineStop


def pipeline_step_identity(run) -> str:
    """Check the new commits carry the profile identity, when one is set.

    Search: identity step, profile identity check.
    """
    try:
        deploy_command_phase(run.res, 'identity', _identity, run.res, run.profile)
    except RuntimeError as err:
        run.stopped = True
        run.error = str(err)
        raise PipelineStop(str(err)) from err
    except Exception as err:  # noqa: BLE001 — a crash propagates, as before
        run.crash = err
        raise PipelineStop(str(err)) from err
    return ''


def _identity(res: dict, profile: dict) -> None:
    """Every new commit's author and committer identity matches the profile, when it is set."""
    started = time.monotonic()
    email = str(profile.get('identity_email') or '').strip()
    if not email:
        deploy_command_step_row(res, 'identity', started, 'skip', 'no identity_email in the profile')
        return
    want_name = str(profile.get('identity_name') or '').strip()
    new = git_commit_ahead(res['worktree'], res['default'])
    bad = []
    for one in new:
        sha = one['sha']
        ae, ce = one['author_email'], one['committer_email']
        an, cn = one['author_name'], one['committer_name']
        if ae.lower() != email.lower() or ce.lower() != email.lower():
            bad.append(f'{sha[:12]}: author {ae}, committer {ce} — expected {email}')
        elif want_name and (an != want_name or cn != want_name):
            bad.append(f'{sha[:12]}: author name {an!r}, committer name {cn!r} — expected {want_name!r}')
    if bad:
        raise RuntimeError('identity mismatch:\n' + '\n'.join(bad))
    deploy_command_step_row(res, 'identity', started, 'ok', f'{len(new)} commit(s) carry {email}')
