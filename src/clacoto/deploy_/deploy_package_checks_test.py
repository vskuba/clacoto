"""Tests for package working checks and the old-reads-new data proof.

Search: package check tests, old version reads new data test, temporary home data copy test,
broken check timeout test, package checks parallel test.
"""
import signal
import subprocess
import tempfile
import threading
from pathlib import Path

import clacoto.deploy_.deploy_package_checks as checks_module
from clacoto.deploy_.deploy_package_checks import (
    deploy_package_checks_run,
)
from clacoto_tools.check_.checks_record import CheckRecord, DataRecord


def test_broken_check_stops_and_names_package_and_check(tmp_path):
    """A red check stops with its package and check name, not its output."""
    new_python, _ = _env(tmp_path, 'new', {'bad': 'printf "private-output\\n"\nexit 3\n'})
    out = deploy_package_checks_run(
        [CheckRecord(name='red', command='bad', timeout=30.0, package='demo')],
        [], new_python, '', str(tmp_path))
    assert out['error']
    assert 'package demo check red failed' in out['error']
    assert 'exit code 3' in out['error']
    assert 'private-output' not in out['error']


def test_a_check_never_reaches_the_persons_tmux_server(tmp_path, monkeypatch):
    """The tmux session variables are dropped and the server folder is the temporary home's."""
    monkeypatch.setenv('TMUX', '/tmp/tmux-1/default,1,0')
    monkeypatch.setenv('TMUX_PANE', '%1')
    monkeypatch.setenv('TMUX_TMPDIR', '/tmp/live')
    new_python, _ = _env(tmp_path, 'new', {
        'show': 'if [ "$TMUX_TMPDIR" = "$HOME/tmp" ]; then echo "own [$TMUX$TMUX_PANE]"; fi\n'})
    out = deploy_package_checks_run(
        [CheckRecord(name='tmux', command='show', timeout=5.0, package='demo', expect='own []')],
        [], new_python, '', str(tmp_path))
    assert out['error'] == ''


def test_a_check_starts_no_background_statistics(tmp_path, monkeypatch):
    """The detached refresh would outlive the check and create its removed home again."""
    monkeypatch.setenv('CLACOTO_STATS_REFRESH', '1')
    env = checks_module._check_env(tmp_path / 'bin' / 'python', tmp_path / 'home')
    assert env['CLACOTO_STATS_REFRESH'] == '0'


def test_hanging_check_times_out_and_is_killed(tmp_path, monkeypatch):
    """A check over its limit times out through the limit passed to communicate and is killed."""
    new_python, _ = _env(tmp_path, 'new', {'hang': 'sleep 30\n'})
    killed, procs = [], []

    def fake_popen(argv, **kwargs):
        procs.append(_FakeHangingProc())
        procs[-1].argv = argv
        return procs[-1]

    monkeypatch.setattr(checks_module.subprocess, 'Popen', fake_popen)
    monkeypatch.setattr(checks_module.os, 'killpg',
                        lambda pid, sig: killed.append((pid, sig)))
    out = deploy_package_checks_run(
        [CheckRecord(name='slow', command='hang', timeout=0.25, package='demo')],
        [], new_python, '', str(tmp_path))
    assert 'package demo check slow failed' in out['error']
    assert 'timed out after 0.25 s' in out['error']
    assert [proc.timeouts for proc in procs] == [[0.25, 5], [0.25, 5]], 'one more try, killed as the first'
    assert killed == [(proc.pid, signal.SIGKILL) for proc in procs]


def test_previous_environment_cannot_read_new_data_stops_with_two_releases(tmp_path):
    """The previous read command failing stops the release and says two releases."""
    project = tmp_path / 'project'
    source = project / 'data' / 'store' / 'token.txt'
    source.parent.mkdir(parents=True)
    source.write_bytes(b'old-marker-secret\n')
    new_python, _ = _env(tmp_path, 'new', {
        'write-data': ('file="$CLACOTO_PROJECT_ROOT/data/store/token.txt"\n'
                       '[ "$(cat "$file")" = "old-marker-secret" ] || exit 4\n'
                       'printf "new-format\\n" > "$file"\n'),
    })
    old_python, _ = _env(tmp_path, 'old', {
        'read-old': ('file="$CLACOTO_PROJECT_ROOT/data/store/token.txt"\n'
                     '[ "$(cat "$file")" = "old-format" ] || exit 1\n'
                     'printf "read ok\\n"\n'),
    })
    record = DataRecord(
        name='store', paths=('data/store/token.txt',), root='project',
        write='write-data', read='read-new', package='demo')
    old_record = DataRecord(
        name='store', paths=('data/store/token.txt',), root='project',
        write='write-data', read='read-old', package='demo')
    out = deploy_package_checks_run(
        [], [record], new_python, old_python, str(project), [old_record])
    assert out['error']
    assert 'package demo data store' in out['error']
    assert 'the change must go in two releases' in out['error']
    assert 'old-marker-secret' not in out['error']
    assert 'new-format' not in out['error']


