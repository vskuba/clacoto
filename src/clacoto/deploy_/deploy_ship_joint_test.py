"""Tests of the joint release: prepare, one check, one push, one switch and publish resume.

Search: joint release tests, several packages in one release, joint check tests, joint push
tests, joint publish resume.
"""
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from clacoto.deploy_ import deploy_command
from clacoto.deploy_ import deploy_ship_joint_release as joint_run
from clacoto.deploy_ import deploy_ship_joint as joint
from clacoto.pipeline_ import pipeline_joint
from clacoto.pipeline_.pipeline import PipelineStop

_IDENTITY = {
    'GIT_AUTHOR_NAME': 'Test', 'GIT_AUTHOR_EMAIL': 'test@example.com',
    'GIT_COMMITTER_NAME': 'Test', 'GIT_COMMITTER_EMAIL': 'test@example.com',
}


def test_joint_prepare_keeps_prepared_refs_and_writes_no_tags(tmp_path):
    """Prepare makes two commits, pins the core sha into both plugins, and leaves tags to release."""
    # fixture is built inside the test to avoid a module-level tmp_path fixture
    monkeypatch = pytest.MonkeyPatch()
    try:
        fx = _fixture(tmp_path, monkeypatch)
    finally:
        monkeypatch.undo()
    rec = fx['record']
    core, shared = rec['core'], rec['shared']
    assert _git(fx['core'], 'rev-parse', rec['ref']) == core['sha']
    assert _git(fx['shared'], 'rev-parse', rec['ref']) == shared['sha']
    assert _git(Path(core['worktree']), 'rev-parse', 'HEAD') == core['sha']
    assert _git(Path(shared['worktree']), 'rev-parse', 'HEAD') == shared['sha']
    assert core['version'] == '0.1.1'
    for plugin in shared['plugins']:
        folder = Path(shared['worktree']) / plugin['folder']
        pyproject = (folder / 'pyproject.toml').read_text(encoding='utf-8')
        pinned = (folder / 'requirements-pinned.txt').read_text(encoding='utf-8')
        assert core['sha'] in pyproject and core['sha'] in pinned
        assert 'clacoto>=0.1.1' in pyproject
        assert _git(fx['shared'], 'tag', '-l') == ''
        assert plugin['version'] == '0.1.1'
    assert _git(fx['core'], 'tag', '-l') == ''


def test_joint_check_runs_every_suite_once_against_the_core_commit(tmp_path, monkeypatch):
    """Core and both plugins check once; core dependents skip the released plugins; marks hold."""
    fx = _fixture(tmp_path, monkeypatch)
    res, calls = _fake_check(monkeypatch, fx['record'], fx['data'], fx['claude'])
    assert res['ok'], res['error']
    checked = [one for one in calls if 'branch' in one]
    assert sorted(one['branch'] for one in checked) == sorted(
        ['core', 'shared-plugin-a', 'shared-plugin-b'])
    core_sha = fx['record']['core']['sha']
    core_wt = fx['record']['core']['worktree']
    for one in checked:
        assert str(one['base_repo']) == core_wt
        assert one['base_sha'] == core_sha
    dependent = [one for one in calls if 'dependent' in one]
    assert dependent == [{'dependent': 'core', 'skip_roots': ['plugin-a', 'plugin-b']}]
    record = joint.deploy_ship_joint_record_read(fx['data'], 'core')
    assert record['check']['ok'] is True
    for name, sha in (('core', fx['record']['core']['sha']),
                      ('shared', fx['record']['shared']['sha'])):
        mark = json.loads((fx['data'] / 'checked' / f'{name}.json').read_text(encoding='utf-8'))
        assert mark['sha'] == sha
        assert mark['prepared']['core']['sha'] == fx['record']['core']['sha']
        assert mark['prepared']['shared']['sha'] == fx['record']['shared']['sha']


def test_joint_check_red_plugin_fails_the_check_and_pushes_nothing(tmp_path, monkeypatch):
    """One red plugin suite fails the joint check; the release refuses and both origins stay put."""
    fx = _fixture(tmp_path, monkeypatch)
    res, _calls = _fake_check(monkeypatch, fx['record'], fx['data'], fx['claude'],
                              red='shared-plugin-b')
    assert not res['ok']
    assert any(row.get('repo') == 'shared-plugin-b' and row['result'] == 'fail'
               for row in res['steps'])
    record = joint.deploy_ship_joint_record_read(fx['data'], 'core')
    assert record['check']['ok'] is False
    assert not (fx['data'] / 'checked' / 'core.json').exists()
    switched = []
    monkeypatch.setattr(joint_run, 'pipeline_switch_run',
                        lambda *a, **k: switched.append(1) or True)
    failed = joint_run.deploy_ship_joint_release_run(
        fx['core'], ['feature'], fx['specs'], push=True,
        worktree_root=fx['root'] / 'base', data_dir=fx['data'], claude_home=fx['claude'])
    assert not failed['ok']
    assert switched == []
    assert _git(fx['core_bare'], 'rev-parse', 'master') == fx['core_base']
    assert _git(fx['shared_bare'], 'rev-parse', 'master') == fx['shared_base']


