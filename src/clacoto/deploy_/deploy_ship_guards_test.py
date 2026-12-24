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
