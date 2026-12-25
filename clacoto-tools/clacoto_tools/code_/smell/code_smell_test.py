"""Checks for `code_smell_detect`: each detector on its fixture, the evidence rule, threshold overrides, the report shape and the CLI."""
import json
import os
import subprocess

import pytest

pytest.importorskip('tree_sitter_language_pack')

from clacoto_tools.code_.smell.code_smell_catalog import CODE_SMELL_CATALOG
from clacoto_tools.code_.smell.code_smell import _main, code_smell_detect


def test_every_finding_carries_its_evidence(tmp_path):
    """The evidence rule: every finding has a file, a line, the measured number and its threshold."""
    _write(tmp_path, 'a.py', 'def wide(a, b, c, d, e, f, g):\n    return a\n')
    report = code_smell_detect(tmp_path)
    assert report['findings']
    for finding in report['findings']:
        assert finding['file'] and finding['line'] >= 1
        assert 'measured' in finding and 'threshold' in finding
        assert finding['severity'] in ('high', 'medium', 'low')


def test_long_parameter_list_flags_wide_functions_and_methods(tmp_path):
    """A function or method above `max_params` is flagged with its count; exactly at the threshold is not."""
    _write(tmp_path, 'wide.py', """
def wide(a, b, c, d, e, f, g):
    return a

class Box:
    def exact(self, a, b, c, d):
        return a

    def wide_method(self, a, b, c, d, e, f, g, h, i, j, k):
        return a
""")

    found = _findings_of(code_smell_detect(tmp_path), 'long_parameter_list')

    names = {(f['detail'].split(' ')[0], f['measured']) for f in found}
    assert ('wide()', 7) in names
    assert ('Box::wide_method', 12) in names                 # self counts as a parameter
    assert not any('exact' in f['detail'] for f in found)    # exactly 5 with self — not flagged
    assert next(f for f in found if f['measured'] == 12)['severity'] == 'high'   # 12 > 2x 5


def test_god_class_needs_both_methods_and_fan_out(tmp_path):
    """A class crossing both thresholds is a god class; a big class that touches nothing is not."""
    methods = ''.join(f'    def step_{i}(self):\n        return {i}\n' for i in range(10))
    _write(tmp_path, 'god.py', f"""
class Engine:
{methods}
    def run(self):
        return Spark() + Wheel() + Piston() + Crank() + Valve() + Cam()

class Quiet:
{methods}
""")

    found = _findings_of(code_smell_detect(tmp_path), 'god_class')

    assert [f['detail'].split(' ')[0] for f in found] == ['Engine']
    assert 'Spark' in found[0]['evidence']['refs']
    assert found[0]['evidence']['methods'] == 11                    # 10 steps + run


def test_feature_envy_flags_methods_that_prefers_foreign_members(tmp_path):
    """A method whose foreign member uses cross the threshold and beat its own is flagged."""
    _write(tmp_path, 'envy.py', """
class Report:
    def render(self, data):
        return data.title() + data.body() + data.footer() + data.header() + data.meta()

    def work(self, other):
        self.value = other.x
        return self.value
""")

    found = _findings_of(code_smell_detect(tmp_path), 'feature_envy')

    assert [f['detail'].split(' ')[0] for f in found] == ['Report::render']
    assert found[0]['evidence']['foreign_uses'] == 5
    assert not any('work' in f['detail'] for f in found)            # own uses are not beaten


