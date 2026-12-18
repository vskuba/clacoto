"""The integration loop in one command: worktree, cherry-picks, checks, identity, land.

Search: integrate branches into the default branch, cherry-pick into an integration worktree,
run repo checks before landing, land an integration branch fast-forward, deploy integrate loop.

The orchestrator's loop, done by hand dozens of times a day: raise a scratch worktree,
fast-forward it to the default branch, cherry-pick the given commits (a branch — its commits
ahead of the default, in order), run the repo's checks, verify the new commits' identity, and
only then land the result into the main checkout. The first failure stops the run with a clear
report; the default branch is never touched before `--land`, and never pushed.

    cct deploy_.deploy_integrate <repo> <commit|branch> [<commit|branch> ...] [--land] [--no-smoke] [--fast]
    cct deploy_.deploy_integrate <repo> --gc

## The steps

| Step       | What happens                                                                    |
|------------|---------------------------------------------------------------------------------|
| worktree   | reuse (or create) `/tmp/<user>/<repo>-integrate` on branch `<repo>-integrate`, align it to the default branch: commits ahead whose patch-id matches a requested ref stay (the picks of a failed run, recognised as `already picked`), any OTHER commit ahead (an older unrelated run) resets the branch to the default with a note listing what was dropped |
| pick       | cherry-pick each ref; a local branch expands to `default..branch`, oldest first; a conflict is auto-resolved mechanically, or regenerated when it lies wholly in generated docs |
| precheck   | the profile's `precheck` command (layer default: `deploy_precheck`)             |
| lint       | the profile's `lint` command, when set                                          |
| test       | the profile's `test` command (layer default: the suite under a systemd memory scope); `--fast` runs only the tests the change touches (`code_deps_tests`), the default stays the full suite |
| smoke      | the profile's `smoke` command (layer default: `deploy_smoke`); `--no-smoke` skips |
| dependent  | only when the integrated repo is the base (it has `src/clacoto/clacoto`): the `dependent_tests` commands of discovered extensions (plugin mode + entry points), run against the integrated worktree; no extension declares one — skip |
| identity   | every new commit's author and committer e-mail matches the profile's `identity_email` |
| land       | with `--land`: `merge --ff-only` into the default branch of the MAIN checkout, and only when it has no tracked changes, is on the default branch, and the branch did not move meanwhile |
| bump       | after a landing that brought commits: the patch version bumps in every declared place (`deploy_version`), the bump is committed with the profile identity and tagged `vX.Y.Z` locally; `--no-bump` opts out |
| gc         | after a successful `--land`: drop this repo's check logs beyond the newest 5 under the log directory; `--gc` also prunes stale `git worktree` registrations of the integration worktree |

The report header always names the commits the integration branch has AHEAD of the default
branch, with their subjects, and the land step repeats them: what was kept or picked, whatever
its origin, is what a landing brings — so what lands is always shown.

## The per-repo profile

`<repo>/.clacoto/dsh.json` — keys `precheck`, `lint`, `test`, `smoke` (a shell string or an argv
list) plus optional `identity_email` and `identity_name`. A string runs through `bash -c`, so
env assignments work; `{python}`, `{repo}`, `{worktree}` and `{layer_src}` are substituted (the main
checkout's interpreter, the main checkout, the integration worktree, the directory holding the
`clacoto` package that runs the integration). No profile — defaults for a
clacoto-layer checkout (the structural signs of `deploy_smoke_applies`); a repo that is neither
a layer checkout nor carries a profile stops with a clear report: there is nothing to verify.

`--fast` replaces the full suite with the selection of `clacoto.clacoto.code_.code_deps_tests`:
the tests of every module the picked commits touch, plus their transitive dependents' tests.
The selector runs in the integration worktree against the default branch (`--base`), on the
worktree's own code; the selected paths are appended to the profile's `test` command. The
selector's FULL decision (a conftest, pytest config, dependencies, the isolation plugin, a
hub module) runs the whole suite and the step row says why; a profile command that cannot
take paths (no `pytest` in it) falls back to the full suite with a note; no affected tests
skip the step. Without `--fast` nothing changes — the full suite is the default.

The `dependent` step runs the tests extensions declare against the integrated base: an
extension fills `dependent_tests` in its own committed `.clacoto/dsh.json` (a shell string or
argv list), and the loop discovers every installed enabled clacoto-dependent plugin and every
`clacoto.extensions` entry-point registration (`deploy_dependent`, generic — no extension named
in the base), running each declared command in the extension root with `{base}` filled to the
integration worktree (plus `{python}`, `{extension}`, `{layer_src}`, `{repo}`, `{worktree}`). A
base change that breaks an extension's contract — the dashboard's render identity, say — is
caught here before landing; an extension that declares nothing contributes nothing and the step
skips.

⚠⚠ The integration branch is **scratch**, and a rerun recognises itself: its commits ahead of
the default branch are compared with the requested refs by `git patch-id` — a commit whose patch
matches a requested ref is **kept** (the pick step says `already picked`, so a rerun after a
failed run never cherry-picks the same change twice and never conflicts with it), while any OTHER
commit ahead (leftovers of an older unrelated run) **resets** the branch to the default with a
note listing what was dropped — those commits still live in their source branches and are nothing
to this run. When the default moved meanwhile, the kept commits are replayed onto its new tip; a
replay that conflicts resets too, and the picks are simply redone. A dirty integration worktree
is never reset: that may be human work, the run stops.
⚠ The checks run in the integration worktree, under the main checkout's interpreter, with a
sanitized environment: `PYTHONPATH`, `PYTHONHOME`, `VIRTUAL_ENV` and `PYTEST_*` are dropped
from the inherited environment — a `PYTHONPATH` pointing at another checkout makes the suite
collect the wrong modules. A command that needs one of them sets it explicitly itself (the
layer defaults do: `PYTHONPATH=src:.`). The suite command carries its own memory scope
(`systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=0`), and the DBus session
address is supplied when the environment lacks it.
⚠ On a conflict the mechanical hunks are tried first (`git_.git_conflict`: identical sides,
one-sided changes, additive unions — registry tails, table rows, imports). A fully resolved
pick is staged and continued — the author stays the original's, the committer is the profile
identity when set, else the current one — and the pick row says `auto-resolved N hunk(s)`;
the checks after it are the safety net. When the mechanical resolver cannot finish and EVERY
conflicted hunk lies in generated content the layer can render again — a docs block of the
`docs_blocks.DOCS_BLOCKS` registry (the about page included), the env/alias registry pages,
the packaged About mirror — `deploy_.deploy_regen` takes either side, reruns the generators
in the integration worktree on its own code, and the pick is staged and continued the same
way; the pick row says `regenerated: <files>`. Anything unresolved aborts the pick as before:
the report names the files, the hunk counts and every unresolved hunk with its base/ours/theirs
excerpts; the default branch stays untouched. A commit already in the default branch (or
already applied under another sha) is skipped with a note saying where it really is — the
default branch, or the integration branch ahead of it (a kept pick); re-running the same command
after `--land` is a green no-op, not a failure. On a failing check the tail of its output is
printed and the full output saved under `/tmp` (the base directory of the worktrees).
⚠ The loop cleans after itself: a successful `--land` drops this repo's check logs beyond the
newest 5 under `/tmp/<user>/<repo>-integrate-*.log`, and `--gc` does the same for a repo without
integrating anything plus `git worktree prune` when a registration of the integration worktree
went stale (its directory removed by hand). It touches nothing else — never another file, another
directory, another repo's logs, a live worktree or any ref.
⚠ `--land` refuses a main checkout with tracked changes (`git status --porcelain
--untracked-files=no`), a checkout on another branch, and a default branch that moved during
the run. Untracked files do not block the landing: an ff-only merge does not touch them, and
git itself refuses if one would be overwritten. Nothing is ever pushed; no ref other than
the integration branch, (with `--land`) the default branch and the local release tag is ever
written. The bump step after a landing is a row, not a gate: a refusal there does not undo
the land — the work already landed, and the dirty tree refuses the next land until a human
looks. A landing that brought no commits (a green rerun) does not bump.
"""
import argparse
import getpass
import json
import os
import shlex
import subprocess
import sys
import time