def test_joint_release_pushes_both_and_resumes_after_second_push_fails(tmp_path, monkeypatch):
    """Core+tags push atomically; a refused shared push leaves live untouched; --resume finishes."""
    fx = _fixture(tmp_path, monkeypatch)
    res, _calls = _fake_check(monkeypatch, fx['record'], fx['data'], fx['claude'])
    assert res['ok'], res['error']
    switched = []
    monkeypatch.setattr(joint_run, 'pipeline_switch_run',
                        lambda *a, **k: switched.append(k.get('joint_record')) or True)
    hook = fx['shared_bare'] / 'hooks' / 'pre-receive'
    hook.write_text('#!/bin/sh\nexit 1\n', encoding='utf-8')
    hook.chmod(0o755)
    failed = joint_run.deploy_ship_joint_release_run(
        fx['core'], ['feature'], fx['specs'], push=True,
        worktree_root=fx['root'] / 'base', data_dir=fx['data'], claude_home=fx['claude'])
    assert not failed['ok']
    assert switched == []
    assert _git(fx['core_bare'], 'rev-parse', 'master') == fx['record']['core']['sha']
    assert _git(fx['shared_bare'], 'rev-parse', 'master') == fx['shared_base']
    hook.unlink()
    again = joint_run.deploy_ship_joint_release_run(
        fx['core'], ['feature'], fx['specs'], resume=True,
        worktree_root=fx['root'] / 'base', data_dir=fx['data'], claude_home=fx['claude'])
    assert again['ok'], again['error']
    assert len(switched) == 1
    assert _git(fx['shared_bare'], 'rev-parse', 'master') == fx['record']['shared']['sha']
    for plugin in fx['record']['shared']['plugins']:
        for tag in plugin['tags']:
            assert _git(fx['shared_bare'], 'rev-parse', f'refs/tags/{tag}^{{commit}}') \
                == plugin['commit']
    for row in fx['record']['core']['releases']:
        assert _git(fx['core_bare'], 'rev-parse', f'refs/tags/{row["tag"]}^{{commit}}') \
            == row['commit']


def test_joint_release_refuses_origin_moved_after_check(tmp_path, monkeypatch):
    """A default branch moved after the check refuses the joint release before any push."""
    fx = _fixture(tmp_path, monkeypatch)
    res, _calls = _fake_check(monkeypatch, fx['record'], fx['data'], fx['claude'])
    assert res['ok'], res['error']
    moved = fx['root'] / 'moved'
    _git(fx['root'], 'clone', '-q', str(fx['core_bare']), str(moved))
    _git(moved, 'checkout', '-q', 'master')
    _write(moved / 'moved.txt', 'moved\n')
    _commit(moved, 'moved after check')
    _git(moved, 'push', '-q', 'origin', 'master')
    switched = []
    monkeypatch.setattr(joint_run, 'pipeline_switch_run',
                        lambda *a, **k: switched.append(1) or True)
    failed = joint_run.deploy_ship_joint_release_run(
        fx['core'], ['feature'], fx['specs'], push=True,
        worktree_root=fx['root'] / 'base', data_dir=fx['data'], claude_home=fx['claude'])
    assert not failed['ok']
    assert 'prepared base' in failed['error']
    assert switched == []
    assert _git(fx['shared_bare'], 'rev-parse', 'master') == fx['shared_base']


