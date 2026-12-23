"""Tests for tests_proof_stub: signature comparison from syntax trees."""

import clacoto_tools.tests_.tests_proof_lang_python as adapter
import clacoto_tools.tests_.tests_proof_stub as stub

_CALC = '''def add(a, b=1):
    return a + b


def run(x):
    return x


async def fetch(x):
    return x
'''


def test_stub_reports_all_signature_mismatch_kinds(monkeypatch, tmp_path):
    """Every mismatch kind is reported with its target and parameter."""
    source = (
        'import calc\n'
        'def test_extra(monkeypatch):\n'
        "    monkeypatch.setattr(calc, 'add', lambda a, b=1, c=2: None)\n"
        'def test_missing(monkeypatch):\n'
        "    monkeypatch.setattr(calc, 'run', lambda: None)\n"
        'def test_default(monkeypatch):\n'
        "    monkeypatch.setattr(calc, 'add', lambda a, b=2: None)\n"
        'def test_async(monkeypatch):\n'
        "    monkeypatch.setattr(calc, 'fetch', lambda x: None)\n"
        'def test_missing_target(monkeypatch):\n'
        "    monkeypatch.setattr(calc, 'missing', lambda: None)\n"
        'def test_varargs(monkeypatch):\n'
        "    monkeypatch.setattr(calc, 'add', lambda *args: None)\n")
    found = _run(monkeypatch, tmp_path, source)
    assert [item['kind'] for item in found] == [
        'extra_parameter', 'missing_parameter', 'default_mismatch',
        'async_mismatch', 'missing_target', 'cannot_tell']


def test_stub_accepts_matching_stubs_and_patch(monkeypatch, tmp_path):
    """Matching signatures, patch new=, side_effect and assignment are clean."""
    source = (
        'import calc\n'
        'from unittest import mock\n'
        'def test_good(monkeypatch):\n'
        "    monkeypatch.setattr(calc, 'add', lambda a, b=1: None)\n"
        'def test_patch():\n'
        "    with mock.patch('calc.run', new=lambda x: x):\n"
        '        pass\n'
        'def test_side_effect():\n'
        "    with mock.patch('calc.run', side_effect=lambda x: x):\n"
        '        pass\n'
        'def test_assignment():\n'
        '    calc.run = lambda x: x\n')
    assert _run(monkeypatch, tmp_path, source) == []


def test_stub_side_effect_mismatch_is_reported(monkeypatch, tmp_path):
    """A side_effect stub missing a required parameter is a finding."""
    source = (
        'from unittest import mock\n'
        'def test_side_effect():\n'
        "    with mock.patch('calc.run', side_effect=lambda y: None):\n"
        '        pass\n')
    found = _run(monkeypatch, tmp_path, source)
    kinds = sorted(item['kind'] for item in found)
    assert kinds == ['extra_parameter', 'missing_parameter']


def test_stub_follows_reexported_function(monkeypatch, tmp_path):
    """A function imported into the patch target module is resolved."""
    (tmp_path / 'facade.py').write_text('from calc import add\n', encoding='utf-8')
    source = (
        'import facade\n'
        'def test_bad(monkeypatch):\n'
        "    monkeypatch.setattr(facade, 'add', lambda a, b=2: None)\n")
    found = _run(monkeypatch, tmp_path, source)
    assert [item['kind'] for item in found] == ['default_mismatch']


def test_stub_ignores_instance_attribute_assignment(monkeypatch, tmp_path):
    """Assigning on self is not assigning over a module attribute."""
    source = (
        'def test_state():\n'
        '    self = object()\n'
        '    self.page = lambda x: x\n')
    assert _run(monkeypatch, tmp_path, source) == []


def test_stub_follows_guarded_import(monkeypatch, tmp_path):
    """A re-export imported inside try/except still resolves to the real function."""
    (tmp_path / 'facade.py').write_text(
        'try:\n    from calc import add\nexcept ImportError:\n    add = None\n',
        encoding='utf-8')
    source = (
        'import facade\n'
        'def test_bad(monkeypatch):\n'
        "    monkeypatch.setattr(facade, 'add', lambda a, b=2: None)\n")
    found = _run(monkeypatch, tmp_path, source)
    assert [item['kind'] for item in found] == ['default_mismatch']


def test_stub_external_import_is_cannot_tell(monkeypatch, tmp_path):
    """An imported external module has no syntax tree to compare."""
    (tmp_path / 'facade.py').write_text('import httpx\n', encoding='utf-8')
    source = (
        'import facade\n'
        'def test_ext(monkeypatch):\n'
        "    monkeypatch.setattr(facade, 'httpx', lambda: None)\n")
    found = _run(monkeypatch, tmp_path, source)
    assert [item['kind'] for item in found] == ['cannot_tell']


def _run(monkeypatch, tmp_path, source):
    """Write the real module, stub the adapter and run the stub check."""
    (tmp_path / 'calc.py').write_text(_CALC, encoding='utf-8')
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_tests_changed_files',
                        lambda repo, base, head: ['test_calc.py'])
    monkeypatch.setattr(
        adapter, 'tests_proof_lang_python_file_text',
        lambda repo, ref, path: source)
    return stub.tests_proof_stub_run(
        {'repo': str(tmp_path), 'base': 'base', 'head': 'head',
         'command': 'pytest'})
