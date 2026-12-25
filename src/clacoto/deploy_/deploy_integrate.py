"""The integration loop in one command: worktree, cherry-picks, checks, identity, land.

Search: integrate branches into the default branch, cherry-pick into an integration worktree,
run repo checks before landing, land an integration branch fast-forward, batch land several
branches at once, bisect the branch that broke the suite, resolve shared counters on a pick.
Documentation: deploy_integrate

The orchestrator's loop, done by hand dozens of times a day: raise a scratch worktree,
fast-forward it to the default branch, cherry-pick the given commits (a branch — its commits
ahead of the default, in order), run the repo's checks, verify the new commits' identity, and
only then land the result into the main checkout. The first failure stops the run with a clear
report; the default branch is never touched before `--land`, and never pushed.

    cct deploy_.deploy_integrate <repo> <commit|branch> [<commit|branch> ...] [--land] [--no-smoke] [--full]
    cct deploy_.deploy_integrate <repo> <branch1> <branch2> ... [--batch] [--land] [--no-bump]
    cct deploy_.deploy_integrate <repo> --gc

## Batch landing (`--batch`, automatic for two or more branch refs)

One worktree cycle for a whole set of branches: every branch is picked in the given order,
precheck + lint + the FULL suite + smoke run ONCE for the integrated tree, and on green all
branches land together with one version bump. A branch whose pick conflicts beyond the
automatic rules is SKIPPED with its reason (the conflict report of its files included) and the
rest continue — one stale card branch no longer poisons the batch. On a red check run the
batch bisects: halving the branch set (`deploy_.deploy_batch.deploy_batch_bisect`) finds the
largest green prefix, the remaining branches are tried one by one against it, the green set
lands and the culprit branches are named — every extra suite run is reported as its own
`bisect-run` row. `--fast` never applies to a batch (the full suite is the point); the batch
is entered automatically when two or more LOCAL BRANCH refs are given, so the plain
`<repo> <b1> <b2> --land` form bisects too; a single branch keeps the flat loop, with the
fast test step on by default (`--full` forces the suite).

## The steps

| Step       | What happens                                                                    |
|------------|---------------------------------------------------------------------------------|
| worktree   | reuse (or create) `/tmp/<user>/<repo>-integrate` on branch `<repo>-integrate`, align it to the default branch: commits ahead whose patch-id matches a requested ref stay (the picks of a failed run, recognised as `already picked`), any OTHER commit ahead (an older unrelated run) resets the branch to the default with a note listing what was dropped |
| pick       | cherry-pick each ref; a local branch expands to `default..branch`, oldest first; a conflict is auto-resolved mechanically, by the SHARED-COUNTER rules (`deploy_.deploy_counters`: names union, level = max(both)+1), or by regeneration when it lies wholly in generated docs |
| counters | after the picks: the drift rules over the merged tree — `CLACOTO_API_LEVEL` follows the names union, `TOOL_STATS_MODEL_VERSION` takes max when the tree sits below the default branch, the generated docs (env and alias registries, About page + packaged copy, every registered docs block) regenerate from the merged tree, and the profile's optional `regen_goldens` command runs; whatever moved is committed as one `chore: shared counters resolved for the integrated set` commit |
| precheck   | the profile's `precheck` command (layer default: `deploy_precheck`)             |
| lint       | the profile's `lint` command, when set                                          |
| test       | the profile's `test` command (layer default: the suite under a systemd memory scope); by default a single-branch land runs only the tests the change touches (`code_deps_tests`), `--full` forces the whole suite |
| smoke      | the profile's `smoke` command (layer default: `deploy_smoke`); `--no-smoke` skips |
| dependent  | only when the integrated repo is the base (it has `src/clacoto/clacoto`): the `dependent_tests` commands of discovered extensions (plugin mode + entry points), run against the integrated worktree on an interpreter resolved against the EXTENSION (its `.venv` / its `dependent_python`, probed for its declared deps); no extension declares one, or none provides such an interpreter — skip with the reason |
| identity   | every new commit's author and committer e-mail matches the profile's `identity_email` |
| land       | with `--land`: `merge --ff-only` into the default branch of the MAIN checkout, and only when it has no tracked changes, is on the default branch, and the branch did not move meanwhile |
| bump       | after a landing that brought commits: the patch version bumps in every declared place of each package the landing touched (`deploy_version`), the bump is committed with the profile identity and tagged `clacoto-vX.Y.Z` / `clacoto-tools-vX.Y.Z` locally (plain `vX.Y.Z` in a one-package repo); `--no-bump` opts out of the bump, not of the tag — a declared version with no tag yet gets one on the landed commit |
| gc         | after a successful `--land`: drop this repo's check logs beyond `tests.log_keep` under the log directory and report the plugin cache’s old copies without removing any; `--gc` also prunes stale `git worktree` registrations of the integration worktree |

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

The test step of a single-branch land is FAST by default: it runs the selection of
`clacoto.clacoto.code_.code_deps_tests` instead of the whole suite — the tests of every module
the picked commits touch, plus their transitive dependents' tests. `--full` forces the suite.
The selector runs in the integration worktree against the default branch (`--base`), on the
worktree's own code; the selected paths are appended to the profile's `test` command. The
selector's FULL decision (a conftest, pytest config, dependencies, the isolation plugin, a
hub module) runs the whole suite and the step row says why; a profile command that cannot
take paths (no `pytest` in it) falls back to the full suite with a note; no affected tests
skip the step. Whatever test step runs the whole command carries `CLACOTO_TESTS_FULL=1`, so
the sandbox budget plan (`tests_budget`) schedules the suite instead of re-selecting: the run
waits for one of the machine's full-suite slots and has its `-n` bounded by the cores over the
active runs (never widened). A monorepo checkout carries two suites: the selector's `scope`
decides where the run happens — a tools change runs the member's own pytest in
`clacoto-tools/` alone (core tests never run for it), a core change runs the core suite alone,
and a change in a root shared file (the conftest, a config, the lock) chains the two suites
with `&&`. A change that touches ONLY docs and non-code assets
(`deploy_.deploy_batch.deploy_batch_docs_only`) takes the fast lane to its end: the test step
skips with `docs/assets-only change`, unless the repository declares lints (`tests_lint`): then
the step runs those lints alone. The docs that matter are also held by the precheck's
`docs`/`env`/`alias` gates and, where the repo declares them, by the `regen_goldens` diff. A
BATCH never uses the fast lane (the whole point of a batch is the suite over the combined
tree), and its checks run under `CLACOTO_TESTS_FULL=1` for the same reason.

The `dependent` step runs the tests extensions declare against the integrated base: an
extension fills `dependent_tests` in its own committed `.clacoto/dsh.json` (a shell string or
argv list), and the loop discovers every installed enabled clacoto-dependent plugin and every
`clacoto.extensions` entry-point registration (`deploy_dependent`, generic — no extension named
in the base), running each declared command in the extension root with `{base}` filled to the
integration worktree (plus `{python}`, `{extension}`, `{layer_src}`, `{repo}`, `{worktree}`).
`{python}` is resolved against the EXTENSION, not the base: the extension's own `.venv`, or an
interpreter its profile names through `dependent_python` — verified by an import probe to carry
the extension's declared deps. A `dependent_python` of `{land_python}` makes the loop build a
land-owned venv (current base overlaid, the extension's pinned lock/export installed) and use
it; both `{python}` and `{land_python}` in the command resolve to that interpreter. The base's
interpreter and the system python are never a default: a dependent test imports the extension's
code, which imports the extension's dependencies. An extension whose deps no found interpreter
carries reports `skip: no interpreter with the extension's deps` instead of a false failure. A base change that breaks an extension's contract —
a page render the extension holds against the base, say — is caught here before landing; an
extension that declares nothing contributes nothing and the step skips.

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
from the `tests.memory_limit_mb` setting (the layer default builds
`systemd-run --user --scope -p MemoryMax=<setting>M -p MemorySwapMax=0`), and the DBus
session address is supplied when the environment lacks it.
⚠ On a conflict the mechanical hunks are tried first (`git_.git_conflict`: identical sides,
one-sided changes, additive unions — registry tails, table rows, imports). A fully resolved
pick is staged and continued — the author stays the original's, the committer is the profile
identity when set, else the current one — and the pick row says `auto-resolved N hunk(s)`;
the checks after it are the safety net. When the mechanical resolver cannot finish, the
SHARED-COUNTER rules get the conflicted files first (`deploy_.deploy_counters`, reading the
three index stages): the two sides' `CLACOTO_API_NAMES` unions and `CLACOTO_API_LEVEL` takes
max(both)+1 when the merged names differ from the default branch's, `TOOL_STATS_MODEL_VERSION`
takes max(both)+1 when both sides moved it — only whole declaration lines qualify, a conflict
that reached anything else in the file stays real code. What remains falls to the generated
docs: when EVERY still-conflicted hunk lies in content the layer can render again — a docs
block of the `docs_blocks.DOCS_BLOCKS` registry (the about page included), the env/alias
registry pages, the packaged About mirror — `deploy_.deploy_regen` takes either side, reruns
the generators in the integration worktree on its own code, and the pick is staged and
continued the same way; the pick row says `auto-resolved`/`counters: …`/`regenerated: <files>`.
Shared-counter DRIFT (a stale branch below the default, names moved without a level, the
generated docs left behind) is repaired after the picks by the `counters` step, whose profile
key `regen_goldens` also runs the repo's golden-regeneration command and commits the diff it
produces. Anything unresolved aborts the pick as before:
the report names the files, the hunk counts and every unresolved hunk with its base/ours/theirs
excerpts; the default branch stays untouched. A commit already in the default branch (or
already applied under another sha) is skipped with a note saying where it really is — the
default branch, or the integration branch ahead of it (a kept pick); re-running the same command
after `--land` is a green no-op, not a failure. On a failing check the tail of its output is
printed and the full output saved under `/tmp` (the base directory of the worktrees).
⚠ The loop cleans after itself: a successful `--land` drops this repo's check logs beyond the
newest `tests.log_keep` under `/tmp/<user>/<repo>-integrate-*.log`, and `--gc` does the same for a repo without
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

The temp root is self-cleaning: the run sweeps the scratch a crashed run left, keeps the
worktrees reused in place, the check logs capped and the `<repo>-land` base dirs at the
newest few, and a run's own scratch is gone when it ends whatever the verdict; a full
volume stops the run with a pointer to `--gc` (`deploy_.deploy_workdirs`).
"""
import argparse
import itertools
import json
import os
import shlex
import signal
import subprocess
import sys
import threading
import time
import tomllib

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

from clacoto_tools.config_.config_root import config_root_git, config_root_main_root
from clacoto.deploy_.deploy_batch import (deploy_batch_bisect, deploy_batch_docs_only,
                                          deploy_batch_groups)
from clacoto.deploy_.deploy_counters import (DEPLOY_COUNTERS_COMMIT_MARK, deploy_counters_merge,
                                            deploy_counters_repair)
from clacoto.deploy_.deploy_baseland import (DEPLOY_BASELAND_PYTHON_TOKEN, deploy_baseland_depends,
                                            deploy_baseland_launch, deploy_baseland_prepare,
                                            deploy_baseland_repo, deploy_baseland_sha)
from clacoto.deploy_.deploy_dependent import (DEPLOY_DEPENDENT_PYTHON_KEY,
                                              deploy_dependent_plans)
from clacoto.deploy_.deploy_matrix import (deploy_matrix_deps, deploy_matrix_deps_run,
                                             deploy_matrix_downstream,
                                             deploy_matrix_downstream_run)
from clacoto.deploy_.deploy_profile import deploy_profile_command, deploy_profile_env
from clacoto.deploy_.deploy_smoke import deploy_smoke_applies
from clacoto.deploy_.deploy_verdict import deploy_verdict_put
from clacoto.deploy_.deploy_version import (DEPLOY_VERSION_PACKAGES, deploy_version_release,
                                            deploy_version_tag_declared)
from clacoto.deploy_.deploy_workdirs import (deploy_workdirs_gc, deploy_workdirs_guard,
                                             deploy_workdirs_root, deploy_workdirs_start)
