"""Remote state and git URL spellings the deploy tools share.

Search: remote default branch sha, ls-remote read only, remote url, commits ahead of base, normalize
git url, url matches repo, repo urls, deploy remote helper.
Documentation: deploy_integrate
`deploy_remote` is the remote vocabulary the landing and ship code share: read-only
`ls-remote` state, the configured remote URL, a commit count ahead, and the one spelling a
git URL is compared by.
"""
import os
from pathlib import Path

from clacoto.deploy_.deploy_command import DEPLOY_COMMAND_GIT_TIMEOUT, deploy_command_run, deploy_command_tail
from clacoto.deploy_.deploy_place import deploy_place
from clacoto_tools.git_.git_command import git_command_ask



def deploy_remote_state(main, default, log=None):
    """`(remote name, url, remote default-branch sha, error)` — read-only `ls-remote`.

Search: shared deploy helper remote state, shared deploy deploy_remote_state."""
    name = 'origin'
    remotes = (git_command_ask(main, 'remote') or '').split()
    if remotes and 'origin' not in remotes:
        name = remotes[0]
    url = git_command_ask(main, 'remote', 'get-url', name) if remotes else ''
    if not remotes:
        return name, '', '', 'no remote configured'
    try:
        done = deploy_command_run(
            ['git', '-C', str(main), 'ls-remote', '--heads', name, f'refs/heads/{default}'],
            cwd=main, log=log, timeout=DEPLOY_COMMAND_GIT_TIMEOUT)
    except Exception as bad:                     # noqa: BLE001 — a remote that cannot answer is a fact
        return name, url, '', str(bad)
    if done['rc'] != 0:
        return (name, url, '',
                deploy_command_tail(done['out'], 1) or f'ls-remote rc {done["rc"]}')
    sha = ''
    for line in done['out'].splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == f'refs/heads/{default}':
            sha = parts[0]
            break
    return name, url, sha, ''

def deploy_remote_url(main, remote):
    """The configured URL of a remote, or '' when there is none.

Search: shared deploy helper remote url, shared deploy deploy_remote_url."""
    return git_command_ask(main, 'remote', 'get-url', remote)

def deploy_remote_commits_ahead(main, base, head):
    """How many commits `head` has ahead of `base`; None when git cannot count.

Search: shared deploy helper commits ahead, shared deploy deploy_remote_commits_ahead."""
    try:
        return int(git_command_ask(main, 'rev-list', '--count', f'{base}..{head}'))
    except (TypeError, ValueError):
        return None

def deploy_remote_url_normalize(url):
    """A git URL/path in the one spelling pins are compared by (scheme, .git and slash folded).

Search: shared deploy helper url normalize, shared deploy deploy_remote_url_normalize."""
    text = str(url or '').strip().strip('"\'')
    if text.startswith('git+'):
        text = text[4:]
    if text.startswith('file://'):
        text = text[7:]
    if '://' not in text and not text.startswith('git@') and text:
        try:
            text = str(Path(os.path.expanduser(text)).resolve())
        except OSError:
            text = text
    text = text.rstrip('/')
    if text.endswith('.git'):
        text = text[:-4]
    if '://' in text:
        scheme, _, rest = text.partition('://')
        host, sep, path = rest.partition('/')
        text = f'{scheme.lower()}://{host.lower()}{sep}{path}'.rstrip('/')
        return text
    return text

def deploy_remote_url_matches(url, urls):
    """Whether a pin's git URL names this repository.

Search: shared deploy helper url matches, shared deploy deploy_remote_url_matches."""
    return deploy_remote_url_normalize(url) in urls

def deploy_remote_repo_urls(main):
    """The normalized URLs that identify this repo: its remotes and checkout paths.

Search: shared deploy helper repo urls, shared deploy deploy_remote_repo_urls.

    A package in a git subdirectory is identified by its git root too: a consumer pins the
    repository URL with `#subdirectory=<subdir>`, which normalizes to the root URL.
    """
    main = Path(main)
    place = deploy_place(main)
    roots = [main]
    git_root = Path(place['git_root'])
    if git_root != main:
        roots.append(git_root)
    urls = set()
    for remote in (git_command_ask(main, 'remote') or '').split():
        url = git_command_ask(main, 'remote', 'get-url', remote)
        if url:
            urls.add(deploy_remote_url_normalize(url))
    for root in roots:
        for one in (str(root), f'file://{root}'):
            urls.add(deploy_remote_url_normalize(one))
    urls.discard('')
    return urls
