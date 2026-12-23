"""Tests for tests_proof: base resolution, check order, report shape.

The two checks are stubbed; what is tested here is the frame: coverage
flows from lines to revert, findings sort, and the report is deterministic.
"""
import clacoto_tools.tests_.tests_proof as frame
import clacoto_tools.tests_.tests_proof_cannot_fail as check_cannot_fail
import clacoto_tools.tests_.tests_proof_repair as check_fix
import clacoto_tools.tests_.tests_proof_lines as check_lines
import clacoto_tools.tests_.tests_proof_revert as check_revert
import clacoto_tools.tests_.tests_proof_stub as check_stub
import clacoto_tools.tests_.tests_proof_weakened as check_weakened


def test_run_passes_coverage_from_lines_to_revert(monkeypatch):
    """Revert receives exactly the coverage map lines produced."""
    seen = {}

    def fake_lines(ctx):
        return {'findings': [], 'coverage': {'per_test': {}}}

    def fake_revert(ctx, coverage):
        seen['coverage'] = coverage
        return []

    monkeypatch.setattr(check_lines, 'tests_proof_lines_run', fake_lines)
    monkeypatch.setattr(check_revert, 'tests_proof_revert_run', fake_revert)
    _stub_other_checks(monkeypatch)
    result = frame.tests_proof_run(
        {'repo': '.', 'base': 'B', 'head': 'H', 'command': 'pytest'})
    assert seen['coverage'] == {'per_test': {}}
    assert result == {'findings': [], 'counts': {
        'lines': 0, 'revert': 0, 'weakened': 0, 'cannot_fail': 0, 'fix': 0,
        'stub': 0}}


def test_run_only_skips_the_other_check(monkeypatch):
    """--only lines does not call revert at all."""
    monkeypatch.setattr(check_lines, 'tests_proof_lines_run',
                        lambda ctx: {'findings': [], 'coverage': None})
    monkeypatch.setattr(check_revert, 'tests_proof_revert_run',
                        lambda *args: (_ for _ in ()).throw(
                            AssertionError('revert must not run')))
    _stub_other_checks(monkeypatch)
    result = frame.tests_proof_run(
        {'repo': '.', 'base': 'B', 'head': 'H', 'command': 'pytest'},
        only=['lines'])
    assert result['findings'] == []


def test_format_sorts_and_counts_only(monkeypatch):
    """Report lists findings in file/line order and ends with counts."""
    result = {
        'findings': [
            {'check': 'revert', 'kind': 'weak', 'file': 'b.py', 'line': 9,
             'message': 'f: weak'},
            {'check': 'lines', 'kind': 'not_run', 'file': 'a.py', 'line': 2,
             'message': 'changed line not run by any test: return 0'},
        ],
        'counts': {'lines': 1, 'revert': 1},
    }
    report = frame.tests_proof_format(
        result, {'repo': '/r', 'base': 'B', 'head': 'H'})
    lines = report.splitlines()
    assert lines[0] == 'tests_proof: repo=/r base=B head=H'
    assert lines[2].startswith('a.py:2 [not_run]')
    assert lines[3].startswith('b.py:9 [weak]')
    assert lines[-1] == ('findings: 2 (lines: 1, revert: 1, weakened: 0, '
                         'cannot_fail: 0, fix: 0, stub: 0)')


def test_default_base_uses_master_when_no_origin_head(monkeypatch, tmp_path):
    """Without origin/HEAD the local master is the default branch."""
    import subprocess
    repo = tmp_path / 'repo'
    repo.mkdir()
    subprocess.run(['git', 'init', '-q', '-b', 'master'], cwd=repo, check=True)
    subprocess.run(['git', '-C', str(repo), 'config', 'user.email', 't@t'], check=True)
    subprocess.run(['git', '-C', str(repo), 'config', 'user.name', 't'], check=True)
    (repo / 'x.txt').write_text('x')
    subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(repo), 'commit', '-qm', 'one'], check=True)
    base = frame.tests_proof_default_base(repo)
    head = subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'],
                          capture_output=True, text=True, check=True).stdout.strip()
    assert base == head  # HEAD is master itself: merge base is HEAD


def _stub_other_checks(monkeypatch):
    """Stub the new checks so the frame tests stay frame tests."""
    monkeypatch.setattr(check_weakened, 'tests_proof_weakened_run', lambda ctx: [])
    monkeypatch.setattr(check_cannot_fail, 'tests_proof_cannot_fail_run',
                        lambda ctx: [])
    monkeypatch.setattr(check_fix, 'tests_proof_repair_run', lambda ctx: [])
    monkeypatch.setattr(check_stub, 'tests_proof_stub_run', lambda ctx: [])
