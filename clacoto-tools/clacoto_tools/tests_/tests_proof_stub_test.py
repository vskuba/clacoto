"""Tests for tests_proof_stub: call sites bound to stub and real signatures."""

import clacoto_tools.tests_.tests_proof_lang_python as adapter
import clacoto_tools.tests_.tests_proof_stub as stub

_CALC = '''def add(a, b=1):
    return a + b


def run(x):
    return x


async def fetch(x):
    return x


def caller():
    add(1, 2, 3)
    run(1, 2)
    return None
'''


def test_stub_binds_call_sites_to_both_signatures(monkeypatch, tmp_path):
    """Stub accepts a call the real refuses; defaults and missing stubs do not."""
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
        'call_refused', 'async_mismatch', 'missing_target', 'call_refused']
    assert 'too many positional arguments' in found[0]['message']
    assert 'calc.py:14' in found[0]['message']


def test_stub_renamed_parameters_called_by_position_are_clean(monkeypatch, tmp_path):
    """A stub lambda p, **k for read(path, mode) is no lie called by position."""
    (tmp_path / 'reader.py').write_text(
        'def read(path, mode):\n    return path\n\n\n'
        'def caller():\n    return read("x", "r")\n', encoding='utf-8')
    source = (
        'import reader\n'
        'def test_renamed(monkeypatch):\n'
        "    monkeypatch.setattr(reader, 'read', lambda p, **k: None)\n")
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_file_text',
                        lambda repo, ref, path: source if path == 'test_reader.py' else '')
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_tests_changed_files',
                        lambda repo, base, head: ['test_reader.py'])
    assert stub.tests_proof_stub_run(
        {'repo': str(tmp_path), 'base': 'base', 'head': 'head',
         'command': 'pytest'}) == []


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
    """A side_effect stub accepting a call the real refuses is a finding."""
    source = (
        'from unittest import mock\n'
        'def test_side_effect():\n'
        "    with mock.patch('calc.run', side_effect=lambda y, z: None):\n"
        '        pass\n')
    found = _run(monkeypatch, tmp_path, source)
    assert [item['kind'] for item in found] == ['call_refused']


def test_stub_starred_call_is_counted_once(monkeypatch, tmp_path):
    """A call with *args is no finding, just one closing count."""
    (tmp_path / 'star.py').write_text(
        'def go(x):\n    return x\n\n\n'
        'def caller():\n    return go(*[1])\n', encoding='utf-8')
    source = (
        'import star\n'
        'def test_star(monkeypatch):\n'
        "    monkeypatch.setattr(star, 'go', lambda *args: None)\n")
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_file_text',
                        lambda repo, ref, path: source if path == 'test_star.py' else '')
    monkeypatch.setattr(adapter, 'tests_proof_lang_python_tests_changed_files',
                        lambda repo, base, head: ['test_star.py'])
    found = stub.tests_proof_stub_run(
        {'repo': str(tmp_path), 'base': 'base', 'head': 'head',
         'command': 'pytest'})
    assert [item['kind'] for item in found] == ['unbound_calls']
    assert found[0]['message'] == '1 stub call(s) with *args/**kwargs could not be bound'


def test_stub_follows_reexported_function(monkeypatch, tmp_path):
    """A function imported into the patch target module is resolved."""
    (tmp_path / 'facade.py').write_text(
        'from calc import add\n\n\n'
        'def caller():\n    return add(1, 2, 3)\n', encoding='utf-8')
    source = (
        'import facade\n'
        'def test_bad(monkeypatch):\n'
        "    monkeypatch.setattr(facade, 'add', lambda a, b=1, c=2: None)\n")
    found = _run(monkeypatch, tmp_path, source)
    assert [item['kind'] for item in found] == ['call_refused']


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
        'try:\n    from calc import add\nexcept ImportError:\n    add = None\n\n\n'
        'def caller():\n    return add(1, 2, 3)\n', encoding='utf-8')
    source = (
        'import facade\n'
        'def test_bad(monkeypatch):\n'
        "    monkeypatch.setattr(facade, 'add', lambda a, b=1, c=2: None)\n")
    found = _run(monkeypatch, tmp_path, source)
    assert [item['kind'] for item in found] == ['call_refused']


