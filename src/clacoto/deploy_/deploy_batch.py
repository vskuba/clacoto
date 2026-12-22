"""Batch plans for the integration loop: branch groups, the bisect search, the fast lane.

Search: batch land several branches, bisect which branch broke the suite, green prefix landing,
docs-only fast test selection, pick conflict skip branch continue batch.
Documentation: deploy_batch

The retro of a busy period: ~110 integrate attempts and 99 full suite runs (~113 s each) for
maybe a dozen real integrations — one worktree cycle per branch, serial. The dominant cost is
not the suite itself but the RE-RUNS: a batch that goes red is bisected by hand, a stale branch
that conflicts poisons the whole pick sequence. This module is the planning half of that fix —
pure decisions, no git and no subprocesses; `deploy_.deploy_integrate` runs the plan:

* `deploy_batch_groups` — the requested refs as GROUPS in the caller's order: a local branch
  becomes its commits ahead of the default (oldest first), a bare sha is a group of one. The
  batch picks group by group: a branch whose pick conflicts is skipped with its reason (the
  conflict report is kept verbatim), the rest continue. Bisect and landing are group-wise, so
  one stale branch costs its own row, not the whole run.
* `deploy_batch_bisect` — the search for the green set after a red full run: binary halving
  over the prefixes (log n runs) finds the largest green prefix, then every remaining group is
  tried alone against it; the keeper set lands, the refusals are the culprits. The caller
  supplies `run(groups) -> green` — the real worktree reset, picks and checks are integration
  machinery, not this module's; the plan only says WHICH subsets to try and in what order.
* `deploy_batch_docs_only` — the fast-lane eligibility test: True when every touched path is
  documentation or a non-code asset (no source, config or packaging file moved). A branch that
  qualifies may run the `--fast` test selection instead of the suite; a BATCH always runs the
  full suite, because the interaction between branches is exactly what the batch is testing.

    cct deploy_.deploy_batch <branch1> <branch2> ...   # the grouping of a repo at cwd

⚠ Nothing here mutates a repository: the group expansion READS refs of the repo it is given;
bisect and classification are pure functions of their inputs.
"""
import argparse
import os
import sys

from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto_tools.git_.git_command import git_command_ask
from clacoto_tools.git_.git_ref import git_ref_ahead_shas, git_ref_exists

# Extensions that make a path CODE for the fast lane: source, build or test logic lives here.
# Everything else — markdown, html, images, plain text — is an asset a test suite does not
# execute. A path under `tests/` or named `*_test.*` is code even without a code extension.
DEPLOY_BATCH_CODE_EXTS = ('.py', '.js', '.mjs', '.ts', '.jsx', '.tsx', '.sql', '.sh',
                          '.toml', '.cfg', '.ini', '.json', '.yaml', '.yml', '.mk',
                          '.gradle', '.cmake', '.po', '.po.in', '.lock')

# Directories whose files can change test behaviour even without a code extension.
DEPLOY_BATCH_CODE_DIRS = ('src/', 'hooks/', 'scripts/', 'tests/', 'tools/', 'conftest.py')


def deploy_batch_groups(repo, default: str, refs: list) -> tuple:
    """The requested refs as ordered groups: `([{'ref', 'shas', 'branch'}], [note])`.

    Search: expand branches for a batch, group refs ahead of the default, branch to commits.

    A local branch becomes its commits ahead of `default`, oldest first; a commit or any other
    rev is a group of itself. A branch with nothing ahead contributes an empty group with a
    note — it lands as a no-op, not a failure. An unknown ref raises: the batch cannot guess
    what a typo was supposed to be.
    """
    groups, notes = [], []
    for ref in refs:
        if git_ref_exists(repo, f'refs/heads/{ref}'):
            shas = git_ref_ahead_shas(repo, default, ref)
            if not shas:
                notes.append(f'{ref}: nothing ahead of {default}')
            groups.append({'ref': ref, 'shas': shas, 'branch': True})
        else:
            sha = git_command_ask(repo, 'rev-parse', '--verify', f'{ref}^{{commit}}')
            if not sha:
                raise RuntimeError(f'unknown ref {ref!r} in {repo}')
            groups.append({'ref': ref, 'shas': [sha], 'branch': False})
    return groups, notes


