"""Guard tests: every refusal of the release, through the public door, with what did not happen."""
import json
import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
import pytest
import clacoto.deploy_.deploy_ship as ds
import clacoto.pipeline_.pipeline_step_checker as dcheck
import clacoto.pipeline_.pipeline_step_manifest as dlist
import clacoto.pipeline_.pipeline_step_publish as dpublish
import clacoto.pipeline_.pipeline_step_restart as drestart
import clacoto.pipeline_.pipeline_step_rollback as drollback
import clacoto.pipeline_.pipeline_step_switch as dswitch
import clacoto.pipeline_.pipeline_switch as psw
import clacoto.pipeline_.pipeline_switch_time as switch_time
import clacoto.deploy_.deploy_service as dsvc
import clacoto.deploy_.deploy_service_apply as dapply
import clacoto.deploy_.deploy_service_live as dlive
import clacoto.deploy_.deploy_service_snapshot as dsnap
import clacoto.deploy_.deploy_ship_release as dl
import clacoto.deploy_.deploy_ship_pins as dp
import clacoto.deploy_.deploy_ship_audit as da
from clacoto.deploy_.deploy_ship_test_helpers import *  # noqa: F401,F403

def test_data_dir_mismatch_stops_before_any_landing(tmp_path, monkeypatch):
    """CLAUDE_PLUGIN_DATA naming a foreign folder stops the ship before integrate or release."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    claude = tmp_path / 'claude'
    core_folder = claude / 'plugins' / 'data' / 'clacoto-other-market'
    core_folder.mkdir(parents=True)
    _add_registry_entry(claude, 'clacoto@other-market', 'a' * 40, '0.1.0',
                        tmp_path / 'install')
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA',
                       str(claude / 'plugins' / 'data' / 'clacoto-clacoto'))
    before = _git(repo, 'rev-parse', 'master')

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    assert 'CLAUDE_PLUGIN_DATA names' in res['error']
    assert 'clacoto-other-market' in res['error']
    assert _git(repo, 'rev-parse', 'master') == before
    assert _git(remote, 'rev-parse', 'master') == before
    _no_release_steps(res)
    assert not (Path(res['data_dir']) / 'releases').exists()


def test_update_with_refs_returns_a_result_dict_and_changes_nothing(tmp_path):
    """--update with branches is a named refusal returning a result, not a bare bool."""
    repo, remote = _make_repo(tmp_path)
    before = _git(repo, 'rev-parse', 'master')

    res = _ship(repo, tmp_path, ['feature'], update=True)

    assert isinstance(res, dict), f'deploy_ship returned {type(res).__name__}'
    assert not res['ok']
    assert '--update takes no branches or commits' in res['error']
    assert _git(repo, 'rev-parse', 'master') == before
    assert _git(remote, 'rev-parse', 'master') == before
    _no_release_steps(res)


def test_deploy_lint_crash_stops_before_the_release(tmp_path, monkeypatch):
    """A deploy_lint exception becomes a failed deploy_lint row, not a traceback."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    before_remote = _git(remote, 'rev-parse', 'master')
    monkeypatch.setattr(ds, 'deploy_lint',
                        lambda *args, **kwargs: (_ for _ in ()).throw(
                            RuntimeError('lint boom')))

    res = _ship(repo, tmp_path, None, push=True, resume=True)

    assert not res['ok']
    row = _row(res, 'deploy_lint')
    assert row['result'] == 'failed'
    assert 'deploy_lint crashed: RuntimeError: lint boom' in row['detail']
    assert _git(remote, 'rev-parse', 'master') == before_remote
    _no_release_steps(res)


def test_machine_lint_before_crash_stops_before_the_release(tmp_path, monkeypatch):
    """A before machine-lint exception is named and no release list is prepared."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    before_remote = _git(remote, 'rev-parse', 'master')
    real_lint = ds.deploy_lint

    def lint(repo='', machine=False, data_dir='', claude_home=None, stage='',
             release_live=False):
        if machine and stage == 'before':
            raise RuntimeError('machine boom')
        return real_lint(repo=repo, machine=machine, data_dir=data_dir,
                         claude_home=claude_home, stage=stage,
                         release_live=release_live)

    monkeypatch.setattr(ds, 'deploy_lint', lint)

    res = _ship(repo, tmp_path, None, push=True, resume=True)

    assert not res['ok']
    row = _row(res, 'machine_lint')
    assert row['result'] == 'failed'
    assert 'machine_lint before crashed: RuntimeError: machine boom' in row['detail']
    assert _git(remote, 'rev-parse', 'master') == before_remote
    _no_release_steps(res)


def test_machine_lint_after_crash_is_named_and_release_stays_live(tmp_path, monkeypatch):
    """An after machine-lint crash is a note on a live release, not a rollback."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    real_lint = ds.deploy_lint

    def lint(repo='', machine=False, data_dir='', claude_home=None, stage='',
             release_live=False):
        if machine and stage == 'after':
            raise RuntimeError('after boom')
        return real_lint(repo=repo, machine=machine, data_dir=data_dir,
                         claude_home=claude_home, stage=stage,
                         release_live=release_live)

    monkeypatch.setattr(ds, 'deploy_lint', lint)

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert res['ok'], res['error']
    row = _row(res, 'machine_lint_after')
    assert row['result'] == 'failed'
    assert 'machine_lint after crashed: RuntimeError: after boom' in row['detail']
    latest = json.loads(sorted((Path(res['data_dir']) / 'releases').glob('*.json'))[-1]
                        .read_text(encoding='utf-8'))
    assert latest['result'] == 'live'


def test_ship_on_a_plain_directory_names_not_a_git_repository(tmp_path):
    """A non-git path fails in the target step before any step row is written."""
    plain = tmp_path / 'plain'
    plain.mkdir()

    res = _ship(plain, tmp_path)

    assert not res['ok']
    assert 'is not a git repository' in res['error']
    assert _row(res, 'ship')['result'] == 'failed'
    _no_release_steps(res)


def test_integrate_crash_is_a_failed_row_and_master_stays(tmp_path, monkeypatch):
    """An integrate exception is a failed integrate row; master and remote stay put."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    before = _git(repo, 'rev-parse', 'master')
    monkeypatch.setattr(ds, 'deploy_integrate',
                        lambda *args, **kwargs: (_ for _ in ()).throw(
                            RuntimeError('integrate boom')))

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    row = _row(res, 'integrate')
    assert row['result'] == 'failed' and 'integrate boom' in row['detail']
    assert _git(repo, 'rev-parse', 'master') == before
    assert _git(remote, 'rev-parse', 'master') == before
    _no_release_steps(res)


def test_no_remote_without_push_stops_after_land_with_resume_next(tmp_path):
    """No remote and no --push lands locally, then stops with the resume command."""
    repo, _remote = _make_repo(tmp_path, remote=False)
    _feature(repo)
    before_local = _git(repo, 'rev-parse', 'master')

    res = _ship(repo, tmp_path, ['feature'], push=False)

    assert res['ok'], res['error']
    assert _git(repo, 'rev-parse', 'master') != before_local
    row = _row(res, 'push')
    assert row['result'] == 'skipped' and row['reason'] == 'push_required'
    assert '--resume --push' in res['next']
    _no_release_steps(res)


def test_no_remote_with_push_is_a_failed_push(tmp_path):
    """No remote and --push fails the push row; no release is prepared."""
    repo, _remote = _make_repo(tmp_path, remote=False)
    _feature(repo)

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    row = _row(res, 'push')
    assert row['result'] == 'failed' and row['reason'] == 'no_remote'
    assert 'no remote configured' in row['detail']
    _no_release_steps(res)


def test_remote_ahead_but_not_fetched_fails_the_fetch(tmp_path, monkeypatch):
    """A remote sha absent locally fetches first; a red fetch stops before the check."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    landed = _ship(repo, tmp_path, ['feature'])
    assert landed['ok'], landed['error']
    other = tmp_path / 'other'
    subprocess.run(['git', 'clone', '-q', str(remote), str(other)], check=True)
    _commit(other, 'other.txt', 'lines\n', 'remote moved', identity=_IDENTITY)
    _git(other, 'push', '-q', 'origin', 'master')
    moved = _git(remote, 'rev-parse', 'master')
    real_run = ds.deploy_command_run

    def run(argv, **kwargs):
        if len(argv) > 3 and argv[3] == 'fetch':
            return {'rc': 1, 'out': 'fetch broke', 'timeout': False}
        return real_run(argv, **kwargs)

    monkeypatch.setattr(ds, 'deploy_command_run', run)

    res = _ship(repo, tmp_path, None, push=True, resume=True)

    assert not res['ok']
    row = _row(res, 'push')
    assert row['result'] == 'failed' and row['reason'] == 'push_fetch_failed'
    assert 'fetch broke' in row['detail']
    assert _git(remote, 'rev-parse', 'master') == moved
    _no_release_steps(res)


def test_git_push_rc_is_a_failed_push(tmp_path, monkeypatch):
    """A red git push keeps the remote at the old sha and prepares no release."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    landed = _ship(repo, tmp_path, ['feature'])
    assert landed['ok'], landed['error']
    before_remote = _git(remote, 'rev-parse', 'master')
    real_run = ds.deploy_command_run

    def run(argv, **kwargs):
        if len(argv) > 3 and argv[3] == 'push':
            return {'rc': 3, 'out': 'push broke', 'timeout': False}
        return real_run(argv, **kwargs)

    monkeypatch.setattr(ds, 'deploy_command_run', run)

    res = _ship(repo, tmp_path, None, push=True, resume=True)

    assert not res['ok']
    row = _row(res, 'push')
    assert row['result'] == 'failed' and row['reason'] == 'push_failed'
    assert 'push broke' in row['detail']
    assert _git(remote, 'rev-parse', 'master') == before_remote
    _no_release_steps(res)


def test_push_verify_error_names_the_push(tmp_path, monkeypatch):
    """A remote read failing after the push names the verification, not the push."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    landed = _ship(repo, tmp_path, ['feature'])
    assert landed['ok'], landed['error']
    real_state = ds.deploy_remote_state
    calls = []

    def state(main, default, log=None):
        calls.append(default)
        if len(calls) == 2:
            return 'origin', '', '', 'verify broke'
        return real_state(main, default, log=log)

    monkeypatch.setattr(ds, 'deploy_remote_state', state)

    res = _ship(repo, tmp_path, None, push=True, resume=True)

    assert not res['ok']
    row = _row(res, 'push')
    assert row['result'] == 'failed' and row['reason'] == 'push_verify_failed'
    assert 'verify broke' in row['detail']
    assert _git(remote, 'rev-parse', 'master') == res['head']
    _no_release_steps(res)


def test_push_sha_mismatch_names_both_shas(tmp_path, monkeypatch):
    """A remote sha different from the local head after the push stops the release."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    landed = _ship(repo, tmp_path, ['feature'])
    assert landed['ok'], landed['error']
    before_remote = _git(remote, 'rev-parse', 'master')
    real_state = ds.deploy_remote_state
    calls = []

    def state(main, default, log=None):
        calls.append(default)
        if len(calls) == 2:
            return 'origin', '', before_remote, ''
        return real_state(main, default, log=log)

    monkeypatch.setattr(ds, 'deploy_remote_state', state)

    res = _ship(repo, tmp_path, None, push=True, resume=True)

    assert not res['ok']
    row = _row(res, 'push')
    assert row['result'] == 'failed' and row['reason'] == 'push_sha_mismatch'
    assert before_remote[:12] in row['detail'] and res['head'][:12] in row['detail']
    _no_release_steps(res)


def test_identity_check_show_rc_refuses_the_push(tmp_path, monkeypatch):
    """A red git show in the identity check refuses instead of skipping the commit."""
    repo, remote = _make_repo(tmp_path, profile={
        'identity_email': 'author@example.com', 'identity_name': 'Test Author'})
    _commit(repo, 'ahead.txt', 'ahead\n', 'ahead commit')
    before_remote = _git(remote, 'rev-parse', 'master')
    real_run = ds.git_command_run

    def run(repo_arg, *args, **kwargs):
        if args and args[0] == 'show':
            return 1, '', 'show broke'
        return real_run(repo_arg, *args, **kwargs)

    monkeypatch.setattr(ds, 'git_command_run', run)

    res = _ship(repo, tmp_path, None, push=True, resume=True)

    assert not res['ok']
    row = _row(res, 'push')
    assert row['result'] == 'failed' and row['reason'] == 'push_gate_failed'
    assert 'cannot read commit' in row['detail'] and 'show broke' in row['detail']
    assert _git(remote, 'rev-parse', 'master') == before_remote
    _no_release_steps(res)


def test_privacy_precheck_crash_refuses_the_push(tmp_path, monkeypatch):
    """A precheck that cannot run refuses the push; the remote stays old."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    landed = _ship(repo, tmp_path, ['feature'])
    assert landed['ok'], landed['error']
    before_remote = _git(remote, 'rev-parse', 'master')
    monkeypatch.setattr(ds, 'deploy_precheck',
                        lambda main, only=(): (_ for _ in ()).throw(
                            RuntimeError('precheck boom')))

    res = _ship(repo, tmp_path, None, push=True, resume=True)

    assert not res['ok']
    row = _row(res, 'push')
    assert row['result'] == 'failed' and row['reason'] == 'push_gate_failed'
    assert 'privacy precheck failed to run: precheck boom' in row['detail']
    assert _git(remote, 'rev-parse', 'master') == before_remote
    _no_release_steps(res)


def test_update_without_repo_or_registry_is_release_empty(tmp_path):
    """No repository and no installed rows: release_list fails, no current appears."""
    data = tmp_path / 'fresh-data'
    claude = tmp_path / 'fresh-claude'
    claude.mkdir()

    res = ds.deploy_ship('', update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude, data_dir=str(data))

    assert not res['ok']
    row = _row(res, 'release_list')
    assert row['result'] == 'failed' and row['reason'] == 'release_empty'
    assert 'no packages in the release list' in row['detail']
    _no_current(data)
    assert not (data / 'releases').exists()


