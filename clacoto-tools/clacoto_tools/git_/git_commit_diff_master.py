"""
Branch check against master before shipping: what will go — commits, files, risks.

Search: what will go to master when i push, branch against master before shipping, commits and files and risks of the branch, is this branch safe to merge
Documentation: git_commit

`git push` to master is not "sent the texts", it is **launching the ship**: CI on
the trigger carries HEAD to the server, `bluegreen.sh` switches the slot. Looking at
`git log --oneline` then means seeing only the first half of the change: commits
tell the intent, but on the server files decide. Between the commit and prod
three things are born that change more than the code:

    migrations — will apply to the live database at ship time;
    submodules — the pointer goes, and the foreign repository must be on origin
                 earlier, otherwise `submodule update` on the server will not find the commit;
    build      — docker-compose, Dockerfile, requirements: the image will be rebuilt.

The module answers at a glance: commits `base..HEAD`, diffstat from merge-base
(three dots: shared history does not count as a foreign change) and a flag list from those
three. The same pair — base and branch — as `commit_pr_view`, and the same argument
parsing: branch defaults to current, base — the first found.

    python -m git_.git_commit_diff_master                # here against master
    python -m git_.git_commit_diff_master feature/task_42 --diff   # and the patch
"""
import argparse
import re
import subprocess

# Bases in trust order — the same as `commit_pr_view`: own branch must
# be compared with the shared one, not with whatever comes first.
_COMMIT_DIFF_MASTER_BASES = ('origin/master', 'master', 'origin/main', 'main')

# Paths whose change alters more than the program text: the flag gets a label and
# a reason — what to expect at ship time.
_COMMIT_DIFF_MASTER_FLAGS = {
    'migrations': (r'migrations/', 'will apply to the live database at ship time'),
    'build': (r'(docker-compose.*\.yml|Dockerfile|requirements.*\.txt|docker/)',
               'the image will be rebuilt'),
    'CI': (r'\.github/workflows/', 'the ship itself changes — check the step order'),
}


def git_commit_diff_master(branch: str = '', base: str = '', root: str = '.') -> dict:
    """What will go to the ship: commits, files, risks.

    Search: what will go to the ship from the branch, commits files and risks against master, pre push branch check against the base

    Args:
        branch: branch; empty — current.
        base: base; empty — the first found from `origin/master`, `master`,
              `origin/main`, `main`.
        root: repository directory.

    Returns:
        {'branch', 'base', 'merge_base', 'head', 'ahead', 'behind', 'link',
         'commits': [{'sha', 'subject'}],
         'files': [{'path', 'added', 'removed', 'binary', 'submodule'}],
         'totals': {'files', 'added', 'removed'},
         'flags': [{'kind', 'why', 'paths'}]}

    ⚠ `behind` is what moved ahead in the base: before push the branch should
    be updated, otherwise the diff shows not what will actually win at merge.
    """
    branch = (branch or _git('rev-parse', '--abbrev-ref', 'HEAD', root)).strip()
    base = (base or next((one for one in _COMMIT_DIFF_MASTER_BASES
                          if _exists(one, root)), '')).strip()
    if not base:
        raise RuntimeError('no base found for comparison — name it directly')

    head = _git('rev-parse', branch, root).strip()
    merge_base = _git('merge-base', base, head, root).strip()

    counts = _git('rev-list', '--left-right', '--count',
                  f'{base}...{head}', root).split()
    commits = [{'sha': sha, 'subject': subject} for sha, _, subject in
               (line.partition('\x1f') for line in
                _git('log', '--format=%h\x1f%s', f'{merge_base}..{head}',
                     root).splitlines())]

    # Three dots: comparison from merge-base — shared history does not enter the change.
    names = _git('diff', '--raw', '--no-renames', f'{merge_base}...{head}',
                 root).splitlines()
    numbers = {}
    for line in _git('diff', '--numstat', '--no-renames',
                     f'{merge_base}...{head}', root).splitlines():
        added, _, rest = line.partition('\t')
        removed, _, path = rest.partition('\t')
        numbers[path] = (added, removed)

    files = []
    for line in names:
        # Raw format — `:mode mode sha sha<TAB>status<TAB>path`: tabs split
        # the line, path last, status second to last.
        parts = line.split('\t')
        modes, path = parts[0], parts[-1]
        added, removed = numbers.get(path, ('0', '0'))
        files.append({'path': path,
                      'binary': added == '-' or removed == '-',
                      'submodule': '160000' in modes,
                      'added': int(added) if added != '-' else 0,
                      'removed': int(removed) if removed != '-' else 0})

    flags = []
    for kind, (pattern, why) in _COMMIT_DIFF_MASTER_FLAGS.items():
        hit = [f['path'] for f in files if _matches(pattern, f['path'])]
        if hit:
            flags.append({'kind': kind, 'why': why, 'paths': hit})
    sub = [f['path'] for f in files if f['submodule']]
    if sub:
        flags.append({'kind': 'submodules', 'why': 'the pointer must be '
                      'pushed to its own repository BEFORE this ship',
                      'paths': sub})

    return {'branch': branch, 'base': base, 'merge_base': merge_base[:7],
            'head': head[:7], 'ahead': int(counts[1]), 'behind': int(counts[0]),
            'link': git_commit_diff_master_link(merge_base[:7], head[:7], root),
            'commits': commits, 'files': files,
            'totals': {'files': len(files),
                       'added': sum(f['added'] for f in files),
                       'removed': sum(f['removed'] for f in files)},
            'flags': flags}


