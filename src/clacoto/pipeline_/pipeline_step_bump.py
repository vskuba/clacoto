"""Step `bump`: the post-land patch bump, bump commit and local tag.

Search: bump version after land, no-bump tag declared, landed packages bump scope.
Documentation: pipeline
"""
import time
from pathlib import Path

from clacoto.deploy_.deploy_command import deploy_command_first_line, deploy_command_step_row
from clacoto.deploy_.deploy_meta import deploy_meta_project
from clacoto.deploy_.deploy_version import DEPLOY_VERSION_PACKAGES, deploy_version_release, deploy_version_tag_declared
from clacoto.project.project_setup import project_setup_python
from clacoto_tools.git_.git_command import git_command_run
from clacoto.pipeline_.pipeline import PipelineStop

_TOOLS_MEMBER_DIR = 'clacoto-tools'




def pipeline_step_bump(run) -> str:
    """Bump the declared versions after a landing, or skip when nothing landed.

    Search: bump step, post-land patch bump.
    """
    if not run.land:
        return ''
    try:
        _bump(run.res, run.main, run.profile, run.no_bump)
    except RuntimeError as err:
        run.stopped = True
        run.error = str(err)
        raise PipelineStop(str(err)) from err
    except Exception as err:  # noqa: BLE001 — a crash propagates, as before
        run.crash = err
        raise PipelineStop(str(err)) from err
    return ''


def _bump(res: dict, main: Path, profile: dict, no_bump: bool) -> None:
    """The post-land release: patch bump, bump commit, local tag — a row, not a check.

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
        deploy_command_step_row(res, 'bump', started, 'skip', 'the landing brought no commits')
        return
    identity = ({'name': profile.get('identity_name'), 'email': profile.get('identity_email')}
                if str(profile.get('identity_email') or '').strip() else None)
    if no_bump:
        got = deploy_version_tag_declared(main, identity=identity)
        if got['skipped']:
            deploy_command_step_row(res, 'bump', started, 'skip', got['error'])
        elif got['tags']:
            _bump_release_events(main, got)
            deploy_command_step_row(res, 'bump', started, 'ok',
                 f'--no-bump, tag {", ".join(got["tags"])}')
        elif got['error']:
            deploy_command_step_row(res, 'bump', started, 'fail', got['error'])
        else:
            deploy_command_step_row(res, 'bump', started, 'skip',
                 '--no-bump — every declared version already tagged')
        return
    got = deploy_version_release(main, identity=identity, python=project_setup_python(str(main)),
                                 packages=_landed_packages(main, res['ahead']))
    if got['skipped']:
        deploy_command_step_row(res, 'bump', started, 'skip', got['error'])
        return
    if not got['ok']:
        deploy_command_step_row(res, 'bump', started, 'fail', got['error'],
             reason='bump', error=deploy_command_first_line(got['error']))
        return
    if got['commit']:
        res['head'] = got['commit']
    _bump_release_events(main, got)
    tag = got['tag'] or ', '.join(f'{one["tag"]} (tag exists, not moved)'
                                  for one in got['releases'])
    deploy_command_step_row(res, 'bump', started, 'ok', f'{got["old"]} -> {got["new"]}, tag {tag}')

def _bump_release_events(main, got) -> None:
    """One `deploy.release` row per package of a finished bump or a `--no-bump` tag.

    Search: journal release event from bump, deploy release rows per package.

    A bumped release names `old`/`new` per package; a `--no-bump` tag names only the
    declared version, so from and to are the same. Result is `released` or `tagged`.
    The package label is the project name (the add-on's own name, `clacoto` or
    `clacoto-tools`), falling back to the internal `core`/`tools` label when the project
    file names none.
    """
    from clacoto.clacoto.clacoto_journal import clacoto_journal_append
    from clacoto.event_.event_core import event_core_note
    project, tools_project = deploy_meta_project(main, tools=True)
    names = {'core': str(project.get('name') or ''),
             'tools': str(tools_project.get('name') or '')}
    for one in got.get('releases') or []:
        if not isinstance(one, dict) or not one.get('package'):
            continue
        label = str(one['package'])
        package = names.get(label) or label
        now = time.time()
        fact = {
            'repo': Path(main).name, 'action': 'release', 'package': package,
            'version_from': str(one.get('old') or one.get('version') or ''),
            'version_to': str(one.get('new') or one.get('version') or ''),
            'result': 'tagged' if one.get('tagged') else 'released'}
        clacoto_journal_append('deploy.release', fact, cwd=str(main), ts=now)
        event_core_note('deploy.release', fact, cwd=str(main), t=now)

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