def test_stub_external_import_is_cannot_tell(monkeypatch, tmp_path):
    """A module this environment cannot import stays cannot_tell."""
    (tmp_path / 'facade.py').write_text('import no_such_pkg_xyz\n', encoding='utf-8')
    source = (
        'import facade\n'
        'def test_ext(monkeypatch):\n'
        "    monkeypatch.setattr(facade.no_such_pkg_xyz, 'thing', lambda: None)\n")
    found = _run(monkeypatch, tmp_path, source)
    assert [item['kind'] for item in found] == ['cannot_tell']
    assert 'facade.no_such_pkg_xyz.thing' in found[0]['message']


def test_stub_resolves_a_standard_library_signature(monkeypatch, tmp_path):
    """A stubbed standard-library name is read by importing it in a child."""
    (tmp_path / 'clock.py').write_text(
        'import time\n\n\ndef now():\n    return time.time()\n', encoding='utf-8')
    source = (
        'import clock\n'
        'def test_now(monkeypatch):\n'
        "    monkeypatch.setattr(clock.time, 'time', lambda: 1.0)\n")
    assert _run(monkeypatch, tmp_path, source) == []


def test_stub_external_module_call_site_is_bound(monkeypatch, tmp_path):
    """A product call to a standard-library name the real signature refuses falls."""
    (tmp_path / 'clock.py').write_text(
        'import time\n\n\ndef now():\n    return time.monotonic(1, 2)\n', encoding='utf-8')
    source = (
        'import clock\n'
        'def test_now(monkeypatch):\n'
        "    monkeypatch.setattr(clock.time, 'monotonic', lambda *args: 0.0)\n")
    found = _run(monkeypatch, tmp_path, source)
    assert [item['kind'] for item in found] == ['call_refused']
    assert 'clock.py:5' in found[0]['message']
    assert 'too many positional arguments' in found[0]['message']


def test_stub_class_real_signature_is_its_init(monkeypatch, tmp_path):
    """A class target is compared by its __init__ signature."""
    (tmp_path / 'flags.py').write_text(
        'import threading\n\n\ndef make():\n    return threading.Event("x")\n',
        encoding='utf-8')
    source = (
        'import flags\n'
        'def test_make(monkeypatch):\n'
        "    monkeypatch.setattr(flags.threading, 'Event', lambda *args: None)\n")
    found = _run(monkeypatch, tmp_path, source)
    assert [item['kind'] for item in found] == ['call_refused']
    assert 'too many positional arguments' in found[0]['message']


def test_stub_class_stub_is_read_by_its_init(monkeypatch, tmp_path):
    """A stub class takes the signature of its __init__ with self dropped."""
    (tmp_path / 'pool.py').write_text(
        'class Pool:\n    def __init__(self, size):\n        self.size = size\n\n\n'
        'def make():\n    return Pool(1, 2)\n', encoding='utf-8')
    source = (
        'import pool\n'
        'class Fake:\n'
        '    def __init__(self, *args):\n'
        '        pass\n'
        'def test_make(monkeypatch):\n'
        "    monkeypatch.setattr(pool, 'Pool', Fake)\n")
    found = _run(monkeypatch, tmp_path, source)
    assert [item['kind'] for item in found] == ['call_refused']
    assert 'pool.py:7' in found[0]['message']


def test_stub_builtin_without_signature_is_one_line_per_name(monkeypatch, tmp_path):
    """A builtin that inspect cannot sign stays cannot_tell once per name."""
    source = (
        'import builtins\n'
        'def test_one(monkeypatch):\n'
        "    monkeypatch.setattr(builtins, 'getattr', lambda obj, name, *a: None)\n"
        'def test_two(monkeypatch):\n'
        "    monkeypatch.setattr(builtins, 'getattr', lambda obj, name, *a: None)\n")
    found = _run(monkeypatch, tmp_path, source)
    assert [item['kind'] for item in found] == ['cannot_tell']
    assert found[0]['file'] == '' and found[0]['line'] == 0
    assert 'builtins.getattr' in found[0]['message']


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
