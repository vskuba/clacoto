"""Tests for tests_proof_revert: weak, signature-only and new-function cases.

Changed functions and test runs are stubbed; the copy is a real temp tree
so the splice and restore are exercised against real files.
"""
import clacoto_tools.tests_.tests_proof_revert as revert
import clacoto_tools.tests_.tests_proof_lang_python as adapter


def test_revert_weak_when_old_body_still_passes(monkeypatch, tmp_path):
    """Baseline, old body and AssertionError control all stay green."""
    calls, coverage = _setup(monkeypatch, tmp_path, [0, 0, 1])
    findings = revert.tests_proof_revert_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD',
         'command': 'pytest'}, coverage)
    assert [(f['kind'], f['line']) for f in findings] == [('weak', 1)]
    assert len(calls) == 3  # baseline, reverted run, control run


def test_revert_passes_when_old_body_falls(monkeypatch, tmp_path):
    """A fall on the old body is a real guard: no finding."""
    _setup(monkeypatch, tmp_path, [0, 1])
    findings = revert.tests_proof_revert_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD',
         'command': 'pytest'}, _setup_coverage(tmp_path))
    assert findings == []


def test_revert_signature_only_when_only_full_old_definition_falls(monkeypatch, tmp_path):
    """Body under the new signature stays green; the old def falls apart."""
    (tmp_path / 'calc.py').write_text(
        'def add(a, b):\n    return a + b + 1\n', encoding='utf-8')
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_changed_functions',
                        lambda repo, base, head: [_item(signature_changed=True)])
    codes = iter([0, 0, 1])
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_tests_run',
                        lambda copy, command, nodeids, timeout=300, stop_at_first=False: (next(codes), []))
    findings = revert.tests_proof_revert_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD',
         'command': 'pytest'}, _setup_coverage(tmp_path))
    assert [f['kind'] for f in findings] == ['signature_only']


def test_revert_skips_new_functions(monkeypatch, tmp_path):
    """A function only in the new code has only check 1, never a revert."""
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_changed_functions',
                        lambda repo, base, head: [_item(is_new=True)])
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_tests_run',
                        lambda *args, **kwargs: (_ for _ in ()).throw(
                            AssertionError('new function must not be run')))
    findings = revert.tests_proof_revert_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD',
         'command': 'pytest'}, {'per_test': {}})
    assert findings == []


def test_revert_skips_a_changed_test_function(monkeypatch, tmp_path):
    """Reverting a strengthened test to its old body is no weak finding."""
    item = _item()
    item['file'] = 'calc_test.py'
    item['qualified'] = 'test_flow'
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_changed_functions',
                        lambda repo, base, head: [item])
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_tests_run',
                        lambda *args, **kwargs: (_ for _ in ()).throw(
                            AssertionError('changed test function must not run')))
    findings = revert.tests_proof_revert_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD',
         'command': 'pytest'}, {'per_test': {}})
    assert findings == []


def test_revert_skips_a_function_whose_code_did_not_change(monkeypatch, tmp_path):
    """A docstring-only change in a function is no weak finding and runs no test."""
    item = _item()
    item['old_source'] = 'def add(a, b):\n    """Old words."""\n    return a + b + 1'
    item['new_source'] = 'def add(a, b):\n    """New words."""\n    return a + b + 1'
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_changed_functions',
                        lambda repo, base, head: [item])
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_tests_run',
                        lambda *args, **kwargs: (_ for _ in ()).throw(
                            AssertionError('docstring-only change must not run')))
    findings = revert.tests_proof_revert_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD',
         'command': 'pytest'}, {'per_test': {}})
    assert findings == []


def test_revert_not_from_copy_when_control_stays_green(monkeypatch, tmp_path):
    """A green AssertionError control names the file the tests really loaded."""
    calls, coverage = _setup(monkeypatch, tmp_path, [0, 0, 0])
    other = tmp_path / 'installed' / 'calc.py'
    other.parent.mkdir()
    other.write_text('def add(a, b):\n    return a + b + 1\n', encoding='utf-8')
    monkeypatch.setattr(
        adapter, 'tests_proof_lang_python_loaded_files',
        lambda copy, command, nodeids, qualified: [str(other.resolve())])
    findings = revert.tests_proof_revert_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD',
         'command': 'pytest'}, coverage)
    assert [f['kind'] for f in findings] == ['not_from_copy']
    assert 'installed/calc.py' in findings[0]['message']
    assert len(calls) == 3