def test_a_slow_previous_environment_is_not_called_unreadable_data(tmp_path):
    """A read that ran out of time stops the release and does not ask for two releases."""
    project = tmp_path / 'project'
    source = project / 'data' / 'store' / 'token.txt'
    source.parent.mkdir(parents=True)
    source.write_bytes(b'old-marker-secret\n')
    new_python, _ = _env(tmp_path, 'new', {
        'write-data': ('file="$CLACOTO_PROJECT_ROOT/data/store/token.txt"\n'
                       '[ "$(cat "$file")" = "old-marker-secret" ] || exit 4\n'
                       'printf "new-format\\n" > "$file"\n'),
    })
    old_python, _ = _env(tmp_path, 'old', {
        'read-old': 'exec sleep 30\n',
    })
    record = DataRecord(
        name='store', paths=('data/store/token.txt',), root='project',
        write='write-data', read='read-new', package='demo', timeout=1)
    old_record = DataRecord(
        name='store', paths=('data/store/token.txt',), root='project',
        write='write-data', read='read-old', package='demo', timeout=1)
    out = deploy_package_checks_run(
        [], [record], new_python, old_python, str(project), [old_record])
    assert out['error']
    assert 'package demo data store' in out['error']
    assert 'did not answer in time' in out['error']
    assert 'two releases' not in out['error']


def test_a_command_that_ran_out_of_time_gets_one_more_try_alone(monkeypatch):
    """A busy machine is not a broken release: the second answer counts, and there is no third."""
    tries = []

    def answer(record, _python):
        tries.append(record.name)
        late = record.name == 'slow' or tries.count(record.name) == 1
        return {'ok': not late, 'kind': 'check', 'label': record.name,
                'error': f'{checks_module.PACKAGE_TIMED_OUT} 1 s' if late else ''}
    monkeypatch.setattr(checks_module, '_package_check_one', answer)
    busy, slow = (CheckRecord(name=one, command='run', package='demo') for one in ('busy', 'slow'))
    out = deploy_package_checks_run([busy], [], '', '')
    assert (out['error'], out['checks'], tries) == ('', ['busy'], ['busy', 'busy'])
    out = deploy_package_checks_run([slow], [], '', '')
    assert out['error'] and tries.count('slow') == 2


def test_real_file_stays_byte_for_byte_and_temp_copy_is_removed(tmp_path, monkeypatch):
    """The declared real file is only read: the same bytes remain and no temp folder stays."""
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    monkeypatch.setattr(tempfile, 'tempdir', str(scratch))
    project = tmp_path / 'project'
    source = project / 'data' / 'store' / 'token.bin'
    source.parent.mkdir(parents=True)
    before = b'old-marker-secret\x00\xff\n'
    source.write_bytes(before)
    new_python, _ = _env(tmp_path, 'new', {
        'write-data': ('file="$CLACOTO_PROJECT_ROOT/data/store/token.bin"\n'
                       'printf "new-format\\n" > "$file"\n'),
    })
    old_python, _ = _env(tmp_path, 'old', {
        'read-old': ('file="$CLACOTO_PROJECT_ROOT/data/store/token.bin"\n'
                     '[ "$(cat "$file")" = "new-format" ] || exit 1\n'
                     'printf "read ok\\n"\n'),
    })
    record = DataRecord(
        name='store', paths=('data/store/token.bin',), root='project',
        write='write-data', read='read-old', package='demo')
    out = deploy_package_checks_run(
        [], [record], new_python, old_python, str(project), [record])
    assert out['error'] == ''
    assert out['data'] == ['demo store']
    assert source.read_bytes() == before
    assert list(scratch.iterdir()) == []


def test_no_previous_declaration_reports_no_baseline_by_name_once(tmp_path):
    """Without a previous env and read command the data is reported as no baseline, not green."""
    project = tmp_path / 'project'
    source = project / 'data' / 'store' / 'token.txt'
    source.parent.mkdir(parents=True)
    source.write_text('old\n', encoding='utf-8')
    new_python, _ = _env(tmp_path, 'new', {'write-data': 'exit 0\n'})
    record = DataRecord(
        name='store', paths=('data/store/token.txt',), root='project',
        write='write-data', read='read-new', package='demo')
    out = deploy_package_checks_run([], [record], new_python, '', str(project))
    assert out['error'] == ''
    assert out['data'] == []
    assert out['no_baseline'] == ['demo store']


def test_data_that_cannot_be_copied_stops_and_is_not_proved_on_an_empty_folder(tmp_path):
    """An unreadable store is a stop: a proof on nothing would be a false green."""
    source = tmp_path / 'project' / 'data' / 'store.txt'
    source.parent.mkdir(parents=True)
    source.write_text('old\n', encoding='utf-8')
    source.chmod(0)
    new_python, _ = _env(tmp_path, 'new', {'write-data': 'exit 0\n', 'read-new': 'exit 0\n'})
    record = DataRecord(
        name='store', paths=('data/store.txt',), root='project',
        write='write-data', read='read-new', package='demo')
    out = deploy_package_checks_run([], [record], new_python, new_python,
                                    str(tmp_path / 'project'))
    assert out['data'] == []
    assert 'demo data store: data/store.txt cannot be copied' in out['error']