from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

from clacoto.config_.config_root import config_root_git, config_root_main_root
from clacoto.deploy_.deploy_dependent import deploy_dependent_plans
from clacoto.deploy_.deploy_profile import deploy_profile_command, deploy_profile_env
from clacoto.deploy_.deploy_regen import deploy_regen_conflicts
from clacoto.deploy_.deploy_smoke import deploy_smoke_applies
from clacoto.deploy_.deploy_version import deploy_version_release
from clacoto.git_.git_command import git_command_ask, git_command_need, git_command_run
from clacoto.git_.git_commit import git_commit_ahead, git_commit_patch_id, git_commit_patch_ids
from clacoto.git_.git_pick import git_pick_apply
from clacoto.git_.git_ref import (git_ref_ahead, git_ref_ahead_shas, git_ref_branch,
                                  git_ref_default_branch, git_ref_exists, git_ref_fast_forward,
                                  git_ref_is_ancestor, git_ref_reset_hard, git_ref_rev_parse)
from clacoto.git_.git_worktree import (git_worktree_create, git_worktree_list, git_worktree_prune,
                                       git_worktree_reuse)
from clacoto.project.project_setup import project_setup_python

# The per-repo check profile: commands and the identity the new commits must carry.
DEPLOY_INTEGRATE_PROFILE = '.clacoto/dsh.json'

# The check steps in run order: fast static checks first, the suite last but for the smoke.
DEPLOY_INTEGRATE_CHECKS = ('precheck', 'lint', 'test', 'smoke')

# One check's ceiling, seconds: the suite of a live repo takes minutes, a hang must not hold
# the loop forever. Git questions get their own, shorter ceiling.
DEPLOY_INTEGRATE_CHECK_TIMEOUT = 3600.0
DEPLOY_INTEGRATE_GIT_TIMEOUT = 120.0

# How many tail lines of a failing output are printed; the whole output goes to the log file.
DEPLOY_INTEGRATE_TAIL = 20

# How many of the repo's check logs stay in the log directory; the rest are dropped by the gc.
DEPLOY_INTEGRATE_LOG_KEEP = 5

# The default commands for a clacoto-layer checkout without a profile. `{python}` is the main
# checkout's interpreter; `{layer_src}` is the directory holding the `clacoto` package that runs
# this integration (a checkout's src/ or site-packages), so the defaults also work for a plugin
# repository with a partial profile, whose own src/ carries no clacoto. `lint` has no default:
# the precheck already carries the lint lane.
DEPLOY_INTEGRATE_LAYER_DEFAULTS = {
    'precheck': 'PYTHONPATH=src:.:{layer_src} {python} -m clacoto.deploy_.deploy_precheck .',
    'test': ('systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=0 '
             '{python} -m pytest -q -p no:cacheprovider -n 8'),
    'smoke': 'PYTHONPATH=src:.:{layer_src} {python} -m clacoto.deploy_.deploy_smoke .',
}


