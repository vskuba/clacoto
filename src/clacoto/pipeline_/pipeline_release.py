"""The release check: everything a release does before the switch, done on a copy, both halves at once.

Search: check a release before releasing, release rehearsal, dry run with a real build, release pipeline.
Documentation: pipeline

One half lands the branch into a copy with the rules and the tests. The other builds the environment
of the live list with this state in a temporary folder, starts its services on spare ports, runs the
commands of every package and lets the live version read the data. Nothing is pushed, switched or
restarted. Both halves green — the mark is written, and only then `deploy_ship` releases.
"""
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from clacoto.deploy_.deploy_integrate import deploy_integrate_profile
from clacoto.deploy_.deploy_place import deploy_place
from clacoto.deploy_.deploy_ship_release import _ship_current_stamp
from clacoto.deploy_.deploy_workdirs import deploy_workdirs_root
from clacoto.pipeline_.pipeline import PipelineStep, PipelineStop, pipeline_run
from clacoto.pipeline_.pipeline_mark import pipeline_mark_around, pipeline_mark_read, pipeline_mark_write
from clacoto.pipeline_.pipeline_step_environment import pipeline_step_environment
from clacoto.pipeline_.pipeline_step_data import pipeline_step_data
from clacoto.pipeline_.pipeline_step_landing import pipeline_step_landing
from clacoto.pipeline_.pipeline_step_lock import pipeline_step_lock
from clacoto.pipeline_.pipeline_step_services import pipeline_step_services
from clacoto.pipeline_.pipeline_step_versions import pipeline_step_versions
from clacoto_tools.git_.git_command import git_command_ask, git_command_run
from clacoto_tools.git_.git_ref import git_ref_default_branch, git_ref_rev_parse

PIPELINE_LANDING = 'landing'
PIPELINE_INSTALLATION = 'installation'
PIPELINE_RELEASE_STEPS = (
    PipelineStep('landing', PIPELINE_LANDING, pipeline_step_landing),
    PipelineStep('lock', PIPELINE_INSTALLATION, pipeline_step_lock),
    PipelineStep('versions', PIPELINE_INSTALLATION, pipeline_step_versions),
    PipelineStep('environment', PIPELINE_INSTALLATION, pipeline_step_environment),
    PipelineStep('services', PIPELINE_INSTALLATION, pipeline_step_services),
    PipelineStep('data', PIPELINE_INSTALLATION, pipeline_step_data),
)


@dataclass
class PipelineRelease:
    """What the steps of one check share: the question above, the answers of the steps below."""

    main: Path
    refs: list
    base: str
    data_dir: Path
    claude_home: object
    profile: dict
    work_root: Path
    folder: Path
    copy: Path
    landed: str = ''
    consent: str = ''
    pinned: str = ''
    release: dict = field(default_factory=dict)
    python: str = ''
    records: list = field(default_factory=list)

    @property
    def package(self) -> Path:
        """The released package inside the copy: its own folder when the repository holds several."""
        return self.copy / deploy_place(self.main)['subdir']


def pipeline_release_check(repo_root, refs=(), data_dir='', claude_home=None, worktree_root='') -> dict:
    """Check a release without releasing: both halves side by side, every failure in one report.

    Search: check release before releasing, rehearse a release, will this release pass.

    Args:
        repo_root: the main checkout of the repository.
        refs: the branches to release; empty — the landed default branch.
        data_dir: the runtime data directory of the live release; only its folder of marks is written.
        claude_home: the Claude home with the installed plugins, None — the usual one.
        worktree_root: where the landing keeps its copy, empty — the usual place.

    Returns:
        dict: `{'ok', 'repo', 'default', 'head', 'steps', 'error', 'consent', 'tree'}`; `consent` is the
        question `lekalo14` asks a person when the release loses a rule, it does not fail the check.
    """
    main, refs = Path(repo_root), [str(one) for one in refs or ()]
    default = git_ref_default_branch(main)
    base = git_ref_rev_parse(main, default)
    root = deploy_workdirs_root(worktree_root)
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=f'{main.name}-check-', dir=root))
    run = PipelineRelease(main, refs, base, Path(data_dir), claude_home, deploy_integrate_profile(main),
                          root, folder, folder / 'copy')
    live = _ship_current_stamp(run.data_dir)
    named = {ref: git_command_ask(main, 'rev-parse', f'{ref}^{{commit}}') for ref in refs}
    around = pipeline_mark_around(main)
    res = {'ok': False, 'repo': main.name, 'default': default, 'head': base, 'steps': [], 'error': '',
           'consent': '', 'tree': ''}
    try:
        picked = _copy_pick(run)
        tree = _tree(run)
        former = pipeline_mark_read(run.data_dir, main.name)
        known = bool(tree and picked) and (
            former.get('tree'), former.get('base'), former.get('around')) == (tree, base, around)
        steps = [one for one in PIPELINE_RELEASE_STEPS
                 if one.branch == PIPELINE_INSTALLATION or (refs and not known)]
        if not picked:
            steps = [one for one in steps if one.branch == PIPELINE_LANDING]
        res['steps'] = pipeline_run(steps, run)
        if run.landed and _green(res) and git_command_ask(main, 'rev-parse', f'{run.landed}^{{tree}}') != tree:
            # The landing settled a conflict or a shared counter, so the state to install is its result.
            tree = _copy_move(run)
            again = pipeline_run([one for one in PIPELINE_RELEASE_STEPS
                                  if one.branch == PIPELINE_INSTALLATION], run)
            res['steps'] = [one for one in res['steps'] if one['step'] == PIPELINE_LANDING] + again
        res.update(ok=_green(res), tree=tree, consent=run.consent)
        res['error'] = '; '.join(f'{one["step"]}: {one["error"]}' for one in res['steps'] if one['error'])
        if res['ok']:
            pipeline_mark_write(run.data_dir, main.name, {
                'repo': main.name, 'tree': tree, 'base': base, 'refs': named, 'live': live, 'around': around})
        return res
    finally:
        git_command_run(main, 'worktree', 'remove', '--force', str(run.copy))
        shutil.rmtree(folder, ignore_errors=True)


def _green(res) -> bool:
    return bool(res['steps']) and all(one['result'] == 'ok' for one in res['steps'])


def _tree(run) -> str:
    return git_command_ask(run.copy, 'rev-parse', 'HEAD^{tree}')


def _copy_pick(run) -> bool:
    """A copy of the default branch with the commits of the branches; False when they do not lie flat."""
    rc, _out, bad = git_command_run(run.main, 'worktree', 'add', '-q', '--detach', str(run.copy), run.base)
    if rc:
        raise PipelineStop(f'no copy of the repository: {bad.strip()}')
    who = ('-c', 'user.name=check', '-c', 'user.email=check@localhost')
    for ref in run.refs:
        span = f'{run.base}..{ref}' if git_command_ask(run.main, 'rev-parse', '--verify', f'refs/heads/{ref}') \
            else f'{ref}~1..{ref}'
        for commit in git_command_ask(run.main, 'rev-list', '--reverse', '--no-merges', span).split():
            rc, _out, _bad = git_command_run(run.copy, *who, 'cherry-pick', '--allow-empty',
                                             '--keep-redundant-commits', commit)
            if rc:
                git_command_run(run.copy, 'cherry-pick', '--abort')
                return False
    return True


def _copy_move(run) -> str:
    git_command_run(run.copy, 'checkout', '-q', '--force', '--detach', run.landed)
    run.release, run.python, run.records, run.pinned = {}, '', [], ''
    return _tree(run)
