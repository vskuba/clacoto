"""Git questions the deploy tools share: need an answer, an env, a source, a head.

Search: git need answer, commit environment identity, pick environment committer, git origin url,
git head commit, deploy git helper.
Documentation: deploy_integrate
`deploy_git` is the small git vocabulary the landing, ship and release code share: a command
whose answer is needed, the profile-identity commit and cherry-pick environments, and the
origin URL / HEAD probes for a local checkout.
"""
import os
from pathlib import Path

from clacoto.deploy_.deploy_command import DEPLOY_COMMAND_GIT_TIMEOUT
from clacoto_tools.config_.config_root import config_root_git
from clacoto_tools.git_.git_command import git_command_ask, git_command_need



def deploy_git_need(repo, *args, env=None, timeout=DEPLOY_COMMAND_GIT_TIMEOUT):
    """One git command whose answer is needed; a refusal raises with git's own words.

Search: shared deploy helper git, shared deploy deploy_git_need."""
    return git_command_need(repo, *args, env=env, timeout=timeout)

def deploy_git_commit_env(root, profile):
    """The commit environment: the profile identity as author and committer when it is set.

Search: shared deploy helper commit env, shared deploy deploy_git_commit_env."""
    env = dict(os.environ)
    email = str(profile.get('identity_email') or '').strip()
    if email:
        name = (str(profile.get('identity_name') or '').strip()
                or git_command_ask(root, 'config', 'user.name')
                or email.split('@')[0])
        env['GIT_AUTHOR_NAME'] = env['GIT_COMMITTER_NAME'] = name
        env['GIT_AUTHOR_EMAIL'] = env['GIT_COMMITTER_EMAIL'] = email
        return env
    return env

def deploy_git_pick_env(wt: str, profile: dict) -> dict:
    """The cherry-pick environment: the profile identity as committer when it is set.

    Search: cherry-pick environment, pick committer identity, profile identity for picks.
    """
    env = dict(os.environ)
    email = str(profile.get('identity_email') or '').strip()
    if email:
        env['GIT_COMMITTER_EMAIL'] = email
        env['GIT_COMMITTER_NAME'] = (str(profile.get('identity_name') or '').strip()
                                     or config_root_git(wt, 'config', 'user.name')
                                     or email.split('@')[0])
    return env

def deploy_git_source(path):
    """The origin URL of a local git checkout, or '' when it is not one.

Search: shared deploy helper git source, shared deploy deploy_git_source."""
    try:
        path = Path(path)
        return ((git_command_ask(path, 'remote', 'get-url', 'origin') or '').strip()
                if (path / '.git').exists() else '')
    except Exception:                            # noqa: BLE001 — a source probe is best effort
        return ''

def deploy_git_head(path):
    """The HEAD commit of a local git checkout, or ''.

Search: shared deploy helper git head, shared deploy deploy_git_head."""
    try:
        path = Path(path)
        return ((git_command_ask(path, 'rev-parse', 'HEAD') or '').strip()
                if (path / '.git').exists() else '')
    except Exception:                            # noqa: BLE001 — a source probe is best effort
        return ''