def deploy_integrate(repo, refs, land=False, no_smoke=False, worktree_root='', fast=False,
                     no_bump=False) -> dict:
    """Run the whole integration loop over `repo`; the first failure stops it with a report.

    Search: integrate commits into the default branch, cherry-pick and check before landing,
    the orchestrator integration loop, land an integration branch fast-forward.

    Args:
        repo: the repository to integrate into (its main checkout is resolved from any worktree).
        refs: commits or local branches; a branch expands to its commits ahead of the default
            branch, oldest first.
        land: with True, fast-forward the default branch of the MAIN checkout to the result —
            only when that checkout has no tracked changes, is on the default branch, and it
            did not move.
        no_smoke: skip the smoke check.
        worktree_root: base directory of the stable worktree path; empty — `/tmp/<user>`.
        fast: run only the tests the change touches (`code_deps_tests` selection appended
            to the profile's `test` command); a FULL decision or a command that cannot
            take paths falls back to the full suite, with the reason in the step row.
        no_bump: skip the post-land patch bump and local tag (`deploy_version_release`).

    Returns:
        dict: `{'ok', 'repo', 'main', 'worktree', 'branch', 'default', 'picked', 'kept', 'ahead',
        'head', 'steps': [{'step', 'result', 'sec', 'detail'}], 'error', 'log'}` — `result`
        is `ok`/`fail`/`skip`, `picked` are the cherry-picked commits oldest first, `kept` are
        the branch commits already ahead whose patch matched a requested ref (recognised by
        `git patch-id`, not picked again), `ahead` lists the commits the integration branch has
        ahead of the default branch as `'<sha> <subject>'` (oldest first, what a landing would
        bring), `log` names the saved output of a failing check (empty otherwise).

    ⚠ Nothing is pushed and no foreign ref is written: the integration branch is the tool's
    own, the default branch moves only under `--land` and only fast-forward.
    """
    main = config_root_main_root(Path(repo).resolve())
    if not config_root_git(main, 'rev-parse', '--git-dir'):
        raise RuntimeError(f'{main} is not a git repository')
    if not refs:
        raise RuntimeError('name at least one commit or branch to integrate')
    name = main.name
    base = Path(worktree_root) if worktree_root else Path('/tmp') / getpass.getuser()
    res = {'ok': False, 'repo': name, 'main': str(main), 'worktree': str(base / f'{name}-integrate'),
           'branch': f'{name}-integrate', 'default': '', 'picked': [], 'kept': [], 'ahead': [],
           'head': '', 'steps': [], 'error': '', 'log': ''}
    try:
        res['default'] = git_ref_default_branch(main)
        base_tip = _git(main, 'rev-parse', res['default'])
        profile = deploy_integrate_profile(main)
        started = time.monotonic()
        try:
            shas, notes = _expand_refs(main, res['default'], refs)
        except RuntimeError as err:
            _row(res, 'pick', started, 'fail', str(err))
            raise
        _phase(res, 'worktree', _worktree, res, main, base_tip, shas, profile)
        _phase(res, 'pick', _pick, res, main, shas, notes, profile)
        # What a landing would bring: kept picks and fresh ones alike — the report must
        # always show every commit the branch carries over the default branch.
        res['ahead'] = git_ref_ahead(res['worktree'], res['default'])
        _checks(res, main, profile, no_smoke, base, fast)
        _phase(res, 'dependent', _dependent, res, main, base)
        _phase(res, 'identity', _identity, res, profile)
        if land:
            _phase(res, 'land', _land, res, main, base_tip)
            _bump(res, main, profile, no_bump)
            _gc_logs(res, base)
        else:
            res['head'] = _git(res['worktree'], 'rev-parse', 'HEAD')
            _row(res, 'land', time.monotonic(), 'skip',
                 f'not requested; {res["branch"]} at {res["head"][:12]}')
        res['ok'] = True
    except RuntimeError as err:
        res['error'] = str(err)

    _journal_run(res)

    return res


def deploy_integrate_profile(root) -> dict:
    """The repo's check profile from `.clacoto/dsh.json`; no file or broken JSON — an empty dict.

    Search: read the repo check profile, dsh.json commands, per-repo test precheck smoke lint.

    The keys the loop reads: `precheck`, `lint`, `test`, `smoke` (a shell string or an argv
    list), `identity_email`, `identity_name`. Foreign keys are kept but never read here.
    A broken file is an empty profile, not a crash: the caller decides whether defaults apply.
    """
    try:
        with open(Path(root) / DEPLOY_INTEGRATE_PROFILE, encoding='utf-8') as handle:
            raw = json.load(handle)
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def deploy_integrate_format(res: dict) -> str:
    """The run as a short table — step, result, time — and the failure report under it.

    Search: integration report table, integrate step results, integration failure tail.

    The header names the commits the integration branch has ahead of the default branch,
    with their subjects: leftover picks of a failed run are no longer picked but still land,
    so what a landing brings is always shown.
    """
    lines = [f'integrate {res["repo"]}: {len(res["picked"])} commit(s) picked on {res["branch"]}']
    ahead = res.get('ahead') or []
    if ahead:
        lines.append(f'ahead of {res["default"]} ({len(ahead)} commit(s), what a landing brings):')
        lines.extend(f'  {one}' for one in ahead)
    lines += [f'worktree: {res["worktree"]}',
              f'{"step":<12} {"result":<7} {"time":>7}']
    for one in res['steps']:
        lines.append(f'{one["step"]:<12} {one["result"]:<7} {one["sec"]:>6.2f}s'
                     + (f'  {one["detail"]}' if one['detail'] else ''))
    if res['ok']:
        lines.append(f'ok: HEAD {res["head"][:12]}')
    else:
        lines.append(f'FAILED: {res["error"]}')
    return '\n'.join(lines)


