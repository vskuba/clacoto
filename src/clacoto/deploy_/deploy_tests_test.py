"""Checks for the one test launcher's report, settings and memory wording."""

import json
import threading
import time

from pathlib import Path

import pytest

from clacoto.deploy_ import deploy_baseland as db
from clacoto.deploy_ import deploy_tests as dt


def test_report_is_one_table_and_faults_group_by_repository():
    """The report has one row per repository and faults grouped under the repository name."""
    result = {'ok': False, 'repos': [
        {'repo': 'one', 'commit': 'a' * 40, 'checks': {'precheck': '1 stop', 'lekalo14': 'ok',
                                                       'docs': 'ok', 'deploy_lint': 'ok',
                                                       'smoke': 'ok'},
         'tests': '3 passed', 'result': 'fail', 'seconds': 1.2, 'peak': '40 MiB',
         'log': '/tmp/one.log',
         'faults': [{'where': 'src/a.py:7', 'what': 'fix the thing'}]},
        {'repo': 'two', 'commit': 'b' * 40, 'checks': {'precheck': 'ok'},
         'tests': '2 passed', 'result': 'ok', 'seconds': 0.4, 'peak': '20 MiB', 'log': '',
         'faults': []}]}
    text = dt.deploy_tests_report(result)
    assert 'repository' in text and 'lekalo14' in text and 'deploy_lint' in text
    assert text.index('one') < text.index('two')
    assert 'Faults:\none:\n  src/a.py:7  fix the thing' in text


def test_config_reads_test_file_list_from_tool_table(tmp_path):
    """`[tool.clacoto.tests]` names the dependent test files; a string is one file."""
    root = tmp_path / 'repo'
    root.mkdir()
    (root / 'pyproject.toml').write_text(
        '[tool.clacoto.tests]\ndependent_tests = ["a_test.py", "b_test.py"]\n'
        'memory_mib = 5120\n', encoding='utf-8')
    got = dt.deploy_tests_config(root)
    assert got['files'] == ['a_test.py', 'b_test.py']
    assert got['memory_mib'] == 5120


def test_memory_stop_sentence_has_limit_and_peak():
    """A run killed by the memory limit names the limit and the peak, not just rc 143."""
    assert dt.deploy_tests_memory_stop(143, 'Terminated', 3072) == (
        'stopped by the memory limit of 3 GB (peak 3.0 GB)')


def test_both_suites_of_the_base_repository_run(tmp_path):
    """The second package is never left out: whole, by selection, and by scope."""
    repo = _member_repo(tmp_path)

    def halves(chosen=(), scope=''):
        return [(one['name'], one['argv'][one['argv'].index('-q') + 1:]) for one in
                db._baseland_suites(repo, ['pytest', '-q'], list(chosen), scope, {}, tmp_path)]

    tools = db.DEPLOY_BASELAND_MEMBER
    assert halves() == [(tools, []), ('', [])]
    assert halves(['a_test.py', f'{tools}/b_test.py']) == [(tools, ['b_test.py']),
                                                           ('', ['a_test.py'])]
    assert halves(['a_test.py']) == [('', ['a_test.py'])]
    assert halves([f'{tools}/b_test.py']) == [(tools, ['b_test.py'])]
    assert halves(scope='tools') == [(tools, [])]
    assert halves(scope='core') == [('', [])]


def test_a_repository_with_one_suite_runs_it_in_any_scope(tmp_path):
    """Without the second package the scope never leaves a repository without tests."""
    for scope in ('', 'core', 'tools'):
        got = db._baseland_suites(tmp_path, ['pytest'], [], scope, {}, tmp_path)
        assert [one['name'] for one in got] == ['']


def test_the_row_adds_the_suites_and_names_the_file_of_the_second_one(tmp_path, monkeypatch):
    """Counts of both suites stand in the row; a fault of the second one carries its folder."""
    outs = iter([{'rc': 1, 'out': 'FAILED x_/a_test.py::test_a - boom\n1 failed, 5 passed in 1s'},
                 {'rc': 0, 'out': '7 passed in 1s'}])
    monkeypatch.setattr(dt, '_run', lambda *a, **k: next(outs))
    row = {'repo': 'core', 'peak': '', 'tests': '', 'result': 'ok', 'faults': [], 'log': ''}
    for name in ('tools', ''):
        suite = {'name': name, 'argv': ['pytest'], 'cwd': str(tmp_path), 'unit': ''}
        dt._deploy_tests_suite(row, suite, {'CLACOTO_TESTS_FAILURES_FILE': ''}, tmp_path, 1024)
    assert row['tests'] == '5 passed, 1 failed + 7 passed'
    assert row['result'] == 'fail'
    assert row['faults'][0]['where'] == 'tools/x_/a_test.py:1'