def test_revert_control_runs_only_for_weak(monkeypatch, tmp_path):
    """A signature-only fall has no AssertionError control run."""
    (tmp_path / 'calc.py').write_text(
        'def add(a, b):\n    return a + b + 1\n', encoding='utf-8')
    calls = []

    def fake_run(copy, command, nodeids, timeout=300, stop_at_first=False):
        calls.append(tuple(nodeids))
        return [0, 0, 1][len(calls) - 1], []

    monkeypatch.setattr(adapter, 'tests_proof_lang_python_changed_functions',
                        lambda repo, base, head: [_item(signature_changed=True)])
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_tests_run', fake_run)
    findings = revert.tests_proof_revert_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD',
         'command': 'pytest'}, _setup_coverage(tmp_path))
    assert [f['kind'] for f in findings] == ['signature_only']
    assert len(calls) == 3


def test_revert_not_finished_when_tests_hit_time_limit(monkeypatch, tmp_path):
    """A timed-out run reports `not finished`, never a silent 0."""
    import subprocess
    calls, coverage = _setup(monkeypatch, tmp_path, [0, 0])
    monkeypatch.setattr(
        adapter, 'tests_proof_lang_python_tests_run',
        lambda copy, command, nodeids, timeout=300, stop_at_first=False: (
            (_ for _ in ()).throw(subprocess.TimeoutExpired('pytest', timeout))
            if stop_at_first else (0, [])))
    findings = revert.tests_proof_revert_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD',
         'command': 'pytest'}, coverage)
    assert [(f['kind'], f['message']) for f in findings] == [
        ('not_finished', 'add: not finished: tests did not finish after 300 s')]
    # The baseline run stayed green; only the reverted run hit the limit.


def test_revert_one_baseline_red_line_names_the_red_tests(monkeypatch, tmp_path):
    """Red before anything is put back: one line naming the red tests."""
    calls, coverage = _setup(monkeypatch, tmp_path, [1])
    monkeypatch.setattr(
        adapter, 'tests_proof_lang_python_tests_run',
        lambda copy, command, nodeids, timeout=300, stop_at_first=False: (
            1, ['test_calc.py::test_add', 'test_calc.py::test_other']))
    findings = revert.tests_proof_revert_run(
        {'repo': str(tmp_path), 'base': 'HEAD~1', 'head': 'HEAD',
         'command': 'pytest'}, coverage)
    assert findings == [{
        'check': 'revert', 'kind': 'baseline_red', 'file': '', 'line': 0,
        'message': 'baseline red: test_calc.py::test_add, test_calc.py::test_other'}]
    assert len(calls) == 0  # no reverted run for a red baseline


def _item(signature_changed=False, is_new=False):
    """One changed function in calc.py, range 1-2, old body returns 2."""
    return {
        'file': 'calc.py', 'qualified': 'add',
        'new_range': (1, 2), 'old_range': (1, 2),
        'new_source': 'def add(a, b):\n    return a + b + 1',
        'old_source': 'def add(a, b):\n    return a + b',
        'signature_changed': signature_changed, 'is_new': is_new,
    }


def _setup(monkeypatch, tmp_path, codes, coverage_lines=(1, 2)):
    """A copy source, a stubbed adapter, and a scripted run_tests sequence."""
    (tmp_path / 'calc.py').write_text(
        'def add(a, b):\n    return a + b + 1\n', encoding='utf-8')
    calls = []

    def fake_run(copy, command, nodeids, timeout=300, stop_at_first=False):
        calls.append((str(copy), tuple(nodeids)))
        return codes[len(calls) - 1], []

    monkeypatch.setattr(adapter, 'tests_proof_lang_python_changed_functions',
                        lambda repo, base, head: [_item()])
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_tests_run', fake_run)
    coverage = {'per_test': {'test_calc.py::test_add': {
        (str((tmp_path / 'calc.py').resolve()), line) for line in coverage_lines}}}
    return calls, coverage


def _setup_coverage(tmp_path):
    """Coverage map naming one test that executes calc.py lines 1-2."""
    return {'per_test': {'test_calc.py::test_add': {
        (str((tmp_path / 'calc.py').resolve()), 1),
        (str((tmp_path / 'calc.py').resolve()), 2)}}}
