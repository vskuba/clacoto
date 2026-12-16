"""The commits of a repository: their identity, their patch, their message shape, the touches.

Search: identity of commits ahead of upstream, commit author and committer e-mail,
commit message shape, commits ahead with identity, commit identity environment variables,
last commit that touched a file, staged file names, git patch-id of a commit, the same change
under another sha.

A commit is judged whole, not by the files it touched: `git_commit_ahead` reads exactly what a
base..head range carries — sha, author and committer identity, the full message — so a deploy
check can judge the author of what leaves, and an integration loop can verify the identity of
what it picked. `git_commit_patch_ids` answers the same-change question through `git patch-id`:
a cherry-pick of a commit carries the patch-id of its original, whatever the sha. The message
shape is the git convention (a short subject, a blank line before the body); a language rule a
project adds (a subject must be English) is passed in as a regex, not baked in here. Nothing is
committed or amended — these are readings.
"""
from clacoto.git_.git_command import git_command_ask, git_command_need, git_command_run

# The four environment variables that stamp a commit's author and committer.
GIT_COMMIT_IDENTITY_ENV = ('GIT_AUTHOR_NAME', 'GIT_AUTHOR_EMAIL',
                           'GIT_COMMITTER_NAME', 'GIT_COMMITTER_EMAIL')

# Subject length cap of a commit — the git convention.
GIT_COMMIT_SUBJECT_MAX = 72


def git_commit_ahead(repo, base, head='HEAD', reverse=False) -> list:
    """The commits `head` carries ahead of `base`, with their identity and full message.

    Search: identity of commits ahead of upstream, commits ahead with author and committer,
    commits a deploy carries, author e-mail of what leaves.

    Args:
        repo: the repository (any checkout of it).
        base: the ref to compare against (`origin/<branch>`, the default branch).
        head: the tip whose ahead set is read.
        reverse: oldest first; False — git's newest first.

    Returns:
        `[{'sha', 'author_email', 'committer_email', 'author_name', 'committer_name',
        'message'}]`; an empty list when nothing is ahead.

    Raises:
        RuntimeError: the range cannot be read (git's own words).
    """
    argv = ['log', '--format=%H%x1f%ae%x1f%ce%x1f%an%x1f%cn%x1f%B%x1e']
    if reverse:
        argv.append('--reverse')
    argv.append(f'{base}..{head}')
    raw = git_command_need(repo, *argv)
    commits = []
    for one in raw.split('\x1e'):
        if not one.strip():
            continue
        sha, ae, ce, an, cn, message = one.strip().split('\x1f', 5)
        commits.append({'sha': sha, 'author_email': ae, 'committer_email': ce,
                        'author_name': an, 'committer_name': cn, 'message': message})
    return commits


def git_commit_patch_id(repo, sha) -> str:
    """The stable patch-id of a commit — the same change under another sha carries the same id.

    Search: git patch-id of a commit, the same change under another sha, cherry-pick twin by
    patch, compare two commits by content.

    `git show <sha> | git patch-id --stable`: the stable algorithm, so a clean cherry-pick and
    its original answer the same id. A commit whose diff git shows empty — a merge, an empty
    commit — has no patch to name: empty string.

    Raises:
        RuntimeError: git cannot show the commit (its own words).
    """
    rc, got, err = git_command_run(repo, 'patch-id', '--stable',
                                   input=git_command_need(repo, 'show', '--no-color', sha))
    if rc != 0:
        raise RuntimeError(f'git patch-id: {(err or got).strip()[:400]}')
    fields = got.split()
    return fields[0] if fields else ''


def git_commit_patch_ids(repo, shas) -> dict:
    """`{sha: patch_id}` for the commits; a commit with no patch (a merge) maps to ''.

    Search: patch-id of several commits at once, cherry-pick twins by patch, compare commits
    by content.
    """
    return {one: git_commit_patch_id(repo, one) for one in shas}


def git_commit_identity_env(repo) -> dict:
    """The repository's author identity as the four `GIT_*` environment variables.

    Search: commit identity environment variables, repository owner author env,
    git config user.name user.email as GIT_AUTHOR GIT_COMMITTER.

    Reads the effective `user.name`/`user.email` (local config, then global) at the repository
    root and returns exactly `GIT_AUTHOR_NAME`/`GIT_AUTHOR_EMAIL`/`GIT_COMMITTER_NAME`/
    `GIT_COMMITTER_EMAIL` — with them a commit made in any copy lands on the repository owner,
    not on the user of the machine the agent runs on. Nothing else from the config leaves.

    Returns:
        the four variables; an empty dict when the name or the e-mail cannot be read — the
        identity is not invented.
    """
    try:
        root = git_command_need(repo, 'rev-parse', '--show-toplevel')
        name = git_command_ask(root, 'config', 'user.name')
        email = git_command_ask(root, 'config', 'user.email')
    except RuntimeError:
        return {}
    if not name or not email:
        return {}
    return {'GIT_AUTHOR_NAME': name, 'GIT_AUTHOR_EMAIL': email,
            'GIT_COMMITTER_NAME': name, 'GIT_COMMITTER_EMAIL': email}


def git_commit_shape(message, subject_max=GIT_COMMIT_SUBJECT_MAX, non_latin=None) -> list:
    """The message shape against the git convention: a short subject, a blank line before the body.

    Search: commit message shape, subject over 72 chars, no blank line before body,
    commit subject non-Latin letters.

    Args:
        message: the full commit message.
        subject_max: the subject length cap.
        non_latin: a compiled regex of letters the subject must not carry (a project's language
            rule, e.g. Cyrillic); None — no language judgement here.

    Returns:
        `[{'kind', …}]` with kinds `subject-non-latin`, `subject-long` (`length`, `max`) and
        `body-glued`, in that order; an empty list — the shape is intact. The caller words the
        findings; this module only measures.
    """
    lines = message.splitlines()
    subject = lines[0] if lines else ''
    out = []
    if non_latin is not None and non_latin.search(subject):
        out.append({'kind': 'subject-non-latin'})
    if len(subject) > subject_max:
        out.append({'kind': 'subject-long', 'length': len(subject), 'max': subject_max})
    if len(lines) > 1 and lines[1].strip():
        out.append({'kind': 'body-glued'})
    return out


def git_commit_last_touch(repo, file) -> str:
    """The last commit that touched a file, as `'<author>: <subject>'`; empty for a new path.

    Search: last commit that touched a file, who changed a file last, file last touch.
    """
    return git_command_ask(repo, 'log', '-1', '--format=%an: %s', '--', file)[:120]


def git_commit_staged(repo) -> list:
    """The file names staged for the next commit (`diff --cached --name-only`).

    Search: staged file names, what goes into the commit, git diff cached name-only.
    """
    return git_command_ask(repo, 'diff', '--cached', '--name-only').splitlines()


def git_commit_staged_diff(repo, path='') -> str:
    """The staged diff text — the whole index, or one path's; empty when nothing is staged.

    Search: staged diff text, git diff cached patch, what a staged file changes.
    """
    argv = ['diff', '--cached']
    if path:
        argv += ['--', path]
    return git_command_ask(repo, *argv)