def test_dry_run_without_repo_or_registry_is_release_empty(tmp_path):
    """A dry run of an empty release fails the same way and writes nothing."""
    data = tmp_path / 'fresh-data'
    claude = tmp_path / 'fresh-claude'
    claude.mkdir()

    res = ds.deploy_ship('', update=True, dry_run=True, worktree_root=tmp_path / 'base',
                         claude_home=claude, data_dir=str(data))

    assert not res['ok']
    assert _row(res, 'release_list')['reason'] == 'release_empty'
    assert not data.exists()


def test_registry_without_plugins_table_stops_the_release(tmp_path):
    """A registry whose plugins value is not a table names the registry."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    path = claude / 'plugins' / 'installed_plugins.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'plugins': []}), encoding='utf-8')

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert 'has no plugins table' in res['error']
    _no_current(Path(res['data_dir']))


def test_registry_not_json_stops_the_release(tmp_path, monkeypatch):
    """A registry that is not JSON names the registry and switches nothing."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    path = claude / 'plugins' / 'installed_plugins.json'
    path.parent.mkdir(parents=True)
    path.write_text('not json', encoding='utf-8')
    real_lint = ds.deploy_lint

    def lint(repo='', machine=False, data_dir='', claude_home=None, stage='',
             release_live=False):
        if machine:
            return {'ok': True, 'rules': []}
        return real_lint(repo=repo, machine=machine, data_dir=data_dir,
                         claude_home=claude_home, stage=stage,
                         release_live=release_live)

    monkeypatch.setattr(ds, 'deploy_lint', lint)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert 'cannot read the installed plugin registry' in res['error']
    _no_current(Path(res['data_dir']))


def test_registry_file_lookup_failure_stops_the_release(tmp_path, monkeypatch):
    """When the registry file cannot be found by name, the release says so."""
    repo, _remote = _make_repo(tmp_path)
    monkeypatch.setattr(dl, 'deploy_plugin_registry_file',
                        lambda home: (_ for _ in ()).throw(
                            RuntimeError('registry search boom')))

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert 'cannot find the installed plugin registry: registry search boom' in res['error']
    _no_current(Path(res['data_dir']))


def test_dry_run_range_exclusion_stops_before_build(tmp_path):
    """A dry run with a dependency floor outside the list fails build, writing nothing."""
    repo, _remote = _make_repo(tmp_path)
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "ext"\nversion = "0.1.0"\n'
        'dependencies = ["clacoto>=9.0.0"]\n', encoding='utf-8')
    _commit(repo, 'pyproject.toml', (repo / 'pyproject.toml').read_text(encoding='utf-8'),
            'extension floor')
    claude = tmp_path / 'claude'
    _registry(claude, 'clacoto@clacoto', 'a' * 40, '0.1.0')

    res = _ship(repo, tmp_path, update=True, dry_run=True)

    assert not res['ok']
    row = _row(res, 'build')
    assert row['result'] == 'failed' and row['reason'] == 'range_excluded'
    assert 'range excludes' in row['detail']
    assert not Path(res['data_dir']).exists() or not (Path(res['data_dir']) / 'releases').exists()


def test_release_lock_acquire_crash_is_a_release_row(tmp_path, monkeypatch):
    """A lock acquire that raises becomes a release row, not a traceback."""
    repo, _remote = _make_repo(tmp_path)
    monkeypatch.setattr(psw, '_ship_release_lock_acquire',
                        lambda *args, **kwargs: (_ for _ in ()).throw(
                            RuntimeError('lock boom')))

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert _row(res, 'release')['result'] == 'failed'
    assert 'lock boom' in res['error']
    _no_current(Path(res['data_dir']))


def test_builder_returning_a_string_is_a_build_failure(tmp_path, monkeypatch):
    """A builder that returns no dict names the type it returned."""
    repo, _remote = _make_repo(tmp_path)
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_build',
                        lambda *args, **kwargs: 'not-a-dict')

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'build')
    assert row['result'] == 'failed' and row['reason'] == 'build_failed'
    assert 'builder returned str' in row['detail']
    _no_current(Path(res['data_dir']))


def test_builder_raising_is_a_build_failure(tmp_path, monkeypatch):
    """A builder exception is a build row; the previous current stays."""
    repo, _remote = _make_repo(tmp_path)
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_build',
                        lambda *args, **kwargs: (_ for _ in ()).throw(
                            RuntimeError('builder boom')))

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert _row(res, 'build')['result'] == 'failed'
    assert 'builder boom' in _row(res, 'build')['detail']
    _no_current(Path(res['data_dir']))


def test_probe_red_fails_check_before_any_switch(tmp_path):
    """A red environment probe fails check; no generation link appears."""
    repo, _remote = _make_repo(tmp_path)
    _FAKE_RELEASE_FLAGS['probe_red'] = True

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert _row(res, 'check')['result'] == 'failed'
    assert 'check before switch failed' in _row(res, 'check')['detail']
    _no_current(Path(res['data_dir']))


def test_switch_lock_replaced_stops_before_the_link_moves(tmp_path, monkeypatch):
    """A lock another release took stops the switch; current stays absent."""
    repo, _remote = _make_repo(tmp_path)
    monkeypatch.setattr(dswitch, '_ship_release_lock_still',
                        lambda handle, path: 'lock was replaced')

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'switch')
    assert row['result'] == 'failed' and row['reason'] == 'lock_replaced'
    assert 'lock was replaced' in row['detail']
    _no_current(Path(res['data_dir']))
    payload = json.loads(_release_path(res).read_text(encoding='utf-8'))
    assert payload['result'] == 'failed' and 'lock was replaced' in payload['reason']


def test_first_release_with_red_live_check_has_no_previous_to_roll_back(tmp_path):
    """A red live check on the first release names that there is no previous release."""
    repo, _remote = _make_repo(tmp_path)
    _FAKE_RELEASE_FLAGS['live_red'] = True

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert _row(res, 'live_check')['result'] == 'failed'
    row = _row(res, 'rollback')
    assert row['result'] == 'failed' and row['reason'] == 'rollback_unavailable'
    assert 'rollback impossible: there is no previous release' in row['detail']
    payload = json.loads((Path(res['data_dir']) / 'releases' /
                          f"{res['release']['stamp']}.json").read_text(encoding='utf-8'))
    assert payload['result'] == 'failed'


def test_rollback_switch_failure_names_the_previous(tmp_path, monkeypatch):
    """A red rollback switch keeps the new link and names the previous stamp."""
    repo, _remote = _make_repo(tmp_path)
    first = _ship(repo, tmp_path, update=True)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = ds._ship_current_stamp(data)
    path = repo / 'pyproject.toml'
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', path.read_text(encoding='utf-8'), 'second version')
    _git(repo, 'push', '-q', 'origin', 'master')
    real_switch = dl.claude_plugin_venv_release_switch
    calls = []

    def switch(data_dir, stamp):
        calls.append(stamp)
        if len(calls) == 2:
            return {'ok': False, 'error': 'rollback broke'}
        return real_switch(data_dir, stamp)

    monkeypatch.setattr(dl, 'claude_plugin_venv_release_switch', switch)
    _FAKE_RELEASE_FLAGS['live_red'] = True

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert len(calls) == 2
    row = _row(res, 'rollback')
    assert row['result'] == 'failed' and row['reason'] == 'rollback_failed'
    assert f'rollback switch to {old_stamp} failed: rollback broke' in row['detail']
    assert ds._ship_current_stamp(data) == res['release']['stamp']
    payload = json.loads(_release_path(res).read_text(encoding='utf-8'))
    assert payload['result'] == 'failed' and 'rollback broke' in payload['reason']


def test_second_run_resets_a_failed_attempts_services(tmp_path):
    """A failed attempt's stored services do not survive into a build-failed re-run."""
    repo, _remote = _make_repo(tmp_path)
    _FAKE_RELEASE_FLAGS['switch_fail'] = True
    first = _ship(repo, tmp_path, update=True)
    assert not first['ok']
    assert _row(first, 'switch')['result'] == 'failed'
    assert 'fake switch red' in _row(first, 'switch')['detail']
    data = Path(first['data_dir'])
    payload = json.loads((data / 'releases' /
                          f"{first['release']['stamp']}.json").read_text(encoding='utf-8'))
    assert payload['result'] == 'failed' and 'services' in payload
    _FAKE_RELEASE_FLAGS['switch_fail'] = False
    _FAKE_RELEASE_FLAGS['build_fail'] = True

    second = _ship(repo, tmp_path, update=True)

    assert not second['ok']
    assert _row(second, 'build')['result'] == 'failed'
    payload = json.loads((data / 'releases' /
                          f"{second['release']['stamp']}.json").read_text(encoding='utf-8'))
    assert payload['result'] == 'failed'
    assert 'services' not in payload
    assert 'previous' not in payload


def test_check_detail_names_python_and_services(tmp_path, monkeypatch):
    """The check row detail names the interpreter and the services it proved."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('new', command='new-serve',
                                                          may_restart=True)])

    res = _ship(repo, tmp_path, update=True)

    assert res['ok'], res['error']
    detail = _row(res, 'check')['detail']
    assert 'python ' in detail
    assert 'services: new' in detail
    live_detail = _row(res, 'live_check')['detail']
    assert 'python ' in live_detail and 'services: new' in live_detail


def test_service_discover_rc_is_a_check_failure(tmp_path, monkeypatch):
    """A red discovery run fails check before any switch."""
    repo, _remote = _make_repo(tmp_path)
    _discover_run(monkeypatch, {'rc': 1, 'out': 'discover broke', 'timeout': False})

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert _row(res, 'check')['result'] == 'failed'
    assert 'service record discovery failed: discover broke' in _row(res, 'check')['detail']
    _no_current(Path(res['data_dir']))


def test_service_discover_timeout_is_a_check_failure(tmp_path, monkeypatch):
    """A discovery timeout fails check with its own words."""
    repo, _remote = _make_repo(tmp_path)
    _discover_run(monkeypatch, {'rc': 0, 'out': '', 'timeout': True})

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert 'service record discovery timed out' in _row(res, 'check')['detail']
    _no_current(Path(res['data_dir']))


def test_service_discover_no_json_is_a_check_failure(tmp_path, monkeypatch):
    """A discovery run with no JSON answer fails check."""
    repo, _remote = _make_repo(tmp_path)
    _discover_run(monkeypatch, {'rc': 0, 'out': 'not json', 'timeout': False})

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert 'service record discovery returned no JSON' in _row(res, 'check')['detail']
    _no_current(Path(res['data_dir']))


def test_service_discover_errors_are_a_check_failure(tmp_path, monkeypatch):
    """Discovery errors from packages fail check, naming package and reason."""
    repo, _remote = _make_repo(tmp_path)
    _discover_run(monkeypatch, {
        'rc': 0,
        'out': json.dumps({'records': [], 'errors': [{'package': 'ext', 'reason': 'bad record'}]}),
        'timeout': False})

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert 'service records cannot be read: ext: bad record' in _row(res, 'check')['detail']
    _no_current(Path(res['data_dir']))
    payload = json.loads(_release_path(res).read_text(encoding='utf-8'))
    assert payload['result'] == 'failed'
    assert 'service records cannot be read' in payload['reason']


def test_live_check_pid_change_rolls_back_with_no_previous(tmp_path, monkeypatch):
    """A service whose MainPID changes between live reads fails live_check and rollback."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('new', command='new-serve',
                                                          may_restart=True)])
    real_show = dsnap._ship_unit_show
    real_apply = dapply._ship_service_apply
    state = {'armed': False, 'live_calls': 0}

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if state['armed'] and unit == 'new.service':
            state['live_calls'] += 1
            if state['live_calls'] >= 2:
                return {**fields, 'MainPID': '9999', 'ActiveState': 'active'}, ''
        return fields, error

    def apply(*args, **kwargs):
        result = real_apply(*args, **kwargs)
        state['armed'] = True
        state['live_calls'] = 0
        return result

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)
    monkeypatch.setattr(dapply, '_ship_service_apply', apply)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert _row(res, 'live_check')['result'] == 'failed'
    assert 'main PID changed between reads' in _row(res, 'live_check')['detail']
    assert _row(res, 'rollback')['reason'] == 'rollback_unavailable'
    assert 'no previous release' in _row(res, 'rollback')['detail']


