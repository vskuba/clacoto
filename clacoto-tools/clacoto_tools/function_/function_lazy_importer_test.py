"""Tests for clacoto_tools.function_.function_lazy_importer — the module-top import floor's escape hatch.

Search: lazy import helper test, module getattr lazy names, ensure keeps monkeypatch stub

The heavy libraries are stood in by stdlib modules (`decimal`, `json`): the contract under test is
the deferral and the caching, not any one library's weight. A synthetic consumer module carries the
`__getattr__` and the globals the helper fills, exactly as a production module wires it.
"""
import sys
import types

import pytest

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
