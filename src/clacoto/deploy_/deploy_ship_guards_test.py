"""Guard tests: every refusal of the release, through the public door, with what did not happen."""
import json
import os
import subprocess
from pathlib import Path
import pytest
import clacoto.deploy_.deploy_ship as ds
import clacoto.deploy_.deploy_ship_switch as dw
import clacoto.deploy_.deploy_ship_release as dl
import clacoto.deploy_.deploy_ship_pins as dp
import clacoto.deploy_.deploy_ship_audit as da
from clacoto.deploy_.deploy_ship_test_helpers import *  # noqa: F401,F403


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
    """A remote sha absent locally fetches first; a red fetch stops before the gate."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    landed = _ship(repo, tmp_path, ['feature'])
    assert landed['ok'], landed['error']
    other = tmp_path / 'other'
    subprocess.run(['git', 'clone', '-q', str(remote), str(other)], check=True)
    _commit(other, 'other.txt', 'lines\n', 'remote moved', identity=_IDENTITY)
    _git(other, 'push', '-q', 'origin', 'master')
    moved = _git(remote, 'rev-parse', 'master')
    real_run = ds.deploy_integrate_shared_run

    def run(argv, **kwargs):
        if len(argv) > 3 and argv[3] == 'fetch':
            return {'rc': 1, 'out': 'fetch broke', 'timeout': False}
        return real_run(argv, **kwargs)

    monkeypatch.setattr(ds, 'deploy_integrate_shared_run', run)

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
    real_run = ds.deploy_integrate_shared_run

    def run(argv, **kwargs):
        if len(argv) > 3 and argv[3] == 'push':
            return {'rc': 3, 'out': 'push broke', 'timeout': False}
        return real_run(argv, **kwargs)

    monkeypatch.setattr(ds, 'deploy_integrate_shared_run', run)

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
    real_state = ds.deploy_integrate_shared_remote_state
    calls = []

    def state(main, default, log=None):
        calls.append(default)
        if len(calls) == 2:
            return 'origin', '', '', 'verify broke'
        return real_state(main, default, log=log)

    monkeypatch.setattr(ds, 'deploy_integrate_shared_remote_state', state)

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
    real_state = ds.deploy_integrate_shared_remote_state
    calls = []

    def state(main, default, log=None):
        calls.append(default)
        if len(calls) == 2:
            return 'origin', '', before_remote, ''
        return real_state(main, default, log=log)

    monkeypatch.setattr(ds, 'deploy_integrate_shared_remote_state', state)

    res = _ship(repo, tmp_path, None, push=True, resume=True)

    assert not res['ok']
    row = _row(res, 'push')
    assert row['result'] == 'failed' and row['reason'] == 'push_sha_mismatch'
    assert before_remote[:12] in row['detail'] and res['head'][:12] in row['detail']
    _no_release_steps(res)


def test_identity_gate_show_rc_refuses_the_push(tmp_path, monkeypatch):
    """A red git show in the identity gate refuses instead of skipping the commit."""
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
    monkeypatch.setattr(dw, '_ship_release_lock_acquire',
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
    monkeypatch.setattr(dw, 'claude_plugin_venv_release_build',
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
    monkeypatch.setattr(dw, 'claude_plugin_venv_release_build',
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
    monkeypatch.setattr(dw, '_ship_release_lock_still',
                        lambda handle, path: 'lock was replaced')

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    row = _row(res, 'switch')
    assert row['result'] == 'failed' and row['reason'] == 'lock_replaced'
    assert 'lock was replaced' in row['detail']
    _no_current(Path(res['data_dir']))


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
    real_switch = dw.claude_plugin_venv_release_switch
    calls = []

    def switch(data_dir, stamp):
        calls.append(stamp)
        if len(calls) == 2:
            return {'ok': False, 'error': 'rollback broke'}
        return real_switch(data_dir, stamp)

    monkeypatch.setattr(dw, 'claude_plugin_venv_release_switch', switch)
    _FAKE_RELEASE_FLAGS['live_red'] = True

    res = _ship(repo, tmp_path, update=True)

    assert not res['ok']
    assert len(calls) == 2
    row = _row(res, 'rollback')
    assert row['result'] == 'failed' and row['reason'] == 'rollback_failed'
    assert f'rollback switch to {old_stamp} failed: rollback broke' in row['detail']
    assert ds._ship_current_stamp(data) == res['release']['stamp']


def test_second_run_resets_a_failed_attempts_services(tmp_path):
    """A failed attempt's stored services do not survive into a build-failed re-run."""
    repo, _remote = _make_repo(tmp_path)
    _FAKE_RELEASE_FLAGS['switch_fail'] = True
    first = _ship(repo, tmp_path, update=True)
    assert not first['ok']
    assert _row(first, 'switch')['result'] == 'failed'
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