def test_publish_timeout_is_a_publish_failure(tmp_path, monkeypatch):
    """A timed-out plugin update fails publish; the release stays checked, not live."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    _feature(repo)
    _registry(tmp_path / 'claude', 'demo@demo', '0' * 40, '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    real_run = dpublish.deploy_command_run

    def run(argv, **kwargs):
        if len(argv) > 2 and argv[1:3] == ['plugin', 'update']:
            return {'rc': None, 'out': 'slow', 'timeout': True}
        return real_run(argv, **kwargs)

    monkeypatch.setattr(dpublish, 'deploy_command_run', run)

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    assert _row(res, 'switch')['result'] == 'ok'
    row = _row(res, 'publish')
    assert row['result'] == 'failed' and row['reason'] == 'publish_timeout'
    assert 'slow' in row['detail']
    assert res['release']['result'] == 'checked'
    assert ds._ship_current_stamp(Path(res['data_dir'])) == res['release']['stamp']


def test_publish_stale_commit_after_update_is_named(tmp_path, monkeypatch):
    """When the installed commit after update is not the head, publish names both."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    _feature(repo)
    _registry(tmp_path / 'claude', 'demo@demo', '0' * 40, '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    real_info = dpublish.deploy_plugin_installed_info
    calls = []

    def info(main, claude_home=None):
        got = real_info(main, claude_home)
        calls.append(got)
        if len(calls) == 2:
            return {**got, 'installed': True, 'commit': 'a' * 40, 'version': '0.9.0'}
        return got

    monkeypatch.setattr(dpublish, 'deploy_plugin_installed_info', info)

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    row = _row(res, 'publish')
    assert row['result'] == 'failed' and row['reason'] == 'plugin_stale'
    assert f'installed commit {("a" * 12)} != local default {res["head"][:12]}' in row['detail']
    assert res['release']['result'] == 'checked'


def test_publish_entry_without_commit_or_version_is_named(tmp_path, monkeypatch):
    """An installed entry with neither commit nor version fails publish verification."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    _feature(repo)
    _registry(tmp_path / 'claude', 'demo@demo', '0' * 40, '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    real_info = dpublish.deploy_plugin_installed_info
    calls = []

    def info(main, claude_home=None):
        got = real_info(main, claude_home)
        calls.append(got)
        if len(calls) == 2:
            return {**got, 'installed': True, 'commit': '', 'version': ''}
        return got

    monkeypatch.setattr(dpublish, 'deploy_plugin_installed_info', info)

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    row = _row(res, 'publish')
    assert row['result'] == 'failed' and row['reason'] == 'plugin_verify_failed'
    assert 'neither a commit nor a version' in row['detail']
    assert res['release']['result'] == 'checked'


def test_pins_on_a_plain_directory_names_not_a_git_repository(tmp_path):
    """deploy_ship_pins on a plain directory fails with the same target words."""
    plain = tmp_path / 'plain'
    plain.mkdir()

    got = dp.deploy_ship_pins(plain, worktree_root=tmp_path / 'base')

    assert not got['ok']
    assert 'is not a git repository' in got['error']
    assert got['rows'] == []


def test_pins_worktree_on_the_wrong_branch_is_named(tmp_path, monkeypatch):
    """A pre-made pins worktree on master is refused, not switched in place."""
    base, _remote = _make_repo(tmp_path, name='base')
    old = _git(base, 'rev-parse', 'master')
    _git(base, 'remote', 'add', 'github', 'https://github.com/example/base')
    _feature(base)
    consumer, _consumer_remote = _make_consumer(tmp_path, name='consumer', old=old)
    consumer_old = _git(consumer, 'rev-parse', 'master')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setattr(dp, 'deploy_dependent_roots', lambda: [consumer])
    worktree = tmp_path / 'pins-base-scratch' / 'consumer-ship-pins'
    _git(consumer, 'worktree', 'add', '-q', '--detach', str(worktree), 'master')

    res = ds.deploy_ship(base, ['feature'], push=True, pins=True,
                         worktree_root=tmp_path / 'pins-base-scratch',
                         claude_home=tmp_path / 'claude')

    assert not res['ok']
    row = _row(res, 'pins')
    assert row['result'] == 'failed' and row['reason'] == 'pins_failed'
    assert "is on '', not" in row['detail']
    assert f"ship-pins-{res['head'][:12]}" in row['detail']
    assert _git(consumer, 'rev-parse', 'master') == consumer_old


def test_pins_worktree_path_that_is_not_a_worktree_is_named(tmp_path, monkeypatch):
    """A plain folder at the pins worktree path is refused, not treated as a worktree."""
    base, _remote = _make_repo(tmp_path, name='base')
    old = _git(base, 'rev-parse', 'master')
    _git(base, 'remote', 'add', 'github', 'https://github.com/example/base')
    _feature(base)
    consumer, _consumer_remote = _make_consumer(tmp_path, name='consumer', old=old)
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setattr(dp, 'deploy_dependent_roots', lambda: [consumer])
    worktree = tmp_path / 'pins-base-scratch' / 'consumer-ship-pins'
    worktree.mkdir(parents=True)

    res = ds.deploy_ship(base, ['feature'], push=True, pins=True,
                         worktree_root=tmp_path / 'pins-base-scratch',
                         claude_home=tmp_path / 'claude')

    assert not res['ok']
    row = _row(res, 'pins')
    assert row['result'] == 'failed'
    assert 'is not a worktree of' in row['detail']


def test_pins_lock_regenerate_error_fails_the_consumer(tmp_path, monkeypatch):
    """A red uv lock/export fails the pins row and leaves the worktree for resume."""
    base, _remote = _make_repo(tmp_path, name='base')
    old = _git(base, 'rev-parse', 'master')
    _git(base, 'remote', 'add', 'github', 'https://github.com/example/base')
    _feature(base)
    consumer, _consumer_remote = _make_consumer(tmp_path, name='consumer', old=old)
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setattr(dp, 'deploy_dependent_roots', lambda: [consumer])
    monkeypatch.setattr(dp, 'deploy_lock_regenerate',
                        lambda worktree: {'commands': [], 'error': 'lock boom'})

    res = ds.deploy_ship(base, ['feature'], push=True, pins=True,
                         worktree_root=tmp_path / 'pins-base-scratch',
                         claude_home=tmp_path / 'claude')

    assert not res['ok']
    row = _row(res, 'pins')
    assert row['result'] == 'failed'
    assert 'uv lock/export failed: lock boom' in row['detail']
    assert (tmp_path / 'pins-base-scratch' / 'consumer-ship-pins').is_dir()


def test_status_on_a_plain_directory_is_not_ok(tmp_path):
    """--status on a plain directory reports not a git repository."""
    plain = tmp_path / 'plain'
    plain.mkdir()

    got = ds.deploy_ship_status(plain, claude_home=tmp_path / 'claude')

    assert not got['ok']
    assert 'is not a git repository' in got['error']
    assert 'FAILED:' in ds.deploy_ship_format(got)


def test_status_for_a_non_plugin_repo_with_no_services(tmp_path, monkeypatch):
    """A non-plugin repo reports not a plugin, no services and no pins, read-only."""
    monkeypatch.setattr(da, 'systemd_service_record_discover',
                        lambda: {'records': [], 'errors': []})   # not the services installed here
    repo, _remote = _make_repo(tmp_path, plugin=False)
    before = _git(repo, 'rev-parse', 'master')

    got = ds.deploy_ship_status(repo, claude_home=tmp_path / 'claude')

    assert got['ok'], got['error']
    assert got['installed'] == {'plugin': False, 'current': True,
                                'detail': 'not a plugin repo'}
    assert got['running']['units'] == []
    assert got['pinned'] == []
    text = ds.deploy_ship_format(got)
    assert 'installed: not a plugin repo' in text
    assert 'running: no services declared' in text
    assert 'pinned: no consumer repo pins this repo' in text
    assert _git(repo, 'rev-parse', 'master') == before


def test_status_service_record_discover_exception_is_reported(tmp_path, monkeypatch):
    """A service-record discovery exception is reported, not raised."""
    repo, _remote = _make_repo(tmp_path)
    monkeypatch.setattr(da, 'systemd_service_record_discover',
                        lambda: (_ for _ in ()).throw(RuntimeError('discover boom')))

    got = ds.deploy_ship_status(repo, claude_home=tmp_path / 'claude')

    assert got['ok'], got['error']
    assert 'RuntimeError: discover boom' in got['running']['error']


def test_status_service_record_discover_not_a_table_is_reported(tmp_path, monkeypatch):
    """A discovery answer that is not a table is reported."""
    repo, _remote = _make_repo(tmp_path)
    monkeypatch.setattr(da, 'systemd_service_record_discover', lambda: [])

    got = ds.deploy_ship_status(repo, claude_home=tmp_path / 'claude')

    assert got['ok'], got['error']
    assert 'service record discovery returned no table' in got['running']['error']


def test_status_service_record_errors_are_reported(tmp_path, monkeypatch):
    """Discovery errors are reported with package and reason."""
    repo, _remote = _make_repo(tmp_path)
    monkeypatch.setattr(da, 'systemd_service_record_discover',
                        lambda: {'records': [], 'errors': [
                            {'package': 'ext', 'reason': 'bad record'}]})

    got = ds.deploy_ship_status(repo, claude_home=tmp_path / 'claude')

    assert got['ok'], got['error']
    assert 'service records cannot be read: ext: bad record' in got['running']['error']


def test_publish_not_installed_after_update_is_named(tmp_path, monkeypatch):
    """When the entry vanishes after the update, publish says it was not installed."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    _feature(repo)
    _registry(tmp_path / 'claude', 'demo@demo', '0' * 40, '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    real_info = dpublish.deploy_plugin_installed_info
    calls = []

    def info(main, claude_home=None):
        got = real_info(main, claude_home)
        calls.append(got)
        if len(calls) == 2:
            return {**got, 'installed': False, 'commit': '', 'version': ''}
        return got

    monkeypatch.setattr(dpublish, 'deploy_plugin_installed_info', info)

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    row = _row(res, 'publish')
    assert row['result'] == 'failed' and row['reason'] == 'plugin_verify_failed'
    assert 'is not installed after the update' in row['detail']
    assert res['release']['result'] == 'checked'


def test_publish_version_stale_after_update_is_named(tmp_path, monkeypatch):
    """An installed version different from the manifest fails publish."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    _feature(repo)
    _registry(tmp_path / 'claude', 'demo@demo', '0' * 40, '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    real_info = dpublish.deploy_plugin_installed_info
    calls = []

    def info(main, claude_home=None):
        got = real_info(main, claude_home)
        calls.append(got)
        if len(calls) == 2:
            return {**got, 'installed': True, 'commit': '', 'version': '9.9.9'}
        return got

    monkeypatch.setattr(dpublish, 'deploy_plugin_installed_info', info)

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    row = _row(res, 'publish')
    assert row['result'] == 'failed' and row['reason'] == 'plugin_stale'
    assert 'installed version 9.9.9 != manifest' in row['detail']
    assert res['release']['result'] == 'checked'


def test_dry_run_without_refs_refuses_before_printing_integrate(tmp_path):
    """A dry run with no branch or commit refuses with no_refs and prints no integrate command."""
    repo, _remote = _make_repo(tmp_path)

    res = _ship(repo, tmp_path, dry_run=True)

    assert not res['ok']
    row = _row(res, 'integrate')
    assert row['result'] == 'failed' and row['reason'] == 'no_refs'
    assert 'name at least one branch or commit' in res['error']
    assert not any('deploy_integrate' in command for command in res['commands'])


def test_push_without_local_tags_does_not_read_remote_tags(tmp_path, monkeypatch):
    """A repo without release tags never asks the remote for its tags."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    _commit(repo, 'ahead.txt', 'ahead\n', 'ahead of remote')
    _fake_bins(tmp_path, monkeypatch)

    def forbidden(*args, **kwargs):
        raise AssertionError('remote tags read with no local release tags')

    monkeypatch.setattr(ds, '_ship_remote_tag_targets', forbidden)

    res = _ship(repo, tmp_path, ['feature'], push=True, dry_run=True)

    assert res['ok'], res['error']
    row = _row(res, 'push')
    assert row['result'] == 'skipped' and row['reason'] == 'dry-run'
    assert any('git -C' in command and 'push' in command for command in res['commands'])


def test_a_broken_remote_refuses_the_push_before_fetching(tmp_path, monkeypatch):
    """A remote that cannot answer ls-remote fails push as remote_unreadable."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    _git(repo, 'remote', 'set-url', 'origin', str(tmp_path / 'gone'))
    before = _git(remote, 'rev-parse', 'master')

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    row = _row(res, 'push')
    assert row['result'] == 'failed' and row['reason'] == 'remote_unreadable'
    assert 'cannot read the remote' in row['detail']
    assert _git(remote, 'rev-parse', 'master') == before


def test_tag_ls_remote_failure_stops_the_push(tmp_path, monkeypatch):
    """A failed tag read fails push as tag_check_failed and pushes nothing."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    landed = _ship(repo, tmp_path, ['feature'])
    assert landed['ok'], landed['error']
    before = _git(remote, 'rev-parse', 'master')
    real_run = ds.deploy_command_run

    def run(argv, **kwargs):
        if 'ls-remote' in argv and '--tags' in argv:
            return {'rc': 1, 'timeout': False, 'out': 'tags broke'}
        return real_run(argv, **kwargs)

    monkeypatch.setattr(ds, 'deploy_command_run', run)

    res = _ship(repo, tmp_path, None, push=True, resume=True)

    assert not res['ok']
    row = _row(res, 'push')
    assert row['result'] == 'failed' and row['reason'] == 'tag_check_failed'
    assert 'cannot read remote tags' in row['detail']
    assert _git(remote, 'rev-parse', 'master') == before
    _no_release_steps(res)


def test_push_needs_a_remote_name_and_url(tmp_path, monkeypatch):
    """A remote state with an empty URL refuses with no_remote before any push."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    before = _git(remote, 'rev-parse', 'master')
    monkeypatch.setattr(ds, 'deploy_remote_state',
                        lambda *args, **kwargs: ('origin', '', '', ''))
    monkeypatch.setattr(ds, 'deploy_remote_url',
                        lambda *args, **kwargs: '')

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    row = _row(res, 'push')
    assert row['result'] == 'failed' and row['reason'] == 'no_remote'
    assert 'no remote configured' in row['detail']
    assert _git(remote, 'rev-parse', 'master') == before
    _no_release_steps(res)


def test_pins_commit_failure_keeps_the_consumer_row(tmp_path, monkeypatch):
    """A failed pins commit is a consumer row error, keeping the other rows."""
    base, _remote = _make_repo(tmp_path, name='base')
    old = _git(base, 'rev-parse', 'master')
    _git(base, 'remote', 'add', 'github', 'https://github.com/example/base')
    _feature(base)
    consumer, _consumer_remote = _make_consumer(tmp_path, name='consumer', old=old)
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setattr(dp, 'deploy_dependent_roots', lambda: [consumer])
    real_run = dp.deploy_command_run

    def run(argv, **kwargs):
        if list(argv[:2]) == ['git', '-C'] and 'commit' in argv:
            return {'rc': 1, 'timeout': False, 'out': 'commit broke'}
        return real_run(argv, **kwargs)

    monkeypatch.setattr(dp, 'deploy_command_run', run)

    res = ds.deploy_ship(base, ['feature'], push=True, pins=True,
                         worktree_root=tmp_path / 'pins-base-scratch',
                         claude_home=tmp_path / 'claude')

    assert not res['ok']
    assert res['pins'], 'the failed consumer row vanished'
    assert 'git commit failed (rc 1)' in res['pins'][0]['error']
    assert _row(res, 'pins')['result'] == 'failed'


def test_pins_wrong_branch_failure_keeps_the_consumer_row(tmp_path, monkeypatch):
    """A consumer worktree on master is a row error with the branch named."""
    base, _remote = _make_repo(tmp_path, name='base')
    old = _git(base, 'rev-parse', 'master')
    _git(base, 'remote', 'add', 'github', 'https://github.com/example/base')
    _feature(base)
    consumer, _consumer_remote = _make_consumer(tmp_path, name='consumer', old=old)
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setattr(dp, 'deploy_dependent_roots', lambda: [consumer])
    worktree = tmp_path / 'pins-base-scratch' / 'consumer-ship-pins'
    _git(consumer, 'worktree', 'add', '-q', '--detach', str(worktree), 'master')

    res = ds.deploy_ship(base, ['feature'], push=True, pins=True,
                         worktree_root=tmp_path / 'pins-base-scratch',
                         claude_home=tmp_path / 'claude')

    assert not res['ok']
    assert res['pins'], 'the failed consumer row vanished'
    assert "is on '', not" in res['pins'][0]['error']
    assert _row(res, 'pins')['result'] == 'failed'


def test_empty_release_refuses_before_reading_a_bad_list_for_its_stamp(tmp_path, monkeypatch):
    """An empty plan reports release_empty even when its would-be list is unreadable."""
    data = tmp_path / 'fresh-data'
    claude = tmp_path / 'fresh-claude'
    claude.mkdir()
    _allow_machine_lint(monkeypatch)
    stamp = dl._ship_release_stamp([], {}, '')
    bad = data / 'releases' / f'{stamp}.json'
    bad.parent.mkdir(parents=True)
    bad.write_text('not json', encoding='utf-8')

    res = ds.deploy_ship('', update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude, data_dir=str(data))

    assert not res['ok']
    row = _row(res, 'release_list')
    assert row['result'] == 'failed' and row['reason'] == 'release_empty'
    assert 'no packages in the release list' in row['detail']
    assert bad.read_text(encoding='utf-8') == 'not json'


def test_unreadable_release_list_for_a_new_stamp_is_refused(tmp_path, monkeypatch):
    """A broken list at the new stamp is refused, not overwritten."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    first = _ship(repo, tmp_path, update=True)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', (repo / 'pyproject.toml').read_text(encoding='utf-8'),
            'next version')
    _git(repo, 'push', '-q', 'origin', 'master')
    head = _git(repo, 'rev-parse', 'master')
    prepared = dl._ship_release_prepare(data, repo, head, claude, True)
    path = Path(prepared['release_path'])
    path.write_text('not json', encoding='utf-8')
    before = path.read_text(encoding='utf-8')

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert str(path) in res['error'] and 'is unreadable; refusing to overwrite it' in res['error']
    assert path.read_text(encoding='utf-8') == before
    assert ds._ship_current_stamp(data) == old_stamp


def test_unstatable_release_list_stops_the_release(tmp_path, monkeypatch):
    """An exists() failure on the new release list names the path and stops."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    real_exists = Path.exists

    def exists(self, *args, **kwargs):
        if self.parent.name == 'releases' and self.suffix == '.json':
            raise OSError('stat boom')
        return real_exists(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'exists', exists)

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    assert 'cannot inspect release list' in res['error']
    assert 'stat boom' in res['error']
    _no_current(Path(res['data_dir']))


def test_unreadable_release_lists_directory_stops_the_release(tmp_path, monkeypatch):
    """A glob failure over the releases directory names the directory."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    real_glob = Path.glob

    def glob(self, pattern, *args, **kwargs):
        if self.name == 'releases' and pattern == '*.json':
            raise OSError('glob boom')
        return real_glob(self, pattern, *args, **kwargs)

    monkeypatch.setattr(Path, 'glob', glob)

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    assert 'cannot read release lists in' in res['error']
    assert 'glob boom' in res['error']


def test_uninspectable_current_link_stops_the_release(tmp_path, monkeypatch):
    """An is_symlink() failure on the current link names the link."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    real_is_symlink = Path.is_symlink

    def is_symlink(self):
        if self.name == 'current' and self.parent.name == 'venvs':
            raise OSError('link stat boom')
        return real_is_symlink(self)

    monkeypatch.setattr(Path, 'is_symlink', is_symlink)

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    assert 'current release link' in res['error']
    assert 'link stat boom' in res['error']


def test_vanshing_current_link_is_treated_as_no_current(tmp_path, monkeypatch):
    """A current link that vanishes before readlink is an empty stamp, not a crash."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    link = tmp_path / 'data-race' / 'venvs' / 'current'
    link.parent.mkdir(parents=True)
    link.symlink_to('gone')
    real_readlink = os.readlink
    real_is_symlink = Path.is_symlink

    def readlink(path, *args, **kwargs):
        if Path(path) == link:
            raise FileNotFoundError('vanished')
        return real_readlink(path, *args, **kwargs)

    monkeypatch.setattr(os, 'readlink', readlink)
    monkeypatch.setattr(Path, 'is_symlink', lambda self: True
                        if self == link else real_is_symlink(self))

    res = ds.deploy_ship(repo, ['feature'], push=True, worktree_root=tmp_path / 'base',
                         claude_home=tmp_path / 'claude', data_dir=str(link.parent.parent))

    assert res['ok'], res['error']
    assert _row(res, 'release_list')['result'] == 'ok'


def test_unreadable_current_link_names_the_link(tmp_path, monkeypatch):
    """A readlink OSError other than FileNotFoundError names the current link."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    link = tmp_path / 'data-race' / 'venvs' / 'current'
    link.parent.mkdir(parents=True)
    link.symlink_to('gone')
    real_readlink = os.readlink

    def readlink(path, *args, **kwargs):
        if Path(path) == link:
            raise PermissionError('link denied')
        return real_readlink(path, *args, **kwargs)

    monkeypatch.setattr(os, 'readlink', readlink)

    res = ds.deploy_ship(repo, ['feature'], push=True, worktree_root=tmp_path / 'base',
                         claude_home=tmp_path / 'claude', data_dir=str(link.parent.parent))

    assert not res['ok']
    assert 'cannot read current release link' in res['error']
    assert 'link denied' in res['error']


def test_unreadable_package_metadata_stops_the_release(tmp_path, monkeypatch):
    """A broken root pyproject names the file and stops the release."""
    repo, _remote = _make_repo(tmp_path)
    _allow_machine_lint(monkeypatch)
    (repo / 'pyproject.toml').write_text('name = "broken\n', encoding='utf-8')

    res = _ship(repo, tmp_path, update=True, dry_run=True)

    assert not res['ok']
    assert 'cannot read package metadata' in res['error']
    assert str(repo / 'pyproject.toml') in res['error']


def test_registry_without_plugins_table_stops_release_with_machine_lint_green(tmp_path, monkeypatch):
    """Without the machine-lint stop, the release itself names the missing plugins table."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    path = claude / 'plugins' / 'installed_plugins.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'plugins': []}), encoding='utf-8')
    _allow_machine_lint(monkeypatch)

    res = _ship(repo, tmp_path, update=True, dry_run=True)

    assert not res['ok']
    assert 'has no plugins table' in res['error']
    _no_current(Path(res['data_dir']))


def test_malformed_pinned_requirement_is_not_a_pin(tmp_path):
    """A malformed pinned requirement is skipped instead of crashing the release."""
    repo, _remote = _make_repo(tmp_path)
    (repo / 'requirements-pinned.txt').write_text('this is not a requirement !!!\n',
                                                  encoding='utf-8')

    res = _ship(repo, tmp_path, update=True, dry_run=True)

    assert res['ok'], res['error']
    assert _row(res, 'release_list')['result'] == 'skipped'


def test_bad_range_pyproject_stops_before_build(tmp_path, monkeypatch):
    """A broken dependent pyproject in the range check names the dependency range check."""
    repo, _remote = _make_repo(tmp_path)
    monkeypatch.setattr(ds, 'deploy_lint', lambda *args, **kwargs: {'ok': True, 'rules': []})
    dep = tmp_path / 'dependent'
    dep.mkdir()
    broken = dep / 'pyproject.toml'
    broken.write_text('name = "broken\n', encoding='utf-8')
    monkeypatch.setattr(dl, 'deploy_dependent_roots', lambda: [dep])

    res = _ship(repo, tmp_path, update=True, dry_run=True)

    assert not res['ok']
    assert 'for the dependency range check' in res['error']
    assert str(broken) in res['error']
    assert not any(one['step'] == 'build' and one['result'] == 'ok' for one in res['steps'])


def test_dry_run_survives_previous_stamp_glob_error(tmp_path, monkeypatch):
    """A glob failure reading previous live stamps is ignored in a dry run."""
    repo, _remote = _make_repo(tmp_path)
    real_glob = Path.glob
    calls = {'n': 0}

    def glob(self, pattern, *args, **kwargs):
        if self.name == 'releases' and pattern == '*.json':
            calls['n'] += 1
            if calls['n'] >= 2:
                raise OSError('stamp glob boom')
        return real_glob(self, pattern, *args, **kwargs)

    monkeypatch.setattr(Path, 'glob', glob)

    res = _ship(repo, tmp_path, update=True, dry_run=True)

    assert res['ok'], res['error']
    assert calls['n'] >= 2
    assert _row(res, 'build')['result'] == 'skipped'


def test_empty_environment_python_names_no_interpreter(tmp_path, monkeypatch):
    """A builder with no python makes discovery name the missing interpreter."""
    repo, _remote = _make_repo(tmp_path)
    _allow_machine_lint(monkeypatch)
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_build',
                        lambda *args, **kwargs: {'ok': True, 'python': ''})

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'check')
    assert row['result'] == 'failed'
    assert 'no environment interpreter to read service records' in row['detail']
    _no_current(Path(res['data_dir']))


