"""The landing pipeline: one branch, the steps in order, and the batch run over a set.

Search: pipeline landing steps, landing pipeline run, batch landing pipeline, bisect batch.
Documentation: pipeline

`PIPELINE_LANDING_STEPS` is the one-branch flow in order: expand the refs, build the
worktree, pick, repair the counters, run the checks, check the neighbours, the identity,
land, bump, verdict. The steps append their own rows to `res['steps']`; the pipeline's own
rows are parallel bookkeeping. The batch runs the same steps over a set of branches, one
check cycle at a time, and bisects the red set — the bisect only decides which set comes
next.
"""
import itertools
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from clacoto.deploy_.deploy_batch import deploy_batch_bisect
from clacoto.deploy_.deploy_command import (
    deploy_command_first_line,
    deploy_command_phase,
    deploy_command_step_row,
)
from clacoto.deploy_.deploy_git import deploy_git_need, deploy_git_pick_env
from clacoto.pipeline_.pipeline import PipelineStep, pipeline_run
from clacoto.pipeline_.pipeline_step_bump import pipeline_step_bump
from clacoto.pipeline_.pipeline_step_checks import _checks, pipeline_step_checks
from clacoto.pipeline_.pipeline_step_counters import _counters_phase, pipeline_step_counters
from clacoto.pipeline_.pipeline_step_dependent import _dependent, pipeline_step_dependent
from clacoto.pipeline_.pipeline_step_downstream import _downstream, pipeline_step_downstream
from clacoto.pipeline_.pipeline_step_identity import pipeline_step_identity
from clacoto.pipeline_.pipeline_step_land import pipeline_step_land
from clacoto.pipeline_.pipeline_step_pick import _pick_one, pipeline_step_pick
from clacoto.pipeline_.pipeline_step_refs import pipeline_step_refs
from clacoto.pipeline_.pipeline_step_verdict import pipeline_step_verdict
from clacoto.pipeline_.pipeline_step_worktree import _worktree, pipeline_step_worktree
from clacoto.project.project_setup import project_setup_python
from clacoto_tools.git_.git_commit import git_commit_patch_ids
from clacoto_tools.git_.git_ref import git_ref_ahead, git_ref_exists, git_ref_reset_hard

PIPELINE_LANDING_STEPS = (
    PipelineStep('refs', 'landing', pipeline_step_refs),
    PipelineStep('worktree', 'landing', pipeline_step_worktree),
    PipelineStep('pick', 'landing', pipeline_step_pick),
    PipelineStep('counters', 'landing', pipeline_step_counters),
    PipelineStep('checks', 'landing', pipeline_step_checks),
    PipelineStep('dependent', 'landing', pipeline_step_dependent),
    PipelineStep('downstream', 'landing', pipeline_step_downstream),
    PipelineStep('identity', 'landing', pipeline_step_identity),
    PipelineStep('land', 'landing', pipeline_step_land),
    PipelineStep('bump', 'landing', pipeline_step_bump),
    PipelineStep('verdict', 'landing', pipeline_step_verdict),
)




@dataclass
class PipelineLanding:
    """The run one branch (or one batch cycle) reads and fills in.

    `res` is the report dict the steps append rows to; `shas`/`notes` come from the refs
    step; `crash` carries a non-RuntimeError out of the pipeline; `groomed` and
    `verdict_done` record that the land path finished its tail.
    """

    res: dict
    main: Path
    base: Path
    base_tip: str
    profile: dict
    refs: list = field(default_factory=list)
    shas: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    land: bool = False
    no_smoke: bool = False
    no_bump: bool = False
    fast: bool = False
    checked_tree: str = ''
    skip_dependent_downstream: bool = False
    stopped: bool = False
    error: str = ''
    crash: object = None
    groomed: bool = False
    verdict_done: bool = False