def test_shotgun_surgery_counts_git_co_change(tmp_path):
    """A file whose persistent co-change with `min_co_changes` distinct files crosses the window."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init')
    for index in range(9):
        _write(repo, f'f{index}.py', f'class F{index}:\n    pass\n')
    for index in range(1, 9):
        for step in range(2):                                        # a pair must persist twice
            # every commit changes f0 together with exactly one other file
            _write(repo, 'f0.py', f'class F0:\n    step = {index * 10 + step}\n')
            _write(repo, f'f{index}.py', f'class F{index}:\n    changed = {index * 10 + step}\n')
            _git(repo, 'add', 'f0.py', f'f{index}.py')
            _git(repo, 'commit', '-m', f'touch f0 and f{index} ({step})')

    found = _findings_of(code_smell_detect(repo), 'shotgun_surgery')

    assert len(found) == 1                                          # only f0 co-changes with 8 files
    assert found[0]['file'].endswith('f0.py')
    assert found[0]['measured'] == 8
    assert found[0]['evidence']['co_changes'] == 8
    assert found[0]['evidence']['min_persist'] == 2
    assert found[0]['evidence']['bulk_files_max'] == 10
    partners = {p['file'] for p in found[0]['evidence']['partners']}
    assert partners == {f'f{i}.py' for i in range(1, 9)}


def test_shotgun_surgery_excludes_bulk_merge_and_rename_commits(tmp_path):
    """Bulk commits, merges and rename-only commits carry no coupling signal and are excluded."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init')
    for index in range(9):
        _write(repo, f'f{index}.py', f'class F{index}:\n    pass\n')
    for index in range(1, 10):
        _write(repo, f'r{index}.py', f'class R{index}:\n    pass\n')
    _git(repo, 'add', '.')                                          # a bulk seed commit: 18 files
    _git(repo, 'commit', '-m', 'bulk lint pass over everything')
    for index in range(1, 9):
        for step in range(2):                                       # the real coupling: 16 commits
            _write(repo, 'f0.py', f'class F0:\n    step = {index * 10 + step}\n')
            _write(repo, f'f{index}.py', f'class F{index}:\n    changed = {index * 10 + step}\n')
            _git(repo, 'add', 'f0.py', f'f{index}.py')
            _git(repo, 'commit', '-m', f'touch f0 and f{index} ({step})')
    _write(repo, 'side.py', 'class Side:\n    pass\n')              # a second bulk commit: 12 files
    for index in range(1, 11):
        _write(repo, f'b{index}.py', f'class B{index}:\n    pass\n')
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-m', 'second bulk pass')
    base = _git_out(repo, 'rev-parse', '--abbrev-ref', 'HEAD').strip()
    _git(repo, 'checkout', '-b', 'side')                            # a merge commit: two parents
    _write(repo, 'f0.py', 'class F0:\n    merged = True\n')
    _write(repo, 'side.py', 'class Side:\n    more = True\n')
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-m', 'side branch edit')
    _git(repo, 'checkout', base)
    _git(repo, 'merge', '--no-ff', 'side', '-m', 'merge side branch')
    for index in range(1, 10):                                      # a rename-only commit: all R
        _git(repo, 'mv', f'r{index}.py', f'q{index}.py')
    _git(repo, 'commit', '-m', 'rename r* to q*')

    found = _findings_of(code_smell_detect(repo), 'shotgun_surgery')

    assert len(found) == 1                                          # only the persistent f0 pair
    assert found[0]['file'].endswith('f0.py')
    assert found[0]['measured'] == 8
    partners = {p['file'] for p in found[0]['evidence']['partners']}
    assert partners == {f'f{i}.py' for i in range(1, 9)}
    assert not any('side.py' in f['file'] or f['file'].endswith(('q1.py', 'b1.py')) for f in found)


def test_shotgun_surgery_without_git_is_silent(tmp_path):
    """A folder outside a git repository shows no shotgun findings — a documented no-findings case."""
    _write(tmp_path, 'a.py', 'class A:\n    pass\n')

    found = _findings_of(code_smell_detect(tmp_path), 'shotgun_surgery')

    assert found == []


def test_duplicated_key_families_flags_shared_key_sets(tmp_path):
    """The same key set in at least `min_files` files is flagged; a one-file repetition is not."""
    _write(tmp_path, 'one.py', "row = {'name': 1, 'size': 2, 'color': 3}\n")
    _write(tmp_path, 'two.py', "row = {'size': 9, 'color': 8, 'name': 7}\n")   # same set, other order
    _write(tmp_path, 'three.py', "small = {'a': 1, 'b': 2}\n")                 # only 2 keys

    found = _findings_of(code_smell_detect(tmp_path), 'duplicated_key_families')

    assert len(found) == 1
    assert sorted(found[0]['evidence']['keys']) == ['color', 'name', 'size']
    assert len(found[0]['evidence']['files']) == 2


def test_thresholds_override_the_catalog(tmp_path):
    """A caller's thresholds replace the catalog values for that smell alone."""
    _write(tmp_path, 'a.py', 'def three(a, b, c):\n    return a\n')

    strict = code_smell_detect(tmp_path, {'long_parameter_list': {'max_params': 2}})
    loose = code_smell_detect(tmp_path, {'long_parameter_list': {'max_params': 9}})

    assert _findings_of(strict, 'long_parameter_list')            # 3 params > 2
    assert _findings_of(loose, 'long_parameter_list') == []       # 3 params, threshold 9


