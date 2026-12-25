"""Tests for `deploy_ship`: command flow, landing, push gates, locking and dry runs."""
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
import pytest
import clacoto.deploy_.deploy_ship as ds
import clacoto.deploy_.deploy_ship_switch as dw
import clacoto.deploy_.deploy_ship_release as dl
import clacoto.deploy_.deploy_ship_pins as dp
from claude_plugin import claude_plugin_venv
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord
from clacoto.deploy_.deploy_lint import _DEPLOY_LINT_RULES
from clacoto.deploy_.deploy_ship_test_helpers import *  # noqa: F401,F403

def test_no_push_without_flag_stops_after_land_and_resume_pushes(tmp_path):
    """Without --push only the local default branch moves; --resume --push sends it and verifies."""
    repo, remote = _make_repo(tmp_path)
    old_remote = _git(remote, 'rev-parse', 'master')
    _feature(repo)
    claude = tmp_path / 'claude'

    res = ds.deploy_ship(repo, ['feature'], worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert res['ok'], res['error']
    assert _git(repo, 'rev-parse', 'master') != old_remote
    assert _git(remote, 'rev-parse', 'master') == old_remote
    push = _row(res, 'push')
    assert push['result'] == 'skipped' and push['reason'] == 'push_required'
    assert '--resume --push' in res['next']
    assert Path(res['log']).is_file()
    assert 'deploy_integrate' in ds.deploy_ship_format(res) or 'next:' in ds.deploy_ship_format(res)

    resumed = ds.deploy_ship(repo, None, push=True, resume=True,
                             worktree_root=tmp_path / 'base', claude_home=claude)

    assert resumed['ok'], resumed['error']
    assert _git(remote, 'rev-parse', 'master') == _git(repo, 'rev-parse', 'master')
    assert _row(resumed, 'integrate')['result'] == 'skipped'
    assert _row(resumed, 'push')['result'] == 'ok'
    assert 'pushed' in _row(resumed, 'push')['detail']
    assert '$ git -C' in Path(resumed['log']).read_text(encoding='utf-8')

def test_push_sends_the_release_tag_atomically_with_the_default_branch(tmp_path, monkeypatch):
    """A landed release pushes its tag together with the default branch under one atomic push."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)

    res = ds.deploy_ship(repo, ['feature'], push=True,
                         worktree_root=tmp_path / 'base', claude_home=tmp_path / 'claude')

    assert res['ok'], res['error']
    tag = _git(repo, 'describe', '--tags', '--exact-match', res['head'])
    assert _git(remote, 'rev-parse', 'master') == res['head']
    assert _git(remote, 'rev-parse', f'refs/tags/{tag}^{{commit}}') == res['head']
    log = Path(res['log']).read_text(encoding='utf-8')
    assert 'push --atomic' in log and f'refs/tags/{tag}' in log


def test_remote_tag_at_another_commit_stops_before_the_release_switches(tmp_path, monkeypatch):
    """An existing remote tag on a foreign commit refuses the push before any release step."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    landed = ds.deploy_ship(repo, ['feature'], worktree_root=tmp_path / 'base',
                            claude_home=tmp_path / 'claude')
    assert landed['ok'], landed['error']
    head = _git(repo, 'rev-parse', 'master')
    tag = _git(repo, 'describe', '--tags', '--exact-match', head)
    old = _git(remote, 'rev-parse', 'master')
    _git(remote, 'tag', '-a', tag, '-m', 'foreign release', old)

    res = ds.deploy_ship(repo, None, push=True, resume=True,
                         worktree_root=tmp_path / 'base', claude_home=tmp_path / 'claude')

    assert not res['ok']
    push = _row(res, 'push')
    assert push['result'] == 'failed' and push['reason'] == 'tag_conflict'
    assert tag in push['detail']
    assert not any(one['step'] in ('release_list', 'build', 'check', 'switch',
                                   'restart') for one in res['steps'])
    assert _git(remote, 'rev-parse', 'master') == old
    assert not (Path(res['data_dir']) / 'releases').exists() or not any(
        (Path(res['data_dir']) / 'releases').glob('*.json'))