def test_discover_invalid_record_names_service_record_invalid(tmp_path, monkeypatch):
    """Discovery records that do not build ServiceRecord fail check by name."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _discover_run(monkeypatch, {
        'rc': 0, 'timeout': False,
        'out': json.dumps({'records': [{'name': 'ext', 'bogus': 1}], 'errors': []}),
    })

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'check')
    assert row['result'] == 'failed' and 'service record is invalid' in row['detail']
    _no_current(Path(res['data_dir']))


def test_bad_health_json_fails_check(tmp_path, monkeypatch):
    """A non-JSON health answer fails check before the switch."""
    repo, _remote = _make_repo(tmp_path, profile={'ship_service_timeout': 0.2})
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', command='true', may_restart=False, port=45123, health='/health')
    _patch_service_discover(monkeypatch, [record])
    _spawn_waiting(monkeypatch)
    monkeypatch.setattr(dsvc, 'systemd_service_record_health_ask',
                        lambda record, port=None, timeout=None: {'ok': True, 'json': 'text'})

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'check')
    assert row['result'] == 'failed' and 'health answer is not JSON' in row['detail']
    _no_current(Path(res['data_dir']))


def test_wrong_health_service_name_fails_check(tmp_path, monkeypatch):
    """A health answer naming another service fails check before the switch."""
    repo, _remote = _make_repo(tmp_path, profile={'ship_service_timeout': 0.2})
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', command='true', may_restart=False, port=45124, health='/health')
    _patch_service_discover(monkeypatch, [record])
    _spawn_waiting(monkeypatch)
    _port_health(monkeypatch, '0.1.0', name='other')

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'check')
    assert row['result'] == 'failed' and "health names 'other'" in row['detail']
    _no_current(Path(res['data_dir']))


def test_health_third_version_names_both_installed_and_previous(tmp_path, monkeypatch):
    """A live health version matching neither installed nor previous is refused by name."""
    repo, _remote = _make_repo(tmp_path, profile={'ship_service_timeout': 0.2})
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', command='true', may_restart=False, port=45125, health='/health')
    _patch_service_discover(monkeypatch, [record])
    state = {'precheck': '0.1.0', 'live': '0.1.0'}

    def ask(record, port=None, timeout=None):
        version = state['precheck'] if port is not None else state['live']
        return {'ok': True, 'json': {'service': record.name, 'version': version}}

    monkeypatch.setattr(dsvc, 'systemd_service_record_health_ask', ask)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', (repo / 'pyproject.toml').read_text(encoding='utf-8'),
            'second version')
    _git(repo, 'push', '-q', 'origin', 'master')
    state.update(precheck='0.2.0', live='0.1.5')

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    row = _row(res, 'live_check')
    assert row['result'] == 'failed'
    assert "neither installed '0.2.0' nor previous '0.1.0'" in row['detail']


def test_spare_command_check_failure_fails_check(tmp_path, monkeypatch):
    """A command_check failure is named as a spare-port command failure."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    record = _service_record('clacoto', command='true', may_restart=False, port=45126, health='/health')
    _patch_service_discover(monkeypatch, [record])

    def bad(record, runtime, port):
        raise ValueError('bad check argv')

    monkeypatch.setattr(dsvc, 'systemd_service_record_command_check', bad)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'check')
    assert row['result'] == 'failed'
    assert 'spare-port command failed: bad check argv' in row['detail']
    _no_current(Path(res['data_dir']))


def test_spare_spawn_failure_fails_check(tmp_path, monkeypatch):
    """A spawn OSError is named as a spare-port start failure."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    record = _service_record('clacoto', command='true', may_restart=False, port=45127, health='/health')
    _patch_service_discover(monkeypatch, [record])

    def fail(*args, **kwargs):
        raise OSError('cannot spawn')

    monkeypatch.setattr(dsvc, 'deploy_command_spawn', fail)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'check')
    assert row['result'] == 'failed'
    assert 'spare-port start failed: cannot spawn' in row['detail']
    _no_current(Path(res['data_dir']))


def test_unit_show_timeout_names_timeout(tmp_path, monkeypatch):
    """A timed-out systemctl show is named as a timeout in the restart check."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('clacoto')])

    def run(argv, **kwargs):
        if argv[:3] == ['systemctl', '--user', 'show']:
            return {'timeout': True, 'rc': None, 'out': 'timed out'}
        return real_run(argv, **kwargs)

    real_run = dsnap.deploy_command_run
    monkeypatch.setattr(dsnap, 'deploy_command_run', run)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'systemctl show clacoto.service timed out after' in row['detail']
    assert res['release']['result'] != 'live'


