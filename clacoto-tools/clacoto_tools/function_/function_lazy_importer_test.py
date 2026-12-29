"""Tests for clacoto_tools.function_.function_lazy_importer — the module-top import floor's escape hatch.

Search: lazy import helper test, module getattr lazy names, ensure keeps monkeypatch stub,
missing optional library names the extra that installs it

The heavy libraries are stood in by stdlib modules (`decimal`, `json`): the contract under test is
the deferral and the caching, not any one library's weight. A synthetic consumer module carries the
`__getattr__` and the globals the helper fills, exactly as a production module wires it.
"""
import sys
import types

import pytest

from clacoto_tools.function_ import function_lazy_importer as fl
from clacoto_tools.function_.function_lazy_importer import function_lazy_importer


def test_attribute_access_imports_and_caches():
    """First attribute access imports the name and caches it in the module globals."""
    module = _consumer({'Decimal': ('decimal', 'Decimal')})
    from decimal import Decimal
    assert module.Decimal is Decimal
    assert module.__dict__['Decimal'] is Decimal


def test_ensure_populates_globals_before_use():
    """ensure fills the named globals so a function can read them without attribute access."""
    module = _consumer({'Decimal': ('decimal', 'Decimal')})
    module._lazy('Decimal')
    assert 'Decimal' in module.__dict__


def test_ensure_without_names_loads_the_whole_table():
    """ensure() with no names loads every name the table declares."""
    module = _consumer({'Decimal': ('decimal', 'Decimal'), 'dumps': ('json', 'dumps')})
    module._lazy()
    assert 'Decimal' in module.__dict__
    assert 'dumps' in module.__dict__


def test_none_attribute_binds_the_module_itself():
    """A None attribute binds the imported module, not one of its attributes."""
    module = _consumer({'json': ('json', None)})
    import json
    assert module.json is json


def test_unknown_name_raises_attribute_error():
    """An attribute outside the table raises AttributeError, like a plain module."""
    module = _consumer({'Decimal': ('decimal', 'Decimal')})
    with pytest.raises(AttributeError):
        module.not_in_table


def test_ensure_keeps_a_monkeypatch_stub():
    """A name already in the globals — a test's stub — is never overwritten by ensure."""
    module = _consumer({'Decimal': ('decimal', 'Decimal')})
    stub = object()
    module.__dict__['Decimal'] = stub
    module._lazy('Decimal')
    assert module.__dict__['Decimal'] is stub


def test_patching_the_attribute_reads_the_real_name_first():
    """setattr reads the attribute (importing the real name) before replacing the cached global."""
    module = _consumer({'Decimal': ('decimal', 'Decimal')})
    stub = object()
    real = module.Decimal                       # the read imports and caches the real name
    module.Decimal = stub                       # the patch replaces the cached global
    module._lazy('Decimal')
    assert module.Decimal is stub
    assert real is not stub


def test_importing_the_helper_loads_no_heavy_library():
    """The helper itself is stdlib-only: its module globals carry no heavy library."""
    import clacoto_tools.function_.function_lazy_importer as helper
    heavy = {'qdrant_client', 'onnxruntime', 'cv2', 'fastapi', 'pydantic_ai', 'pymysql', 'rq'}
    assert not (set(helper.__dict__) & heavy)
    assert helper.function_lazy_importer is function_lazy_importer


def _consumer(table):
    module = types.ModuleType('lazy_consumer')
    module.__getattr__, module._lazy = function_lazy_importer(module.__dict__, table)
    sys.modules['lazy_consumer'] = module
    return module


# ── the refusal names the line that installs the library ──

class _Dist:
    """An installed distribution: only its requirement lines matter to the lookup."""

    def __init__(self, requires):
        self.requires = requires


def _manifest(monkeypatch):
    """The real manifest of this distribution, so the test reads the same table a person installs."""
    import pathlib
    import tomllib
    data = tomllib.loads((pathlib.Path(fl.__file__).resolve().parents[2]
                          / 'pyproject.toml').read_text(encoding='utf-8'))
    bags = data['project']['optional-dependencies']
    requires = [one for one in data['project']['dependencies']]
    for extra, entries in bags.items():
        requires.extend(f'{one}; extra == "{extra}"' for one in entries)
    monkeypatch.setattr(fl.importlib.metadata, 'distribution', lambda name: _Dist(requires))
    monkeypatch.setattr(fl, '_LAZY_IMPORT_EXTRAS', {})


def test_extra_lookup_names_the_topic_that_carries_the_library(monkeypatch):
    """One topic: that topic answers; a topic and `tools`: the topic, because tools is everything."""
    _manifest(monkeypatch)
    assert fl.function_lazy_importer_extras('qdrant_client') == ('ai',)
    assert fl.function_lazy_importer_extras('yoyo.migrations') == ('mysql',)
    assert fl.function_lazy_importer_extras('bs4') == ('http',)


def test_extra_lookup_names_the_base_floor(monkeypatch):
    """A base dependency answers `base`: no extra installs it, the plain package does."""
    _manifest(monkeypatch)
    assert fl.function_lazy_importer_extras('PIL') == ('base',)


def test_extra_lookup_is_silent_without_metadata(monkeypatch):
    """No readable install — a checkout on PYTHONPATH: no invented line, the caller says it plainly."""
    def missing(name):
        raise Exception('no metadata')
    monkeypatch.setattr(fl.importlib.metadata, 'distribution', missing)
    monkeypatch.setattr(fl, '_LAZY_IMPORT_EXTRAS', {})
    assert fl.function_lazy_importer_extras('redis') == ()


def test_refusal_quotes_the_install_line(monkeypatch):
    """The sentence a person can run: the module, the extra, the command."""
    _manifest(monkeypatch)
    for module, wanted in (('qdrant_client', 'clacoto-tools[ai]'), ('redis', 'clacoto-tools[redis]')):
        text = fl._lazy_import_refusal(ModuleNotFoundError(f"No module named '{module}'",
                                                          name=module))
        assert module in text and wanted in text, text


def test_refusal_of_a_floor_library_offers_the_whole_bag(monkeypatch):
    """httpx stands in every topic: the answer is the bag, with the topics shown as examples."""
    _manifest(monkeypatch)
    text = fl._lazy_import_refusal(ModuleNotFoundError("No module named 'httpx'", name='httpx'))
    assert 'clacoto-tools[tools]' in text and 'floor' in text


def test_refusal_of_an_undeclared_library_names_the_library(monkeypatch):
    """osmium belongs to no extra: the line is the library itself, said without pretending."""
    _manifest(monkeypatch)
    text = fl._lazy_import_refusal(ModuleNotFoundError("No module named 'osmium'", name='osmium'))
    assert 'pip install osmium' in text and 'clacoto-tools[' not in text


def test_missing_lazy_name_raises_module_not_found_with_the_hint(monkeypatch):
    """The type a caller already catches stands, with the install line as its text."""
    _manifest(monkeypatch)
    globals_ = {'__name__': 'fake_module'}
    getattr_, _ensure = fl.function_lazy_importer(
        globals_, {'Anything': ('no_such_optional_library_xyz', 'Anything')})
    with pytest.raises(ModuleNotFoundError) as caught:
        getattr_('Anything')
    assert 'no_such_optional_library_xyz' in str(caught.value)
    assert 'pip install no_such_optional_library_xyz' in str(caught.value)
    assert isinstance(caught.value, ImportError)