def test_unknown_threshold_ids_are_ignored(tmp_path):
    """An override for an id the catalog does not know changes nothing and breaks nothing."""
    _write(tmp_path, 'a.py', 'def a(b, c, d, e, f, g):\n    return b\n')

    report = code_smell_detect(tmp_path, {'no_such_smell': {'x': 1}, 'long_parameter_list': {'max_params': 3}})

    assert report['thresholds']['long_parameter_list']['max_params'] == 3
    assert 'no_such_smell' not in report['thresholds']
    assert _findings_of(report, 'long_parameter_list')


def test_report_shape_and_counts_are_consistent(tmp_path):
    """The report carries every documented key; the counts add up and cover the whole catalog."""
    _write(tmp_path, 'a.py', 'class A:\n    pass\n')

    report = code_smell_detect(tmp_path)

    assert set(report) == {'label', 'files', 'langs', 'counts', 'coverage', 'thresholds',
                           'findings', 'errors'}
    assert report['label'] == str(tmp_path)
    assert report['files'] == 1
    counts = report['counts']
    assert counts['findings'] == len(report['findings'])
    assert sum(counts['by_severity'].values()) == counts['findings']
    assert sum(counts['by_smell'].values()) == counts['findings']
    assert set(counts['by_smell']) == {entry['id'] for entry in CODE_SMELL_CATALOG}
    assert set(report['coverage']) == {entry['id'] for entry in CODE_SMELL_CATALOG}


def test_findings_are_sorted_by_severity_then_file_then_line(tmp_path):
    """The report's findings are in render order: severity, then file, then line."""
    _write(tmp_path, 'a.py', 'def wide(a, b, c, d, e, f, g, h, i, j, k, l, m):\n    return a\n')
    _write(tmp_path, 'b.py', 'def plain(a, b, c, d, e, f, g):\n    return a\n')

    report = code_smell_detect(tmp_path)

    ranks = {'high': 0, 'medium': 1, 'low': 2}
    keys = [(ranks[f['severity']], f['file'], f['line']) for f in report['findings']]
    assert keys == sorted(keys)


def test_cli_prints_text_by_default_and_json_with_the_flag(tmp_path, capsys):
    """The CLI exits 0 both ways: a text report without flags, the JSON report with `--json`."""
    _write(tmp_path, 'a.py', 'def wide(a, b, c, d, e, f, g):\n    return a\n')

    assert _main([str(tmp_path)]) == 0
    text = capsys.readouterr().out
    assert 'Smell report' in text and 'long_parameter_list' in text

    assert _main([str(tmp_path), '--json']) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['label'] == str(tmp_path)
    assert _findings_of(report, 'long_parameter_list')


def test_cli_without_paths_scans_the_current_folder(tmp_path, capsys, monkeypatch):
    """No paths means the current folder — the CLI defaults to `.`."""
    _write(tmp_path, 'a.py', 'def wide(a, b, c, d, e, f, g):\n    return a\n')
    monkeypatch.chdir(tmp_path)

    assert _main([]) == 0
    assert 'Smell report' in capsys.readouterr().out


def _write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def _git(repo, *args):
    """A git command inside the repo with a fixed identity — the test never depends on global config."""
    env = dict(os.environ,
               GIT_AUTHOR_NAME='Test', GIT_AUTHOR_EMAIL='test@example.com',
               GIT_COMMITTER_NAME='Test', GIT_COMMITTER_EMAIL='test@example.com')
    subprocess.run(['git', '-C', str(repo), *args], check=True, env=env, capture_output=True)


def _git_out(repo, *args):
    """A git command whose stdout the test reads — same fixed identity as `_git`."""
    env = dict(os.environ,
               GIT_AUTHOR_NAME='Test', GIT_AUTHOR_EMAIL='test@example.com',
               GIT_COMMITTER_NAME='Test', GIT_COMMITTER_EMAIL='test@example.com')
    done = subprocess.run(['git', '-C', str(repo), *args], check=True, env=env,
                          capture_output=True, text=True)
    return done.stdout


def _findings_of(report, smell_id):
    return [f for f in report['findings'] if f['smell'] == smell_id]