def test_unit_show_rc_names_failure(tmp_path, monkeypatch):
    """A non-zero systemctl show is named with its rc in the restart check."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('clacoto')])
    real_run = dsnap.deploy_command_run

    def run(argv, **kwargs):
        if argv[:3] == ['systemctl', '--user', 'show']:
            return {'timeout': False, 'rc': 3, 'out': 'show broke'}
        return real_run(argv, **kwargs)

    monkeypatch.setattr(dsnap, 'deploy_command_run', run)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'systemctl show clacoto.service failed (rc 3)' in row['detail']


def test_unreadable_unit_file_fails_snapshot(tmp_path, monkeypatch):
    """A unit file that cannot be read fails check with the unit path."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('clacoto', may_restart=False)])
    unit_dir = tmp_path / 'home' / '.config' / 'systemd' / 'user'
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit = unit_dir / 'clacoto.service'
    unit.write_text('[Service]\nExecStart=/bin/true\n', encoding='utf-8')
    real_read = Path.read_text

    def read(self, *args, **kwargs):
        if self == unit:
            raise OSError('unit read boom')
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', read)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'check')
    assert row['result'] == 'failed'
    assert 'cannot read unit' in row['detail'] and 'unit read boom' in row['detail']
    _no_current(Path(res['data_dir']))


def test_unit_show_error_with_existing_unit_fails_snapshot(tmp_path, monkeypatch):
    """A show failure on an existing unit fails check instead of being ignored."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('clacoto', may_restart=False)])
    unit_dir = tmp_path / 'home' / '.config' / 'systemd' / 'user'
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / 'clacoto.service').write_text('[Service]\nExecStart=/bin/true\n',
                                              encoding='utf-8')
    real_run = dsnap.deploy_command_run

    def run(argv, **kwargs):
        if argv[:3] == ['systemctl', '--user', 'show']:
            return {'timeout': False, 'rc': 1, 'out': 'show broke'}
        return real_run(argv, **kwargs)

    monkeypatch.setattr(dsnap, 'deploy_command_run', run)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'check')
    assert row['result'] == 'failed'
    assert 'systemctl show clacoto.service failed (rc 1)' in row['detail']
    _no_current(Path(res['data_dir']))


def test_listen_inodes_error_is_not_a_foreign_owner(tmp_path, monkeypatch):
    """An unreadable /proc/net keeps the health answer and never fails live."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    data = claude / 'plugins' / 'data' / 'clacoto-clacoto'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False, port=45128, health='/health')
    _patch_service_discover(monkeypatch, [record])
    _port_health(monkeypatch, '0.1.0')
    pid = os.getpid()
    real_show = dsnap._ship_unit_show

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            return {'UnitFileState': 'enabled', 'ActiveState': 'active',
                    'MainPID': str(pid), 'ExecMainStartTimestampMonotonic': '1',
                    'ExecStart': ''}, ''
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)
    runtime_bin = data / 'venvs' / 'current' / 'bin'
    real_bytes = Path.read_bytes

    def read_bytes(self, *args, **kwargs):
        if self == Path(f'/proc/{pid}/cmdline'):
            return (str(runtime_bin / 'python') + '\0').encode()
        return real_bytes(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_bytes', read_bytes)
    real_read = Path.read_text

    def read(self, *args, **kwargs):
        if self == Path('/proc/net/tcp'):
            raise OSError('proc net denied')
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', read)

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude, data_dir=str(data))

    assert res['ok'], res['error']
    assert _row(res, 'live_check')['result'] == 'ok'


def test_proc_listdir_error_in_socket_owners_keeps_health_answer(tmp_path, monkeypatch):
    """An unreadable /proc while finding socket owners keeps the health answer."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    data = claude / 'plugins' / 'data' / 'clacoto-clacoto'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False, port=45129, health='/health')
    _patch_service_discover(monkeypatch, [record])
    _port_health(monkeypatch, '0.1.0')
    pid = os.getpid()
    real_show = dsnap._ship_unit_show

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            return {'UnitFileState': 'enabled', 'ActiveState': 'active',
                    'MainPID': str(pid), 'ExecMainStartTimestampMonotonic': '1',
                    'ExecStart': ''}, ''
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)
    runtime_bin = data / 'venvs' / 'current' / 'bin'
    real_bytes = Path.read_bytes

    def read_bytes(self, *args, **kwargs):
        if self == Path(f'/proc/{pid}/cmdline'):
            return (str(runtime_bin / 'python') + '\0').encode()
        return real_bytes(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_bytes', read_bytes)
    monkeypatch.setattr(dlive, '_ship_listen_inodes', lambda port: {'12345'})
    real_listdir = os.listdir

    def listdir(path='.'):
        if path == '/proc':
            raise OSError('proc list denied')
        return real_listdir(path)

    monkeypatch.setattr(os, 'listdir', listdir)

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude, data_dir=str(data))

    assert res['ok'], res['error']
    assert _row(res, 'live_check')['result'] == 'ok'


def test_proc_listdir_error_in_pid_tree_keeps_health_answer(tmp_path, monkeypatch):
    """An unreadable /proc while walking the PID tree keeps the health answer."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    data = claude / 'plugins' / 'data' / 'clacoto-clacoto'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False, port=45130, health='/health')
    _patch_service_discover(monkeypatch, [record])
    _port_health(monkeypatch, '0.1.0')
    pid = os.getpid()
    real_show = dsnap._ship_unit_show

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            return {'UnitFileState': 'enabled', 'ActiveState': 'active',
                    'MainPID': str(pid), 'ExecMainStartTimestampMonotonic': '1',
                    'ExecStart': ''}, ''
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)
    runtime_bin = data / 'venvs' / 'current' / 'bin'
    real_bytes = Path.read_bytes

    def read_bytes(self, *args, **kwargs):
        if self == Path(f'/proc/{pid}/cmdline'):
            return (str(runtime_bin / 'python') + '\0').encode()
        return real_bytes(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_bytes', read_bytes)
    monkeypatch.setattr(dlive, '_ship_listen_inodes', lambda port: {'12345'})
    monkeypatch.setattr(dlive, '_ship_socket_owners', lambda inodes: {999999})
    real_listdir = os.listdir

    def listdir(path='.'):
        if path == '/proc':
            raise OSError('proc list denied')
        return real_listdir(path)

    monkeypatch.setattr(os, 'listdir', listdir)

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude, data_dir=str(data))

    assert res['ok'], res['error']
    assert _row(res, 'live_check')['result'] == 'ok'


def test_non_numeric_main_pid_has_no_owner_error(tmp_path, monkeypatch):
    """A non-numeric MainPID leaves the socket owner check empty."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False, port=45131, health='/health')
    _patch_service_discover(monkeypatch, [record])
    _port_health(monkeypatch, '0.1.0')
    real_show = dsnap._ship_unit_show

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            return {'UnitFileState': 'enabled', 'ActiveState': 'active',
                    'MainPID': 'abc', 'ExecMainStartTimestampMonotonic': '1',
                    'ExecStart': ''}, ''
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert res['ok'], res['error']
    assert _row(res, 'live_check')['result'] == 'ok'


def test_cmdline_read_error_keeps_health_answer(tmp_path, monkeypatch):
    """An unreadable /proc/<pid>/cmdline keeps the health answer."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    data = claude / 'plugins' / 'data' / 'clacoto-clacoto'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False, port=45132, health='/health')
    _patch_service_discover(monkeypatch, [record])
    _port_health(monkeypatch, '0.1.0')
    pid = os.getpid()
    real_show = dsnap._ship_unit_show

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            return {'UnitFileState': 'enabled', 'ActiveState': 'active',
                    'MainPID': str(pid), 'ExecMainStartTimestampMonotonic': '1',
                    'ExecStart': ''}, ''
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)
    real_bytes = Path.read_bytes

    def read_bytes(self, *args, **kwargs):
        if self == Path(f'/proc/{pid}/cmdline'):
            raise OSError('cmdline denied')
        return real_bytes(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_bytes', read_bytes)

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude, data_dir=str(data))

    assert res['ok'], res['error']
    assert _row(res, 'live_check')['result'] == 'ok'


def test_timer_not_enabled_fails_live(tmp_path, monkeypatch):
    """A timer that is not enabled and active fails live check."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False, schedule='*:0/5')
    _patch_service_discover(monkeypatch, [record])
    real_show = dsnap._ship_unit_show

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if unit.endswith('.timer') and (_unit_dir_path(tmp_path) / unit).is_file():
            return {'UnitFileState': 'disabled', 'ActiveState': 'inactive'}, ''
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'live_check')
    assert row['result'] == 'failed'
    assert 'timer is not enabled and active' in row['detail']


def test_timer_show_error_fails_live(tmp_path, monkeypatch):
    """A systemctl show error for the timer is the live-check error."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False, schedule='*:0/5')
    _patch_service_discover(monkeypatch, [record])
    real_show = dsnap._ship_unit_show

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if unit.endswith('.timer') and (_unit_dir_path(tmp_path) / unit).is_file():
            return {}, 'systemctl show clacoto.timer failed (rc 9)'
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'live_check')
    assert row['result'] == 'failed'
    assert 'systemctl show clacoto.timer failed (rc 9)' in row['detail']


def test_timer_service_show_error_fails_live(tmp_path, monkeypatch):
    """A systemctl show error for the timer's service is the live-check error."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False, schedule='*:0/5')
    _patch_service_discover(monkeypatch, [record])
    real_show = dsnap._ship_unit_show

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if unit.endswith('.service') and (_unit_dir_path(tmp_path) / unit).is_file():
            return {}, 'systemctl show clacoto.service failed (rc 9)'
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'live_check')
    assert row['result'] == 'failed'
    assert 'systemctl show clacoto.service failed (rc 9)' in row['detail']


def test_timer_service_exec_start_wrong_names_unit(tmp_path, monkeypatch):
    """A timer's service ExecStart outside the current runtime fails live check."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False, schedule='*:0/5')
    _patch_service_discover(monkeypatch, [record])
    real_show = dsnap._ship_unit_show

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if unit.endswith('.service') and (_unit_dir_path(tmp_path) / unit).is_file():
            return {'ExecStart': '{ path=/bin/other ; argv[]=/bin/other ; '
                                 'ignore_errors=no ; }'}, ''
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'live_check')
    assert row['result'] == 'failed'
    assert 'unit ExecStart does not point into' in row['detail']


def test_port_show_error_fails_live(tmp_path, monkeypatch):
    """A systemctl show error for a port service is the live-check error."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False, port=45133, health='/health')
    _patch_service_discover(monkeypatch, [record])
    _port_health(monkeypatch, '0.1.0')
    real_show = dsnap._ship_unit_show

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            return {}, 'systemctl show clacoto.service failed (rc 9)'
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'live_check')
    assert row['result'] == 'failed'
    assert 'systemctl show clacoto.service failed (rc 9)' in row['detail']


def test_port_inactive_unit_fails_live(tmp_path, monkeypatch):
    """A port service whose unit is not active fails live check by state."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False, port=45134, health='/health')
    _patch_service_discover(monkeypatch, [record])
    _port_health(monkeypatch, '0.1.0')
    real_show = dsnap._ship_unit_show

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            return {'UnitFileState': 'enabled', 'ActiveState': 'failed',
                    'MainPID': '0', 'ExecMainStartTimestampMonotonic': '1',
                    'ExecStart': ''}, ''
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'live_check')
    assert row['result'] == 'failed' and 'unit is not active' in row['detail']


def test_port_unit_without_main_pid_fails_live(tmp_path, monkeypatch):
    """A port service with no MainPID fails live check by name."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False, port=45135, health='/health')
    _patch_service_discover(monkeypatch, [record])
    _port_health(monkeypatch, '0.1.0')
    real_show = dsnap._ship_unit_show

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            return {'UnitFileState': 'enabled', 'ActiveState': 'active',
                    'MainPID': '0', 'ExecMainStartTimestampMonotonic': '1',
                    'ExecStart': ''}, ''
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'live_check')
    assert row['result'] == 'failed' and 'unit has no MainPID' in row['detail']


def test_non_port_first_show_error_fails_live(tmp_path, monkeypatch):
    """A show error on the first live read fails live check by the show error."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False)
    _patch_service_discover(monkeypatch, [record])
    real_show = dsnap._ship_unit_show
    calls = {'n': 0}

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            calls['n'] += 1
            if calls['n'] == 1:
                return {}, 'systemctl show clacoto.service failed (rc 9)'
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'live_check')
    assert row['result'] == 'failed'
    assert 'systemctl show clacoto.service failed (rc 9)' in row['detail']


def test_non_port_unit_inactive_fails_live(tmp_path, monkeypatch):
    """An inactive non-port unit fails live check with its state."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False)
    _patch_service_discover(monkeypatch, [record])
    real_show = dsnap._ship_unit_show
    calls = {'n': 0}

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            calls['n'] += 1
            if calls['n'] == 1:
                return {'ActiveState': 'failed', 'MainPID': '0'}, ''
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'live_check')
    assert row['result'] == 'failed' and 'unit is not active' in row['detail']


def test_non_port_first_read_without_main_pid_fails_live(tmp_path, monkeypatch):
    """A non-port unit whose first read has no MainPID fails live check."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False)
    _patch_service_discover(monkeypatch, [record])
    real_show = dsnap._ship_unit_show
    calls = {'n': 0}

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            calls['n'] += 1
            if calls['n'] == 1:
                return {'ActiveState': 'active', 'MainPID': '0'}, ''
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'live_check')
    assert row['result'] == 'failed' and 'unit has no MainPID' in row['detail']