def pipeline_landing_run(res: dict, main: Path, base: Path, base_tip: str, profile: dict,
                         refs: list, land: bool = False, no_smoke: bool = False,
                         no_bump: bool = False, fast: bool = False,
                         checked_tree: str = '') -> PipelineLanding:
    """Run one branch through `PIPELINE_LANDING_STEPS`; the rows land in `res['steps']`.

    Search: run landing pipeline for one branch.
    """
    run = PipelineLanding(res=res, main=main, base=base, base_tip=base_tip, profile=profile,
                          refs=list(refs), land=land, no_smoke=no_smoke, no_bump=no_bump,
                          fast=fast, checked_tree=checked_tree)
    pipeline_run(PIPELINE_LANDING_STEPS, run)
    if run.stopped:
        res['error'] = run.error
    if run.crash is not None:
        raise run.crash
    if run.land and run.verdict_done:
        from clacoto.deploy_.deploy_integrate import _gc_logs  # noqa: PLC0415
        _gc_logs(res, base)
        run.groomed = True
    return run


def pipeline_landing_batch(res: dict, main: Path, base: Path, base_tip: str, profile: dict,
                           groups: list, notes: list, land: bool = False,
                           no_smoke: bool = False, no_bump: bool = False) -> bool:
    """The batch run: pick all, check once, bisect the red, land the green set.

    Search: batch landing pipeline, bisect the red set, land the green set.
    Returns True when the land path groomed the logs, False otherwise.
    """
    shas = [one for grp in groups for one in grp['shas']]
    deploy_command_phase(res, 'worktree', _worktree, res, main, base_tip, shas, profile)
    red = _batch_cycle(res, main, groups, notes, profile, no_smoke, base, fresh=False)
    if red and len(groups) > 1:
        red = _batch_bisect(res, main, groups, profile, no_smoke, base)
    if red:
        raise RuntimeError(red)
    res['ahead'] = git_ref_ahead(res['worktree'], res['default'])
    from clacoto.pipeline_.pipeline_step_identity import _identity  # noqa: PLC0415
    from clacoto.pipeline_.pipeline_step_land import _land  # noqa: PLC0415
    from clacoto.pipeline_.pipeline_step_bump import _bump  # noqa: PLC0415
    from clacoto.pipeline_.pipeline_step_verdict import _verdict  # noqa: PLC0415
    deploy_command_phase(res, 'identity', _identity, res, profile)
    if land:
        deploy_command_phase(res, 'land', _land, res, main, base_tip)
        _bump(res, main, profile, no_bump)
        _verdict(res, main)
        from clacoto.deploy_.deploy_integrate import _gc_logs  # noqa: PLC0415
        _gc_logs(res, base)
        return True
    res['head'] = deploy_git_need(res['worktree'], 'rev-parse', 'HEAD')
    deploy_command_step_row(res, 'land', time.monotonic(), 'skip',
         f'not requested; {res["branch"]} at {res["head"][:12]}')
    return False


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
    env = deploy_git_pick_env(wt, profile)
    python = project_setup_python(str(main))
    picked = []
    for grp in groups:
        if not grp['shas']:
            continue
        mark = deploy_git_need(wt, 'rev-parse', 'HEAD')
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
    deploy_command_step_row(res, 'pick', started, 'fail' if len(res['skipped']) > skipped_before else 'ok',
         '; '.join([detail, *notes,
                    *(f'{one["ref"]}: {deploy_command_first_line(one["reason"])}'
                      for one in res['skipped'][skipped_before:])]),
         **({'reason': 'pick_conflict', 'error': deploy_command_first_line(res['skipped'][-1]['reason'])}
            if len(res['skipped']) > skipped_before else {}))
    notes.clear()
    sides = [grp['shas'][-1] for grp in groups if grp['shas']]
    try:
        deploy_command_phase(res, 'counters', _counters_phase, res, main, profile, sides)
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
    res['green_tip'] = deploy_git_need(wt, 'rev-parse', 'HEAD')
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
        return (f'the green set turned red when rebuilt: {deploy_command_first_line(rebuild)}' if rebuild
                else None)

    def _run(indices):
        started = time.monotonic()
        subset = [groups[candidates[one]] for one in indices]
        red = _batch_cycle(res, main, subset, [], profile, no_smoke, base, fresh=True)
        deploy_command_step_row(res, 'bisect-run', started, 'fail' if red else 'ok',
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
        return f'the green set turned red when rebuilt: {deploy_command_first_line(rebuild)}'
    return None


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
