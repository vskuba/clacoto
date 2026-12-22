"""
Where the branch commits went: base, PRs, orphaned commits — at a glance.

Search: did my branch commits land in the base, orphaned commits of a branch, where did the branch commits go, commits missing from a pr, retried gh git command runner
Documentation: commit_pr

A commit made into a branch lives in anxiety until it lands in the base. Between
`git push` and `master` stands a PR, and it may merge **before** the next ones
arrive into the branch: a push into a dead PR goes nowhere, commits hang in a closed
branch, and you learn about it by accident. That is how it was caught: PR #1 merged at
`b22a95b`, two later commits stayed dead in the closed branch — and it was
pure luck that they were noticed.

Hence two questions the module answers at once:

    git question:  which branch commits are not yet in the base and where they are now;
    gh question:   is the branch PR open, what did it close on, are there commits
                 older and **after** its head — orphaned.

The decision about a second PR then stops being luck: `--create` will open it
with the same material — title and body are assembled from commit messages (they were
already written as `<module>: <what and why>`, see `commit_style`).
"""
import argparse
import json
import subprocess
import time
from pathlib import Path

# Bases in trust order: own branch must be compared with the shared branch,
# not with whatever comes first.
_COMMIT_PR_BASES = ('origin/master', 'master', 'origin/main', 'main')

# How many tries the retried runner takes before it says the command is dead.
_ATTEMPTS = 3

# What we take from `gh pr list` in one call: `headRefOid` — the PR head, by it
# "did the commit enter this PR" is checked.
_COMMIT_PR_FIELDS = ('number,title,state,headRefName,headRefOid,mergedAt')


def commit_pr_view(branch: str = '', base: str = '', root: str = '.') -> dict:
    """Where the current branch commits went.

    Search: where the branch commits went, base prs and orphaned commits at a glance, which commits did not land anywhere

    Args:
        branch: branch; empty — current.
        base: base (`origin/master`); empty — the first found from
              `origin/master`, `master`, `origin/main`, `main`.
        root: repository directory.

    Returns:
        {'branch', 'base', 'commits': [{'sha', 'subject', 'where'}],
         'prs': [...], 'orphan': bool} — `where` says where the commit is now:
        in an open PR, in a merged one (base not pulled yet) or **in none**
        (orphaned: the branch moved past the closed PR).

    ⚠ An orphaned commit is not "awaiting review": the closed PR will let it
    nowhere, a **second** PR is needed, and silence here costs more than any finding.
    """
    root = str(Path(root).resolve())
    branch = (branch or _git('rev-parse', '--abbrev-ref', 'HEAD', root)).strip()
    base = (base or next((one for one in _COMMIT_PR_BASES
                         if _exists(one, root)), '')).strip()

    prs = _prs(branch, root)
    commits = []

    for line in _git('log', '--format=%h\x1f%s', f'{base}..HEAD', root).splitlines():
        sha, _, subject = line.partition('\x1f')
        home = [pr for pr in prs if _ancestor(sha, pr['headRefOid'], root)]

        if not home:
            where = 'in no PR of the branch — ORPHANED, a second PR is needed'
        elif any(pr['state'] == 'OPEN' for pr in home):
            pr = next(pr for pr in home if pr['state'] == 'OPEN')
            where = f"in open PR #{pr['number']}"
        else:
            pr = home[0]
            where = f"in merged PR #{pr['number']}, base not pulled yet"

        commits.append({'sha': sha, 'subject': subject, 'where': where})

    return {'branch': branch, 'base': base, 'commits': commits, 'prs': prs,
            'orphan': any('ORPHANED' in c['where'] for c in commits)}


def commit_pr_create(view: dict, root: str = '.') -> dict:
    """Open a second PR for orphaned commits: title and body — from the commits themselves.

    Search: open a pr for the orphaned commits, pr from commits that missed the merge, second pr for lost commits

    ⚠ The body is the messages of the commits that did not arrive: they were already written
    by the style (`commit_style`), retelling them by hand a second time is the path
    to words diverging from deeds.
    """
    root = str(Path(root).resolve())
    orphan = [c for c in view['commits'] if 'ORPHANED' in c['where']]
    if not orphan:
        raise RuntimeError('nothing to carry: no orphaned commits')

    # `_git` returns stdout as is, with a trailing `\n` — the gh PR title
    # must be a clean subject, otherwise a line break rides into it.
    first = _git('log', '-1', '--format=%s', orphan[-1]['sha'], root).strip()
    body = '\n'.join(f"- {c['sha']}: {c['subject']}\n{_bodies(c['sha'], root)}"
                     for c in orphan)
    out = _run(['gh', 'pr', 'create', '--title', first, '--body', body,
                '--head', view['branch'], '--base', view['base'].replace('origin/', '')])
    return {'url': out.strip()}