def test_integrate_failure_is_nonzero_and_a_fixed_profile_resumes(tmp_path, monkeypatch):
    """A red integrate row stops the ship with a non-zero exit; fixing the check lets it land."""
    repo, remote = _make_repo(tmp_path, profile={'test': 'test "$CHECK_OK" = 1'})
    _feature(repo)
    original = ds.deploy_integrate

    def full_integrate(*args, **kwargs):
        kwargs['fast'] = False
        return original(*args, **kwargs)

    monkeypatch.setattr(ds, 'deploy_integrate', full_integrate)
    monkeypatch.setenv('CHECK_OK', '0')
    before = _git(repo, 'rev-parse', 'master')
    failed = _cli(repo, 'feature', worktree_root=tmp_path / 'base')
    assert failed == 1
    assert _git(repo, 'rev-parse', 'master') == before
    assert _git(remote, 'rev-parse', 'master') == before
    monkeypatch.setenv('CHECK_OK', '1')
    again = ds.deploy_ship(repo, ['feature'], worktree_root=tmp_path / 'base',
                           claude_home=tmp_path / 'claude')

    assert again['ok'], again['error']
    assert _row(again, 'integrate')['result'] == 'ok'
    assert _git(remote, 'rev-parse', 'master') == _git(remote, 'rev-parse', 'master')
    assert _row(again, 'push')['reason'] == 'push_required'

def test_diverged_remote_is_refused_not_forced(tmp_path):
    """A remote that moved independently is not an ancestor: push fails, remote stays untouched."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    landed = ds.deploy_ship(repo, ['feature'], worktree_root=tmp_path / 'base',
                            claude_home=tmp_path / 'claude')
    assert landed['ok'], landed['error']
    other = tmp_path / 'other'
    subprocess.run(['git', 'clone', '-q', str(remote), str(other)], check=True)
    _commit(other, 'other.txt', 'lines\n', 'remote moved', identity=_IDENTITY)
    _git(other, 'push', '-q', 'origin', 'master')
    moved = _git(remote, 'rev-parse', 'master')

    res = ds.deploy_ship(repo, None, push=True, resume=True,
                         worktree_root=tmp_path / 'base', claude_home=tmp_path / 'claude')

    assert not res['ok']
    push = _row(res, 'push')
    assert push['result'] == 'failed' and push['reason'] == 'diverged_remote'
    assert 'not an ancestor' in push['detail']
    assert _git(remote, 'rev-parse', 'master') == moved
    assert _git(repo, 'rev-parse', 'master') != moved

def test_push_gate_checks_identity_of_commits_since_remote(tmp_path):
    """The profile identity gate reads the unpushed range and refuses a foreign author."""
    repo, remote = _make_repo(tmp_path, profile={'identity_email': 'author@example.com',
                                                 'identity_name': 'Test Author'})
    base = _git(repo, 'rev-parse', 'master')
    _commit(repo, 'bad.txt', 'one\n', 'foreign author',
            identity={**_IDENTITY, 'GIT_AUTHOR_EMAIL': 'stranger@example.com'})
    head = _git(repo, 'rev-parse', 'master')
    profile = ds.deploy_integrate_profile(repo)
    log = ds.DeployLog(None)

    ok, reason, tail = ds._ship_push_gates(repo, profile, base, head, log)

    assert not ok
    assert 'identity mismatch' in reason
    assert 'stranger@example.com' in reason
    assert 'stranger@example.com' in tail

def test_publish_failure_is_nonzero_and_resume_updates_the_plugin(tmp_path, monkeypatch):
    """Fake claude failing on `plugin update` fails publish (exit 1); resume retries and verifies."""
    repo, remote = _make_repo(tmp_path, plugin=True)
    _feature(repo)
    old = _git(repo, 'rev-parse', 'master')
    claude = tmp_path / 'claude'
    _registry(claude, 'demo@demo', old, '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    monkeypatch.setenv('FAKE_CLAUDE_FAIL', '1')
    failed = _cli(repo, 'feature', '--push', worktree_root=tmp_path / 'base',
                  claude_home=claude)
    assert failed == 1
    monkeypatch.delenv('FAKE_CLAUDE_FAIL', raising=False)
    again = ds.deploy_ship(repo, None, push=True, resume=True,
                           worktree_root=tmp_path / 'base', claude_home=claude)

    assert again['ok'], again['error']
    publish = _row(again, 'publish')
    assert publish['result'] == 'ok'
    head = _git(repo, 'rev-parse', 'master')
    data = json.loads((claude / 'plugins' / 'installed_plugins.json').read_text(encoding='utf-8'))
    assert data['plugins']['demo@demo'][0]['gitCommitSha'] == head
    assert _git(remote, 'rev-parse', 'master') == head

def test_privacy_gate_refuses_push_and_resume_pushes_after_it_clears(tmp_path, monkeypatch):
    """The privacy precheck gates the push; a stop fails the row and the next resume pushes."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setattr(ds, 'deploy_precheck',
                        lambda main, only=(): [{'level': 'stop', 'where': 'secret.txt',
                                                'what': 'private word found'}])
    failed = ds.deploy_ship(repo, ['feature'], push=True,
                            worktree_root=tmp_path / 'base',
                            claude_home=tmp_path / 'claude')

    assert not failed['ok']
    push = _row(failed, 'push')
    assert push['result'] == 'failed' and push['reason'] == 'push_gate_failed'
    assert 'private word found' in push['detail']
    assert _git(remote, 'rev-parse', 'master') != _git(repo, 'rev-parse', 'master')
    assert 'secret.txt' in Path(failed['log']).read_text(encoding='utf-8')

    monkeypatch.setattr(ds, 'deploy_precheck', lambda main, only=(): [])
    again = ds.deploy_ship(repo, None, push=True, resume=True,
                           worktree_root=tmp_path / 'base',
                           claude_home=tmp_path / 'claude')

    assert again['ok'], again['error']
    assert _row(again, 'push')['result'] == 'ok'
    assert _git(remote, 'rev-parse', 'master') == _git(repo, 'rev-parse', 'master')

