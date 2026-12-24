"""The refs of a repository: the default branch, a snapshot to compare, commits ahead of a ref.

Search: default branch of a repo, snapshot git refs, compare git refs before and after,
Documentation: git_ref
commits ahead of upstream, commits ahead of a ref, current branch of a checkout,
fast-forward a branch, is a commit an ancestor.

A ref is read, never moved behind the caller's back: the default branch is the LOCAL branch
`origin/HEAD` names (landed work moves it ahead of the remote, so a remote-tracking ref would
be stale), a snapshot captures every branch, remote branch and tag so a round that moves any
of them is caught, and "ahead" is what a branch carries over a base — oldest first, what a
landing brings. Nothing here fetches or pushes; only refs that already exist are read, and the
one write (`git_ref_fast_forward`) is a fast-forward the caller asked for by name.
"""
from clacoto_tools.git_.git_command import git_command_ask, git_command_need, git_command_run


def git_ref_default_branch(repo) -> str:
    """The repo's local default branch: origin/HEAD's target, else the first of master/main.

    Search: default branch of a repo, the main branch name, origin/HEAD local branch.

    Returns:
        the branch name (`master`, `main`, …) — the LOCAL ref, resolved right now.

    Raises:
        RuntimeError: no origin/HEAD and no local master/main — there is no default to name.
    """
    head = git_command_ask(repo, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD')
    if head and '/' in head:
        name = head.split('/', 1)[1]
        if git_ref_exists(repo, f'refs/heads/{name}'):
            return name
    for name in ('master', 'main'):
        if git_ref_exists(repo, f'refs/heads/{name}'):
            return name
    raise RuntimeError(f'no default branch found in {repo} (no origin/HEAD, no master/main)')


def git_ref_local_default(repo) -> tuple:
    """`(branch, warning)` for the local default branch — origin/HEAD's name resolved locally.

    Search: local default branch with a warning, worktree base branch, origin/HEAD no local branch.

    The base a copy grows from must be the LOCAL branch of the name `origin/HEAD` gives: it is
    the one landed work moves ahead of the remote. When the named branch has no local
    counterpart, `master` then `main` stand in (with a warning when a name was given and not
    honoured); an empty name when no local default exists at all — the caller falls back to the
    checkout's branch. Nothing is fetched and no ref is moved.
    """
    head = git_command_ask(repo, 'symbolic-ref', 'refs/remotes/origin/HEAD')
    named = head.removeprefix('refs/remotes/origin/') if head else ''
    for name in ([named] if named else []) + ['master', 'main']:
        if git_ref_exists(repo, f'refs/heads/{name}'):
            if named and name != named:
                return name, (f'⚠ origin/HEAD names branch {named!r}, but it has no local branch — '
                              f'the copy grows from local {name}')
            return name, ''
    if named:
        return '', (f'⚠ origin/HEAD names branch {named!r}, but no local master/main exists either — '
                    'the copy grows from the checkout branch')
    return '', ''


def git_ref_branch(repo) -> str:
    """The checkout's current branch; empty when HEAD is detached.

    Search: current branch of a checkout, the branch HEAD stands on, detached HEAD empty.
    """
    return git_command_ask(repo, 'symbolic-ref', '--quiet', '--short', 'HEAD')


def git_ref_exists(repo, ref) -> bool:
    """Whether a ref resolves in this repository at all.

    Search: does a ref exist, git rev-parse verify, branch or tag present.
    """
    rc, out, _ = git_command_run(repo, 'rev-parse', '--verify', '--quiet', ref)
    return rc == 0 and bool(out.strip())


def git_ref_rev_parse(repo, ref) -> str:
    """The sha a ref names; a refusal raises with git's own words.

    Search: resolve a ref to a sha, git rev-parse, the commit a branch points at.
    """
    return git_command_need(repo, 'rev-parse', ref)


def git_ref_current_branch(repo) -> str:
    """The branch HEAD sits on, or '' for a detached HEAD.

    Search: current branch name, HEAD branch, symbolic ref of HEAD.
    """
    rc, out, _ = git_command_run(repo, 'symbolic-ref', '--quiet', '--short', 'HEAD')
    return out.strip() if rc == 0 else ''


def git_ref_snapshot(repo) -> dict:
    """`{refname: objectname}` for every branch, remote branch and tag — the git-refs backstop.

    Search: snapshot git refs, capture every branch remote branch and tag, refs map before a round.

    `for-each-ref` lists the whole repository's refs; worktrees share them, so every checkout's
    view is the same map and a ref moved by any of them is visible to all. An empty dict when
    the refs cannot be read — there is nothing to compare.
    """
    rc, out, _ = git_command_run(repo, 'for-each-ref', '--format=%(refname) %(objectname)',
                                 'refs/heads', 'refs/remotes', 'refs/tags')
    if rc != 0:
        return {}
    refs = {}
    for line in out.splitlines():
        ref, _, sha = line.partition(' ')
        if ref.strip():
            refs[ref.strip()] = sha.strip()
    return refs


def git_ref_compare(before: dict, after: dict) -> dict:
    """What moved between two ref snapshots: moved, added and removed refs.

    Search: compare git refs before and after, refs moved by a round, git refs backstop diff.

    Args:
        before: the snapshot taken before (`git_ref_snapshot`).
        after: the snapshot taken after.

    Returns:
        `{'moved', 'added', 'removed', 'changed'}` — `moved` lists refs whose object changed,
        `added`/`removed` the refs that appeared/vanished, `changed` is True when any did.
    """
    moved = sorted(ref for ref in before if ref in after and before[ref] != after[ref])
    added = sorted(ref for ref in after if ref not in before)
    removed = sorted(ref for ref in before if ref not in after)
    return {'moved': moved, 'added': added, 'removed': removed,
            'changed': bool(moved or added or removed)}


def git_ref_ahead(repo, base, head='HEAD') -> list:
    """The commits `head` has ahead of `base`, oldest first, as `'<sha> <subject>'`.

    Search: commits ahead of upstream, commits ahead of a ref, what a landing brings, branch ahead log.
    """
    out = git_command_need(repo, 'log', '--reverse', '--format=%h %s', f'{base}..{head}')
    return out.splitlines() if out else []


def git_ref_ahead_shas(repo, base, head='HEAD') -> list:
    """The shas `head` has ahead of `base`, oldest first — a branch expanded to its commits.

    Search: commits ahead of a ref as shas, expand a branch to its commits, rev-list ahead.
    """
    return git_command_need(repo, 'rev-list', '--reverse', f'{base}..{head}').split()


def git_ref_is_ancestor(repo, sha, ref='HEAD') -> bool:
    """Whether the commit is already part of `ref`'s history.

    Search: is a commit an ancestor, commit already in a branch, merge-base is-ancestor.
    """
    rc, _, _ = git_command_run(repo, 'merge-base', '--is-ancestor', sha, ref)
    return rc == 0


def git_ref_fast_forward(repo, ref) -> None:
    """Fast-forward the current branch to `ref` (`merge --ff-only`); a refusal raises.

    Search: fast-forward a branch, ff-only merge, land a branch fast-forward.

    Raises:
        RuntimeError: the branch cannot fast-forward to `ref` (it diverged) — git's own words.
    """
    git_command_need(repo, 'merge', '--ff-only', ref)


def git_ref_reset_hard(repo, ref) -> None:
    """Reset the current branch and tree hard to `ref`; a refusal raises.

    Search: reset a scratch branch hard, discard leftover picks, align a branch to a ref.

    ⚠ Discards uncommitted work and commits ahead of `ref` — for a scratch branch the caller
    owns, never a human's checkout.
    """
    git_command_need(repo, 'reset', '--hard', ref)