from clacoto_tools.config_.config_setting import config_setting_get
from clacoto_tools.git_.git_command import git_command_ask, git_command_need, git_command_run
from clacoto_tools.git_.git_commit import git_commit_ahead, git_commit_patch_id, git_commit_patch_ids
from clacoto_tools.git_.git_pick import git_pick_apply
from clacoto_tools.git_.git_ref import (git_ref_ahead, git_ref_ahead_shas, git_ref_branch,
                                  git_ref_default_branch, git_ref_exists, git_ref_fast_forward,
                                  git_ref_is_ancestor, git_ref_reset_hard, git_ref_rev_parse)
from clacoto_tools.git_.git_worktree import (git_worktree_create, git_worktree_list, git_worktree_prune,
                                       git_worktree_reuse)
from clacoto.project.project_setup import project_setup_python
from clacoto_tools.tests_.tests_budget import (TESTS_BUDGET_FULL_ENV,
                                               tests_budget_memory_mib)
from clacoto_tools.tests_.tests_lint import TESTS_LINT_FILE, tests_lint_declared

# The per-repo check profile: commands and the identity the new commits must carry.
DEPLOY_INTEGRATE_PROFILE = '.clacoto/dsh.json'

# The check steps in run order: fast static checks first, the suite last but for the smoke.
DEPLOY_INTEGRATE_CHECKS = ('precheck', 'lint', 'test', 'smoke')

# One check's ceiling, seconds: the suite of a live repo takes minutes, a hang must not hold
# the loop forever. Git questions get their own, shorter ceiling.


# How many tail lines of a failing output are printed; the whole output goes to the log file.
# The machine reason codes a failed step journals (owner 20.12, the guard-rail review bug 6:
# the failure stored only the log PATH — the Deploy page could not say WHY a step stopped).
# One of these per fail row, plus the error tail: the first line the check spoke, capped —
# where the whole output lies stays `log`, what it said reaches the journal in this short form.
DEPLOY_INTEGRATE_REASONS = ('ref_expand', 'pick_conflict', 'bisect_red', 'rebuild_red',
                            'counters', 'no_profile', 'base_dependency', 'check_failed',
                            'timeout', 'dependent', 'matrix', 'downstream', 'bump',
                            'gc', 'error')
# The error tail cap: long enough to name the failure, short enough to never carry a report.
DEPLOY_INTEGRATE_ERROR_CHARS = 200



# The default commands for a clacoto-layer checkout without a profile. `{python}` is the main
# checkout's interpreter; `{layer_src}` is the directory holding the `clacoto` package that runs
# this integration (a checkout's src/ or site-packages), so the defaults also work for a plugin
# repository with a partial profile, whose own src/ carries no clacoto. `lint` has no default:
# the precheck already carries the lint lane. The test default names `{memory_max}`: the memory
# scope comes from the `tests.memory_limit_mb` setting, and the full run's workers and dist mode
# come from `tests.workers` / `tests.dist` through the test sandbox's budget plan.
DEPLOY_INTEGRATE_LAYER_DEFAULTS = {
    'precheck': 'PYTHONPATH=src:.:{layer_src} {python} -m clacoto.deploy_.deploy_precheck .',
    'test': ('systemd-run --user --scope -q -p MemoryMax={memory_max} -p MemorySwapMax=0 '
             '{python} -m pytest -q -p no:cacheprovider'),
    'smoke': 'PYTHONPATH=src:.:{layer_src} {python} -m clacoto.deploy_.deploy_smoke .',
}

# The monorepo's workspace member dir; its `clacoto_tools/` package runs its own pytest
# (see `_fast_test_command`). The name matches `code_deps_tests`' constant of the same file.
_TOOLS_MEMBER_DIR = 'clacoto-tools'

def deploy_integrate(repo, refs, land=False, no_smoke=False, worktree_root='', fast=True,
                     no_bump=False, batch=None, checked_tree='') -> dict:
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
            to the profile's `test` command) — the DEFAULT of a single-branch land; False
            (the CLI `--full`) runs the whole suite. A FULL decision or a command that cannot
            take paths falls back to the full suite, with the reason in the step row.
        no_bump: skip the post-land patch bump; a declared version with no tag yet
            still gets one on the landed commit (`deploy_version_tag_declared`).
        batch: force (True) or forbid (False) the batch mode; None — auto: two or more LOCAL
            BRANCH refs run as one batch (`deploy_integrate_batch`), anything else keeps the
            single-branch loop.
        checked_tree: the tree that passed all of this already (the mark of the release check):
            when the picked commits give exactly it, the checks are not repeated; any other
            result is checked as usual.

    Returns:
        dict: `{'ok', 'repo', 'main', 'worktree', 'branch', 'default', 'picked', 'kept', 'ahead',
        'head', 'steps': [{'step', 'result', 'sec', 'detail'}], 'error', 'log', 'batch'}` —
        `result` is `ok`/`fail`/`skip`, `picked` are the cherry-picked commits oldest first,
        `kept` are the branch commits already ahead whose patch matched a requested ref
        (recognised by `git patch-id`, not picked again), `ahead` lists the commits the
        integration branch has ahead of the default branch as `'<sha> <subject>'` (oldest
        first, what a landing would bring), `log` names the saved output of a failing check
        (empty otherwise). Under a batch the dict additionally carries `skipped` (branches
        whose pick conflicted beyond the automatic rules, each with its reason), `culprits`
        (the branches the bisect proved red) and `runs` (how many check cycles the suite ran).

    ⚠ Nothing is pushed and no foreign ref is written: the integration branch is the tool's
    own, the default branch moves only under `--land` and only fast-forward.
    """
    if batch is None:
        batch = False
        try:
            probe = config_root_main_root(Path(repo).resolve())
            batch = len(refs) > 1 and all(git_ref_exists(probe, f'refs/heads/{one}')
                                          for one in refs)
        except (RuntimeError, OSError):
            batch = False                          # the main path reports a broken repo itself
    if batch:
        return deploy_integrate_batch(repo, refs, land=land, no_smoke=no_smoke,
                                      worktree_root=worktree_root, no_bump=no_bump)
    main = config_root_main_root(Path(repo).resolve())
    if not config_root_git(main, 'rev-parse', '--git-dir'):
        raise RuntimeError(f'{main} is not a git repository')
    if not refs:
        raise RuntimeError('name at least one commit or branch to integrate')
    _merge_commit_guard(main, refs)
    name = main.name
    base = deploy_workdirs_root(worktree_root)
    res = {'ok': False, 'repo': name, 'run': _run_id(),
           'main': str(main), 'worktree': str(base / f'{name}-integrate'),
           'branch': f'{name}-integrate', 'source_branches': [],
           'default': '', 'picked': [], 'kept': [], 'ahead': [],
           'head': '', 'steps': [], 'error': '', 'log': '', 'batch': False, 'skipped': [],
           'culprits': [], 'runs': 1, 'bisect': []}
    groomed = False
    try:
        # The owner principle before anything heavy: the crashed runs' scratch and the base
        # dirs older than the newest few go now, and the temp volume answers for space before
        # the first suite, not with an ENOSPC in its middle (`deploy_.deploy_workdirs`).
        deploy_workdirs_start(base, tool='deploy_integrate')
        deploy_workdirs_guard(base / f'{name}-land', tool='deploy_integrate')
        res['source_branches'] = _source_branches(main, refs)
        res['default'] = git_ref_default_branch(main)
        base_tip = _git(main, 'rev-parse', res['default'])
        profile = deploy_integrate_profile(main)
        started = time.monotonic()
        try:
            shas, notes = _expand_refs(main, res['default'], refs)
        except RuntimeError as err:
            _row(res, 'pick', started, 'fail', str(err),
                 reason='ref_expand', error=_first_line(str(err)))
            raise
        _phase(res, 'worktree', _worktree, res, main, base_tip, shas, profile)
        _phase(res, 'pick', _pick, res, main, shas, notes, profile)
        _phase(res, 'counters', _counters_phase, res, main, profile,
               _refs_tips(main, res['default'], refs))
        # What a landing would bring: kept picks and fresh ones alike — the report must
        # always show every commit the branch carries over the default branch.
        res['ahead'] = git_ref_ahead(res['worktree'], res['default'])
        if checked_tree and _git(res['worktree'], 'rev-parse', 'HEAD^{tree}') == checked_tree:
            _row(res, 'checks', time.monotonic(), 'skip',
                 'exactly this state passed the release check')
        else:
            _checks(res, main, profile, no_smoke, base, fast)
            _phase(res, 'dependent', _dependent, res, main, base)
            _phase(res, 'downstream', _downstream, res, main, profile, base)
        _phase(res, 'identity', _identity, res, profile)
        if land:
            _phase(res, 'land', _land, res, main, base_tip)
            _bump(res, main, profile, no_bump)
            _verdict(res, main)
            _gc_logs(res, base)
            groomed = True
        else:
            res['head'] = _git(res['worktree'], 'rev-parse', 'HEAD')
            _row(res, 'land', time.monotonic(), 'skip',
                 f'not requested; {res["branch"]} at {res["head"][:12]}')
        res['ok'] = True
    except RuntimeError as err:
        res['error'] = str(err)
    finally:
        # The owner principle on the way out too: a run that failed or was interrupted leaves
        # no pile of check logs either — the land path groomed them above with a row, every
        # other exit does it here in silence, success or Ctrl-C alike.
        if not groomed:
            try:
                _gc_logs_files(base, name)
            except OSError:
                pass

    _journal_run(res)

    return res


def deploy_integrate_batch(repo, refs, land=False, no_smoke=False, worktree_root='',
                           no_bump=False) -> dict:
    """One cycle, several branches: pick all, check ONCE, bisect the red, land the green set.

    Search: batch land branches, one suite run for several cards, bisect the breaking branch,
    skip a conflicting branch and continue, integrate batch landing.

    The branches are picked in the given order; a branch whose pick conflicts beyond the
    automatic rules (mechanical, counters, generated docs) is SKIPPED with the conflict report
    as its reason and the rest continue — one stale card branch costs its own row, not the
    run. Precheck, lint, the FULL suite (`--fast` never applies) and the smoke then run ONCE
    over the integrated tree. On a red cycle the set is bisected (`deploy_.deploy_batch`):
    halving finds the largest green prefix, the rest are tried one by one against it, the
    green branches land with ONE version bump, the culprits are named, every extra suite run
    is its own `bisect-run` row.

    Returns:
        dict: the same shape as `deploy_integrate` plus `batch: True`, `skipped`
        (`{'ref', 'reason'}` per branch whose pick conflicted), `culprits` (branch names the
        bisect proved red) and `runs` (how many pick+check cycles the suite paid for). The run
        is red when a branch stayed outside: `error` names each skip and culprit, the green
        ones still landed under `--land`.

    ⚠ Every attempt starts from the default branch tip: the scratch branch is reset between
    runs, so a culprit never leaks into the green set. Nothing is pushed; the landing guards
    are the single-mode ones, unchanged.
    """
    main = config_root_main_root(Path(repo).resolve())
    if not config_root_git(main, 'rev-parse', '--git-dir'):
        raise RuntimeError(f'{main} is not a git repository')
    if not refs:
        raise RuntimeError('name at least one branch to integrate')
    _merge_commit_guard(main, refs)
    base = deploy_workdirs_root(worktree_root)
    res = {'ok': False, 'batch': True, 'repo': main.name, 'run': _run_id(), 'main': str(main),
           'worktree': str(base / f'{main.name}-integrate'), 'branch': f'{main.name}-integrate',
           'source_branches': [], 'default': '', 'picked': [], 'kept': [], 'ahead': [],
           'head': '', 'steps': [], 'error': '', 'log': '', 'skipped': [], 'culprits': [],
           'runs': 0, 'bisect': []}
    groomed = False
    try:
        # Same hygiene as the single loop: the temp root is swept and trimmed, and asked for
        # room, before the batch pays for its first suite (`deploy_.deploy_workdirs`).
        deploy_workdirs_start(base, tool='deploy_integrate')
        deploy_workdirs_guard(base / f'{main.name}-land', tool='deploy_integrate')
        res['source_branches'] = _source_branches(main, refs)
        res['default'] = git_ref_default_branch(main)
        base_tip = _git(main, 'rev-parse', res['default'])
        profile = deploy_integrate_profile(main)
        started = time.monotonic()
        try:
            groups, notes = deploy_batch_groups(main, res['default'], refs)
        except RuntimeError as err:
            _row(res, 'pick', started, 'fail', str(err),
                 reason='ref_expand', error=_first_line(str(err)))
            raise
        shas = [one for grp in groups for one in grp['shas']]
        _phase(res, 'worktree', _worktree, res, main, base_tip, shas, profile)
        red = _batch_cycle(res, main, groups, notes, profile, no_smoke, base, fresh=False)
        if red and len(groups) > 1:
            # The halving names the culprit branches; the green set is rebuilt on the branch
            # and continues to the landing — the run still ends red, with every culprit named.
            red = _batch_bisect(res, main, groups, profile, no_smoke, base)
        if red:
            raise RuntimeError(red)
        res['ahead'] = git_ref_ahead(res['worktree'], res['default'])
        _phase(res, 'identity', _identity, res, profile)
        if land:
            _phase(res, 'land', _land, res, main, base_tip)
            _bump(res, main, profile, no_bump)
            _verdict(res, main)
            _gc_logs(res, base)
            groomed = True
        else:
            res['head'] = _git(res['worktree'], 'rev-parse', 'HEAD')
            _row(res, 'land', time.monotonic(), 'skip',
                 f'not requested; {res["branch"]} at {res["head"][:12]}')
        res['ok'] = not res['skipped'] and not res['culprits']
        if not res['ok']:
            bits = [f'{one["ref"]}: pick conflict — {one["reason"]}' for one in res['skipped']]
            bits += [f'{one}: red — bisect left it out' for one in res['culprits']]
            res['error'] = ('batch incomplete: ' + '; '.join(bits)
                            + (f'; the rest landed in {res["branch"]}' if land else
                               f'; the rest is ready on {res["branch"]}'))
    except RuntimeError as err:
        res['error'] = str(err)
    finally:
        # Same exit hygiene as the single loop: failed, interrupted or Ctrl-C, a batch leaves
        # no pile of check logs either.
        if not groomed:
            try:
                _gc_logs_files(base, main.name)
            except OSError:
                pass

    _journal_run(res)

    return res


def deploy_integrate_profile(root) -> dict:
    """The repo's check profile from `.clacoto/dsh.json`; no file or broken JSON — an empty dict.

    Search: read the repo check profile, dsh.json commands, per-repo test precheck smoke lint.

    The keys the loop reads: `precheck`, `lint`, `test`, `smoke` (a shell string or an argv
    list), `identity_email`, `identity_name`. Foreign keys are kept but never read here.
    A broken file is an empty profile, not a crash: the caller decides whether defaults apply.

    ⚠ One key of this file is read elsewhere on purpose: `clacoto_conventions` — a boolean, not
    a command — is the repository's answer to "does it owe the layer's house rules", and
    `clacoto.project.project.project_is_clacoto` reads it. That reader keeps to one key and imports no
    command handling, so the identity layer never depends on the deploy package; the commands of
    this profile keep their single reader here.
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
    if res.get('batch'):
        lines.append(f'batch: {res.get("runs", 1)} run(s), {len(res.get("skipped") or [])} '
                     f'skipped, {len(res.get("culprits") or [])} culprit(s)')
        for one in res.get('skipped') or []:
            lines.append(f'  skipped {one["ref"]}: {_first_line(one["reason"])}')
        for one in res.get('culprits') or []:
            lines.append(f'  culprit {one}: red in bisect, green without it')
    ahead = res.get('ahead') or []
    if ahead:
        lines.append(f'ahead of {res["default"]} ({len(ahead)} commit(s), what a landing brings):')
        lines.extend(f'  {one}' for one in ahead)
    lines += [f'worktree: {res["worktree"]}',
              f'{"step":<12} {"result":<7} {"time":>7}']
    for one in res['steps']:
        lines.append(f'{one["step"]:<12} {one["result"]:<7} {one["sec"]:>6.2f}s'
                     + (f'  {one["detail"]}' if one['detail'] else ''))
    for note in res.get('notes') or []:
        lines.append(f'note: {note}')
    if res['ok']:
        lines.append(f'ok: HEAD {res["head"][:12]}')
    else:
        lines.append(f'FAILED: {res["error"]}')
        try:
            from clacoto.deploy_.deploy_tests import deploy_tests_faults  # noqa: PLC0415
            bad = [one for one in res['steps'] if one.get('result') == 'fail']
            faults = [{'repo': res['repo'], 'where': f"{one['step']}:1",
                       'what': one.get('error') or one.get('detail') or 'failed'}
                      for one in bad]
            if faults:
                lines.append(deploy_tests_faults(faults))
        except Exception:  # noqa: BLE001 — the report keeps its own words when grouping fails
            pass
    return '\n'.join(lines)