def test_no_previous_declaration_uses_new_read_command_in_old_environment(tmp_path):
    """An old env without a data declaration still reads with the new read command if installed."""
    project = tmp_path / 'project'
    source = project / 'data' / 'store' / 'token.txt'
    source.parent.mkdir(parents=True)
    source.write_text('old\n', encoding='utf-8')
    new_python, _ = _env(tmp_path, 'new', {
        'write-data': ('file="$CLACOTO_PROJECT_ROOT/data/store/token.txt"\n'
                       'printf "new-format\\n" > "$file"\n'),
    })
    old_python, _ = _env(tmp_path, 'old', {
        'read-new': ('file="$CLACOTO_PROJECT_ROOT/data/store/token.txt"\n'
                     '[ "$(cat "$file")" = "new-format" ] || exit 1\n'
                     'printf "read by the new command in the old env\\n"\n'),
    })
    record = DataRecord(
        name='store', paths=('data/store/token.txt',), root='project',
        write='write-data', read='read-new', package='demo')
    out = deploy_package_checks_run(
        [], [record], new_python, old_python, str(project), [])
    assert out['error'] == ''
    assert out['data'] == ['demo store']


def test_a_renamed_package_is_read_by_its_former_command():
    """The same name and paths under another package name are the same data; two such records are not a proof."""
    def one(package, read, paths=('.app/mode',)):
        return DataRecord(name='mode', paths=paths, root='home', write='w', read=read, package=package)
    new, former = one('shop_app', 'new read'), one('app_', 'old read')
    find = checks_module._find_old_data
    assert find(new, [former]).read == 'old read'
    assert find(new, [former, one('shop_app', 'own read')]).read == 'own read', 'its own record comes first'
    assert find(new, [one('app_', 'old read', ('.app/other',))]) is None, 'other files are other data'
    assert find(new, [former, one('post_', 'third read')]) is None


def test_a_read_command_younger_than_the_old_release_is_no_baseline(tmp_path):
    """The old program lacks the subcommand: no baseline, unless that release declared the data itself."""
    (tmp_path / 'store.txt').write_text('old\n', encoding='utf-8')
    new_python, _ = _env(tmp_path, 'new', {'tool': 'exit 0\n'})
    old_python, _ = _env(tmp_path, 'old', {
        'tool': 'echo "tool: error: argument command: invalid choice: \'check\'" >&2\nexit 2\n'})
    record = DataRecord(name='store', paths=('store.txt',), root='project',
                        write='tool install', read='tool check', package='demo')
    out = deploy_package_checks_run([], [record], new_python, old_python, str(tmp_path), [])
    assert (out['error'], out['data'], out['no_baseline']) == ('', [], ['demo store'])
    declared = deploy_package_checks_run([], [record], new_python, old_python, str(tmp_path), [record])
    assert 'the change must go in two releases' in declared['error']


def test_checks_run_in_parallel(tmp_path, monkeypatch):
    """Two checks meet at a barrier, so the run must start both before either can finish."""
    barrier = threading.Barrier(2)

    def fake_check(record, new_python):
        barrier.wait(timeout=5)
        return {'ok': True, 'kind': 'check', 'label': f'demo {record.name}', 'error': ''}

    monkeypatch.setattr(checks_module, '_package_check_one', fake_check)
    out = deploy_package_checks_run([
        CheckRecord(name='one', command='slow-one', timeout=2.0, expect='one', package='demo'),
        CheckRecord(name='two', command='slow-two', timeout=2.0, expect='two', package='demo'),
    ], [], str(tmp_path / 'python'), '', str(tmp_path))
    assert out['error'] == ''
    assert sorted(out['checks']) == ['demo one', 'demo two']


class _FakeHangingProc:
    """A command whose communicate times out once, then returns after the kill."""

    pid = 424242

    def __init__(self):
        self.timeouts = []
        self.returncode = None
        self.killed = False

    def communicate(self, input=None, timeout=None):
        self.timeouts.append(timeout)
        if len(self.timeouts) == 1:
            raise subprocess.TimeoutExpired(['hang'], timeout)
        self.returncode = -9
        return '', ''

    def kill(self):
        self.killed = True


def _env(tmp_path, name, scripts):
    bin_dir = tmp_path / name / 'bin'
    bin_dir.mkdir(parents=True)
    (bin_dir / 'python').write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    (bin_dir / 'python').chmod(0o755)
    for script_name, body in scripts.items():
        script = bin_dir / script_name
        script.write_text('#!/bin/sh\n' + body, encoding='utf-8')
        script.chmod(0o755)
    return str(bin_dir / 'python'), bin_dir