def deploy_integrate_gc(repo, worktree_root='') -> dict:
    """The loop's own tidiness: this repo's check logs beyond the newest 5, stale worktrees.

    Search: prune integrate check logs, clean /tmp integrate leftovers, prune stale integration
    worktree registrations, deploy integrate gc, temp cleanup after a successful land, plugin
    cache housekeeping once a day from gc.

    Removes every `<repo>-integrate-*.log` under the log directory except the newest
    `DEPLOY_INTEGRATE_LOG_KEEP` (by modification time), and runs `git worktree prune` when a
    registration of THIS loop's integration worktree went stale (its directory removed by
    hand). The third half folds in here is the once-a-day plugin cache sweep
    (`deploy_plugin_cache_housekeep`) — the machine's own tidiness, failure-soft: cleaning the
    cache never breaks or fails the gc. ⚠ Nothing else is touched: never another file, another
    directory, another repo's logs, a live worktree or any ref.

    Args:
        repo: the repository whose outputs are cleaned (any checkout of it).
        worktree_root: override for the log/worktree base; empty — `/tmp/<user>`.

    Returns:
        dict: `{'ok', 'repo', 'main', 'base', 'dropped', 'kept', 'worktrees', 'cache', 'error'}` —
        `dropped`/`kept` are the log paths, `worktrees` the stale registrations pruned, `cache`
        the plugin cache housekeeping outcome (`{'ran', 'reason', ...}`).
    """
    main = config_root_main_root(Path(repo).resolve())
    name = main.name
    base = Path(worktree_root) if worktree_root else Path('/tmp') / getpass.getuser()
    res = {'ok': False, 'repo': name, 'main': str(main), 'base': str(base),
           'dropped': [], 'kept': [], 'worktrees': [], 'cache': None, 'error': ''}
    try:
        if not config_root_git(main, 'rev-parse', '--git-dir'):
            raise RuntimeError(f'{main} is not a git repository')
        res['dropped'], res['kept'] = _gc_logs_files(base, name)
        res['worktrees'] = _gc_worktrees(main, base, name)
        res['ok'] = True
    except (RuntimeError, OSError) as err:
        res['error'] = str(err)
    res['cache'] = _gc_cache()
    return res


def _main(argv: list) -> int:
    ap = argparse.ArgumentParser(
        prog='deploy_integrate',
        description='The integration loop: worktree, cherry-picks, checks, identity, land.')
    ap.add_argument('repo', help='the repository to integrate into')
    ap.add_argument('refs', nargs='*', help='commits or branches; a branch — its commits ahead '
                    'of the default branch, in order')
    ap.add_argument('--land', action='store_true',
                    help='fast-forward the default branch of the main checkout to the result')
    ap.add_argument('--no-smoke', action='store_true', help='skip the smoke check')
    ap.add_argument('--no-bump', action='store_true',
                    help='skip the post-land patch bump and local release tag')
    ap.add_argument('--fast', action='store_true',
                    help='run only the tests the change touches (code_deps_tests selection); '
                         'a full-run decision or a command that cannot take paths falls back '
                         'to the full suite')
    ap.add_argument('--gc', action='store_true',
                    help='clean instead of integrating: drop this repo’s check logs beyond the '
                         'newest 5 under /tmp/<user>, prune stale git worktree registrations of '
                         'its integration worktree, run the plugin cache sweep if a day passed; '
                         'touches nothing else')
    ns = ap.parse_args(argv)
    if ns.gc:
        res = deploy_integrate_gc(ns.repo)
        print(_gc_format(res))
        return 0 if res['ok'] else 1
    if not ns.refs:
        ap.error('name at least one commit or branch to integrate (or use --gc)')
    res = deploy_integrate(ns.repo, ns.refs, land=ns.land, no_smoke=ns.no_smoke, fast=ns.fast,
                           no_bump=ns.no_bump)
    print(deploy_integrate_format(res))
    return 0 if res['ok'] else 1


def _phase(res: dict, name: str, fn, *args) -> None:
    """Run one phase; a refusal becomes a `fail` row before it stops the run."""
    started = time.monotonic()
    try:
        fn(*args)
    except RuntimeError as err:
        _row(res, name, started, 'fail', str(err).splitlines()[0])
        raise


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


def _worktree(res: dict, main: Path, base_tip: str, shas: list, profile: dict) -> None:
    """Reuse or create the stable integration worktree and align its scratch branch."""
    started = time.monotonic()
    wt = Path(res['worktree'])
    if wt.exists():
        detail = git_worktree_reuse(main, wt, res['branch'])
    else:
        git_worktree_create(main, wt, res['branch'], res['default'])
        detail = 'created'
    if _git(wt, 'rev-parse', 'HEAD') == base_tip:
        detail += f', at {res["default"]} {base_tip[:12]}'
    else:
        detail += ', ' + _align_scratch(res, wt, base_tip, shas, profile)
    _row(res, 'worktree', started, 'ok', detail)