def git_commit_diff_master_link(merge_base: str, head: str,
                            root: str = '.') -> str:
    """Comparison link in the web interface: the same diff, but for human eyes.

    Search: comparison link in the web interface for the branch diff, same diff for human eyes, github compare url base and head

    ⚠ The pair is mandatory: base and head must be **on the server** — before push
    the unpushed head is not there and GitHub will answer 404. For a not yet sent
    slice only the local `--diff` is valid; the link becomes alive together
    with the push.
    """
    url = _git('remote', 'get-url', 'origin', root).strip()
    if url.startswith('git@'):
        host, _, path = url.partition(':')
        url = 'https://' + host[4:].removesuffix('.git') + '/' + path
    url = url.removesuffix('.git')
    found = re.match(r'https?://([^/]+)/(.+)', url)
    if not found:
        return ''
    host, repo = found.groups()
    # GitLab-like carry compare under `/-/`, GitHub — directly.
    # The link — by short shas: a base name with a slash (`origin/master`)
    # in the path GitHub reads ambiguously, commit numbers — always right.
    tail = f"{merge_base}...{head}"
    return f"https://{host}/{repo}{'' if 'github' in host else '/-'}" \
           f"/compare/{tail}"


def git_commit_diff_master_report(view: dict, patch: bool = False,
                              root: str = '.') -> str:
    """Outcome in words: commits, files, totals, flags; with `patch` — the whole diff too.

    Search: branch diff outcome in words, commits files totals and flags of the diff, readable report of what will ship
    """
    lines = [f"`{view['branch']}` against `{view['base']}` "
             f"(base {view['merge_base']}): ahead {view['ahead']}, "
             f"behind {view['behind']}"]
    if view.get('link'):
        lines.append('view in browser: ' + view['link'])
    if view['behind']:
        lines.append('⚠ base moved ahead — update the branch, otherwise you are checking the wrong thing')

    for one in view['commits']:
        lines.append(f"  {one['sha']}  {one['subject'][:72]}")

    lines.append(f"  total: {view['totals']['files']} files, "
                 f"+{view['totals']['added']} −{view['totals']['removed']}")
    for f in view['files']:
        if f['binary']:
            lines.append(f"    {f['path']}  binary")
        elif f['submodule']:
            lines.append(f"    {f['path']} (submodule)")
        else:
            lines.append(f"    {f['path']}  +{f['added']} −{f['removed']}")

    for flag in view['flags']:
        lines.append(f"⚠ {flag['kind']}: {flag['why']}")
        for path in flag['paths']:
            lines.append(f"      · {path}")

    if patch:
        lines.append(_git('diff', f"{view['merge_base']}...{view['branch']}", root))
    return '\n'.join(lines)


def _exists(ref: str, root: str) -> bool:
    """Whether such a ref exists in this repository at all."""
    return _run(['git', '-C', root, 'rev-parse', '--verify', '--quiet', ref],
                code=True) == 0


def _matches(pattern: str, path: str) -> bool:
    """Flag by path: regex without flags, a broken regex — not a match."""
    try:
        return re.search(pattern, path) is not None
    except re.error:
        return False


def _git(*args) -> str:
    """git whose output is needed; the last argument is the repo directory."""
    *git_args, root = args
    return _run(['git', '-C', root, *git_args])


def _run(argv, code: bool = False):
    """Command; `code` — return code only, otherwise stdout."""
    got = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    if code:
        return got.returncode
    if got.returncode:
        raise RuntimeError(f'{" ".join(argv[:3])}…: {got.stderr.strip()[:200]}')
    return got.stdout


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Branch check against master before shipping: commits, files, risks.')
    ap.add_argument('branch', nargs='?', default='', help='branch; empty — current')
    ap.add_argument('--base', default='', help='base; empty — the first found')
    ap.add_argument('--root', default='.', help='repository directory')
    ap.add_argument('--diff', action='store_true', help='append the full patch')
    args = ap.parse_args()

    try:
        view = git_commit_diff_master(args.branch, args.base, args.root)
        print(git_commit_diff_master_report(view, args.diff, args.root))
        raise SystemExit(1 if view['flags'] or view['behind'] else 0)
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')