def test_release_lock_is_one_data_dir_flock_and_names_the_holder(tmp_path, monkeypatch):
    """Landings of two repos run in parallel; a second release waits nowhere and names the holder."""
    first_repo, _first_remote = _make_repo(tmp_path, name='first')
    second_repo, _second_remote = _make_repo(tmp_path, name='second')
    _feature(first_repo)
    _feature(second_repo)
    _fake_bins(tmp_path, monkeypatch)
    data_dir = tmp_path / 'runtime-data'
    entered, release = threading.Event(), threading.Event()
    old_build = dw.claude_plugin_venv_release_build

    def blocking_build(data, payload, timeout=None):
        if not entered.is_set():
            entered.set()
            assert release.wait(10)
        return old_build(data, payload, timeout=timeout)

    monkeypatch.setattr(dw, 'claude_plugin_venv_release_build', blocking_build)
    first = {}

    def run_first():
        first['res'] = ds.deploy_ship(first_repo, ['feature'], push=True,
                                      worktree_root=tmp_path / 'base-first',
                                      claude_home=tmp_path / 'claude', data_dir=data_dir)

    worker = threading.Thread(target=run_first)
    worker.start()
    assert entered.wait(10)
    second = ds.deploy_ship(second_repo, ['feature'], push=True,
                            worktree_root=tmp_path / 'base-second',
                            claude_home=tmp_path / 'claude', data_dir=data_dir)
    release.set()
    worker.join(10)

    assert not worker.is_alive()
    assert first['res']['ok'], first['res']['error']
    assert not second['ok']
    assert _row(second, 'lock')['result'] == 'failed'
    assert 'another release is running' in second['error']
    assert 'pid' in second['error']
    # The second repo landed while the first held the release lock.
    assert _row(second, 'integrate')['result'] == 'ok'
    assert _row(second, 'push')['result'] == 'ok'
    assert first['res']['lock'] == str(data_dir / 'ship.lock')