def _align_scratch(res: dict, wt: Path, base_tip: str, shas: list, profile: dict) -> str:
    """Tell the branch's commits ahead of the default: keep this run's own picks, drop the rest.

    A rerun after a failed run must neither pick the same change twice nor conflict with it:
    an ahead commit whose patch-id equals a requested ref's patch-id is KEPT (`res['kept']`,
    the pick step recognises it by the same id), while any OTHER commit ahead belongs to an
    older unrelated run: the scratch branch is reset to the default and the note lists what was
    dropped — those commits still live in their source branches. Returns the row's note.
    """
    ahead = git_ref_ahead_shas(wt, res['default'])
    if not ahead:                       # the branch is only behind — a plain fast-forward
        git_ref_fast_forward(wt, res['default'])
        return f'fast-forwarded to {res["default"]} {base_tip[:12]}'
    ids = git_commit_patch_ids(wt, [*ahead, *shas])
    want = {ids[one] for one in shas if ids.get(one)}
    kept = [one for one in ahead if ids.get(one) and ids[one] in want]
    if len(kept) < len(ahead):
        note = _commits_note(wt, ahead)                  # read it before the reset buries it
        git_ref_reset_hard(wt, res['default'])
        res['kept'] = []
        return (f'reset to {res["default"]} {base_tip[:12]} — dropped {len(ahead)} leftover '
                f'commit(s) of earlier runs (they still live in their source branches): {note}')
    if not git_ref_is_ancestor(wt, res['default']):
        # The default moved under the kept picks — replay them onto its new tip; a replay that
        # conflicts is not worth arguing about: reset, the pick step redoes them in order.
        fork = _git(wt, 'merge-base', res['default'], 'HEAD')
        rc, _, _ = git_command_run(wt, 'rebase', '--onto', base_tip, fork,
                                   env=_pick_env(wt, profile))
        if rc != 0:
            git_command_ask(wt, 'rebase', '--abort')
            git_ref_reset_hard(wt, res['default'])
            res['kept'] = []
            return (f'reset to {res["default"]} {base_tip[:12]} — the already-picked commits '
                    'did not replay onto the moved branch, they are picked again')
        res['kept'] = git_ref_ahead_shas(wt, res['default'])
        return (f'kept {len(kept)} already-picked commit(s), replayed onto '
                f'{res["default"]} {base_tip[:12]}')
    res['kept'] = kept
    return f'kept {len(kept)} already-picked commit(s) ahead of {res["default"]}'


def _commits_note(wt, shas) -> str:
    """The commits as `'<sha> <subject>'`, joined — what a reset dropped, named one by one."""
    return '; '.join(_git(wt, 'show', '-s', '--format=%h %s', one)[:90] for one in shas)


def _pick(res: dict, main: Path, shas: list, notes: list, profile: dict) -> None:
    """Cherry-pick the resolved commits onto the integration branch; the picks a failed run left
    on the branch are recognised by patch-id and skipped, mechanical conflicts are
    auto-resolved, conflicts wholly in generated docs are regenerated, the rest abort and
    are reported."""
    started = time.monotonic()
    wt = res['worktree']
    kept_ids = {one for one in git_commit_patch_ids(wt, res['kept']).values() if one}
    env = _pick_env(wt, profile)
    python = project_setup_python(str(main))
    picked = []
    for sha in shas:
        if git_ref_is_ancestor(wt, sha):
            where = (f'already in {res["default"]}' if git_ref_is_ancestor(wt, sha, res['default'])
                     else f'already on {res["branch"]} (ahead of {res["default"]})')
            notes.append(f'{sha[:12]}: {where} — skipped')
            continue
        if kept_ids and git_commit_patch_id(wt, sha) in kept_ids:
            # The worktree step kept this ref's twin ahead of the default — re-picking it would
            # only conflict with it.
            notes.append(f'{sha[:12]}: already picked on {res["branch"]} '
                         f'(ahead of {res["default"]}) — skipped')
            continue
        got = git_pick_apply(wt, sha, env=env,
                             regen=lambda repo: deploy_regen_conflicts(repo, python=python))
        if got['status'] == 'empty':
            notes.append(f'{sha[:12]}: already applied — skipped')
            continue
        if got['status'] == 'emptied':
            notes.append(f'{sha[:12]}: already applied — skipped (the union emptied the pick)')
            continue
        picked.append(sha)
        if got['resolved_hunks']:
            notes.append(f'{sha[:12]}: auto-resolved {got["resolved_hunks"]} hunk(s)')
        if got.get('regenerated'):
            notes.append(f'{sha[:12]}: regenerated: {", ".join(got["regenerated"])}')
    res['picked'] = picked
    _row(res, 'pick', started, 'ok',
         '; '.join([f'{len(picked)} commit(s) onto {res["branch"]}', *notes]))


def _pick_env(wt: str, profile: dict) -> dict:
    """The cherry-pick environment: the profile identity as committer when it is set."""
    env = dict(os.environ)
    email = str(profile.get('identity_email') or '').strip()
    if email:
        env['GIT_COMMITTER_EMAIL'] = email
        env['GIT_COMMITTER_NAME'] = (str(profile.get('identity_name') or '').strip()
                                     or config_root_git(wt, 'config', 'user.name')
                                     or email.split('@')[0])
    return env