def commit_pr_format(view: dict) -> str:
    """Outcome in words: where each branch commit is and what to do about it.

    Search: commit journey in words, what to do about each branch commit, readable pr check outcome
    """
    lines = [f"branch `{view['branch']}` against `{view['base']}`: "
             f"commits not arrived {len(view['commits'])}, "
             f"branch PRs: {len(view['prs']) or 'none'}"]
    for one in view['commits']:
        lines.append(f"  {one['sha']}  {one['where']}: {one['subject'][:60]}")
    for pr in view['prs']:
        closed = f", closed {pr['mergedAt'][:10]}" if pr['mergedAt'] else ''
        lines.append(f"  · PR #{pr['number']} «{pr['title'][:48]}» — "
                     f"{pr['state'].lower()}{closed}")
    if view['orphan']:
        lines.append('⚠ some commits will go nowhere until a second PR is created '
                     '(`--create`)')
    return '\n'.join(lines)


def commit_pr_retry(argv: list, cwd: str, attempts: int = _ATTEMPTS) -> str:
    """The ONE retried gh/git runner of the package: i/o timeout to api.github.com is routine.

    Search: gh command with retry on timeouts, github api i o timeout retry, push or gh call that retries itself

    Args:
        argv: the command as a list (`shell=False` — everything is already parsed arguments).
        cwd: the repo directory the command runs in.
        attempts: how many times to try before giving up; the wait between tries grows.

    Returns:
        str: the command's stdout, once it returned zero.

    Raises:
        RuntimeError: `attempts` in a row the command returned a nonzero code; the text carries
                      the stderr (or stdout) tail of the last miss.
    """
    for n in range(1, attempts + 1):
        got = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
        if got.returncode == 0:
            return got.stdout
        if n < attempts:
            time.sleep(4 * n)
    raise RuntimeError(f"{' '.join(argv)} -> {(got.stderr or got.stdout).strip()[-300:]}")


def commit_pr_gh(root: str, *argv: str) -> str:
    """`gh` in the repo `root`, through the retried runner; stdout is the answer.

    Search: gh call in the repo retried, github cli runner seam for ships and syncs
    """
    return commit_pr_retry(['gh', *argv], cwd=root)


def _prs(branch: str, root: str) -> list:
    """PRs of this branch, any fate: open, merged, closed.

    ⚠ `--state all`: the tragedy is exactly that the PR is **closed**, while memory
    suggests only open ones.
    """
    raw = _run(['gh', 'pr', 'list', '--state', 'all', '--limit', '50',
                '--json', _COMMIT_PR_FIELDS], root, allow_fail=True)
    try:
        got = json.loads(raw or '[]')
    except ValueError as err:
        raise RuntimeError(f'gh answered not JSON: {raw[:120]}') from err
    return [pr for pr in got if pr.get('headRefName') == branch]


def _exists(ref: str, root: str) -> bool:
    """Whether such a ref exists in this repository at all."""
    got = _run(['git', 'rev-parse', '--verify', '--quiet', ref], root,
               allow_fail=True, code=True)
    return got == 0


def _ancestor(sha: str, ref: str, root: str) -> bool:
    """Whether the commit is contained in the PR/base head.

    ⚠ An empty `ref` (branch without a PR) is not "not contained" but "nothing to check against": such
    a commit counts as uncovered, and that is correct.
    """
    return bool(ref) and _run(['git', 'merge-base', '--is-ancestor', sha, ref],
                              root, code=True) == 0


def _bodies(sha: str, root: str) -> str:
    """Commit message body — it is the "why" itself, nothing to retell."""
    return '\n'.join('  ' + one for one in
                     _git('log', '-1', '--format=%b', sha, root).splitlines())


def _git(*args) -> str:
    """git whose output is needed; the last argument is the repo directory."""
    *git_args, root = args
    return _run(['git', '-C', root, *git_args])


def _run(argv, root='', code: bool = False, allow_fail: bool = False):
    """Command; `code` — return code only, otherwise stdout.

    ⚠ `shell=False`, as a list: no three-layer quotes come here, as in
    `ssh_x`, everything is already parsed arguments.
    """
    got = subprocess.run(argv, capture_output=True, text=True, timeout=120,
                         cwd=root or None)
    if code:
        return got.returncode
    if got.returncode and not allow_fail:
        raise RuntimeError(f'{" ".join(argv[:3])}…: {got.stderr.strip()[:200]}')
    if got.returncode:
        return None
    return got.stdout


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Where the branch commits went: base, PRs, orphaned.')
    ap.add_argument('--branch', default='', help='branch; empty — current')
    ap.add_argument('--base', default='', help='base; empty — the first found')
    ap.add_argument('--root', default='.', help='repository directory')
    ap.add_argument('--create', action='store_true',
                    help='open a second PR for orphaned commits')
    args = ap.parse_args()

    try:
        view = commit_pr_view(args.branch, args.base, args.root)
        print(commit_pr_format(view))
        if args.create:
            print('PR created: ' + commit_pr_create(view, args.root)['url'])
        raise SystemExit(1 if view['orphan'] else 0)
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')