def test_non_port_second_show_error_fails_live(tmp_path, monkeypatch):
    """A show error on the second live read fails live check by the show error."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', may_restart=False)
    _patch_service_discover(monkeypatch, [record])
    real_show = dsnap._ship_unit_show
    calls = {'n': 0}

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            calls['n'] += 1
            if calls['n'] == 2:
                return {}, 'systemctl show clacoto.service failed (rc 9)'
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'live_check')
    assert row['result'] == 'failed'
    assert 'systemctl show clacoto.service failed (rc 9)' in row['detail']


def test_launcher_registry_discovery_error_is_named(tmp_path, monkeypatch):
    """A registry lookup exception is named as an unreadable installed plugin registry."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    monkeypatch.setattr(dlive, 'deploy_plugin_registry_file',
                        lambda *args, **kwargs: (_ for _ in ()).throw(
                            RuntimeError('registry boom')))

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'check')
    assert row['result'] == 'failed'
    assert 'installed plugin registry unreadable: registry boom' in row['detail']
    _no_current(Path(res['data_dir']))


def test_launcher_registry_bad_json_is_named(tmp_path, monkeypatch):
    """A broken installed plugin registry JSON is named by the launcher check."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    bad = tmp_path / 'installed_plugins.json'
    bad.write_text('not json', encoding='utf-8')
    monkeypatch.setattr(dlive, 'deploy_plugin_registry_file', lambda *args, **kwargs: bad)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'check')
    assert row['result'] == 'failed'
    assert 'installed plugin registry unreadable' in row['detail']
    _no_current(Path(res['data_dir']))


def test_current_python_exception_falls_back_to_the_link(tmp_path, monkeypatch):
    """A failing python-path lookup still allows the release to finish."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    monkeypatch.setattr(dl, 'claude_plugin_venv_python_path',
                        lambda *args, **kwargs: (_ for _ in ()).throw(
                            RuntimeError('path boom')))

    res = _ship(repo, tmp_path, update=True)

    assert res['ok'], res['error']
    assert _row(res, 'release_list')['result'] == 'ok'


def test_apply_invalid_stored_record_fails_restart(tmp_path, monkeypatch):
    """An invalid stored service record fails restart with its record words."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    first = _ship(repo, tmp_path, update=True)
    assert first['ok'], first['error']
    _edit_release(first, lambda payload: payload.update({
        'result': 'checked',
        'after_switch': {},
        'services': {'records': [{'name': 'clacoto', 'bogus': 1}],
                     'previous_records': [], 'snapshot': {}},
    }))

    res = _ship(repo, tmp_path, None, update=True, resume=True)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed' and 'service record is invalid' in row['detail']


def test_apply_discovery_failure_after_switch_fails_restart(tmp_path, monkeypatch):
    """A discovery failure in the after-switch apply fails restart by its error."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    first = _ship(repo, tmp_path, update=True)
    assert first['ok'], first['error']
    _edit_release(first, lambda payload: payload.update({
        'result': 'checked',
        'after_switch': {},
        'services': {'records': 'not a list', 'previous_records': [], 'snapshot': {}},
    }))
    _discover_run(monkeypatch, {'rc': 1, 'timeout': False, 'out': 'discover broke'})

    res = _ship(repo, tmp_path, None, update=True, resume=True)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'service record discovery failed: discover broke' in row['detail']


def test_stop_of_removed_unit_failure_fails_restart(tmp_path, monkeypatch):
    """A failed stop of a removed unit fails restart with the unit named."""
    repo, claude, _records = _unit_second_release(tmp_path, monkeypatch)
    _fail_systemctl(monkeypatch, 'stop', 'old.service', 'stop broke')

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'stop of old.service failed (rc 1)' in row['detail']


def test_disable_of_removed_unit_failure_fails_restart(tmp_path, monkeypatch):
    """A failed disable of a removed unit fails restart with the unit named."""
    repo, claude, _records = _unit_second_release(tmp_path, monkeypatch)
    _fail_systemctl(monkeypatch, 'disable', 'old.service', 'disable broke')

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'disable of old.service failed (rc 1)' in row['detail']


def test_remove_of_removed_unit_failure_fails_restart(tmp_path, monkeypatch):
    """A failed unlink of a removed unit fails restart with the unit named."""
    repo, claude, _records = _unit_second_release(tmp_path, monkeypatch)
    unit_dir = _unit_dir_path(tmp_path)
    path = unit_dir / 'old.service'
    if path.is_file() or path.is_symlink():
        path.unlink()
    path.mkdir()
    state_path = tmp_path / 'fake-systemd-state.json'
    state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {
        'units': {}, 'next_pid': 4321}
    state.setdefault('units', {})['old.service'] = {
        'UnitFileState': 'enabled', 'ActiveState': 'active', 'MainPID': '4321',
        'ExecMainStartTimestampMonotonic': '1000'}
    state_path.write_text(json.dumps(state), encoding='utf-8')

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'remove of old.service failed' in row['detail']


def test_scheduled_record_removal_stops_disables_and_removes_timer_and_service_only(
        tmp_path, monkeypatch):
    """A removed scheduled record takes its timer and service; unrelated units stay untouched."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    records = [_service_record('old', command='true', may_restart=False,
                               schedule='every 5 min')]
    _patch_service_discover(monkeypatch, records)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    unit_dir = _unit_dir_path(tmp_path)
    assert (unit_dir / 'old.service').is_file() and (unit_dir / 'old.timer').is_file()
    keep = {'keep.service': '[Service]\nExecStart=/bin/true\n',
            'keep.timer': '[Timer]\nOnCalendar=daily\n'}
    for name, text in keep.items():
        (unit_dir / name).write_text(text, encoding='utf-8')
    _second_version(repo, remote)
    records[:] = [_service_record('new', command='true', may_restart=False)]

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert res['ok'], res['error']
    for name in ('old.service', 'old.timer'):
        assert not (unit_dir / name).exists() and not (unit_dir / name).is_symlink()
        assert f'systemctl --user stop {name}' in res['commands']
        assert f'systemctl --user disable {name}' in res['commands']
    for name, text in keep.items():
        assert (unit_dir / name).read_text(encoding='utf-8') == text
    state = json.loads((tmp_path / 'fake-systemd-state.json').read_text(encoding='utf-8'))
    for name in ('old.service', 'old.timer'):
        row = state['units'].get(name) or {}
        assert row.get('UnitFileState') == 'disabled'
    assert 'keep.service' not in state['units'] and 'keep.timer' not in state['units']


def test_daemon_reload_runs_after_a_unit_removal(tmp_path, monkeypatch):
    """Replacing a unit runs systemctl --user daemon-reload before the restart."""
    repo, claude, _records = _unit_second_release(tmp_path, monkeypatch)

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert res['ok'], res['error']
    assert 'systemctl --user daemon-reload' in res['commands']


def test_daemon_reload_failure_fails_restart(tmp_path, monkeypatch):
    """A failed daemon-reload fails restart with the command's error."""
    repo, claude, _records = _unit_second_release(tmp_path, monkeypatch)
    _fail_systemctl(monkeypatch, 'daemon-reload', '', 'reload broke')

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'daemon-reload failed (rc 1)' in row['detail']


def test_readonly_unit_dir_replace_failure_is_named(tmp_path, monkeypatch):
    """A unit link that cannot be replaced fails restart with the replace words."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('clacoto', may_restart=False)])
    unit_dir = _unit_dir_path(tmp_path)
    unit_dir.mkdir(parents=True, exist_ok=True)
    target = tmp_path / 'target.service'
    target.write_text('[Service]\nExecStart=/bin/true\n', encoding='utf-8')
    (unit_dir / 'clacoto.service').symlink_to(target)
    unit_dir.chmod(0o555)
    try:
        res = _ship(repo, tmp_path, update=True)
    finally:
        unit_dir.chmod(0o755)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'replace of clacoto.service failed' in row['detail']


def test_readonly_unit_dir_install_failure_is_named(tmp_path, monkeypatch):
    """A unit file that cannot be installed fails restart with the install words."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('clacoto', may_restart=False)])
    unit_dir = _unit_dir_path(tmp_path)
    unit_dir.mkdir(parents=True, exist_ok=True)
    unit_dir.chmod(0o555)
    try:
        res = _ship(repo, tmp_path, update=True)
    finally:
        unit_dir.chmod(0o755)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'install of clacoto.service failed' in row['detail']


def test_timer_restart_failure_fails_restart(tmp_path, monkeypatch):
    """A failed timer restart fails restart and names the timer command."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    record = _service_record('clacoto', command='true', may_restart=False,
                             schedule='*:0/5')
    _patch_service_discover(monkeypatch, [record])
    _fail_systemctl(monkeypatch, 'restart', 'clacoto.timer', 'timer broke')

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'restart of clacoto.timer failed' in row['detail']
    assert 'timer broke' in row['detail']


def test_unchanged_timer_is_not_restarted_on_a_second_release(tmp_path, monkeypatch):
    """The same timer schedule on a second release is not restarted again."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    tool_log = tmp_path / 'fake-tools.log'
    monkeypatch.setenv('FAKE_TOOL_LOG', str(tool_log))
    record = _service_record('clacoto', command='true', may_restart=False,
                             schedule='*:0/5')
    records = [record]

    def discover(env_python, timeout, log=None):
        return list(records), ''

    monkeypatch.setattr(dsvc, '_ship_service_discover', discover)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    _second_version(repo)
    if tool_log.exists():
        tool_log.write_text('', encoding='utf-8')

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert res['ok'], res['error']
    text = tool_log.read_text(encoding='utf-8') if tool_log.exists() else ''
    assert 'restart clacoto.timer' not in text
    assert _row(res, 'restart')['result'] == 'ok'


def test_before_restart_show_error_fails_restart(tmp_path, monkeypatch):
    """A show error before the restart fails restart with the show error."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('clacoto')])
    real_show = dsnap._ship_unit_show
    calls = {'n': 0}

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            calls['n'] += 1
            if calls['n'] == 1:
                return {}, 'systemctl show clacoto.service failed (rc 9)'
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'systemctl show clacoto.service failed (rc 9)' in row['detail']


def test_after_restart_show_error_fails_restart(tmp_path, monkeypatch):
    """A show error after the restart fails restart with the show error."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('clacoto')])
    real_show = dsnap._ship_unit_show
    calls = {'n': 0}

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            calls['n'] += 1
            if calls['n'] == 2:
                return {}, 'systemctl show clacoto.service failed (rc 9)'
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'systemctl show clacoto.service failed (rc 9)' in row['detail']


def test_restart_exec_start_change_is_named(tmp_path, monkeypatch):
    """An effective ExecStart that differs from the unit file is named."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('clacoto')])
    real_show = dsnap._ship_unit_show
    calls = {'n': 0}

    def show(unit, main, log, timeout):
        fields, error = real_show(unit, main, log, timeout)
        if (_unit_dir_path(tmp_path) / unit).is_file():
            calls['n'] += 1
            if calls['n'] == 2:
                return {'UnitFileState': 'enabled', 'ActiveState': 'active',
                        'MainPID': '4322', 'ExecMainStartTimestampMonotonic': '2000',
                        'ExecStart': '{ path=/bin/other ; argv[]=/bin/other ; '
                                     'ignore_errors=no ; start_time=[n/a] ; pid=0 ; '
                                     'code=(null) ; status=0/0 }'}, ''
        return fields, error

    monkeypatch.setattr(dsnap, '_ship_unit_show', show)

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'drop-in changes ExecStart' in row['detail']


def test_unreadable_unit_file_after_restart_is_ignored(tmp_path, monkeypatch):
    """An unreadable unit file during ExecStart comparison keeps the release going."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('clacoto')])
    unit = _unit_dir_path(tmp_path) / 'clacoto.service'
    real_read = Path.read_text

    def read(self, *args, **kwargs):
        if self == unit:
            raise OSError('unit read boom')
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', read)

    res = _ship(repo, tmp_path, update=True)

    assert res['ok'], res['error']
    assert _row(res, 'live_check')['result'] == 'ok'


def test_bad_exec_start_quote_after_restart_is_ignored(tmp_path, monkeypatch):
    """A bad quoted ExecStart in the unit file keeps the release going."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('clacoto')])
    unit = _unit_dir_path(tmp_path) / 'clacoto.service'
    real_read = Path.read_text

    def read(self, *args, **kwargs):
        if self == unit:
            return '[Service]\nExecStart=true "unclosed\n'
        return real_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', read)

    res = _ship(repo, tmp_path, update=True)

    assert res['ok'], res['error']
    assert _row(res, 'live_check')['result'] == 'ok'


def test_plugin_only_rollback_has_no_plugin_note(tmp_path, monkeypatch):
    """A plugin-only rollback has no repo, so no plugin identity note is added."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    _registry(claude, 'clacoto@clacoto', 'b' * 40, '0.2.0')
    monkeypatch.setattr(drollback, 'deploy_plugin_identity',
                        lambda *args, **kwargs: {'plugin_repo': True, 'key': 'demo'})
    monkeypatch.setattr(drollback, 'deploy_plugin_installed_info',
                        lambda *args, **kwargs: {'installed': False, 'home': str(claude),
                                                 'error': '', 'commit': '', 'version': ''})
    _FAKE_RELEASE_FLAGS['live_red'] = True

    res = ds.deploy_ship('', update=True, data_dir=str(data),
                         worktree_root=tmp_path / 'base', claude_home=claude)

    assert not res['ok']
    row = _row(res, 'rollback')
    assert row['result'] == 'ok' and '; plugin ' not in row['detail']
    payload = json.loads(Path(res['release']['path']).read_text(encoding='utf-8'))
    assert payload['result'] == 'rolled_back'
    assert res['release']['result'] == 'rolled_back'