def _discover_run(monkeypatch, payload):
    """Make the service-record discovery seam in dw answer `payload`."""
    real_run = dw.deploy_integrate_shared_run

    def run(argv, **kwargs):
        if len(argv) > 2 and argv[1] == '-c' and 'systemd_service_record_discover' in str(argv[2]):
            return payload
        return real_run(argv, **kwargs)

    monkeypatch.setattr(dw, 'deploy_integrate_shared_run', run)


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


def test_live_check_pid_change_rolls_back_with_no_previous(tmp_path, monkeypatch):
    """A service whose MainPID changes between live reads fails live_check and rollback."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record('new', command='new-serve',
                                                          may_restart=True)])
    real_show = dw._ship_unit_show
    real_apply = dw._ship_service_apply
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

    monkeypatch.setattr(dw, '_ship_unit_show', show)
    monkeypatch.setattr(dw, '_ship_service_apply', apply)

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
    real_run = dw.deploy_integrate_shared_run

    def run(argv, **kwargs):
        if len(argv) > 2 and argv[1:3] == ['plugin', 'update']:
            return {'rc': None, 'out': 'slow', 'timeout': True}
        return real_run(argv, **kwargs)

    monkeypatch.setattr(dw, 'deploy_integrate_shared_run', run)

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    assert _row(res, 'switch')['result'] == 'ok'
    row = _row(res, 'publish')
    assert row['result'] == 'failed' and row['reason'] == 'publish_timeout'
    assert res['release']['result'] == 'checked'
    assert ds._ship_current_stamp(Path(res['data_dir'])) == res['release']['stamp']


def test_publish_stale_commit_after_update_is_named(tmp_path, monkeypatch):
    """When the installed commit after update is not the head, publish names both."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    _feature(repo)
    _registry(tmp_path / 'claude', 'demo@demo', '0' * 40, '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    real_info = dw.deploy_plugin_installed_info
    calls = []

    def info(main, claude_home=None):
        got = real_info(main, claude_home)
        calls.append(got)
        if len(calls) == 2:
            return {**got, 'installed': True, 'commit': 'a' * 40, 'version': '0.9.0'}
        return got

    monkeypatch.setattr(dw, 'deploy_plugin_installed_info', info)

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
    real_info = dw.deploy_plugin_installed_info
    calls = []

    def info(main, claude_home=None):
        got = real_info(main, claude_home)
        calls.append(got)
        if len(calls) == 2:
            return {**got, 'installed': True, 'commit': '', 'version': ''}
        return got

    monkeypatch.setattr(dw, 'deploy_plugin_installed_info', info)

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


def test_status_for_a_non_plugin_repo_with_no_services(tmp_path):
    """A non-plugin repo reports not a plugin, no services and no pins, read-only."""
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
    real_info = dw.deploy_plugin_installed_info
    calls = []

    def info(main, claude_home=None):
        got = real_info(main, claude_home)
        calls.append(got)
        if len(calls) == 2:
            return {**got, 'installed': False, 'commit': '', 'version': ''}
        return got

    monkeypatch.setattr(dw, 'deploy_plugin_installed_info', info)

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
    real_info = dw.deploy_plugin_installed_info
    calls = []

    def info(main, claude_home=None):
        got = real_info(main, claude_home)
        calls.append(got)
        if len(calls) == 2:
            return {**got, 'installed': True, 'commit': '', 'version': '9.9.9'}
        return got

    monkeypatch.setattr(dw, 'deploy_plugin_installed_info', info)

    res = _ship(repo, tmp_path, ['feature'], push=True)

    assert not res['ok']
    row = _row(res, 'publish')
    assert row['result'] == 'failed' and row['reason'] == 'plugin_stale'
    assert 'installed version 9.9.9 != manifest' in row['detail']
    assert res['release']['result'] == 'checked'