def test_joint_publish_failure_names_old_plugins_and_resume_updates_only_them(
        tmp_path, monkeypatch):
    """A failed plugin copy is named; the resume updates only the copies still old."""
    fx = _fixture(tmp_path, monkeypatch)
    record = fx['record']
    core_sha = record['core']['sha']
    shared_sha = record['shared']['sha']
    plugin_commits = {one['name']: one['commit'] for one in record['shared']['plugins']}
    state = {
        'clacoto@clacoto': {'commit': fx['core_base'], 'version': '0.1.0'},
        'plugin-a@plugin-a': {'commit': fx['shared_base'], 'version': '0.1.0'},
        'plugin-b@plugin-b': {'commit': fx['shared_base'], 'version': '0.1.0'},
    }
    old = {key: dict(value) for key, value in state.items()}
    calls = []
    fail = {'key': 'plugin-b@plugin-b'}

    def identity(main):
        name = Path(main).name if Path(main).name != 'core-joint' else 'clacoto'
        if name == 'core-joint':
            name = 'clacoto'
        return {'plugin': name, 'marketplace': name, 'key': f'{name}@{name}',
                'version': '0.1.1', 'plugin_repo': True, 'manifest': {}}

    def installed(main, claude_home=None):
        key = identity(main)['key']
        row = state[key]
        return {'installed': True, 'key': key, 'commit': row['commit'],
                'version': row['version'], 'error': ''}

    def command(argv, cwd=None, env=None, log=None, timeout=None):
        if argv[:3] == ['claude', 'plugin', 'marketplace']:
            return {'rc': 0, 'out': '', 'timeout': False}
        key = argv[3] if argv[:3] == ['claude', 'plugin', 'update'] else ''
        calls.append(key)
        if key == fail['key']:
            return {'rc': 3, 'out': 'fake update failed', 'timeout': False}
        commit = (core_sha if cwd == Path(record['core']['worktree']) and key == 'clacoto@clacoto'
                  else plugin_commits.get(key.split('@')[0], shared_sha))
        state[key] = {'commit': commit, 'version': '0.1.1'}
        return {'rc': 0, 'out': 'updated', 'timeout': False}

    monkeypatch.setattr(pipeline_joint, 'deploy_plugin_identity', identity)
    monkeypatch.setattr(pipeline_joint, 'deploy_plugin_installed_info', installed)
    monkeypatch.setattr(pipeline_joint, 'deploy_command_run', command)
    marked = []
    monkeypatch.setattr(pipeline_joint.deploy_ship_release, '_ship_after_mark',
                        lambda *args: marked.append(args) or 'marked')
    payload = {'stamp': 's', 'result': 'checked'}

    def run():
        return SimpleNamespace(
            joint_record=record, claude_home=fx['claude'], log=deploy_command.DeployCommandLog(None),
            res={'steps': [], 'commands': []}, profile={}, dry_run=False, data_dir=fx['data'],
            payload=payload)

    with pytest.raises(PipelineStop) as bad:
        pipeline_joint.pipeline_joint_publish(run())
    assert 'plugin-b@plugin-b' in str(bad.value)
    assert 'plugins still old: plugin-b@plugin-b' in str(bad.value)
    assert state['clacoto@clacoto']['commit'] == core_sha
    assert state['plugin-a@plugin-a']['commit'] == plugin_commits['plugin-a']
    assert state['plugin-b@plugin-b'] == old['plugin-b@plugin-b']
    assert marked == []
    calls.clear()
    fail['key'] = ''
    pipeline_joint.pipeline_joint_publish(run())
    assert calls == ['plugin-b@plugin-b']
    assert state['plugin-b@plugin-b']['commit'] == plugin_commits['plugin-b']
    assert len(marked) == 1


def test_joint_check_without_a_data_dir_uses_the_runtime_folder(tmp_path, monkeypatch):
    """The command passes an empty data directory: the check must resolve it, not take the cwd."""
    seen = []
    claude = tmp_path / 'claude'
    monkeypatch.delenv('CLAUDE_PLUGIN_DATA', raising=False)
    monkeypatch.setattr(joint, 'deploy_ship_joint_prepare', lambda *_a, **_k: {'name': 'core'})
    monkeypatch.setattr(pipeline_joint, 'pipeline_joint_check',
                        lambda _record, data, **_k: seen.append(data) or {'ok': True})
    pipeline_joint.pipeline_joint_prepare_check(tmp_path, [], [], data_dir='', claude_home=claude)
    assert seen == [joint_run._ship_data_dir('', claude)]
    assert claude in seen[0].parents


def _git(repo, *args):
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True,
                          text=True, env={**os.environ, **_IDENTITY}, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def _commit(repo, message):
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', message)


def _bare(root, name):
    path = root / f'{name}.git'
    path.mkdir(parents=True)
    _git(path, 'init', '-q', '--bare')
    return path