def test_dry_run_prints_every_command_and_changes_nothing(tmp_path, monkeypatch):
    """--dry-run plans integrate/push/publish/restart/pins, yet no file, lock, log or branch moves."""
    base, base_remote = _make_repo(tmp_path, name='base', plugin=True)
    old = _git(base, 'rev-parse', 'master')
    _git(base, 'remote', 'add', 'github', 'https://github.com/example/base')
    _feature(base)
    head = _git(base, 'rev-parse', 'master')
    remote_before = _git(base_remote, 'rev-parse', 'master')
    consumer, consumer_remote = _make_consumer(tmp_path, name='consumer', old=old)
    claude = tmp_path / 'claude'
    _registry(claude, 'base@base', old, '0.9.0')
    log_path = tmp_path / 'fake-tools.log'
    monkeypatch.setenv('FAKE_TOOL_LOG', str(log_path))
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(base))
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setattr(dp, 'deploy_dependent_roots', lambda: [consumer])
    worktree_root = tmp_path / 'base-ship-scratch'
    profile = ds.deploy_integrate_profile(base)
    profile.update({
        'regen_goldens': 'echo golden > regenerated.txt',
    })
    _write_profile_file(base, **{k: v for k, v in profile.items()
                                 if k not in ('precheck', 'lint', 'test', 'smoke')})
    _git(base, 'add', '-A')
    _git(base, 'commit', '-qm', 'ship profile')
    head = _git(base, 'rev-parse', 'master')
    remote_before = _git(base_remote, 'rev-parse', 'master')
    consumer_before = _git(consumer, 'rev-parse', 'master')

    res = ds.deploy_ship(base, ['feature'], push=True, pins=True, dry_run=True,
                         worktree_root=worktree_root, claude_home=claude)

    assert res['ok'], res['error']
    assert res['log'] == '' and res['lock'] == ''
    assert not worktree_root.exists()
    assert not log_path.exists()
    assert _git(base, 'rev-parse', 'master') == head
    assert _git(base_remote, 'rev-parse', 'master') == remote_before
    assert _git(consumer, 'rev-parse', 'master') == consumer_before
    assert _git(consumer_remote, 'rev-parse', 'master') == consumer_before
    assert not _git(consumer, 'branch', '--list', f'ship-pins-{head[:12]}')
    text = '\n'.join(res['commands'])
    assert 'cct deploy_.deploy_integrate' in text
    assert 'git -C' in text and 'push' in text
    assert 'claude plugin marketplace update base' in text
    assert 'claude plugin update base@base' in text
    assert 'uv lock' in text
    assert all(one['result'] == 'skipped' for one in res['steps'])
    assert json.loads((claude / 'plugins' / 'installed_plugins.json').read_text(
        encoding='utf-8'))['plugins']['base@base'][0]['gitCommitSha'] == old

def test_no_refs_without_resume_is_a_nonzero_refusal(tmp_path):
    """A ship with no branch and no --resume fails before any lock/log or git write."""
    repo, remote = _make_repo(tmp_path)
    before = _git(repo, 'rev-parse', 'master')

    code = _cli(repo)

    assert code == 1
    assert _git(repo, 'rev-parse', 'master') == before
    assert _git(remote, 'rev-parse', 'master') == before

def test_push_sends_the_checked_sha_and_dry_run_shows_the_same_ref(tmp_path, monkeypatch):
    """A default branch that moves during the gate cannot add unchecked commits to the push."""
    repo, remote = _make_repo(tmp_path, name='dry')
    _commit(repo, 'ahead.txt', 'ahead\n', 'ahead commit')
    ahead = _git(repo, 'rev-parse', 'master')
    dry = ds.deploy_ship(repo, resume=True, push=True, dry_run=True,
                         worktree_root=tmp_path / 'dry-base', claude_home=tmp_path / 'dry-claude')
    assert dry['ok'], dry['error']
    assert any(f'{ahead}:refs/heads/master' in one for one in dry['commands'])
    assert not any(' master:master' in one or ' master:refs/heads/master' in one
                   for one in dry['commands'])

    race_repo, race_remote = _make_repo(tmp_path, name='race')
    _feature(race_repo)
    real_precheck = ds.deploy_precheck
    moved = []

    def moving_precheck(path, only=None):
        if not moved:
            _commit(race_repo, 'unchecked.txt', 'unchecked\n', 'unchecked commit')
            moved.append(_git(race_repo, 'rev-parse', 'master'))
        return real_precheck(path, only=only)

    monkeypatch.setattr(ds, 'deploy_precheck', moving_precheck)
    res = ds.deploy_ship(race_repo, ['feature'], push=True,
                         worktree_root=tmp_path / 'race-base',
                         claude_home=tmp_path / 'race-claude')
    assert not res['ok']
    checked = res['head']
    assert _git(race_remote, 'rev-parse', 'master') == checked
    assert moved and moved[0] != checked
    assert _git(race_repo, 'rev-parse', 'master') == moved[0]
    row = _row(res, 'deploy_lint')
    assert row['result'] == 'failed'
    assert 'release_tree_clean' in row['detail']
    assert not any(one['step'] == 'release_list' for one in res['steps'])