def deploy_integrate_gc(repo, worktree_root='', claude_home='') -> dict:
    """The loop's own tidiness: this repo's check logs beyond the kept count, stale worktrees.

    Search: prune integrate check logs, clean /tmp integrate leftovers, prune stale integration
    worktree registrations, deploy integrate gc, temp cleanup after a successful land, plugin
    cache report from gc, clean land base dirs, report temp dir sizes.

    Removes every `<repo>-integrate-*.log` under the log directory except the newest
    `tests.log_keep` (by modification time), and runs `git worktree prune` when a
    registration of THIS loop's integration worktree went stale (its directory removed by
    hand). The third half folds in here is the plugin cache sweep, dry: `deploy_plugin_cache`
    counts the old copies and the gc row names the by-hand command that moves them to the
    trash — the gc itself removes none, failure-soft like the rest. The fourth half is the
    temp tree of the land tools: `deploy_workdirs_gc` sweeps the scratch of crashed runs
    under `<repo>-land` and drops the base dirs beyond the newest few per key level,
    reporting the bytes it freed. ⚠ Nothing else is touched: never another file, another
    directory, another repo's logs, a live worktree or any ref.

    Args:
        repo: the repository whose outputs are cleaned (any checkout of it).
        worktree_root: override for the log/worktree base; empty — `/tmp/<user>`.
        claude_home: the Claude home for the plugin cache report; empty — the sweep's
            default (`CLAUDE_CONFIG_DIR`, else `~/.claude`).

    Returns:
        dict: `{'ok', 'repo', 'main', 'base', 'dropped', 'kept', 'worktrees', 'cache',
        'workdirs', 'error'}` — `dropped`/`kept` are the log paths, `worktrees` the stale
        registrations pruned, `cache` the dry plugin cache report (`{'dropped', 'bytes',
        ...}`), `workdirs` the temp sweep report (`{'dropped', 'kept', 'freed'}`, None when
        the gc raised before reaching it).
    """
    main = config_root_main_root(Path(repo).resolve())
    name = main.name
    base = deploy_workdirs_root(worktree_root)
    res = {'ok': False, 'repo': name, 'main': str(main), 'base': str(base),
           'dropped': [], 'kept': [], 'worktrees': [], 'cache': None, 'workdirs': None,
           'error': ''}
    try:
        if not config_root_git(main, 'rev-parse', '--git-dir'):
            raise RuntimeError(f'{main} is not a git repository')
        res['dropped'], res['kept'] = _gc_logs_files(base, name)
        res['worktrees'] = _gc_worktrees(main, base, name)
        # The land half: this repo's `<repo>-land` scratch of crashed runs and its base dirs
        # beyond the newest few go too — the same `deploy_.deploy_workdirs` every run applies
        # at its start, here offered on demand with the size report it frees.
        res['workdirs'] = deploy_workdirs_gc(str(base / f'{name}-land'))
        res['ok'] = True
    except (RuntimeError, OSError) as err:
        res['error'] = str(err)
    res['cache'] = _gc_cache(claude_home or None)
    return res


# One command's ceiling, seconds; a hang must not hold the fleet.
DEPLOY_SHARED_COMMAND_TIMEOUT = 3600.0
DEPLOY_SHARED_GIT_TIMEOUT = 120.0
DEPLOY_SHARED_TOOL_TIMEOUT = 300.0
# Lines of relevant output kept for the terminal on failure.
DEPLOY_SHARED_TAIL = 20


class DeployLog:
    """The run's full-output log: append-only, thread-safe, absent in a dry run."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text('', encoding='utf-8')

    def write(self, text):
        """Append one block of text, newline-terminated, to the log."""
        if self.path is None or not text:
            return
        with self._lock:
            with open(self.path, 'a', encoding='utf-8') as handle:
                handle.write(text.rstrip('\n') + '\n')

    def command(self, display):
        """Record the command that is about to run."""
        self.write(f'$ {display}')

    def result(self, rc, out=''):
        """Record the command's exit code and full output."""
        self.write(f'[rc {rc}]')
        if out:
            self.write(out)


def deploy_integrate_shared_decoded(value):
    """Decode timeout output; TimeoutExpired carries bytes even when text=True.

Search: shared deploy helper decoded, shared deploy deploy_integrate_shared_decoded."""
    if isinstance(value, bytes):
        return value.decode('utf-8', 'replace')
    return str(value or '')


def deploy_integrate_shared_tail(text, count=DEPLOY_SHARED_TAIL):
    """The last non-empty lines of a command's output, joined for the terminal and the log.

Search: shared deploy helper tail, shared deploy deploy_integrate_shared_tail."""
    lines = [one for one in str(text or '').splitlines() if one.strip()]
    return '\n'.join(lines[-count:])


def deploy_integrate_shared_row(res, step, started, result, detail='', reason='', error='', tail=''):
    """Append one step row in the deploy shape; every row carries a reason field.

Search: shared deploy helper row, shared deploy deploy_integrate_shared_row."""
    row = {'step': step, 'result': result, 'sec': round(time.monotonic() - started, 3),
           'detail': detail or '', 'reason': reason or '', 'error': error or ''}
    if tail:
        row['tail'] = tail
    res['steps'].append(row)
    return row


def deploy_integrate_shared_run(argv, cwd, env=None, timeout=DEPLOY_SHARED_COMMAND_TIMEOUT, log=None,
                                display=''):
    """Run one command, record its output, kill its process group on timeout.

Search: shared deploy helper run, shared deploy deploy_integrate_shared_run."""
    argv = [str(one) for one in argv]
    text = display or shlex.join(argv)
    if log is not None:
        log.command(text)
    started = time.monotonic()
    try:
        proc = subprocess.Popen(
            argv, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, start_new_session=(os.name == 'posix'))
        try:
            out, err = proc.communicate(timeout=timeout)
            rc = proc.returncode
            out = (out or '') + (err or '')
            timed_out = False
        except subprocess.TimeoutExpired as bad:
            part = ''.join(
                deploy_integrate_shared_decoded(one) for one in (bad.stdout, bad.stderr) if one)
            try:
                if os.name == 'posix':
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
            except OSError:
                try:
                    proc.kill()
                except OSError:
                    pass
            try:
                rest, rest_err = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                rest, rest_err = '', ''
            if not part:
                part = (rest or '') + (rest_err or '')
            rc = None
            out = part + f'\ntimed out after {timeout:g} s'
            timed_out = True
    except OSError as bad:
        rc = None
        out = f'could not run: {bad}'
        timed_out = False
    if log is not None:
        log.result(rc, out)
    return {'rc': rc, 'out': out, 'sec': round(time.monotonic() - started, 3),
            'timeout': timed_out, 'argv': argv, 'display': text}


def deploy_integrate_shared_spawn(argv, cwd, env=None, log=None):
    """Start a long-running command in its own process group; output appends to the run log.

Search: shared deploy helper spawn, shared deploy deploy_integrate_shared_spawn."""
    argv = [str(one) for one in argv]
    if log is not None:
        log.command(shlex.join(argv))
    handle = None
    if log is not None and log.path is not None:
        handle = open(log.path, 'a', encoding='utf-8')
    try:
        return subprocess.Popen(
            argv, cwd=str(cwd), env=env,
            stdout=handle if handle is not None else subprocess.DEVNULL,
            stderr=subprocess.STDOUT, start_new_session=(os.name == 'posix'))
    finally:
        if handle is not None:
            handle.close()


def deploy_integrate_shared_stop(proc, timeout=5.0):
    """Stop a spawned process and its whole group; a missing process is not an error.

Search: shared deploy helper stop, shared deploy deploy_integrate_shared_stop."""
    if proc is None:
        return
    if proc.poll() is None:
        try:
            if os.name == 'posix':
                os.killpg(proc.pid, signal.SIGTERM)
            else:
                proc.terminate()
        except OSError:
            pass
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                if os.name == 'posix':
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                pass