def _checks(res: dict, main: Path, profile: dict, no_smoke: bool, base: Path,
            fast: bool = False) -> None:
    """Run the profile's checks in the integration worktree; the first failure stops the run.

    The environment is sanitized (`deploy_profile_env`): inherited `PYTHONPATH`, `PYTHONHOME`,
    `VIRTUAL_ENV`, `PYTEST_*` and the launching project's own settings never reach a check
    unless the command sets them itself.
    With `fast`, the test step runs the `code_deps_tests` selection instead of the whole
    suite — a FULL decision or a command that cannot take paths falls back, with a note.
    """
    wt = Path(res['worktree'])
    layer = deploy_smoke_applies(wt)
    if not profile and not layer:
        message = (f'no checks to run: {main / DEPLOY_INTEGRATE_PROFILE} is missing and '
                   f'{main.name} is not a clacoto-layer checkout — write the profile '
                   f'(keys: {", ".join(DEPLOY_INTEGRATE_CHECKS)})')
        _row(res, 'checks', time.monotonic(), 'fail', message)
        raise RuntimeError(message)
    python = project_setup_python(str(main))
    env = deploy_profile_env()
    bus = Path(f'/run/user/{os.getuid()}/bus')
    if not env.get('DBUS_SESSION_BUS_ADDRESS') and bus.exists():
        env['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={bus}'
    # The suite-run trigger: a pytest launched inside the integration loop is an 'integrate' run
    # (the isolation plugin reads this marker; a bare `pytest` reads 'manual'). Set after the
    # sanitization so it reaches the test step — it is a launcher marker, not a project setting.
    env['CLACOTO_TESTS_TRIGGER'] = 'integrate'
    # The directory holding the running `clacoto` package (for PYTHONPATH): one floor up
    # is the package itself in both layouts, its parent is the holder — no constant climb
    # of two floors, which lands in `lib/pythonX` and sweeps site-packages in a wheel.
    fill = {'python': python, 'repo': str(main), 'worktree': str(wt),
            'layer_src': str(Path(__file__).resolve().parents[1].parent)}
    for name in DEPLOY_INTEGRATE_CHECKS:
        started = time.monotonic()
        if name == 'smoke' and no_smoke:
            _row(res, name, started, 'skip', '--no-smoke')
            continue
        cmd = profile.get(name) or (DEPLOY_INTEGRATE_LAYER_DEFAULTS.get(name, '') if layer else '')
        if not cmd:
            _row(res, name, started, 'skip', 'not in the profile')
            continue
        note = ''
        fast_run = False
        if name == 'test' and fast:
            cmd, note, fast_run = _fast_test_command(cmd, _fast_select(wt, res['default'], python))
            if cmd is None:
                _row(res, name, started, 'skip', note)
                continue
        argv = deploy_profile_command(cmd, fill)
        # The selected-run marker: the isolation plugin reads it into the run's `tests.run` /
        # `tests.memory` events (`fast: true`), so the Tests page shows exactly the runs whose
        # `--fast` selection reached the command — a FULL or fallback run stays unmarked. Set per
        # step and popped right after: the marker belongs to the suite, never to the smoke.
        if name == 'test' and fast_run:
            env['CLACOTO_TESTS_FAST'] = '1'
        rc, out = _check_run(argv, wt, env)
        if name == 'test' and fast_run:
            env.pop('CLACOTO_TESTS_FAST', None)
        last = next((line for line in reversed(out.splitlines()) if line.strip()), '')
        # The test step journals pytest's machine summary ('8204 passed … in 112 s') — counts and
        # duration only, the backfill source for suite-run history. The recognizer gates it: any
        # other output (people's test talk) stays out of the journal, only the log path is kept.
        summary = ''
        if name == 'test':
            from clacoto.tool_.tool_stats_tests import tool_stats_tests_summary_line  # noqa: PLC0415
            summary = tool_stats_tests_summary_line(last)
        if rc != 0:
            log = base / f'{res["repo"]}-integrate-{name}-{time.strftime("%Y%m%d-%H%M%S")}.log'
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(out, encoding='utf-8')
            res['log'] = str(log)
            tail = '\n'.join(out.splitlines()[-DEPLOY_INTEGRATE_TAIL:])
            _row(res, name, started, 'fail', f'rc {rc}; full output: {log}')
            if summary:
                res['steps'][-1]['summary'] = summary
            if name == 'test' and fast_run:
                res['steps'][-1]['fast'] = True
            raise RuntimeError(f'{name} failed (rc {rc if rc is not None else "timeout"}), '
                               f'command: {" ".join(argv)}\ntail:\n{tail}\nfull output: {log}')
        _row(res, name, started, 'ok', (note + '; ' if note else '') + last[:120])
        if summary:
            res['steps'][-1]['summary'] = summary
        if name == 'test' and fast_run:
            res['steps'][-1]['fast'] = True


def _check_run(argv: list, cwd: Path, env: dict) -> tuple:
    """One check command: (return code, whole output); a timeout is a failure with its partial output."""
    try:
        done = subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, text=True,
                              timeout=DEPLOY_INTEGRATE_CHECK_TIMEOUT)
    except subprocess.TimeoutExpired as bad:
        part = ''.join(one for one in (bad.stdout, bad.stderr) if isinstance(one, str))
        return None, part + f'\ntimed out after {DEPLOY_INTEGRATE_CHECK_TIMEOUT:g} s'
    except OSError as bad:
        return 127, f'could not run: {bad}'
    return done.returncode, (done.stdout or '') + (done.stderr or '')