def _fixture(tmp_path, monkeypatch):
    """Two real repositories: core and a shared repo holding two plugins, with bare origins."""
    root = tmp_path / 'joint'
    root.mkdir()
    core = root / 'core'
    core.mkdir()
    _git(core, 'init', '-q', '-b', 'master')
    _write(core / 'pyproject.toml',
           '[project]\nname = "clacoto"\nversion = "0.1.0"\ndependencies = []\n')
    _write(core / '.claude-plugin' / 'plugin.json',
           json.dumps({'name': 'clacoto', 'version': '0.1.0'}) + '\n')
    _write(core / '.clacoto' / 'dsh.json',
           json.dumps({'identity_name': 'Test', 'identity_email': 'test@example.com'}) + '\n')
    _commit(core, 'base')
    core_bare = _bare(root, 'core')
    _git(core, 'remote', 'add', 'origin', str(core_bare))
    _git(core, 'remote', 'add', 'github', 'https://github.com/example/core.git')
    _git(core, 'push', '-q', '-u', 'origin', 'master')
    core_base = _git(core, 'rev-parse', 'master')
    _git(core, 'checkout', '-qb', 'feature')
    _write(core / 'feature.txt', 'one\n')
    _commit(core, 'core feature')
    _git(core, 'checkout', '-q', 'master')

    shared = root / 'shared'
    shared.mkdir()
    _git(shared, 'init', '-q', '-b', 'master')
    for name in ('plugin-a', 'plugin-b'):
        folder = shared / name
        _write(folder / 'pyproject.toml',
               f'[project]\nname = "{name}"\nversion = "0.1.0"\n'
               'dependencies = ["clacoto>=0.1.0"]\n\n'
               '[tool.uv.sources]\n'
               f'clacoto = {{ git = "https://github.com/example/core", '
               f'rev = "{core_base}" }}\n')
        _write(folder / 'requirements-pinned.txt',
               f'clacoto @ git+https://github.com/example/core@{core_base}\n')
        _write(folder / 'uv.lock', 'version = 1\n')
        _write(folder / '.claude-plugin' / 'plugin.json',
               json.dumps({'name': name, 'version': '0.1.0'}) + '\n')
        _write(folder / '.clacoto' / 'dsh.json',
               json.dumps({'identity_name': 'Test',
                           'identity_email': 'test@example.com'}) + '\n')
        _write(folder / 'base.txt', 'base\n')
    _commit(shared, 'plugins base')
    shared_bare = _bare(root, 'shared')
    _git(shared, 'remote', 'add', 'origin', str(shared_bare))
    _git(shared, 'push', '-q', '-u', 'origin', 'master')
    shared_base = _git(shared, 'rev-parse', 'master')
    for name in ('plugin-a', 'plugin-b'):
        _git(shared, 'checkout', '-qb', name)
        _write(shared / name / 'feature.txt', 'one\n')
        _commit(shared, f'{name} feature')
        _git(shared, 'checkout', '-q', 'master')

    bin_dir = root / 'bin'
    bin_dir.mkdir()
    uv = bin_dir / 'uv'
    uv.write_text('#!/bin/sh\nif [ "$1" = "lock" ]; then touch uv.lock; fi\nexit 0\n')
    uv.chmod(0o755)
    monkeypatch.setenv('PATH', f'{bin_dir}{os.pathsep}{os.environ.get("PATH", "")}')
    data = root / 'data'
    specs = [f'{shared / name}:{name}' for name in ('plugin-a', 'plugin-b')]
    record = joint.deploy_ship_joint_prepare(
        core, ['feature'], specs, worktree_root=root / 'base', data_dir=data)
    return {'root': root, 'core': core, 'core_bare': core_bare, 'shared': shared,
            'shared_bare': shared_bare, 'core_base': core_base,
            'shared_base': shared_base, 'data': data, 'specs': specs,
            'record': record, 'claude': root / 'claude'}


def _fake_check(monkeypatch, record, data, claude, *, red=None):
    calls = []

    def checks(res, main, profile, no_smoke, base, **kwargs):
        calls.append({'branch': res['repo'], 'main': str(main),
                      'base_repo': kwargs.get('base_repo'),
                      'base_sha': kwargs.get('base_sha')})
        if red and res['repo'] == red:
            deploy_command.deploy_command_step_row(
                res, 'test', 0.0, 'fail', 'red suite', reason='check_failed', error='red suite')
            raise RuntimeError('test failed (rc 1)')
        deploy_command.deploy_command_step_row(res, 'checks', 0.0, 'ok', 'fake suite')

    def dependent(res, main, base, skip_roots=None):
        calls.append({'dependent': res['repo'], 'skip_roots': list(skip_roots or [])})
        deploy_command.deploy_command_step_row(res, 'dependent', 0.0, 'skip', 'fake')

    def downstream(res, main, profile, base):
        deploy_command.deploy_command_step_row(res, 'downstream', 0.0, 'skip', 'fake')

    def step(name):
        def run(_own):
            return 'fake ' + name
        return run

    monkeypatch.setattr(pipeline_joint, '_checks', checks)
    monkeypatch.setattr(pipeline_joint, '_dependent', dependent)
    monkeypatch.setattr(pipeline_joint, '_downstream', downstream)
    monkeypatch.setattr(pipeline_joint, 'pipeline_step_lock', step('lock'))
    monkeypatch.setattr(pipeline_joint, 'pipeline_step_environment', step('environment'))
    monkeypatch.setattr(pipeline_joint, 'pipeline_step_services', step('services'))
    monkeypatch.setattr(pipeline_joint, 'pipeline_step_data', step('data'))
    res = pipeline_joint.pipeline_joint_check(
        record, data, claude_home=claude, worktree_root=record['core']['worktree'])
    return res, calls