def deploy_integrate_shared_git(repo, *args, env=None, timeout=DEPLOY_SHARED_GIT_TIMEOUT):
    """One git command whose answer is needed; a refusal raises with git's own words.

Search: shared deploy helper git, shared deploy deploy_integrate_shared_git."""
    return git_command_need(repo, *args, env=env, timeout=timeout)


def deploy_integrate_shared_layer_src() -> str:
    """The holder of the `clacoto` package that runs this code — the layer's src.

Search: shared deploy helper layer src, shared deploy deploy_integrate_shared_layer_src."""
    return str(Path(__file__).resolve().parents[1].parent)


def deploy_integrate_shared_fill(main, worktree=None):
    """The profile command tokens, the same vocabulary the integration loop fills.

Search: shared deploy helper fill, shared deploy deploy_integrate_shared_fill."""
    return {'python': project_setup_python(str(main)), 'repo': str(main),
            'worktree': str(worktree if worktree is not None else main),
            'layer_src': deploy_integrate_shared_layer_src()}


def deploy_integrate_shared_commit_env(root, profile):
    """The commit environment: the profile identity as author and committer when it is set.

Search: shared deploy helper commit env, shared deploy deploy_integrate_shared_commit_env."""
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


def deploy_integrate_shared_env_for_python(env_python):
    """A sanitized profile environment with the chosen interpreter first on PATH.

Search: shared deploy helper env for python, shared deploy deploy_integrate_shared_env_for_python."""
    from clacoto.deploy_.deploy_profile import deploy_profile_env
    env = deploy_profile_env()
    if env_python:
        binary = str(Path(env_python).parent)
        env['PATH'] = binary + os.pathsep + env.get('PATH', '')
        env['VIRTUAL_ENV'] = str(Path(env_python).parent.parent)
        env['CLACOTO_SHIP_PYTHON'] = str(env_python)
    return env


def deploy_integrate_shared_number(value, default):
    """A non-negative profile number, else the default — a broken value never crashes a run.

Search: shared deploy helper number, shared deploy deploy_integrate_shared_number."""
    try:
        got = float(value)
    except (TypeError, ValueError):
        return default
    return got if got >= 0 else default


def deploy_integrate_shared_normalize_name(name):
    """PEP 503-ish package name for matching release rows to requirements.

Search: shared deploy helper normalize name, shared deploy deploy_integrate_shared_normalize_name."""
    return str(name or '').strip().lower().replace('_', '-').replace('.', '-')


def deploy_integrate_shared_pyprojects(root):
    """The repo's pyproject files, including the monorepo tools member.

Search: shared deploy helper pyprojects, shared deploy deploy_integrate_shared_pyprojects."""
    return [one for one in (Path(root) / 'pyproject.toml', Path(root) / 'clacoto-tools' / 'pyproject.toml')
            if one.is_file()]


def deploy_integrate_shared_project(root, tools=False):
    """`(project dict, tools project dict)` from one installed plugin root.

Search: shared deploy helper project, shared deploy deploy_integrate_shared_project."""
    project = {}
    try:
        with open(Path(root) / 'pyproject.toml', 'rb') as handle:
            data = tomllib.load(handle)
        if isinstance(data.get('project'), dict):
            project = data['project']
    except (OSError, ValueError):
        pass
    tool_project = {}
    if tools:
        try:
            with open(Path(root) / 'clacoto-tools' / 'pyproject.toml', 'rb') as handle:
                data = tomllib.load(handle)
            if isinstance(data.get('project'), dict):
                tool_project = data['project']
        except (OSError, ValueError):
            pass
    return project, tool_project


def deploy_integrate_shared_git_source(path):
    """The origin URL of a local git checkout, or '' when it is not one.

Search: shared deploy helper git source, shared deploy deploy_integrate_shared_git_source."""
    try:
        path = Path(path)
        return ((git_command_ask(path, 'remote', 'get-url', 'origin') or '').strip()
                if (path / '.git').exists() else '')
    except Exception:                            # noqa: BLE001 — a source probe is best effort
        return ''


def deploy_integrate_shared_git_head(path):
    """The HEAD commit of a local git checkout, or ''.

Search: shared deploy helper git head, shared deploy deploy_integrate_shared_git_head."""
    try:
        path = Path(path)
        return ((git_command_ask(path, 'rev-parse', 'HEAD') or '').strip()
                if (path / '.git').exists() else '')
    except Exception:                            # noqa: BLE001 — a source probe is best effort
        return ''


def deploy_integrate_shared_remote_state(main, default, log=None):
    """`(remote name, url, remote default-branch sha, error)` — read-only `ls-remote`.

Search: shared deploy helper remote state, shared deploy deploy_integrate_shared_remote_state."""
    name = 'origin'
    remotes = (git_command_ask(main, 'remote') or '').split()
    if remotes and 'origin' not in remotes:
        name = remotes[0]
    url = git_command_ask(main, 'remote', 'get-url', name) if remotes else ''
    if not remotes:
        return name, '', '', 'no remote configured'
    try:
        done = deploy_integrate_shared_run(
            ['git', '-C', str(main), 'ls-remote', '--heads', name, f'refs/heads/{default}'],
            cwd=main, log=log, timeout=DEPLOY_SHARED_GIT_TIMEOUT)
    except Exception as bad:                     # noqa: BLE001 — a remote that cannot answer is a fact
        return name, url, '', str(bad)
    if done['rc'] != 0:
        return (name, url, '',
                deploy_integrate_shared_tail(done['out'], 1) or f'ls-remote rc {done["rc"]}')
    sha = ''
    for line in done['out'].splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == f'refs/heads/{default}':
            sha = parts[0]
            break
    return name, url, sha, ''


def deploy_integrate_shared_remote_url(main, remote):
    """The configured URL of a remote, or '' when there is none.

Search: shared deploy helper remote url, shared deploy deploy_integrate_shared_remote_url."""
    return git_command_ask(main, 'remote', 'get-url', remote)


def deploy_integrate_shared_commits_ahead(main, base, head):
    """How many commits `head` has ahead of `base`; None when git cannot count.

Search: shared deploy helper commits ahead, shared deploy deploy_integrate_shared_commits_ahead."""
    try:
        return int(git_command_ask(main, 'rev-list', '--count', f'{base}..{head}'))
    except (TypeError, ValueError):
        return None


def deploy_integrate_shared_url_normalize(url):
    """A git URL/path in the one spelling pins are compared by (scheme, .git and slash folded).

Search: shared deploy helper url normalize, shared deploy deploy_integrate_shared_url_normalize."""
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


def deploy_integrate_shared_url_matches(url, urls):
    """Whether a pin's git URL names this repository.

Search: shared deploy helper url matches, shared deploy deploy_integrate_shared_url_matches."""
    return deploy_integrate_shared_url_normalize(url) in urls


def deploy_integrate_shared_repo_urls(main):
    """The normalized URLs that identify this repo: its remotes and main checkout path.

Search: shared deploy helper repo urls, shared deploy deploy_integrate_shared_repo_urls."""
    main = Path(main)
    urls = set()
    for remote in (git_command_ask(main, 'remote') or '').split():
        url = git_command_ask(main, 'remote', 'get-url', remote)
        if url:
            urls.add(deploy_integrate_shared_url_normalize(url))
    for one in (str(main), f'file://{main}'):
        urls.add(deploy_integrate_shared_url_normalize(one))
    urls.discard('')
    return urls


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
                    help='skip the post-land patch bump (a declared version with no tag yet still gets one)')
    ap.add_argument('--fast', action='store_true',
                    help='the default of a single-branch land: run only the tests the change '
                         'touches (code_deps_tests selection); kept for scripts')
    ap.add_argument('--full', action='store_true',
                    help='force the FULL suite for a single-branch land, overriding the default '
                         'fast selection; a batch runs the full suite anyway')
    ap.add_argument('--gc', action='store_true',
                    help='clean instead of integrating: drop this repo’s check logs beyond the '
                         'newest tests.log_keep under /tmp/<user>, prune stale git worktree registrations of '
                         'its integration worktree, sweep the <repo>-land scratch of crashed '
                         'runs and its base dirs beyond the newest 2, report the plugin cache’s '
                         'old copies without removing any (move them by hand: '
                         'cct deploy_.deploy_plugin_cache --apply); touches nothing else')
    ap.add_argument('--batch', action='store_true',
                    help='batch mode even for one ref (two or more branch refs run it '
                         'anyway): pick all, run the checks once, on red bisect the set and '
                         'land the green branches, naming the culprits')
    ap.add_argument('--no-batch', action='store_true',
                    help='force the single-ref loop: one flat pick sequence, the first '
                         'failure stops the run (the pre-batch behaviour)')
    ns = ap.parse_args(argv)
    if ns.gc:
        res = deploy_integrate_gc(ns.repo)
        print(_gc_format(res))
        return 0 if res['ok'] else 1
    if not ns.refs:
        ap.error('name at least one commit or branch to integrate (or use --gc)')
    if ns.fast and ns.full:
        ap.error('--fast and --full contradict: choose one')
    batch = True if ns.batch else (False if ns.no_batch else None)
    res = deploy_integrate(ns.repo, ns.refs, land=ns.land, no_smoke=ns.no_smoke,
                           fast=not ns.full, no_bump=ns.no_bump, batch=batch)
    print(deploy_integrate_format(res))
    return 0 if res['ok'] else 1


def _phase(res: dict, name: str, fn, *args) -> None:
    """Run one phase; a refusal becomes a `fail` row before it stops the run."""
    started = time.monotonic()
    try:
        fn(*args)
    except RuntimeError as err:
        _row(res, name, started, 'fail', str(err).splitlines()[0],
             reason='error', error=_first_line(str(err)))
        raise


def _merge_commit_guard(main: Path, refs: list) -> None:
    """Refuse a ref carrying a merge commit before any work, with the way out.

    git cherry-pick cannot pick a merge commit (it answers `is a merge but no -m option was
    given` only after the worktree and the picks started). The branch must be linearized
    first; the way out is named at once, in the first second of the run.
    """
    default = git_ref_default_branch(main)
    for ref in refs:
        merges = []
        if git_ref_exists(main, f'refs/heads/{ref}'):
            merges = [one for one in (git_command_ask(
                main, 'rev-list', '--merges', f'{default}..{ref}') or '').split() if one]
        else:
            sha = git_command_ask(main, 'rev-parse', '--verify', f'{ref}^{{commit}}') or ''
            parents = (git_command_ask(main, 'rev-list', '--parents', '-n', '1', sha) or '').split()
            if sha and len(parents) > 2:
                merges = [sha]
        if not merges:
            continue
        short = merges[0][:12]
        raise RuntimeError(
            f'{ref}: commit {short} is a merge commit — git cherry-pick cannot pick a merge '
            f'commit. Linearize the branch first: git rebase --onto {default} '
            f'$(git merge-base {default} {ref}) {ref}, or pass the non-merge commits '
            f'(git log --no-merges --reverse --format=%H {default}..{ref})')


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