def _dependent(res: dict, main: Path, base: Path) -> None:
    """Run the dependent tests the discovered extensions declare, against the integrated worktree.

    Search: integration dependent tests step, run extension dependent tests against the worktree,
    catch an extension contract break before landing.

    Each plan's command runs in the extension root with `{base}` filled to the integration
    worktree, so the extension's tests import the integrated base, not the installed snapshot.
    No extension declares `dependent_tests` — the step skips with a note. The first failing
    command stops the run with its saved log; the discovery itself is generic (no extension
    named in the base).
    """
    if not (main / 'src' / 'clacoto' / 'clacoto').is_dir():
        # Dependent tests pin an extension against the BASE; integrating any other repo (an
        # extension, a project) cannot break that contract, so the step stays out of its way.
        _row(res, 'dependent', time.monotonic(), 'skip', 'not the clacoto base: no dependent tests')
        return
    plans = deploy_dependent_plans()
    if not plans:
        _row(res, 'dependent', time.monotonic(), 'skip', 'no extension declares dependent_tests')
        return
    wt = Path(res['worktree'])
    python = project_setup_python(str(main))
    env = deploy_profile_env()
    bus = Path(f'/run/user/{os.getuid()}/bus')
    if not env.get('DBUS_SESSION_BUS_ADDRESS') and bus.exists():
        env['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={bus}'
    env['CLACOTO_TESTS_TRIGGER'] = 'integrate'
    layer_src = str(Path(__file__).resolve().parents[1].parent)
    for plan in plans:
        started = time.monotonic()
        root = plan['root']
        fill = {'python': python, 'repo': str(main), 'worktree': str(wt),
                'layer_src': layer_src, 'base': str(wt), 'extension': str(root)}
        argv = deploy_profile_command(plan['command'], fill)
        rc, out = _check_run(argv, root, env)
        last = next((line for line in reversed(out.splitlines()) if line.strip()), '')
        if rc != 0:
            log = base / f'{res["repo"]}-integrate-dependent-{root.name}-' \
                       f'{time.strftime("%Y%m%d-%H%M%S")}.log'
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(out, encoding='utf-8')
            res['log'] = str(log)
            tail = '\n'.join(out.splitlines()[-DEPLOY_INTEGRATE_TAIL:])
            _row(res, 'dependent', started, 'fail', f'{root.name}: rc {rc}; full output: {log}')
            raise RuntimeError(f'dependent tests of {root.name} failed '
                               f'(rc {rc if rc is not None else "timeout"}), '
                               f'command: {" ".join(argv)}\ntail:\n{tail}\nfull output: {log}')
        _row(res, 'dependent', started, 'ok', f'{root.name}: {last[:100]}')


def _fast_select(wt: Path, default: str, python: str):
    """The test selection for the picked change, from the worktree's own `code_deps_tests`.

    The selector runs on the worktree's code (`PYTHONPATH` over its floors) against the
    default branch; a worktree without the module, or a broken answer, is None — the
    caller falls back to the full suite and says so.
    """
    env = {**deploy_profile_env(), 'PYTHONPATH': f'{wt / "src"}:{wt}'}
    rc, out = _check_run([python, '-m', 'clacoto.clacoto.code_.code_deps_tests',
                          str(wt), '--base', default, '--json'], wt, env)
    if rc != 0:
        return None
    try:
        res = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None
    return res if isinstance(res, dict) and 'tests' in res else None


def _fast_test_command(cmd, decision):
    """The test command under `--fast`: (command or None to skip, the note for the row, applied).

    The selected paths are appended to the profile command — a shell string gets them
    quoted, an argv list as they stand. A command without `pytest` in it cannot take
    paths: the full suite runs instead, with a note. A FULL decision keeps the command
    and carries the selector's reasons; an empty selection skips the step.
    `applied` is True only when the paths actually reached the command — the caller marks
    the subprocess with `CLACOTO_TESTS_FAST` from it, so the run's `tests.run` event says
    honestly whether it was a selected run or a fallback of the full suite.
    """
    if decision is None:
        return cmd, 'fast: selector unavailable in the worktree — full suite', False
    if decision.get('full'):
        return (cmd, 'fast: full run — ' + '; '.join(decision.get('reasons') or []), False)
    tests = decision.get('tests') or []
    if not tests:
        return None, 'fast: no affected tests — step skipped', False
    parts = [cmd] if isinstance(cmd, str) else [str(one) for one in cmd]
    if not any('pytest' in one for one in parts):
        return cmd, 'fast: the profile test command cannot take paths — full suite', False
    quoted = ' '.join(shlex.quote(one) for one in tests)
    if isinstance(cmd, str):
        return f'{cmd} {quoted}', f'fast: {len(tests)} selected test file(s)', True
    return [*cmd, *tests], f'fast: {len(tests)} selected test file(s)', True


def _identity(res: dict, profile: dict) -> None:
    """Every new commit's author and committer identity matches the profile, when it is set."""
    started = time.monotonic()
    email = str(profile.get('identity_email') or '').strip()
    if not email:
        _row(res, 'identity', started, 'skip', 'no identity_email in the profile')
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
    _row(res, 'identity', started, 'ok', f'{len(new)} commit(s) carry {email}')


def _land(res: dict, main: Path, base_tip: str) -> None:
    """Fast-forward the default branch of the MAIN checkout — only when it is safe.

    Dirty means TRACKED changes only: an ff-only merge does not touch untracked files
    (another session's notes, a stray worktree directory), and git itself refuses the
    merge when an untracked file would be overwritten.
    """
    started = time.monotonic()
    if git_command_ask(main, 'status', '--porcelain', '--untracked-files=no'):
        raise RuntimeError(f'the main checkout {main} is dirty (tracked changes) — refusing to land')
    here = git_ref_branch(main)
    if here != res['default']:
        raise RuntimeError(f'the main checkout is on {here!r}, not {res["default"]!r} — refusing to land')
    now = git_ref_rev_parse(main, res['default'])
    if now != base_tip:
        raise RuntimeError(f'{res["default"]} moved during the run '
                           f'({base_tip[:12]} -> {now[:12]}) — refusing to land')
    git_ref_fast_forward(main, res['branch'])
    res['head'] = git_ref_rev_parse(main, 'HEAD')
    ahead = res.get('ahead') or []
    detail = (f'landed {len(ahead)} commit(s): ' + '; '.join(ahead) + '; ' if ahead else 'landed; ')
    _row(res, 'land', started, 'ok', f'{detail}HEAD {res["head"][:12]}')


def _bump(res: dict, main: Path, profile: dict, no_bump: bool) -> None:
    """The post-land release: patch bump, bump commit, local tag — a row, not a gate.

    The work already landed, so a refusal here is a `fail` row, not a failed run (the same
    stance as the gc step). A landing that brought no commits — a green rerun — does not
    bump; `--no-bump` opts out; a repo that declares no version skips with its reason.
    """
    started = time.monotonic()
    if no_bump:
        _row(res, 'bump', started, 'skip', '--no-bump')
        return
    if not (res.get('ahead') or []):
        _row(res, 'bump', started, 'skip', 'the landing brought no commits')
        return
    identity = ({'name': profile.get('identity_name'), 'email': profile.get('identity_email')}
                if str(profile.get('identity_email') or '').strip() else None)
    got = deploy_version_release(main, identity=identity, python=project_setup_python(str(main)))
    if got['skipped']:
        _row(res, 'bump', started, 'skip', got['error'])
        return
    if not got['ok']:
        _row(res, 'bump', started, 'fail', got['error'])
        return
    if got['commit']:
        res['head'] = got['commit']
    tag = got['tag'] or f'v{got["new"]} (tag exists, not moved)'
    _row(res, 'bump', started, 'ok', f'{got["old"]} -> {got["new"]}, tag {tag}')


def _gc_logs(res: dict, base: Path) -> None:
    """The gc row of a run: drop this repo's check logs beyond the newest 5, fold in the plugin
    cache sweep of the day; a refusal is a row, not a failed run — the work already landed."""
    started = time.monotonic()
    try:
        dropped, kept = _gc_logs_files(base, res['repo'])
    except OSError as err:
        _row(res, 'gc', started, 'fail', str(err))
        return
    detail = (f'dropped {len(dropped)} old check log(s), kept the newest {len(kept)}'
              if dropped else f'nothing to drop, {len(kept)} log(s) in the newest 5')
    _row(res, 'gc', started, 'ok', detail + '; plugin cache: ' + _gc_cache_summary(_gc_cache()))


def _gc_logs_files(base: Path, name: str) -> tuple:
    """Remove `{name}-integrate-*.log` under `base` beyond the newest keep; returns the lists.

    Only files of this one repo's own name pattern are touched — never a directory (the
    worktree itself is a sibling), never another repo's logs. `(dropped, kept)` as strings.
    """
    files = sorted((one for one in base.glob(f'{name}-integrate-*.log') if one.is_file()),
                   key=lambda one: (one.stat().st_mtime, one.name))
    keep = max(1, DEPLOY_INTEGRATE_LOG_KEEP)
    gone, rest = files[:-keep] if len(files) > keep else [], files[-keep:]
    for one in gone:
        one.unlink(missing_ok=True)
    return [str(one) for one in gone], [str(one) for one in rest]


def _gc_worktrees(main: Path, base: Path, name: str) -> list:
    """Prune stale registrations of THIS loop's worktrees; a live worktree is never touched."""
    own = str(base / f'{name}-integrate')
    stale = [str(one.get('path', '')) for one in git_worktree_list(main)
             if str(one.get('path', '')).startswith(own)
             and one.get('path') and not Path(one['path']).exists()]
    if stale:
        git_worktree_prune(main)
    return stale


def _gc_cache() -> dict:
    """The plugin-cache half of the gc: the once-a-day sweep, failure-soft — cleaning the machine's
    cache must never break or fail the integration that happened to call it."""
    try:
        from clacoto.deploy_.deploy_plugin_cache import deploy_plugin_cache_housekeep
        return deploy_plugin_cache_housekeep()
    except Exception as err:                    # the failure-soft contract is the whole point here
        return {'ran': False, 'reason': f'{type(err).__name__}: {err}', 'report': None}


def _gc_cache_summary(out: dict) -> str:
    """One line for a gc row: what the cache sweep removed, or why it stayed quiet."""
    if out.get('ran') and out.get('report') is not None:
        report = out['report']
        return (f'removed {len(report["dropped"])} old version(s), '
                f'{report["bytes"] / 1048576:.0f} MiB'
                if report['dropped'] else 'nothing beyond the kept versions')
    return f'skipped ({out.get("reason", "unknown")})'


def _gc_format(res: dict) -> str:
    """The gc report: what fell of the logs, what registrations were pruned, the cache half."""
    lines = [f'gc {res["repo"]} in {res["base"]}:']
    lines.append(f'gc   logs: dropped {len(res["dropped"])}, kept the newest {len(res["kept"])}'
                 + (': ' + ', '.join(Path(one).name for one in res['dropped'])
                    if res['dropped'] else ''))
    lines.append('gc   worktrees: pruned stale registration(s): ' + ', '.join(res['worktrees'])
                 if res['worktrees'] else 'gc   worktrees: no stale registrations')
    lines.append('gc   plugin cache: ' + _gc_cache_summary(res.get('cache') or {}))
    if not res['ok']:
        lines.append(f'FAILED: {res["error"]}')
    return '\n'.join(lines)


def _git(repo, *args, env=None) -> str:
    """A git command whose answer is needed; a refusal raises with git's own words."""
    return git_command_need(repo, *args, env=env, timeout=DEPLOY_INTEGRATE_GIT_TIMEOUT)


def _row(res: dict, step: str, started: float, result: str, detail: str = '') -> None:
    """One step row of the report: the result and the seconds the step took."""
    res['steps'].append({'step': step, 'result': result,
                         'sec': round(time.monotonic() - started, 2), 'detail': detail})


def _journal_run(res: dict) -> None:
    """The run's step rows to the unified journal, one `deploy.integrate` event each.

    What lands: the step, its result, its seconds, the repo's name, the test step's `fast` mark
    and the PATH of the failing check's log — never the log text, never the row's prose detail:
    a check output is people's test talk, the journal stores where it is, not what it says. The
    one exception is the test step's `summary`: pytest's own machine counts line ('8204 passed …
    in 112 s'), the backfill source for suite-run history — numbers, not people's words.
    Failure-soft: the journal must not break the integration report.
    """
    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append
        for row in res['steps']:
            clacoto_journal_append('deploy.integrate',
                                   {'repo': res['repo'], 'step': row['step'],
                                    'result': row['result'], 'seconds': row['sec'],
                                    'ok': bool(res['ok']), 'log': res['log'],
                                    'fast': bool(row.get('fast')),
                                    'summary': row.get('summary', '')})
    except Exception:                                       # noqa: BLE001 — the journal must not break the report
        pass


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