def test_a_softened_rule_stops_the_release_until_a_person_consents(tmp_path, monkeypatch):
    """The lock compares with the commit the machine runs, so a softening landed earlier and
    never released is still a loss; only the code for exactly these rules lets it through."""
    monkeypatch.delenv('LEKALO14_CONSENT', raising=False)
    repo, _remote = _make_repo(tmp_path)
    _commit(repo, 'tool.py', 'NAME = 1\nSIZE = 2\n', 'a file')
    _commit(repo, '.lekalo14/project.yaml', 'format: 1\n', 'project')
    rules = 'tool:\n  description: The tool\n  files: "tool.py"\n  anywhere:\n    contain: ["NAME = *", "SIZE = *"]\n'
    rest = ('other:\n  description: Everything else\n'
            '  files: ["**/*.txt", "**/*.toml", "**/*.json", "**/*.yaml"]\n')
    _commit(repo, '.lekalo14/patterns.yaml', rules + rest, 'rules')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'clacoto@clacoto', _git(repo, 'rev-parse', 'HEAD'), '0.1.0', repo)

    def lock():
        res = {'steps': []}
        done = ds._ship_pattern_lock_step(res, tmp_path / 'data', repo, claude, False)
        return done, res

    assert lock()[0], lock()[1]
    _commit(repo, '.lekalo14/patterns.yaml', rules.replace(', "SIZE = *"', '') + rest, 'soften')
    _commit(repo, 'tool.py', 'NAME = 1\n', 'a later landing')
    done, res = lock()
    assert not done and res['steps'][-1]['result'] == 'failed'
    code = re.search(r'LEKALO14_CONSENT=(\w+) cct deploy_.deploy_ship', res['consent'])
    assert code, res['consent']
    shown = ds.deploy_ship_format({**res, 'repo': 'demo', 'ok': False})
    assert res['consent'] in shown and 'BEFORE' in shown
    monkeypatch.setenv('LEKALO14_CONSENT', 'a' * len(code.group(1)))
    assert not lock()[0]
    monkeypatch.setenv('LEKALO14_CONSENT', code.group(1))
    assert lock()[0], lock()[1]
    monkeypatch.delenv('LEKALO14_CONSENT')
    _open_lock_keeps_its_base(tmp_path, monkeypatch, repo, claude, lock)


def test_the_lock_stands_before_the_release_list(tmp_path, monkeypatch):
    """A lost rule stops the whole command; nothing is built and the machine stays as it was."""
    repo, _remote = _make_repo(tmp_path)
    monkeypatch.setattr(ds, '_ship_deploy_lint_step', lambda *a: True)
    monkeypatch.setattr(ds, '_ship_live_commit', lambda *a: 'f' * 40)

    res = ds.deploy_ship(repo, resume=True, worktree_root=tmp_path / 'base',
                         claude_home=tmp_path / 'claude')

    assert not res['ok'] and 'pattern_lock stop' in res['error']
    assert not any(one['step'] in ('release_list', 'build') for one in res['steps'])


def test_the_report_says_switched_when_only_the_publish_failed(tmp_path):
    """After the link moved the machine is not "unchanged", whatever failed later."""
    res = {'repo': 'demo', 'steps': [{'step': 'switch', 'result': 'ok', 'sec': 0}],
           'release': {'result': 'checked', 'stamp': '0.2.0@aa'}, 'ok': False, 'error': 'x'}
    assert 'live: 0.2.0@aa (switched, not finished: --resume)' in ds.deploy_ship_format(res)


def test_machine_before_stop_keeps_the_release_from_starting(tmp_path, monkeypatch):
    """A `before` machine rule stop runs before the release list and changes nothing."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    for name in ('clacoto-one', 'clacoto-two'):
        (tmp_path / 'claude' / 'plugins' / 'data' / name / 'venvs').mkdir(parents=True)

    res = ds.deploy_ship(repo, ['feature'], push=True,
                         worktree_root=tmp_path / 'base', claude_home=tmp_path / 'claude')

    assert not res['ok']
    row = _row(res, 'machine_lint')
    assert row['result'] == 'failed' and 'one_core_data_folder' in row['detail']
    assert not any(one['step'] == 'release_list' for one in res['steps'])
    assert _git(repo, 'rev-parse', 'master') == _git(remote, 'rev-parse', 'master')


def test_harmless_leftovers_do_not_hold_a_release():
    """Old backups and plugin copies are named after a release; they never keep one from starting."""
    stages = {one[0]: one[2] for one in _DEPLOY_LINT_RULES}
    assert stages['no_bak_units'] == stages['plugin_copies_within_keep'] == 'after'


def test_machine_after_stop_is_named_and_the_release_stays_live(tmp_path, monkeypatch):
    """An `after` machine rule stop is reported by name without rolling the live release back."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    real_lint = ds.deploy_lint

    def lint(repo='', machine=False, data_dir='', claude_home=None, stage='',
             release_live=False):
        out = real_lint(repo=repo, machine=machine, data_dir=data_dir,
                        claude_home=claude_home, stage=stage,
                        release_live=release_live)
        if machine and stage == 'after':
            out.update(ok=False, result='stop', rules=[{
                'rule': 'current_generation_complete', 'status': 'stop',
                'findings': [{'file': 'venvs/current', 'fact': 'after test stop',
                              'fix': 'repair the generation'}]}])
        return out

    monkeypatch.setattr(ds, 'deploy_lint', lint)
    res = ds.deploy_ship(repo, ['feature'], push=True,
                         worktree_root=tmp_path / 'base', claude_home=tmp_path / 'claude')

    assert res['ok'], res['error']
    row = _row(res, 'machine_lint_after')
    assert row['result'] == 'failed' and 'current_generation_complete' in row['detail']
    assert 'current_generation_complete' in res['error']
    latest = sorted((Path(res['data_dir']) / 'releases').glob('*.json'))[-1]
    assert json.loads(latest.read_text(encoding='utf-8'))['result'] == 'live'