def test_plugin_identity_exception_still_marks_rolled_back(tmp_path, monkeypatch):
    """A plugin identity exception during rollback still marks the release rolled back."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    old_stamp = ds._ship_current_stamp(Path(first['data_dir']))
    _second_version(repo, remote)
    monkeypatch.setattr(drollback, 'deploy_plugin_identity',
                        lambda *args, **kwargs: (_ for _ in ()).throw(
                            RuntimeError('identity boom')))
    _FAKE_RELEASE_FLAGS['live_red'] = True

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    row = _row(res, 'rollback')
    assert row['result'] == 'ok'
    assert ds._ship_current_stamp(Path(first['data_dir'])) == old_stamp
    payload = json.loads(Path(res['release']['path']).read_text(encoding='utf-8'))
    assert payload['result'] == 'rolled_back'


def test_non_plugin_identity_rollback_has_no_plugin_note(tmp_path, monkeypatch):
    """A rollback with identity.plugin_repo false adds no plugin note."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    _second_version(repo, remote)
    monkeypatch.setattr(drollback, 'deploy_plugin_identity',
                        lambda *args, **kwargs: {'plugin_repo': False, 'key': 'demo'})
    monkeypatch.setattr(drollback, 'deploy_plugin_installed_info',
                        lambda *args, **kwargs: {'installed': False, 'home': str(claude),
                                                 'error': '', 'commit': '', 'version': ''})
    _FAKE_RELEASE_FLAGS['live_red'] = True

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    row = _row(res, 'rollback')
    assert row['result'] == 'ok' and '; plugin ' not in row['detail']


def test_empty_plugin_key_rollback_has_no_plugin_note(tmp_path, monkeypatch):
    """A rollback with an empty plugin key adds no plugin note."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    _second_version(repo, remote)
    monkeypatch.setattr(drollback, 'deploy_plugin_identity',
                        lambda *args, **kwargs: {'plugin_repo': True, 'key': ''})
    monkeypatch.setattr(drollback, 'deploy_plugin_installed_info',
                        lambda *args, **kwargs: {'installed': False, 'home': str(claude),
                                                 'error': '', 'commit': '', 'version': ''})
    _FAKE_RELEASE_FLAGS['live_red'] = True

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    row = _row(res, 'rollback')
    assert row['result'] == 'ok' and '; plugin ' not in row['detail']


def test_plugin_installed_info_exception_reports_not_installed(tmp_path, monkeypatch):
    """An installed-info exception during rollback reports the plugin not installed."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    _second_version(repo, remote)
    monkeypatch.setattr(drollback, 'deploy_plugin_identity',
                        lambda *args, **kwargs: {'plugin_repo': True, 'key': 'demo'})
    monkeypatch.setattr(drollback, 'deploy_plugin_installed_info',
                        lambda *args, **kwargs: (_ for _ in ()).throw(
                            RuntimeError('info boom')))
    _FAKE_RELEASE_FLAGS['live_red'] = True

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    row = _row(res, 'rollback')
    assert row['result'] == 'ok'
    assert 'plugin demo is not installed' in row['detail']


def test_record_source_unreadable_in_dry_run(tmp_path):
    """An unreadable service source is an unreadable-records dry-run note."""
    repo, _remote = _make_repo(tmp_path)
    (repo / 'service_').mkdir()
    (repo / 'service_' / 'service.py').mkdir()

    res = _ship(repo, tmp_path, update=True, dry_run=True)

    assert res['ok'], res['error']
    commands = [one for one in res['commands'] if 'service records unreadable' in one]
    assert commands and 'Is a directory' in commands[0]


def test_record_source_kwargs_are_rejected_in_dry_run(tmp_path):
    """A **kwargs ServiceRecord call is refused as unreadable statically."""
    repo, _remote = _make_repo(tmp_path)
    service = repo / 'service_' / 'service.py'
    service.parent.mkdir()
    service.write_text('from clacoto_tools.systemd_.systemd_service_record import ServiceRecord\n'
                       'def declare(**kwargs):\n'
                       '    return ServiceRecord(**kwargs)\n', encoding='utf-8')

    res = _ship(repo, tmp_path, update=True, dry_run=True)

    assert res['ok'], res['error']
    commands = [one for one in res['commands'] if 'service records unreadable' in one]
    assert commands and '**kwargs is not readable statically' in commands[0]


def test_record_source_without_declaration_is_a_dry_run_note(tmp_path):
    """A service source without ServiceRecord is named in a dry-run note."""
    repo, _remote = _make_repo(tmp_path)
    service = repo / 'service_' / 'service.py'
    service.parent.mkdir()
    service.write_text('print("no record here")\n', encoding='utf-8')

    res = _ship(repo, tmp_path, update=True, dry_run=True)

    assert res['ok'], res['error']
    commands = [one for one in res['commands'] if 'service records unreadable' in one]
    assert commands and 'no ServiceRecord declaration' in commands[0]


def test_dry_run_locked_conflict_fails_release_list(tmp_path):
    """Two roots pinning one library differently fail the dry run as locked_conflict."""
    repo, _remote = _make_repo(tmp_path)
    (repo / 'requirements-pinned.txt').write_text('shared==1.0\n', encoding='utf-8')
    tools = repo / 'clacoto-tools'
    tools.mkdir()
    (tools / 'pyproject.toml').write_text(
        '[project]\nname = "clacoto-tools"\nversion = "0.1.0"\ndependencies = []\n',
        encoding='utf-8')
    (tools / 'requirements-pinned.txt').write_text('shared==2.0\n', encoding='utf-8')

    res = _ship(repo, tmp_path, update=True, dry_run=True)

    assert not res['ok']
    row = _row(res, 'release_list')
    assert row['result'] == 'failed' and row['reason'] == 'locked_conflict'
    assert 'incompatible third-party demands' in row['detail']
    assert not any(one['step'] == 'build' and one['result'] == 'ok' for one in res['steps'])


def test_plugin_update_rc_names_plugin_update_failed(tmp_path, monkeypatch):
    """A failing claude plugin update fails publish as plugin_update_failed."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    _feature(repo)
    _registry(tmp_path / 'claude', 'demo@demo', '0' * 40, '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    monkeypatch.setenv('FAKE_CLAUDE_FAIL', '1')

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    row = _row(res, 'publish')
    assert row['result'] == 'failed' and row['reason'] == 'plugin_update_failed'
    assert 'claude plugin plugin update failed (rc 3)' in row['detail']
    assert res['release']['result'] == 'checked'


def test_resume_publish_failure_keeps_checked_without_rollback(tmp_path, monkeypatch):
    """A resumed publish failure keeps the release checked and does not roll back."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    claude = tmp_path / 'claude'
    _registry(claude, 'demo@demo', '0' * 40, '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', (repo / 'pyproject.toml').read_text(encoding='utf-8'),
            'second version')
    _git(repo, 'push', '-q', 'origin', 'master')
    monkeypatch.setenv('FAKE_CLAUDE_FAIL', '1')
    second = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)
    assert not second['ok']
    assert _row(second, 'publish')['reason'] == 'plugin_update_failed'
    stamp = ds._ship_current_stamp(Path(first['data_dir']))
    assert stamp == second['release']['stamp']

    res = ds.deploy_ship(repo, None, update=True, resume=True,
                         worktree_root=tmp_path / 'base', claude_home=claude)

    assert not res['ok']
    assert res['release']['result'] == 'checked'
    assert ds._ship_current_stamp(Path(first['data_dir'])) == stamp
    assert not any(one['step'] == 'rollback' for one in res['steps'])


def test_builder_string_error_is_carried_in_result(tmp_path, monkeypatch):
    """A string builder result names the returned type in the result error."""
    repo, _remote = _make_repo(tmp_path)
    _allow_machine_lint(monkeypatch)
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_build',
                        lambda *args, **kwargs: 'not-a-dict')

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'build')
    assert row['result'] == 'failed' and 'builder returned str' in row['detail']
    assert 'builder returned str' in res['error']
    _no_current(Path(res['data_dir']))


def test_masked_unit_stops_check_before_switch(tmp_path, monkeypatch):
    """A unit masked to /dev/null fails check and stops before the switch."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _allow_machine_lint(monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('clacoto', may_restart=False)])
    unit_dir = _unit_dir_path(tmp_path)
    unit_dir.mkdir(parents=True, exist_ok=True)
    (unit_dir / 'clacoto.service').symlink_to('/dev/null')

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'check')
    assert row['result'] == 'failed' and 'is masked' in row['detail']
    _no_current(Path(res['data_dir']))
    payload = json.loads(_release_path(res).read_text(encoding='utf-8'))
    assert payload['result'] == 'failed' and 'is masked' in payload['reason']


def test_port_live_without_release_version_fails_live(tmp_path, monkeypatch):
    """A port record with no matching release package fails live check by that name."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    data = claude / 'plugins' / 'data' / 'clacoto-clacoto'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _allow_machine_lint(monkeypatch)
    record = _service_record('clacoto', command='true', may_restart=False, port=45136,
                             health='/health')
    _patch_service_discover(monkeypatch, [record])

    def ask(record, port=None, timeout=None):
        version = '0.1.0' if record.name == 'clacoto' else ''
        return {'ok': True, 'json': {'service': record.name, 'version': version}}

    monkeypatch.setattr(dsvc, 'systemd_service_record_health_ask', ask)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    path = _release_path(first)
    payload = json.loads(path.read_text(encoding='utf-8'))
    payload['result'] = 'checked'
    payload['after_switch'] = {}
    payload['services']['records'][0]['name'] = 'nomatch'
    path.write_text(json.dumps(payload), encoding='utf-8')

    res = ds.deploy_ship(repo, None, update=True, resume=True,
                         worktree_root=tmp_path / 'base', claude_home=claude)

    assert not res['ok']
    row = _row(res, 'live_check')
    assert row['result'] == 'failed'
    assert 'no release package version to compare' in row['detail']


def test_rollback_restores_every_unit_state_and_current_byte_for_byte(tmp_path, monkeypatch):
    """A rollback puts back files, links, masks, enabled, active, PIDs and current byte for byte."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _allow_machine_lint(monkeypatch)
    records = [
        _service_record('runon', command='true'),
        _service_record('runoff', command='true'),
        _service_record('stopon', command='true'),
        _service_record('stopoff', command='true'),
        _service_record('masked', command='true'),
        _service_record('absent', command='true'),
        _service_record('timer', command='true', schedule='*:0/5'),
    ]
    monkeypatch.setattr(dsvc, '_ship_service_discover',
                        lambda env_python, timeout, log=None: (list(records), ''))
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    old_stamp = ds._ship_current_stamp(Path(first['data_dir']))
    unit_dir = _unit_dir_path(tmp_path)
    units = ['runon.service', 'runoff.service', 'stopon.service', 'stopoff.service',
             'masked.service', 'absent.service', 'timer.service', 'timer.timer']
    for name in ('runon', 'runoff', 'stopon', 'stopoff', 'timer'):
        suffixes = ['.service'] + (['.timer'] if name == 'timer' else [])
        for suffix in suffixes:
            path = unit_dir / (name + suffix)
            path.write_text(path.read_text(encoding='utf-8') +
                            f'# pre-release {name}{suffix}\n', encoding='utf-8')
    (unit_dir / 'masked.service').unlink()
    (unit_dir / 'masked.service').symlink_to('/dev/null')
    (unit_dir / 'absent.service').unlink()
    entries = {
        'runon.service': ('enabled', 'active', 6101),
        'runoff.service': ('disabled', 'active', 6102),
        'stopon.service': ('enabled', 'inactive', 0),
        'stopoff.service': ('disabled', 'inactive', 0),
        'masked.service': ('disabled', 'inactive', 0),
        'absent.service': ('disabled', 'inactive', 0),
        'timer.service': ('disabled', 'inactive', 0),
        'timer.timer': ('enabled', 'active', 6107),
    }
    _seed_systemd_state(tmp_path, {
        unit: {'UnitFileState': enabled, 'ActiveState': active, 'MainPID': pid,
               'ExecMainStartTimestampMonotonic': str(pid)}
        for unit, (enabled, active, pid) in entries.items()
    })
    records[:] = [one for one in records if one.name not in ('masked', 'absent')]
    _second_version(repo, remote)
    before = _release_state(Path(first['data_dir']), units)
    _FAKE_RELEASE_FLAGS['live_red'] = True

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    assert ds._ship_current_stamp(Path(first['data_dir'])) == old_stamp
    assert _row(res, 'rollback')['result'] == 'ok'
    after = _release_state(Path(first['data_dir']), units)
    assert after == before
    run_commands = [one for one in res['commands'] if one.endswith('runon.service')]
    assert run_commands[-1] == 'systemctl --user start runon.service'
    assert not any(one == 'systemctl --user start stopon.service'
                   for one in res['commands'])
    assert 'systemctl --user disable runoff.service' in res['commands']
    assert res['commands'].count('systemctl --user daemon-reload') >= 2


def test_rollback_restore_error_gets_its_own_failed_row(tmp_path, monkeypatch):
    """A rollback that cannot restore a unit names it in its own failed row, result error and release file."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _allow_machine_lint(monkeypatch)
    records = [_service_record('old', command='true', may_restart=False)]

    def discover(env_python, timeout, log=None):
        return list(records), ''

    monkeypatch.setattr(dsvc, '_ship_service_discover', discover)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    old_stamp = ds._ship_current_stamp(Path(first['data_dir']))
    _second_version(repo, remote)
    records[:] = []
    _FAKE_RELEASE_FLAGS['live_red'] = True
    old_unit = _unit_dir_path(tmp_path) / 'old.service'
    real_write = Path.write_text

    def fail_write(path, data, *args, **kwargs):
        if path == old_unit:
            raise OSError('disk full')
        return real_write(path, data, *args, **kwargs)

    monkeypatch.setattr(Path, 'write_text', fail_write)
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    assert ds._ship_current_stamp(Path(first['data_dir'])) == old_stamp
    assert not old_unit.exists()
    assert _row(res, 'rollback')['result'] == 'ok'
    assert 'rolled back to' in _row(res, 'rollback')['detail']
    restore_row = _row(res, 'rollback_restore')
    assert restore_row['result'] == 'failed'
    assert restore_row['reason'] == 'rollback_restore_failed'
    printed = ds.deploy_ship_format(res)
    for text in (restore_row['detail'], restore_row['error'], res['error'], printed):
        assert 'cannot restore' in text
        assert 'old.service' in text
        assert 'disk full' in text
    payload = json.loads(_release_path(res).read_text(encoding='utf-8'))
    assert payload['result'] == 'rolled_back'
    assert 'cannot restore' in payload['reason']
    assert 'old.service' in payload['reason']
    assert 'disk full' in payload['reason']