def _refs_tips(main: Path, default: str, refs: list) -> list:
    """The tip commit of each ref: the side states the counter drift rules compare against.

    A branch's side is its newest commit ahead of the default (a branch that already merged
    contributes nothing — its names are the default's own); a bare sha is its own side.
    """
    out = []
    for ref in refs:
        if git_ref_exists(main, f'refs/heads/{ref}'):
            ahead = git_ref_ahead_shas(main, default, ref)
            if ahead:
                out.append(ahead[-1])
        else:
            sha = git_command_ask(main, 'rev-parse', '--verify', f'{ref}^{{commit}}')
            if sha:
                out.append(sha)
    return out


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
    dropped — those commits still live in their source branches. The loop's own `counters`
    commit (`DEPLOY_COUNTERS_COMMIT_MARK`) is not a requested ref but is this work's: it is
    kept along the picks (the repair pass recognises its own result and skips), and never
    counts as a leftover. Returns the row's note.
    """
    ahead = git_ref_ahead_shas(wt, res['default'])
    if not ahead:                       # the branch is only behind — a plain fast-forward
        git_ref_fast_forward(wt, res['default'])
        return f'fast-forwarded to {res["default"]} {base_tip[:12]}'
    own = [one for one in ahead
           if _git(wt, 'show', '-s', '--format=%s', one).startswith(DEPLOY_COUNTERS_COMMIT_MARK)]
    foreign = [one for one in ahead if one not in own]
    ids = git_commit_patch_ids(wt, [*ahead, *shas])
    want = {ids[one] for one in shas if ids.get(one)}
    kept = [one for one in foreign if ids.get(one) and ids[one] in want]
    if len(kept) < len(foreign):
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
        res['kept'] = [one for one in git_ref_ahead_shas(wt, res['default']) if one not in own]
        return (f'kept {len(kept)} already-picked commit(s), replayed onto '
                f'{res["default"]} {base_tip[:12]}')
    res['kept'] = kept
    note = f'kept {len(kept)} already-picked commit(s) ahead of {res["default"]}'
    return note + (f', kept {len(own)} counters commit(s)' if own else '')


def _commits_note(wt, shas) -> str:
    """The commits as `'<sha> <subject>'`, joined — what a reset dropped, named one by one."""
    return '; '.join(_git(wt, 'show', '-s', '--format=%h %s', one)[:90] for one in shas)


def _pick(res: dict, main: Path, shas: list, notes: list, profile: dict) -> None:
    """Cherry-pick the resolved commits onto the integration branch; the picks a failed run left
    on the branch are recognised by patch-id and skipped, mechanical conflicts are
    auto-resolved, shared-counter conflicts are merged by rule, conflicts wholly in generated
    docs are regenerated, the rest abort and are reported."""
    started = time.monotonic()
    wt = res['worktree']
    kept_ids = {one for one in git_commit_patch_ids(wt, res['kept']).values() if one}
    env = _pick_env(wt, profile)
    python = project_setup_python(str(main))
    picked = []
    for sha in shas:
        got = _pick_one(res, wt, sha, kept_ids, env, python, notes)
        if got:
            picked.append(sha)
    res['picked'] = picked
    _row(res, 'pick', started, 'ok',
         '; '.join([f'{len(picked)} commit(s) onto {res["branch"]}', *notes]))


def _pick_one(res: dict, wt, sha, kept_ids, env, python, notes) -> bool:
    """One commit onto the integration branch; True when it became a new commit there.

    Already-in-branch and already-picked twins skip with a note; a conflict goes through the
    mechanical resolver, then the shared-counter rules and the generated-docs regeneration
    (`deploy_.deploy_counters` wraps `deploy_.deploy_regen`); anything left raises with the
    conflict report — the caller decides (single mode stops, a batch skips its branch).
    """
    if git_ref_is_ancestor(wt, sha):
        where = (f'already in {res["default"]}' if git_ref_is_ancestor(wt, sha, res['default'])
                 else f'already on {res["branch"]} (ahead of {res["default"]})')
        notes.append(f'{sha[:12]}: {where} — skipped')
        return False
    if kept_ids and git_commit_patch_id(wt, sha) in kept_ids:
        # The worktree step kept this ref's twin ahead of the default — re-picking it would
        # only conflict with it.
        notes.append(f'{sha[:12]}: already picked on {res["branch"]} '
                     f'(ahead of {res["default"]}) — skipped')
        return False
    merged = {}

    def _resolve(repo):
        got = deploy_counters_merge(repo, python=python)
        merged['notes'] = got['merged']
        return got['files'] if got['ok'] else None

    got = git_pick_apply(wt, sha, env=env, regen=_resolve)
    if got['status'] == 'empty':
        notes.append(f'{sha[:12]}: already applied — skipped')
        return False
    if got['status'] == 'emptied':
        notes.append(f'{sha[:12]}: already applied — skipped (the union emptied the pick)')
        return False
    for one in merged.get('notes') or []:
        notes.append(f'{sha[:12]}: counters: {one["what"]}')
    if got['resolved_hunks']:
        notes.append(f'{sha[:12]}: auto-resolved {got["resolved_hunks"]} hunk(s)')
    if got.get('regenerated'):
        notes.append(f'{sha[:12]}: regenerated: {", ".join(got["regenerated"])}')
    return True


def _batch_cycle(res: dict, main: Path, groups: list, notes: list, profile: dict,
                 no_smoke: bool, base: Path, fresh: bool, run_checks: bool = True):
    """One batch attempt: reset (when asked), pick the groups, repair counters, run the checks.

    Returns None when the cycle is green, the failure text when red. A group whose pick
    conflicts is skipped with its report — the run continues with the rest. `res['runs']`
    counts the cycles; `res['green_tip']` records the branch tip of every green cycle.
    """
    if run_checks:                       # a rebuild of the green set pays no extra suite
        res['runs'] += 1
    wt = Path(res['worktree'])
    if fresh:
        git_ref_reset_hard(wt, res['default'])
        res['picked'], res['kept'], res['head'] = [], [], ''
    started = time.monotonic()
    skipped_before = len(res['skipped'])
    kept_ids = ({one for one in git_commit_patch_ids(wt, res['kept']).values() if one}
                if not fresh else set())
    env = _pick_env(wt, profile)
    python = project_setup_python(str(main))
    picked = []
    for grp in groups:
        if not grp['shas']:
            continue
        mark = _git(wt, 'rev-parse', 'HEAD')
        own = []
        try:
            for sha in grp['shas']:
                if _pick_one(res, wt, sha, kept_ids, env, python, own):
                    picked.append(sha)
            notes.extend(own)
        except RuntimeError as err:
            git_ref_reset_hard(wt, mark)               # the group's own picks of this attempt go
            res['skipped'].append({'ref': grp['ref'], 'reason': str(err)})
    res['picked'] = picked
    skipped_refs = {one['ref'] for one in res['skipped']}
    res['source_branches'] = [grp['ref'] for grp in groups
                              if grp.get('branch') and grp['ref'] not in skipped_refs]
    detail = f'{len(picked)} commit(s) from {len([g for g in groups if g["shas"]])} branch(es)'
    _row(res, 'pick', started, 'fail' if len(res['skipped']) > skipped_before else 'ok',
         '; '.join([detail, *notes,
                    *(f'{one["ref"]}: {_first_line(one["reason"])}'
                      for one in res['skipped'][skipped_before:])]),
         **({'reason': 'pick_conflict', 'error': _first_line(res['skipped'][-1]['reason'])}
            if len(res['skipped']) > skipped_before else {}))
    notes.clear()
    sides = [grp['shas'][-1] for grp in groups if grp['shas']]
    try:
        _phase(res, 'counters', _counters_phase, res, main, profile, sides)
    except RuntimeError as err:
        return str(err)
    res['ahead'] = git_ref_ahead(res['worktree'], res['default'])
    if not run_checks:
        return None
    try:
        _checks(res, main, profile, no_smoke, base, fast=False)
        _dependent(res, main, base)
        _downstream(res, main, profile, base)
    except RuntimeError as err:
        return str(err)
    res['green_tip'] = _git(wt, 'rev-parse', 'HEAD')
    return None


def _batch_bisect(res: dict, main: Path, groups: list, profile: dict, no_smoke: bool,
                  base: Path):
    """Halve the red set to the largest green prefix, try the rest alone, land the keepers.

    Returns None when the search completed — the culprits are recorded in `res['culprits']`
    and the branch stands at exactly the green set (rebuilt with picks and counters, no second
    suite); a single candidate group is its own culprit and no extra run is paid for it. Text
    comes back only for the hard case: a set that turned red when rebuilt. Every extra cycle
    is a `bisect-run` row naming its groups.
    """
    candidates = [i for i, one in enumerate(groups)
                  if not any(one['ref'] == bad['ref'] for bad in res['skipped'])]
    if len(candidates) <= 1:
        res['culprits'] = [groups[i]['ref'] for i in candidates]
        rebuild = _batch_cycle(res, main, [], [], profile, no_smoke, base, fresh=True,
                               run_checks=False)
        return (f'the green set turned red when rebuilt: {_first_line(rebuild)}' if rebuild
                else None)

    def _run(indices):
        started = time.monotonic()
        subset = [groups[candidates[one]] for one in indices]
        red = _batch_cycle(res, main, subset, [], profile, no_smoke, base, fresh=True)
        _row(res, 'bisect-run', started, 'fail' if red else 'ok',
             f'groups: {", ".join(one["ref"] for one in subset) or "(none)"} — '
             + ('red' if red else 'green'),
             **({'reason': 'bisect_red', 'error': 'the subset cycle turned red'} if red else {}))
        return red is None

    plan = deploy_batch_bisect(_run, len(candidates))
    res['bisect'] = [{'groups': [candidates[i] for i in one['indices']],
                      'green': one['green']} for one in plan['runs']]
    res['culprits'] = [groups[candidates[i]]['ref'] for i in plan['culprits']]
    keep = [groups[candidates[i]] for i in plan['green']]
    rebuild = _batch_cycle(res, main, keep, [], profile, no_smoke, base, fresh=True,
                           run_checks=False)
    if rebuild:
        return f'the green set turned red when rebuilt: {_first_line(rebuild)}'
    return None


def _first_line(text: str) -> str:
    """The first non-empty line of a multi-line failure — enough for a table cell."""
    return next((one.strip() for one in str(text).splitlines() if one.strip()), str(text))


def _counters_phase(res: dict, main: Path, profile: dict, sides: list) -> None:
    """The drift pass after the picks: counters, generated docs, goldens — one commit.

    Search: repair shared counters after picks, commit regenerated docs on integrate, golden
    regeneration step, counter drift commit.

    `deploy_.deploy_counters.deploy_counters_repair` applies the drift rules to the merged
    tree (level follows the names union, version follows the default branch, the generated
    pages/blocks/About copies re-render, the profile's `regen_goldens` command runs). What
    moved is committed as ONE `chore: shared counters resolved for the integrated set`
    commit with the profile identity, so the checks that follow, the identity step and the
    landing all see the same tree; the next run's scratch alignment recognises the commit by
    its subject and keeps it. A golden-command failure is this step's failure — the batch
    treats it as a red cycle; nothing is half-committed.
    """
    started = time.monotonic()
    wt = Path(res['worktree'])
    python = project_setup_python(str(main))
    # The worktree's OWN profile goes to the golden step (the `profile` above is the main
    # checkout's, for the commit identity): the counters read it here, never import back.
    got = deploy_counters_repair(wt, base=res['default'], python=python, sides=sides,
                                 profile=deploy_integrate_profile(wt))
    if got['error']:
        _row(res, 'counters', started, 'fail', got['error'],
             reason='counters', error=_first_line(got['error']))
        raise RuntimeError(f'counters step failed: {got["error"]}')
    dirty = bool(git_command_ask(wt, 'status', '--porcelain'))
    if not (got['changes'] or got['regenerated'] or dirty):
        _row(res, 'counters', started, 'skip', 'the counters agree with the default branch')
        return
    env = _commit_env(wt, profile)
    git_command_need(wt, 'add', '-A', env=env)
    commit = ''
    if git_command_run(wt, 'diff', '--cached', '--quiet', env=env,
                       timeout=DEPLOY_SHARED_GIT_TIMEOUT)[0] != 0:
        git_command_need(wt, 'commit', '-q', '-m', DEPLOY_COUNTERS_COMMIT_MARK, env=env)
        commit = git_command_ask(wt, 'rev-parse', '--short', 'HEAD')
    bits = [f'{one["file"]}: {one["what"]}' for one in got['changes']]
    if got['regenerated']:
        bits.append('regenerated: ' + ', '.join(got['regenerated']))
    if commit:
        bits.append(f'committed {commit}')
    _row(res, 'counters', started, 'ok', '; '.join(bits) or 'the tree was refreshed')


def _commit_env(wt, profile: dict) -> dict:
    """The commit environment: the profile identity as author AND committer when it is set."""
    return deploy_integrate_shared_commit_env(wt, profile)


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


def _integrate_json_findings(out: str):
    """The last `CLACOTO_JSON:` payload a core check printed, else None."""
    for line in reversed((out or '').splitlines()):
        if line.startswith('CLACOTO_JSON:'):
            try:
                return json.loads(line[len('CLACOTO_JSON:'):])
            except ValueError:
                return None
    return None


def _integrate_core_root(wt: Path, main: Path, profile: dict):
    """The core checkout whose dev environment runs the integration checks, or None."""
    for candidate in (wt, main):
        try:
            if ((candidate / 'src' / 'clacoto' / 'deploy_').is_dir()
                    or (candidate / 'hooks' / 'clacoto' / 'deploy_').is_dir()) and (
                    candidate / 'pyproject.toml').is_file():
                return candidate.resolve()
        except OSError:
            continue
    try:
        found = deploy_baseland_repo(main, profile)
    except Exception:  # noqa: BLE001 — a broken profile falls back to the running layer
        found = None
    if found and ((Path(found) / 'src' / 'clacoto' / 'deploy_').is_dir()
                  or (Path(found) / 'hooks' / 'clacoto' / 'deploy_').is_dir()):
        return Path(found).resolve()
    checkout = config_root_layer_checkout(Path(__file__))
    if checkout and ((Path(checkout) / 'src' / 'clacoto' / 'deploy_').is_dir()
                     or (Path(checkout) / 'hooks' / 'clacoto' / 'deploy_').is_dir()):
        return Path(checkout).resolve()
    return None


def _integrate_checks_launch(core_root: Path, checks_land: Path) -> dict:
    """The environment of the core checks: a clean copy of the core with its own packages."""
    return deploy_baseland_launch(
        core_root, kind='precheck', land_root=checks_land,
        fallback_python=sys.executable, skip=('deploy_lint', 'smoke'))


def _integrate_check_program(kind: str, skip=()) -> str:
    """The `-c` program for one core check (precheck or smoke)."""
    if kind == 'precheck':
        call = f'deploy_precheck(".", skip={tuple(skip)!r})'
        return ('import json; from clacoto.deploy_.deploy_precheck import deploy_precheck; '
                f'print("CLACOTO_JSON:" + json.dumps({call}))')
    return ('import json; from clacoto.deploy_.deploy_smoke import deploy_smoke; '
            'print("CLACOTO_JSON:" + json.dumps(deploy_smoke(".")))')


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
    if not (main / DEPLOY_INTEGRATE_PROFILE).is_file() and not layer:
        message = (f'no checks to run: {main / DEPLOY_INTEGRATE_PROFILE} is missing and '
                   f'{main.name} is not a clacoto-layer checkout — write the profile '
                   f'(keys: {", ".join(DEPLOY_INTEGRATE_CHECKS)})')
        _row(res, 'checks', time.monotonic(), 'fail', message,
         reason='no_profile', error=_first_line(message))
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
    core_root = _integrate_core_root(wt, main, profile)
    checks_launch = {}
    checks_error = ''
    checks_land = Path(wt).parent / f'{res["repo"]}-checks-land'
    if core_root is not None:
        try:
            checks_launch = _integrate_checks_launch(core_root, checks_land)
        except (RuntimeError, OSError) as err:
            checks_error = f'core checks environment failed: {err}'
    else:
        checks_error = 'no core checkout found for the checks environment'
    # The layer's src for `{layer_src}` in the profile commands: the holder of the
    # running `clacoto` package (see `_deploy_integrate_layer_src`).
    fill = {'python': python, 'repo': str(main), 'worktree': str(wt),
            'layer_src': _deploy_integrate_layer_src(),
            'memory_max': f'{_deploy_integrate_memory_mib(str(wt))}M'}
    base_dep = deploy_baseland_depends(main, profile)
    ignored = [name for name in DEPLOY_INTEGRATE_CHECKS if profile.get(name)]
    if ignored:
        res['ignored_profile_commands'] = ignored
        res.setdefault('notes', []).append(
            'ignored profile commands (the launcher runs the checks): ' + ', '.join(ignored))
    for name in DEPLOY_INTEGRATE_CHECKS:
        started = time.monotonic()
        if name == 'smoke' and no_smoke:
            _row(res, name, started, 'skip', '--no-smoke')
            continue
        note = ''
        fast_run = False
        selection = None
        scope = ''
        full_run = name == 'test'
        if name == 'test' and fast:
            changed = _git(wt, 'diff', '--name-only', f'{res["default"]}..HEAD').splitlines()
            docs_only = deploy_batch_docs_only(changed)
            if docs_only and not _declared_lints(wt):
                # The fast lane's end: a docs/assets-only change has nothing for the suite to
                # execute; the precheck's docs/env/alias gates and `regen_goldens` hold it.
                _row(res, name, started, 'skip',
                     'fast: docs/assets-only change — the suite adds nothing')
                continue
            decision = {'tests': _declared_lints(wt)} if docs_only else _fast_select(
                wt, res['default'], python)
            reason = decision.get('unavailable')
            if reason:
                note = f'fast: selector unavailable in the worktree — {reason}; full suite'
                full_run = True
            elif decision.get('full'):
                note = 'fast: full run — ' + '; '.join(decision.get('reasons') or [])
                full_run = True
                scope = str(decision.get('scope') or '')
            else:
                selection = [str(one) for one in decision.get('tests') or []]
                if not selection:
                    selection = [str(one) for one in _declared_lints(wt)]
                if not selection:
                    _row(res, name, started, 'skip', 'fast: no affected tests — step skipped')
                    continue
                note = f'fast: {len(selection)} selected test file(s)'
                fast_run = True
                full_run = False
        # The launcher knows every repository: the interpreter/env/argv are built here from the
        # landing environment and the settings, never from a profile command.
        target_land = (checks_land if core_root is not None
                       and core_root == wt.resolve()
                       else Path(wt).parent / f'{res["repo"]}-land')
        try:
            launch = deploy_baseland_launch(
                wt, selection=selection, full=full_run, kind=name, scope=scope,
                land_root=target_land, profile=profile)
        except (RuntimeError, OSError) as err:
            message = str(err)
            _row(res, name, started, 'fail', message, reason='launcher',
                 error=_first_line(message))
            raise RuntimeError(f'the {name} launcher failed: {message}') from err
        argv = launch['argv']
        if name != 'test':
            if checks_error:
                message = checks_error
                _row(res, name, started, 'fail', message, reason='launcher',
                     error=_first_line(message))
                raise RuntimeError(f'the {name} checks environment failed: {message}')
            checks_python = str(checks_launch['python'])
            if name == 'lint':
                argv = [checks_python, '-m', 'clacoto.deploy_.deploy_lint', '.',
                        '--stage', 'land']
            else:
                skip = ('deploy_lint', 'smoke') if name == 'precheck' else ()
                argv = [checks_python, '-c', _integrate_check_program(name, skip)]
            launch = {**launch, 'argv': argv, 'python': checks_python,
                      'env': checks_launch.get('env') or launch['env']}
        step_env = dict(launch['env'])
        if name == 'test' and full_run:
            step_env[TESTS_BUDGET_FULL_ENV] = '1'
        if name == 'test' and fast_run:
            step_env['CLACOTO_TESTS_FAST'] = '1'
            # The marker rides in from the launching full run's env; a fast run is not full.
            step_env.pop(TESTS_BUDGET_FULL_ENV, None)
        matrix_result = None
        if name == 'test' and deploy_matrix_deps(wt, profile):
            # A declared matrix dep runs the profile's test command at its floor and
            # newest clean venvs instead of the single land run.
            matrix_result = deploy_matrix_deps_run(
                wt, profile, profile.get('test') or '{python} -m pytest -q',
                fill=fill, env=step_env,
                base_sha=res.get('base_sha') or _git(main, 'rev-parse', res['default']),
                land_root=Path(wt).parent / f'{res["repo"]}-land',
                fallback_python=launch['python'], timeout=_deploy_integrate_check_timeout())
            rc = 0 if matrix_result['ok'] else 1
            out = matrix_result.get('log') or ''
        elif name == 'test' and profile.get('test') and not fast_run and not (fast and full_run):
            # A named profile test command runs in the launch environment; the launcher
            # pytest argv is for fast/full selections and profile-less repos.
            rc, out = _check_run(deploy_profile_command(profile['test'], fill),
                                 Path(launch['cwd']), step_env)
        elif name == 'test':
            out = ''
            for suite in launch['suites']:
                marks = {key: value for key, value in step_env.items()
                         if launch['env'].get(key) != value}
                env_one = {**suite['env'], **marks}
                if fast_run:
                    env_one.pop(TESTS_BUDGET_FULL_ENV, None)
                rc, said = _check_run(suite['argv'], Path(suite['cwd']), env_one)
                out += said
                if rc != 0:
                    break
        else:
            rc, out = _check_run(launch['argv'], Path(launch['cwd']), step_env)
        check_note = ''
        if name in ('precheck', 'smoke'):
            findings = _integrate_json_findings(out)
            if isinstance(findings, list):
                stops = [one for one in findings if str(one.get('level') or '') == 'stop']
                notes = [str(one.get('what') or '') for one in findings
                         if one.get('what') and not one.get('level')]
                if stops:
                    rc = 1
                    first_stop = stops[0]
                    check_note = (f'{len(stops)} stop: '
                                  f'{first_stop.get("where", "")} '
                                  f'{first_stop.get("what", "")}').strip()
                elif notes:
                    check_note = '; '.join(notes)
        base_note = ''
        if name == 'test' and base_dep and launch.get('base_sha'):
            base_repo = Path(launch['base_repo'])
            base_branch = _git(base_repo, 'rev-parse', '--abbrev-ref', 'HEAD') or 'HEAD'
            res['base_sha'] = launch['base_sha']
            res['base_branch'] = base_branch
            res['base_repo'] = str(base_repo)
            base_note = f'base {base_repo.name} @ {launch["base_sha"]}'
            if launch.get('lock_sha'):
                res['base_lock'] = launch['lock_sha']
                base_note += f' lock {launch["lock_sha"][:12]}'
        argv = launch['argv']
        from clacoto.deploy_.deploy_tests import deploy_tests_memory_stop  # noqa: PLC0415
        memory_stop = deploy_tests_memory_stop(rc, out, launch.get('memory_mib', 3072))
        last = check_note or next((line for line in reversed(out.splitlines()) if line.strip()), '')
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
            tail = '\n'.join(out.splitlines()[-DEPLOY_SHARED_TAIL:])
            matrix_detail = (matrix_result.get('detail', '') + '; '
                             if matrix_result else '')
            _row(res, name, started, 'fail',
                 matrix_detail + (base_note + '; ' if base_note else '')
                 + (memory_stop + '; ' if memory_stop else '')
                 + f'rc {rc}; full output: {log}',
                 reason=('timeout' if rc is None else
                         'matrix' if matrix_result else 'check_failed'),
                 error=(matrix_result.get('error') if matrix_result else '')
                 or memory_stop or last or _first_line(tail))
            if summary:
                res['steps'][-1]['summary'] = summary
            if name == 'test' and fast_run:
                res['steps'][-1]['fast'] = True
            matrix_error = (matrix_result.get('error', '') + '; ' if matrix_result else '')
            raise RuntimeError(f'{name} failed (rc {rc if rc is not None else "timeout"}), '
                               f'{matrix_error}command: {" ".join(argv)}\ntail:\n{tail}\n'
                               f'full output: {log}')
        if matrix_result:
            _row(res, name, started, 'ok',
                 (note + '; ' if note else '') + matrix_result.get('detail', ''))
        else:
            _row(res, name, started, 'ok', (note + '; ' if note else '') +
                 (base_note + '; ' if base_note else '') + last[:120])
        if summary:
            res['steps'][-1]['summary'] = summary
        if name == 'test' and fast_run:
            res['steps'][-1]['fast'] = True


def _check_run(argv: list, cwd: Path, env: dict) -> tuple:
    """One check command: (return code, whole output); a timeout is a failure with its partial output."""
    done = deploy_integrate_shared_run(argv, cwd, env=env, timeout=_deploy_integrate_check_timeout())
    if done['rc'] is None and not done['timeout']:
        return 127, done['out']
    return done['rc'], done['out']


def _dependent(res: dict, main: Path, base: Path) -> None:
    """Run the dependent tests the discovered extensions declare, against the integrated worktree.

    Search: integration dependent tests step, run extension dependent tests against the worktree,
    catch an extension contract break before landing.

    The repositories are the neighbours of the base that declare `[tool.clacoto.tests]`
    (`deploy_tests_roots`), each with the files it lists under `dependent_tests`. They run in an
    environment the landing builds: the repository's pinned dependencies with the integrated
    worktree in front, never the installed snapshot. Nobody declares files — the step skips with
    a note. The first red repository stops the run with its saved log.
    """
    if not (main / 'src' / 'clacoto' / 'clacoto').is_dir():
        # Dependent tests pin an extension against the BASE; integrating any other repo (an
        # extension, a project) cannot break that contract, so the step stays out of its way.
        _row(res, 'dependent', time.monotonic(), 'skip', 'not the clacoto base: no dependent tests')
        return
    from clacoto.deploy_.deploy_tests import (  # noqa: PLC0415
        deploy_tests_config, deploy_tests_roots)
    roots = deploy_tests_roots(main)[1:]
    declared = [(root, deploy_tests_config(root).get('files') or []) for root in roots]
    declared = [(root, files) for root, files in declared if files]
    if not declared:
        _row(res, 'dependent', time.monotonic(), 'skip',
             'no extension names test files in [tool.clacoto.tests]')
        return
    wt = Path(res['worktree'])
    base_sha = _git(wt, 'rev-parse', 'HEAD')
    env = deploy_profile_env()
    bus = Path(f'/run/user/{os.getuid()}/bus')
    if not env.get('DBUS_SESSION_BUS_ADDRESS') and bus.exists():
        env['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={bus}'
    env['CLACOTO_TESTS_TRIGGER'] = 'integrate'
    ran = 0
    for root, files in declared:
        started = time.monotonic()
        try:
            launch = deploy_baseland_launch(
                root, selection=files, base_repo=wt, base_sha=base_sha,
                land_root=base / f'{root.name}-land', profile=None)
        except (RuntimeError, OSError) as err:
            message = str(err)
            _row(res, 'dependent', started, 'fail', f'{root.name}: {message}',
                 reason='base_dependency', error=_first_line(message))
            raise RuntimeError(f'land environment for dependent tests of {root.name} failed: '
                               f'{message}') from err
        ran += 1
        step_env = dict(launch['env'])
        rc, out = _check_run(launch['argv'], Path(launch['cwd']), step_env)
        last = next((line for line in reversed(out.splitlines()) if line.strip()), '')
        if rc != 0:
            log = base / f'{res["repo"]}-integrate-dependent-{root.name}-' \
                       f'{time.strftime("%Y%m%d-%H%M%S")}.log'
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(out, encoding='utf-8')
            res['log'] = str(log)
            tail = '\n'.join(out.splitlines()[-DEPLOY_SHARED_TAIL:])
            _row(res, 'dependent', started, 'fail', f'{root.name}: rc {rc}; full output: {log}',
                 reason='timeout' if rc is None else 'dependent',
                 error=last or _first_line(tail))
            raise RuntimeError(f'dependent tests of {root.name} failed '
                               f'(rc {rc if rc is not None else "timeout"}), '
                               f'command: {" ".join(launch["argv"])}\ntail:\n{tail}\n'
                               f'full output: {log}')
        _row(res, 'dependent', started, 'ok', f'{root.name}: {last[:100]}')
    if not ran:
        _row(res, 'dependent', time.monotonic(), 'skip',
             'no extension provided test files in [tool.clacoto.tests]')


def _downstream(res: dict, main: Path, profile: dict, base: Path) -> None:
    """Run the profile's downstream suites against the candidate build (the reverse matrix).

    Search: downstream suite step, run downstream suite against candidate tools, reverse
    compatibility check on a tools land, downstream profile key.

    The `downstream` profile key lists `{repo, suite}` entries; each suite runs in a clean
    land-owned venv carrying the candidate tree at the integrated HEAD, with the downstream
    checkout's own code and interpreter bridge on the path. The first red downstream stops the
    run like any check, with its log saved and the downstream named. No `downstream` key — the
    step skips with a note.
    """
    started = time.monotonic()
    try:
        specs = deploy_matrix_downstream(main, profile)
    except RuntimeError as err:
        message = str(err)
        _row(res, 'downstream', started, 'fail', message, reason='downstream',
             error=_first_line(message))
        raise RuntimeError(f'downstream matrix failed: {message}') from err
    if not specs:
        _row(res, 'downstream', started, 'skip', 'not in the profile')
        return
    wt = Path(res['worktree'])
    env = deploy_profile_env()
    bus = Path(f'/run/user/{os.getuid()}/bus')
    if not env.get('DBUS_SESSION_BUS_ADDRESS') and bus.exists():
        env['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={bus}'
    env['CLACOTO_TESTS_TRIGGER'] = 'integrate'
    fill = {'repo': str(main), 'worktree': str(wt), 'base': str(wt),
            'layer_src': _deploy_integrate_layer_src()}
    try:
        got = deploy_matrix_downstream_run(
            wt, specs, fill=fill, env=env,
            base_sha=(res.get('base_sha')
                      or _git(main, 'rev-parse', res['default'])),
            candidate_ref=_git(wt, 'rev-parse', 'HEAD'),
            land_root=Path(wt).parent / f'{res["repo"]}-land',
            fallback_python=project_setup_python(str(main)),
            timeout=_deploy_integrate_check_timeout())
    except (RuntimeError, OSError) as err:
        message = str(err)
        _row(res, 'downstream', started, 'fail', message, reason='downstream',
             error=_first_line(message))
        raise RuntimeError(f'downstream matrix failed: {message}') from err
    if not got['ok']:
        log = base / f'{res["repo"]}-integrate-downstream-{time.strftime("%Y%m%d-%H%M%S")}.log'
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(got.get('log') or '', encoding='utf-8')
        res['log'] = str(log)
        tail = '\n'.join((got.get('log') or '').splitlines()[-DEPLOY_SHARED_TAIL:])
        _row(res, 'downstream', started, 'fail',
             (got.get('detail') or '') + f'; full output: {log}',
             reason='downstream', error=got.get('error') or _first_line(tail))
        raise RuntimeError(f'downstream failed: {got.get("error", "")}\n'
                           f'tail:\n{tail}\nfull output: {log}')
    _row(res, 'downstream', started, 'ok', got.get('detail', ''))


def _deploy_integrate_layer_src() -> str:
    """The holder of the `clacoto` package that runs this integration — the layer's src.

    Search: layer src for PYTHONPATH, the package holder of the running layer.
    """
    return deploy_integrate_shared_layer_src()


def _deploy_integrate_check_timeout() -> float:
    """The check command ceiling in seconds, from the `tests.check_timeout_s` setting."""
    return max(1.0, float(config_setting_get('tests.check_timeout_s')))


def _deploy_integrate_log_keep() -> int:
    """How many newest check logs one repository keeps, from the `tests.log_keep` setting."""
    return max(1, int(config_setting_get('tests.log_keep')))


def _deploy_integrate_memory_mib(cwd='') -> int:
    """The full-run memory limit in MiB: env > setting > repo pyproject > default."""
    return max(1, int(tests_budget_memory_mib(cwd=cwd)))


def _fast_select_reason(out: str) -> str:
    """The selector's failure reason: its first error line, or the exception after a traceback.

    `_check_run` folds stdout and stderr into one string. A Python failure opens with
    `Traceback (most recent call last):` and puts the useful error last; anything else
    reports its first non-empty line.
    """
    lines = [line.strip() for line in (out or '').splitlines() if line.strip()]
    if not lines:
        return 'no output'
    if lines[0].startswith('Traceback (most recent call last):'):
        return lines[-1]
    return lines[0]


def _fast_select(wt: Path, default: str, python: str):
    """The test selection for the picked change, from the worktree's own `code_deps_tests`.

    The selector runs on the worktree's code (`PYTHONPATH` over its floors) against the
    default branch; a worktree without the module, or a broken answer, is an `unavailable`
    decision carrying its first error line — the caller falls back to the full suite and
    says why.

    ⚠ The selector imports `clacoto` itself, so the path carries the layer's src — the
    checkout or install this integration runs with — beside the worktree's own floors:
    a plugin repository has no `clacoto` under its own floors, and without the layer on
    the path every plugin's selection answers "selector unavailable" and the full suite
    runs. The plugin's own floors (`scripts`, `hooks`) stand in front, so the dependency
    walk resolves the plugin's modules the way its suite imports them.

    ⚠ The selector also imports `clacoto_tools`, which the configured project interpreter
    may not carry: under the Claude plugin environment `CLAUDE_PLUGIN_OPTION_PYTHON` can
    point at a bare system Python while the layer's own interpreter has the tools. A run
    that fails with the missing `clacoto_tools` is therefore retried once on the
    interpreter running this integration (`sys.executable`), which imports the tools. In a
    monorepo worktree the member dir stands on the path in front of the layer, so the
    selector reads the checkout's own tools, not an installed copy.
    """
    paths = [str(wt / 'src'), str(wt), str(wt / 'scripts'), str(wt / 'hooks'),
             str(wt / _TOOLS_MEMBER_DIR), _deploy_integrate_layer_src()]
    env = {**deploy_profile_env(), 'PYTHONPATH': ':'.join(paths)}
    argv = [python, '-m', 'clacoto.clacoto.code_.code_deps_tests',
            str(wt), '--base', default, '--json']
    rc, out = _check_run(argv, wt, env)
    if rc != 0 and python != sys.executable and "No module named 'clacoto_tools" in out:
        rc, out = _check_run([sys.executable, *argv[1:]], wt, env)
    if rc != 0:
        return {'unavailable': _fast_select_reason(out)}
    try:
        res = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {'unavailable': _fast_select_reason(out)}
    if not (isinstance(res, dict) and 'tests' in res):
        return {'unavailable': 'the selector answer has no tests'}
    return res


def _fast_test_command(cmd, decision, wt=None):
    """The test command under `--fast`: (command or None to skip, the note for the row, applied).

    The selected paths are appended to the profile command — a shell string gets them
    quoted, an argv list as they stand. A command without `pytest` in it cannot take
    paths: the full suite runs instead, with a note. A FULL decision keeps the command
    and carries the selector's reasons; an empty selection skips the step. In a monorepo
    the selector's `scope` sends the run: a `tools` decision runs the member's own pytest
    inside `clacoto-tools/` (paths member-relative), a `both` decision chains the two
    suites with `&&`. `applied` is True only when the paths actually reached the command —
    the caller marks the subprocess with `CLACOTO_TESTS_FAST` from it, so the run's
    `tests.run` event says honestly whether it was a selected run or a fallback of the
    full suite.
    """
    if decision is None:
        return cmd, 'fast: selector unavailable in the worktree — full suite', False
    reason = decision.get('unavailable')
    if reason:
        return cmd, (f'fast: selector unavailable in the worktree — {reason}; full suite'), False
    scope = decision.get('scope') or 'core'
    member = (Path(wt) / _TOOLS_MEMBER_DIR) if wt and scope in ('tools', 'both') else None
    if member is None or not (member / 'clacoto_tools').is_dir():
        scope = 'core'                             # not a monorepo worktree — the old behaviour

    if decision.get('full'):
        note = 'fast: full run — ' + '; '.join(decision.get('reasons') or [])
        if scope == 'tools':
            return (_member_test_command(cmd, member), f'{note} (tools suite only)', False)
        if scope == 'both':
            return (_core_and_tools_command(cmd, member, ''), f'{note} (both suites)', False)
        return cmd, note, False

    parts = [cmd] if isinstance(cmd, str) else [str(one) for one in cmd]
    tests = decision.get('tests') or _declared_lints(wt)
    if not tests:
        return None, 'fast: no affected tests — step skipped', False
    if not any('pytest' in one for one in parts):
        return cmd, 'fast: the profile test command cannot take paths — full suite', False
    core_tests = [one for one in tests if not one.startswith(f'{_TOOLS_MEMBER_DIR}/')]
    tools_tests = [one[len(_TOOLS_MEMBER_DIR) + 1:] for one in tests
                   if one.startswith(f'{_TOOLS_MEMBER_DIR}/')]
    halves, said = [], []
    if core_tests:
        quoted = ' '.join(shlex.quote(one) for one in core_tests)
        halves.append(f'{cmd} {quoted}' if isinstance(cmd, str) else [*cmd, *core_tests])
        said.append(f'{len(core_tests)} selected test file(s)')
    if tools_tests:
        halves.append(_member_test_command(cmd, member, paths=tools_tests))
        said.append(f'{len(tools_tests)} tools test file(s) in the member suite')
    note = 'fast: ' + '; '.join(said)
    if scope == 'tools':
        return halves[-1], note, True
    if len(halves) == 2 and isinstance(halves[0], str):
        return f'{halves[0]} && {halves[1]}', note, True
    return halves[0], note, True


def _declared_lints(wt) -> list:
    """The one path that runs only the repository's own lints; empty when it declares none."""
    return [TESTS_LINT_FILE] if wt and tests_lint_declared(wt) else []


def _core_and_tools_command(cmd, member: Path, paths: str) -> str:
    """One string running the core suite and then the whole tools suite, `&&`-chained."""
    return f'{cmd} && {_member_test_command(cmd, member, paths=paths)}'


def _member_test_command(cmd, member: Path, paths=''):
    """The profile test command moved into the workspace member: its own pytest config runs.

    `cd` into the member makes it the pytest rootdir (its `[tool.pytest]` wins over the
    root's), and `$PWD` in front of `PYTHONPATH` puts the member's `clacoto_tools` ahead of
    anything the interpreter carries — the member's suite tests the checkout's own tools.
    """
    parts = [str(one) for one in cmd] if not isinstance(cmd, str) else [cmd]
    line = ' '.join(parts)
    start = line.find('pytest')
    if start < 0:
        return f'cd {shlex.quote(str(member))} && {line}'
    run = line[:start].rstrip() + ' ' if line[:start].rstrip() else ''
    rest = line[start:]
    if paths:
        rest += ' ' + ' '.join(shlex.quote(one) for one in paths)
    return (f'cd {shlex.quote(str(member))} && PYTHONPATH="$PWD{os.pathsep}${{PYTHONPATH:-}}" '
            f'{run}{rest}')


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
    bump; `--no-bump` opts out of the bump, not of the tag: a declared version with no
    tag yet gets one on the landed commit, bump or not. A repo that declares no version
    skips with its reason. In the monorepo only the packages the landed commits touched
    get their patch bump and their prefixed tag — a tools-only landing never spends a
    core version.
    """
    started = time.monotonic()
    if not (res.get('ahead') or []):
        _row(res, 'bump', started, 'skip', 'the landing brought no commits')
        return
    identity = ({'name': profile.get('identity_name'), 'email': profile.get('identity_email')}
                if str(profile.get('identity_email') or '').strip() else None)
    if no_bump:
        got = deploy_version_tag_declared(main, identity=identity)
        if got['skipped']:
            _row(res, 'bump', started, 'skip', got['error'])
        elif got['tags']:
            _bump_release_events(main, got)
            _row(res, 'bump', started, 'ok',
                 f'--no-bump, tag {", ".join(got["tags"])}')
        elif got['error']:
            _row(res, 'bump', started, 'fail', got['error'])
        else:
            _row(res, 'bump', started, 'skip',
                 '--no-bump — every declared version already tagged')
        return
    got = deploy_version_release(main, identity=identity, python=project_setup_python(str(main)),
                                 packages=_landed_packages(main, res['ahead']))
    if got['skipped']:
        _row(res, 'bump', started, 'skip', got['error'])
        return
    if not got['ok']:
        _row(res, 'bump', started, 'fail', got['error'],
             reason='bump', error=_first_line(got['error']))
        return
    if got['commit']:
        res['head'] = got['commit']
    _bump_release_events(main, got)
    tag = got['tag'] or ', '.join(f'{one["tag"]} (tag exists, not moved)'
                                  for one in got['releases'])
    _row(res, 'bump', started, 'ok', f'{got["old"]} -> {got["new"]}, tag {tag}')


def _verdict(res: dict, main: Path) -> None:
    """Keep "this commit is checked" for the landed commit: the hook before a push reads it and runs nothing.

    Only a landing whose precheck really passed says so; a repository without one stays unchecked.
    """
    if any(one['step'] == 'precheck' and one['result'] == 'ok' for one in res['steps']):
        deploy_verdict_put(main, stopped=0, by='deploy_integrate')


def _bump_release_events(main, got) -> None:
    """One `deploy.release` row per package of a finished bump or a `--no-bump` tag.

    Search: journal release event from bump, deploy release rows per package.

    A bumped release names `old`/`new` per package; a `--no-bump` tag names only the
    declared version, so from and to are the same. Result is `released` or `tagged`.
    """
    from clacoto.clacoto.clacoto_journal import clacoto_journal_append
    for one in got.get('releases') or []:
        if not isinstance(one, dict) or not one.get('package'):
            continue
        clacoto_journal_append('deploy.release', {
            'repo': Path(main).name, 'action': 'release', 'package': str(one['package']),
            'version_from': str(one.get('old') or one.get('version') or ''),
            'version_to': str(one.get('new') or one.get('version') or ''),
            'result': 'tagged' if one.get('tagged') else 'released'},
            cwd=str(main))


def _landed_packages(main, ahead) -> tuple:
    """The packages the landed commits touched: member paths are the tools', the rest core's.

    Search: which package did a landing change, per-package bump, monorepo release scope.

    Without the member tree the repo is one package and the answer is simply core. When git
    cannot name a landing commit's files, both packages are named — bumping a package the
    landing never touched is cheaper than staying silent about one it did.
    """
    if not (Path(main) / _TOOLS_MEMBER_DIR).is_dir():
        return ('core',)
    hit = {'core': False, 'tools': False}
    for one in ahead:
        rc, out, _ = git_command_run(main, 'show', '--name-only', '--pretty=format:',
                                     str(one).split(' ', 1)[0])
        if rc != 0:
            return ('core', 'tools')
        for path in out.splitlines():
            hit['tools' if path.startswith(f'{_TOOLS_MEMBER_DIR}/') else 'core'] = True
    return tuple(name for name in DEPLOY_VERSION_PACKAGES if hit[name]) or ('core',)


def _gc_logs(res: dict, base: Path, claude_home=None) -> None:
    """The gc row of a run: drop this repo's check logs beyond `tests.log_keep`, report the
    plugin cache's old copies without removing any; a refusal is a row, not a failed run —
    the work already landed."""
    started = time.monotonic()
    try:
        dropped, kept = _gc_logs_files(base, res['repo'])
    except OSError as err:
        _row(res, 'gc', started, 'fail', str(err), reason='gc', error=_first_line(str(err)))
        return
    detail = (f'dropped {len(dropped)} old check log(s), kept the newest {len(kept)}'
              if dropped else f'nothing to drop, {len(kept)} log(s) in the newest '
              f'{_deploy_integrate_log_keep()}')
    _row(res, 'gc', started, 'ok', detail + '; plugin cache: '
         + _gc_cache_summary(_gc_cache(claude_home)))


def _gc_logs_files(base: Path, name: str) -> tuple:
    """Remove `{name}-integrate-*.log` under `base` beyond the newest keep; returns the lists.

    Only files of this one repo's own name pattern are touched — never a directory (the
    worktree itself is a sibling), never another repo's logs. `(dropped, kept)` as strings.
    """
    files = sorted((one for one in base.glob(f'{name}-integrate-*.log') if one.is_file()),
                   key=lambda one: (one.stat().st_mtime, one.name))
    keep = _deploy_integrate_log_keep()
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


def _gc_cache(claude_home=None) -> dict:
    """The plugin-cache half of the gc: the sweep, dry, failure-soft — reporting the machine's
    cache must never break or fail the integration that happened to call it."""
    try:
        from clacoto.deploy_.deploy_plugin_cache import deploy_plugin_cache_sweep
        return deploy_plugin_cache_sweep(claude_home=claude_home, apply=False)
    except Exception as err:                    # the failure-soft contract is the whole point here
        return {'dropped': [], 'bytes': 0, 'notes': [f'{type(err).__name__}: {err}']}


def _gc_cache_summary(out: dict) -> str:
    """One line for a gc row: how many old plugin copies wait, and the by-hand command for them."""
    if out.get('dropped'):
        count = len(out['dropped'])
        return (f'{count} old version{"s" if count != 1 else ""}, '
                f'{out["bytes"] / 1048576:.0f} MiB; '
                'to move them to the trash: cct deploy_.deploy_plugin_cache --apply')
    return 'nothing beyond the kept versions'


def _gc_format(res: dict) -> str:
    """The gc report: logs, stale registrations, the land temp dirs, the cache half."""
    lines = [f'gc {res["repo"]} in {res["base"]}:']
    lines.append(f'gc   logs: dropped {len(res["dropped"])}, kept the newest {len(res["kept"])}'
                 + (': ' + ', '.join(Path(one).name for one in res['dropped'])
                    if res['dropped'] else ''))
    lines.append('gc   worktrees: pruned stale registration(s): ' + ', '.join(res['worktrees'])
                 if res['worktrees'] else 'gc   worktrees: no stale registrations')
    wd = res.get('workdirs')
    if wd is None:
        lines.append('gc   temp dirs: not reached')
    else:
        gone = len(wd['sweep']['dropped']) + len(wd['retained']['dropped'])
        lines.append(f'gc   temp dirs: dropped {gone}, freed {wd["freed"] / 1e9:.2f} GB under '
                     f'{wd["root"]}')
    lines.append('gc   plugin cache: ' + _gc_cache_summary(res.get('cache') or {}))
    if not res['ok']:
        lines.append(f'FAILED: {res["error"]}')
    return '\n'.join(lines)


def _git(repo, *args, env=None) -> str:
    """A git command whose answer is needed; a refusal raises with git's own words."""
    return deploy_integrate_shared_git(repo, *args, env=env, timeout=DEPLOY_SHARED_GIT_TIMEOUT)