def test_identity_gate_refuses_when_rev_list_cannot_read(tmp_path, monkeypatch):
    """A failing git rev-list refuses the push instead of looking like an empty range."""
    repo, _remote = _make_repo(tmp_path)
    head = _git(repo, 'rev-parse', 'master')
    old = _git(repo, 'rev-parse', 'master~1')
    real_run = ds.git_command_run
    real_ask = ds.git_command_ask

    def broken_run(repo_arg, *args, **kwargs):
        if args and args[0] == 'rev-list':
            return 1, '', 'rev-list broke'
        return real_run(repo_arg, *args, **kwargs)

    def broken_ask(repo_arg, *args, **kwargs):
        if args and args[0] == 'rev-list':
            return ''
        return real_ask(repo_arg, *args, **kwargs)

    monkeypatch.setattr(ds, 'git_command_run', broken_run)
    monkeypatch.setattr(ds, 'git_command_ask', broken_ask)
    ok, reason, _tail = ds._ship_push_gates(
        repo, {'identity_email': 'author@example.com'}, old, head, ds.DeployLog(None))
    assert not ok
    assert 'cannot read' in reason

def test_identity_gate_refuses_when_show_line_does_not_parse(tmp_path, monkeypatch):
    """An unparseable git show answer refuses the push instead of skipping the commit."""
    repo, _remote = _make_repo(tmp_path)
    head = _git(repo, 'rev-parse', 'master')
    old = _git(repo, 'rev-parse', 'master~1')
    real_run = ds.git_command_run
    real_ask = ds.git_command_ask

    def broken_run(repo_arg, *args, **kwargs):
        if args and args[0] == 'show':
            return 0, 'not four fields', ''
        return real_run(repo_arg, *args, **kwargs)

    def broken_ask(repo_arg, *args, **kwargs):
        if args and args[0] == 'show':
            return 'not four fields'
        return real_ask(repo_arg, *args, **kwargs)

    monkeypatch.setattr(ds, 'git_command_run', broken_run)
    monkeypatch.setattr(ds, 'git_command_ask', broken_ask)
    ok, reason, _tail = ds._ship_push_gates(
        repo, {'identity_email': 'author@example.com'}, old, head, ds.DeployLog(None))
    assert not ok
    assert 'cannot parse' in reason


def _open_lock_keeps_its_base(tmp_path, monkeypatch, repo, claude, lock):
    """Shown and passed while open; closed again, the rule is still missed although a release went live."""
    import clacoto.deploy_.deploy_lekalo14 as dk
    mode = ['show']
    monkeypatch.setattr(dk, 'config_setting_get', lambda _key: mode[0])
    before = _git(repo, 'rev-parse', 'HEAD~2')
    done, res = lock()
    assert done and res['lost_rules'].passed and res['lost_rules'].base == before
    assert 'SIZE = *' in ds.deploy_ship_format({**res, 'repo': 'demo', 'ok': True})
    dk.deploy_lekalo14_lock_keep(tmp_path / 'data', repo.name, res['lost_rules'])
    monkeypatch.setattr(ds, '_ship_live_commit', lambda *_a: _git(repo, 'rev-parse', 'HEAD'))
    assert lock()[1]['lost_rules'].base == before, 'the release that lost the rule is not the measure'
    mode[0] = 'stop'
    done, res = lock()
    assert not done and 'LEKALO14_CONSENT=' in res['consent']
    dk.deploy_lekalo14_lock_keep(tmp_path / 'data', repo.name, dk.DeployLekalo14Lock(base=before))
    assert lock()[0], 'accepted under the closed lock: measured by the live commit again'