def deploy_batch_bisect(run, total: int, full_red: bool = True) -> dict:
    """Find the green subset of `total` groups after a red full run; the plan of extra runs.

    Search: bisect the failing batch, largest green prefix, which branch broke the suite.

    Args:
        run: callable(indices) -> bool — reset the integration branch, pick exactly these
            groups (in order), run the checks; True when the set is green. The caller pays a
            suite per call; this function only asks. It may raise — the plan stops, the loop
            reports the attempt as it stands.
        total: the number of groups the batch tried in the full run.
        full_red: the caller already paid the full set and it came back red — that result is
            remembered, and a later prefix equal to the full set is not run a second time.

    Returns:
        dict: `{'green', 'culprits', 'runs'}` — `green` the keeper group indices (a landing
        set), `culprits` the rest, named by the report; `runs` one entry per extra attempt
        `{'indices', 'green'}` so every re-run is counted and shown. The full run itself is
        not repeated: prefix 0 (empty) is trivially green, and group 0 alone is skipped when
        total is 1 — one group, one red: it is the culprit, no extra run.
    """
    if total <= 0:
        return {'green': [], 'culprits': [], 'runs': []}
    if total == 1:
        return {'green': [], 'culprits': [0], 'runs': []}
    runs, tested = [], {total: not full_red}
    lo, hi = 0, total - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        green = bool(run(list(range(mid))))
        runs.append({'indices': list(range(mid)), 'green': green})
        tested[mid] = green
        if green:
            lo = mid
        else:
            hi = mid - 1
    keep = list(range(lo))
    for i in range(lo, total):
        if len(keep) == i and (i + 1) in tested:      # keep is range(i): the same prefix, paid
            if tested[i + 1]:
                keep.append(i)
            continue
        green = bool(run([*keep, i]))
        runs.append({'indices': [*keep, i], 'green': green})
        if len(keep) == i:                           # the answer is about prefix i+1 only then
            tested[i + 1] = green
        if green:
            keep.append(i)
    return {'green': keep, 'culprits': [i for i in range(total) if i not in keep], 'runs': runs}


def deploy_batch_docs_only(paths) -> bool:
    """Whether a change touches only docs and non-code assets — fast-lane eligible.

    Search: is this change docs only, non-code asset diff, fast test selection eligibility.

    True when there is at least one path and none of them is code: no code extension, not
    under a code directory, not a test file. A packaging or config touch (`.json`, `.toml`,
    a lockfile) is code: the precheck and the suite read those. An empty list is False — a
    change nobody can see is nobody's fast lane.
    """
    files = [str(one).replace('\\', '/') for one in paths]
    if not files:
        return False
    for one in files:
        if any(one.startswith(dir_) or one == dir_ for dir_ in DEPLOY_BATCH_CODE_DIRS):
            return False
        name = one.rsplit('/', 1)[-1]
        if '_test.' in name or name.startswith('test_'):
            return False
        if one.endswith(DEPLOY_BATCH_CODE_EXTS) or '.' not in name:
            return False
    return True


def deploy_batch_format(plan: dict) -> str:
    """The bisect plan as rows: each extra run, what it tried, what it answered.

    Search: bisect report, extra suite runs table, which subsets the bisect tried.
    """
    lines = [f'bisect: {len(plan.get("runs") or [])} extra run(s)']
    for i, one in enumerate(plan.get('runs') or [], 1):
        lines.append(f'  run {i}: groups {one["indices"]} — '
                     f'{"green" if one["green"] else "RED"}')
    lines.append(f'green: {plan.get("green")}, culprits: {plan.get("culprits")}')
    return '\n'.join(lines)


def _main(argv: list) -> int:
    ap = argparse.ArgumentParser(
        prog='deploy_batch',
        description='Batch plans for the integration loop: groups, bisect, fast lane.')
    ap.add_argument('refs', nargs='*', help='branches or commits, in landing order')
    ap.add_argument('--repo', default='.', help='the repository to expand the refs in')
    ap.add_argument('--base', default='', help='the default branch; empty — auto-detect')
    ns = ap.parse_args(argv)
    if not ns.refs:
        ap.error('name at least one branch or commit to plan')
    from clacoto_tools.git_.git_ref import git_ref_default_branch
    default = ns.base or git_ref_default_branch(ns.repo)
    groups, notes = deploy_batch_groups(ns.repo, default, ns.refs)
    for one in groups:
        print(f'{one["ref"]}: {len(one["shas"])} commit(s) ahead of {default}')
    for one in notes:
        print(one)
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