_run_seq = itertools.count(1)


def _source_branches(repo: Path, refs: list) -> list:
    """The requested refs that are local branches, in order, without duplicates.

    Search: source branch names for journal, requested branches, branch refs in a land.

    A bare commit sha names no branch — the journal still carries the field, empty, so an old
    reader and a new commit-only run answer the same shape.
    """
    found = []
    for ref in refs:
        name = str(ref)
        if name and name not in found and git_ref_exists(repo, f'refs/heads/{name}'):
            found.append(name)
    return found


def _run_id() -> str:
    """One integration loop's journal identity: the stats group steps by it (data bug 3 of
    the guard-rail review: two runs of one repo closer than the gap rule merged into one).
    Time and process place the call in the world; the in-process counter keeps two calls of
    the same second apart — a dispatcher may well integrate twice in one breath."""
    return f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}-{next(_run_seq)}"


def _row(res: dict, step: str, started: float, result: str, detail: str = '',
         reason: str = '', error: str = '') -> None:
    """One step row of the report: the result, the seconds the step took and the machine
    reason code and error tail the journal keeps — present on every row, empty when the step
    has no reason, so one shape covers ok, fail and skip alike."""
    res['steps'].append({'step': step, 'result': result,
                         'sec': round(time.monotonic() - started, 2), 'detail': detail,
                         'reason': reason, 'error': error[:DEPLOY_INTEGRATE_ERROR_CHARS]})