def test_the_neighbours_that_declare_tests_are_found(tmp_path):
    """No list and no switch: a repository beside the core enters by its own declaration."""
    for name, text in (('core', ''), ('declares', '[tool.clacoto.tests]\nworkers = 2\n'),
                       ('silent', '[project]\nname = "x"\n'),
                       ('copy', '[tool.clacoto.tests]\nworkers = 2\n')):
        (tmp_path / name).mkdir()
        (tmp_path / name / 'pyproject.toml').write_text(text)
        if name != 'copy':
            (tmp_path / name / '.git').mkdir()
    (tmp_path / 'link').symlink_to(tmp_path / 'declares')
    assert dt.deploy_tests_roots(tmp_path / 'core') == [tmp_path / 'core', tmp_path / 'declares']


def test_schedule_runs_side_by_side_only_what_fits():
    """Workers must fit the processors and the limit the free memory; else one after another."""
    needs = [('a', 10, 100), ('b', 6, 100), ('c', 4, 100)]
    assert _schedule(needs, processors=32, free=1000) == 3
    assert _schedule(needs, processors=16, free=1000) == 2
    assert _schedule(needs, processors=4, free=1000) == 1
    assert _schedule(needs, processors=32, free=50) == 1


def test_schedule_passes_a_broken_run_on():
    """An error inside a run is not swallowed."""
    def run(key):
        raise ValueError(key)
    with pytest.raises(ValueError):
        dt.deploy_tests_schedule([('a', 1, 1)], run, processors=4, free_mib=lambda: 9)


def test_kill_cause_names_memory_timeout_and_person():
    """A stopped run's table row says which of the three causes ended it."""
    assert dt.deploy_tests_kill_cause(
        {'rc': -15, 'out': '', 'timed_out': False}, 6144,
        unit_result='oom-kill', unit_peak=6442450944) == \
        'stopped by the memory limit of 6 GB (peak 6 GB)'
    assert 'timeout' in dt.deploy_tests_kill_cause(
        {'rc': None, 'out': '', 'timed_out': True}, 3072)
    assert 'person' in dt.deploy_tests_kill_cause(
        {'rc': -15, 'out': '', 'timed_out': False}, 3072, unit_result='success')
    assert dt.deploy_tests_kill_cause(
        {'rc': -15, 'out': '', 'timed_out': False}, 3072, wrapped=True) == \
        'stopped by signal 15, the cause is unknown'
    assert dt.deploy_tests_kill_cause({'rc': 0, 'out': '', 'timed_out': False}, 3072) == ''


def test_launch_builds_settings_only_argv_and_land_env(tmp_path, monkeypatch):
    """The launcher appends paths, loads isolation with -p and puts workers/memory in argv."""
    repo = tmp_path / 'repo'
    (repo / 'src').mkdir(parents=True)
    (repo / 'clacoto-tools').mkdir()
    seen = {}

    def prepare(*args, **kwargs):
        seen['prepare'] = kwargs
        return {'python': '/land/python', 'base_src': '/base/src', 'base_root': '/base',
                'venv': '/land/venv', 'mode': 'venv', 'lock_sha': 'abc'}

    monkeypatch.setattr(db, 'deploy_baseland_prepare', prepare)
    monkeypatch.setattr(db, 'deploy_baseland_repo', lambda root, profile=None: None)
    monkeypatch.setattr(db, 'deploy_baseland_sha', lambda root: ('master', 'c' * 40))
    monkeypatch.setattr(db, 'tests_budget_memory_argv',
                        lambda argv, env=None, cwd='', unit='': argv)
    monkeypatch.setattr(db, 'config_root_git', lambda *a: False)
    launch = db.deploy_baseland_launch(
        repo, selection=['a_test.py'], env={'PATH': '/bin', 'PID': '1'},
        base_repo=tmp_path / 'base', base_sha='c' * 40, land_root=tmp_path / 'land',
        clean=False)
    assert launch['argv'][0] == '/land/python'
    assert '-p' in launch['argv'] and 'clacoto_tools.tests_.tests_isolation' in launch['argv']
    assert ['-n', '8', '--dist', 'worksteal'] == launch['argv'][
        launch['argv'].index('-n'):launch['argv'].index('-n') + 4]
    assert launch['argv'][-1] == 'a_test.py'
    assert launch['env']['PATH'].startswith('/land:')
    assert 'clacoto-tools' in launch['env']['PYTHONPATH']
    assert 'PYTHONPATH' in launch['env']
    assert seen['prepare']['profile'] == {}


def _member_repo(tmp_path):
    """A repository with a second package that has its own pytest settings."""
    member = tmp_path / db.DEPLOY_BASELAND_MEMBER
    member.mkdir()
    (member / 'pyproject.toml').write_text('[tool.pytest.ini_options]\n')
    return tmp_path


def _schedule(needs, processors, free):
    """Run the schedule with a fake suite; return the most repositories seen side by side."""
    seen, now, lock = [], [], threading.Lock()

    def run(key):
        with lock:
            now.append(key)
            seen.append(sorted(now))
        time.sleep(0.1)
        with lock:
            now.remove(key)

    dt.deploy_tests_schedule(needs, run, processors=processors, free_mib=lambda: free)
    assert sorted({key for step in seen for key in step}) == sorted(one[0] for one in needs)
    return max(len(step) for step in seen)