def test_release_prunes_old_ship_logs_but_keeps_the_current_one(tmp_path, monkeypatch):
    """A release keeps the newest ship logs and removes the older ones."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _allow_machine_lint(monkeypatch)
    first = _ship(repo, tmp_path, update=True)
    assert first['ok'], first['error']
    Path(first['log']).unlink()
    base = Path(first['base'])
    old = []
    for index in range(6):
        path = base / f"{first['repo']}-ship-2020010{index}-1.log"
        path.write_text(f'old {index}\n', encoding='utf-8')
        os.utime(path, (1000 + index, 1000 + index))
        old.append(path)
    second = _ship(repo, tmp_path, update=True)
    assert second['ok'], second['error']
    assert not old[0].exists() and not old[1].exists()
    assert all(one.exists() for one in old[2:])
    assert Path(second['log']).is_file()


def test_rollback_without_service_snapshot_names_units_not_restored(tmp_path, monkeypatch):
    """A rollback from a release file without a snapshot reports units were not restored."""
    repo, claude, _records = _unit_second_release(tmp_path, monkeypatch)
    second = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)
    assert second['ok'], second['error']
    _edit_release(second, lambda payload: payload.update({
        'result': 'checked', 'after_switch': {}}))
    _edit_release(second, lambda payload: payload['services'].pop('snapshot', None))
    _FAKE_RELEASE_FLAGS['live_red'] = True
    res = ds.deploy_ship(repo, update=True, resume=True,
                         worktree_root=tmp_path / 'base', claude_home=claude)

    assert not res['ok']
    assert _row(res, 'rollback')['result'] == 'ok'
    row = _row(res, 'rollback_restore')
    assert row['result'] == 'failed'
    assert 'no service snapshot stored; units were not restored' in row['detail']
    assert 'no service snapshot stored' in res['error']
    payload = json.loads(_release_path(res).read_text(encoding='utf-8'))
    assert 'no service snapshot stored' in payload['reason']


def test_rollback_restore_names_failed_enable_and_start(tmp_path, monkeypatch):
    """A rollback reports which enable and start of a snapshotted unit failed."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _allow_machine_lint(monkeypatch)
    records = [_service_record('old', command='true', may_restart=False)]

    def discover(env_python, timeout, log=None):
        return list(records), ''

    monkeypatch.setattr(dsvc, '_ship_service_discover', discover)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    _second_version(repo, remote)
    records[:] = []
    _FAKE_RELEASE_FLAGS['live_red'] = True
    real_run = dsnap.deploy_command_run

    def run(argv, **kwargs):
        if list(argv) == ['systemctl', '--user', 'enable', 'old.service']:
            return {'rc': 1, 'timeout': False, 'out': 'enable broke'}
        if list(argv) == ['systemctl', '--user', 'start', 'old.service']:
            return {'rc': 1, 'timeout': False, 'out': 'start broke'}
        return real_run(argv, **kwargs)

    monkeypatch.setattr(dsnap, 'deploy_command_run', run)
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    row = _row(res, 'rollback_restore')
    assert row['result'] == 'failed'
    assert 'systemctl --user enable old.service failed (rc 1)' in row['detail']
    assert 'systemctl --user start old.service failed (rc 1)' in row['detail']


def test_restart_failure_names_reason_and_rolls_back(tmp_path, monkeypatch):
    """A failed restart of a service names the failure and rolls back."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _allow_machine_lint(monkeypatch)
    records = [_service_record('old', command='true', may_restart=False)]

    def discover(env_python, timeout, log=None):
        return list(records), ''

    monkeypatch.setattr(dsvc, '_ship_service_discover', discover)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    old_stamp = ds._ship_current_stamp(Path(first['data_dir']))
    _second_version(repo, remote)
    records[:] = [_service_record('old', command='true', may_restart=True)]
    _fail_systemctl(monkeypatch, 'restart', 'old.service', 'restart broke')

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed'
    assert 'restart of old.service failed' in row['detail']
    assert 'restart broke' in row['detail']
    assert _row(res, 'rollback')['result'] == 'ok'
    assert ds._ship_current_stamp(Path(first['data_dir'])) == old_stamp


def test_rollback_file_snapshot_replaces_a_symlink_without_touching_target(tmp_path, monkeypatch):
    """A rollback of a regular unit file replaces a symlink without writing through it."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _allow_machine_lint(monkeypatch)
    records = [_service_record('old', command='true', may_restart=False)]

    def discover(env_python, timeout, log=None):
        return list(records), ''

    monkeypatch.setattr(dsvc, '_ship_service_discover', discover)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    unit = _unit_dir_path(tmp_path) / 'old.service'
    old_text = unit.read_bytes()
    target = tmp_path / 'target.txt'
    target.write_text('target original\n', encoding='utf-8')
    _second_version(repo, remote)
    records[:] = []
    _FAKE_RELEASE_FLAGS['live_red'] = True
    real_probe = dlive._ship_environment_probe

    def probe(env_python, main, profile, post_switch=False):
        if post_switch:
            if unit.exists() or unit.is_symlink():
                unit.unlink()
            unit.symlink_to(target)
        return real_probe(env_python, main, profile, post_switch=post_switch)

    monkeypatch.setattr(dlive, '_ship_environment_probe', probe)
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    assert _row(res, 'rollback')['result'] == 'ok'
    assert not unit.is_symlink()
    assert unit.read_bytes() == old_text
    assert target.read_text(encoding='utf-8') == 'target original\n'


def test_rollback_restore_names_failed_daemon_reload(tmp_path, monkeypatch):
    """A failed daemon-reload during rollback is named in the restore failure."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _allow_machine_lint(monkeypatch)
    records = [_service_record('old', command='true', may_restart=False)]

    def discover(env_python, timeout, log=None):
        return list(records), ''

    monkeypatch.setattr(dsvc, '_ship_service_discover', discover)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    _second_version(repo, remote)
    _fail_systemctl(monkeypatch, 'daemon-reload', '', 'reload broke')
    _FAKE_RELEASE_FLAGS['live_red'] = True

    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert not res['ok']
    row = _row(res, 'rollback_restore')
    assert row['result'] == 'failed'
    assert 'systemctl --user daemon-reload failed (rc 1)' in row['detail']
    assert 'reload broke' in row['detail']


def test_kill_after_switch_movement_leaves_previous_stamp_on_disk(tmp_path, monkeypatch):
    """A switch killed after moving current leaves the previous stamp in the release file."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _allow_machine_lint(monkeypatch)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = ds._ship_current_stamp(data)
    _second_version(repo, remote)
    real_switch = dl.claude_plugin_venv_release_switch

    def move_then_die(data_dir, stamp):
        real_switch(data_dir, stamp)
        raise KeyboardInterrupt('killed after the link moved')

    monkeypatch.setattr(dl, 'claude_plugin_venv_release_switch', move_then_die)
    with pytest.raises(KeyboardInterrupt):
        ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                       claude_home=claude)

    new_stamp = ds._ship_current_stamp(data)
    assert new_stamp != old_stamp
    payload = json.loads((data / 'releases' / f'{new_stamp}.json').read_text(encoding='utf-8'))
    assert payload.get('previous') == old_stamp


def test_switch_previous_result_is_written_before_after_switch(tmp_path, monkeypatch):
    """The previous stamp returned by the switch is already on disk before after-switch work."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    _allow_machine_lint(monkeypatch)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = ds._ship_current_stamp(data)
    _second_version(repo, remote)
    real_switch = dl.claude_plugin_venv_release_switch

    def switch(data_dir, stamp):
        result = real_switch(data_dir, stamp)
        if isinstance(result, dict):
            result = {**result, 'previous': 'previous-from-switch'}
        return result

    monkeypatch.setattr(dl, 'claude_plugin_venv_release_switch', switch)

    def die_after_switch(*args, **kwargs):
        raise KeyboardInterrupt('killed in after switch')

    monkeypatch.setattr(drestart, '_ship_restart_begin', die_after_switch)
    with pytest.raises(KeyboardInterrupt):
        ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                       claude_home=claude)

    new_stamp = ds._ship_current_stamp(data)
    assert new_stamp != old_stamp
    payload = json.loads((data / 'releases' / f'{new_stamp}.json').read_text(encoding='utf-8'))
    assert payload.get('previous') == 'previous-from-switch'


def _ship(repo, tmp_path, refs=None, **kwargs):
    """Run deploy_ship with the test's temp worktree root and Claude home by default."""
    kwargs.setdefault('worktree_root', tmp_path / 'base')
    kwargs.setdefault('claude_home', tmp_path / 'claude')
    return ds.deploy_ship(repo, refs, **kwargs)


def _no_release_steps(res):
    """Assert no release-list, build, check or switch step ran (skipped rows are fine)."""
    assert not any(one['step'] in ('release_list', 'build', 'check', 'switch')
                   and one['result'] in ('ok', 'failed') for one in res['steps']), res['steps']


def _no_current(data_dir):
    """Assert no current generation link exists in the data directory."""
    assert not (Path(data_dir) / 'venvs' / 'current').exists()


def _discover_run(monkeypatch, payload):
    """Make the service-record discovery seam in dw answer `payload`."""
    real_run = dsvc.deploy_command_run

    def run(argv, **kwargs):
        if len(argv) > 2 and argv[1] == '-c' and 'systemd_service_record_discover' in str(argv[2]):
            return payload
        return real_run(argv, **kwargs)

    monkeypatch.setattr(dsvc, 'deploy_command_run', run)


def _allow_machine_lint(monkeypatch):
    """Keep the real repository lint but answer the machine lint green."""
    real = ds.deploy_lint

    def lint(repo='', machine=False, data_dir='', claude_home=None, stage='',
             release_live=False):
        if machine:
            return {'ok': True, 'rules': []}
        return real(repo=repo, machine=machine, data_dir=data_dir,
                    claude_home=claude_home, stage=stage, release_live=release_live)

    monkeypatch.setattr(ds, 'deploy_lint', lint)


def _port_health(monkeypatch, version, name=None):
    """Answer the health seam with one JSON service answer."""
    def ask(record, port=None, timeout=None):
        return {'ok': True, 'json': {'service': name or record.name, 'version': version}}
    monkeypatch.setattr(dsvc, 'systemd_service_record_health_ask', ask)


def _no_sleep(monkeypatch):
    """Make the switch's time seam skip sleeps while keeping the real clock."""
    clock = SimpleNamespace(monotonic=time.monotonic, sleep=lambda seconds: None)
    for module in (switch_time, dsvc, dlive):
        monkeypatch.setattr(module, 'time', clock)


def _spawn_waiting(monkeypatch):
    """Make the spare-port spawn return a process that stays alive until stopped."""
    class Proc:
        pid = 999999

        def poll(self):
            return None

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(dsvc, 'deploy_command_spawn',
                        lambda *args, **kwargs: Proc())


def _unit_dir_path(tmp_path):
    """The user unit directory under the test's temp HOME."""
    return tmp_path / 'home' / '.config' / 'systemd' / 'user'


def _second_version(repo, remote=None):
    """Bump the synthetic repo version, commit it and push master to its remote."""
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', (Path(repo) / 'pyproject.toml').read_text(encoding='utf-8'),
            'second version')
    _git(repo, 'push', '-q', 'origin', 'master')


def _release_path(res):
    """The release list file of the result."""
    return Path(res['data_dir']) / 'releases' / f"{res['release']['stamp']}.json"


def _edit_release(res, change):
    """Read the release list, apply `change` and write it back."""
    path = _release_path(res)
    payload = json.loads(path.read_text(encoding='utf-8'))
    change(payload)
    path.write_text(json.dumps(payload), encoding='utf-8')


def _fail_systemctl(monkeypatch, action, unit, message):
    """Make one systemctl action fail with rc 1 while delegating everything else."""
    real_run = dsnap.deploy_command_run
    argv_wanted = ['systemctl', '--user', action] + ([unit] if unit else [])

    def run(argv, **kwargs):
        if list(argv) == argv_wanted:
            return {'rc': 1, 'timeout': False, 'out': message}
        return real_run(argv, **kwargs)

    for module in (dsnap, dapply):
        monkeypatch.setattr(module, 'deploy_command_run', run)


def _unit_second_release(tmp_path, monkeypatch):
    """First release with old.service, then a second version removing it for new.service."""
    repo, remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _no_sleep(monkeypatch)
    records = [_service_record('old', command='true', may_restart=False)]

    def discover(env_python, timeout, log=None):
        return list(records), ''

    monkeypatch.setattr(dsvc, '_ship_service_discover', discover)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    _second_version(repo, remote)
    records[:] = [_service_record('new', command='true', may_restart=False)]
    return repo, claude, records


def _seed_systemd_state(tmp_path, entries):
    """Write fake systemd unit state entries before a release snapshots them."""
    path = tmp_path / 'fake-systemd-state.json'
    state = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'units': {}}
    state.setdefault('units', {}).update(entries)
    state['next_pid'] = 7000
    path.write_text(json.dumps(state), encoding='utf-8')


def _release_state(data_dir, units):
    """Read the whole machine state the release tests compare: files, links, masks, units, current."""
    unit_dir = Path(os.environ['HOME']) / '.config' / 'systemd' / 'user'
    state_path = Path(os.environ['HOME']).parent / 'fake-systemd-state.json'
    state = json.loads(state_path.read_text(encoding='utf-8'))
    fake_units = state.get('units', {})
    result = {'units': {}, 'current': os.readlink(Path(data_dir) / 'venvs' / 'current')}
    for unit in sorted(units):
        path = unit_dir / unit
        if path.is_symlink():
            entry = {'kind': 'link', 'target': os.readlink(path), 'text': None}
        elif path.is_file():
            entry = {'kind': 'file', 'target': '', 'text': path.read_bytes()}
        else:
            entry = {'kind': 'absent', 'target': '', 'text': None}
        fake = fake_units.get(unit) or {}
        entry.update({
            'enabled': fake.get('UnitFileState') in ('enabled', 'enabled-runtime'),
            'active': fake.get('ActiveState') == 'active',
            'pid': bool(fake.get('MainPID')),
        })
        result['units'][unit] = entry
    return result