def _journal_run(res: dict) -> None:
    """The run's step rows to the unified journal, one `deploy.integrate` event each.

    What lands: the step, its result, its seconds, the repo's name, the raw source branch,
    the test step's `fast` mark and the PATH of the failing check's log — never the log text,
    never the row's prose detail: a check output is people's test talk, the journal stores
    where it is, not what it says. The one exception is the test step's `summary`: pytest's own
    machine counts line ('8204 passed … in 112 s'), the backfill source for suite-run history —
    numbers, not people's words. The branch fields stay present (empty on a commit-only run)
    so old readers keep their shape. Failure-soft: the journal must not break the report.
    """
    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append
        branches = [str(one) for one in res.get('source_branches') or [] if str(one)]
        batch = {'batch': bool(res.get('batch')), 'runs': int(res.get('runs') or 0),
                 'culprits': ','.join(res.get('culprits') or [])[:200],
                 'skipped': ','.join(one['ref'] for one in res.get('skipped') or [])[:200]}
        source = {'branch': ','.join(branches), 'branches': branches}
        base = {'base_sha': res.get('base_sha', ''),
                'base_branch': res.get('base_branch', ''),
                'base_repo': res.get('base_repo', ''),
                'base_lock': res.get('base_lock', '')}
        for row in res['steps']:
            clacoto_journal_append('deploy.integrate',
                                   {'repo': res['repo'], 'run': str(res.get('run') or ''),
                                    'step': row['step'],
                                    'result': row['result'], 'seconds': row['sec'],
                                    'ok': bool(res['ok']), 'log': res['log'],
                                    'fast': bool(row.get('fast')),
                                    'reason': row.get('reason', ''),
                                    'error': row.get('error', ''),
                                    'summary': row.get('summary', ''),
                                    # The run's size, on every step row.
                                    'commits': len(res.get('ahead') or []),
                                    **source, **base, **batch})
    except Exception:                                       # noqa: BLE001 — the journal must not break the report
        pass


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
