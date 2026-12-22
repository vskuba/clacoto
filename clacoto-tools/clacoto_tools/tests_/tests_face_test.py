"""`tests_face_test`: the frozen tools face exists, imports, and only grows.

Search: tools face test, frozen universal API names, tools API growth, face names on clacoto_tools.

The checks read `clacoto_tools/api.py`, compare it with the baseline next to this file, import
every face module and assert the face only grows inside one major version. The face is
self-contained: it names only `clacoto_tools` modules, never the core.
"""
import importlib
from pathlib import Path

import pytest

from clacoto_tools import api as face

BASELINE = Path(__file__).with_name('tests_face_baseline.txt')


def _baseline():
    major, names, modules = None, set(), set()
    for line in BASELINE.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        kind, value = line.split(' ', 1)
        if kind == 'major':
            major = int(value)
        elif kind == 'name':
            names.add(value)
        elif kind == 'module':
            modules.add(value)
    return major, names, modules


def test_face_declares_sorted_unique_names_and_modules():
    assert isinstance(face.CLACOTO_TOOLS_API_MAJOR, int) and face.CLACOTO_TOOLS_API_MAJOR >= 1
    names = list(face.CLACOTO_TOOLS_API_NAMES)
    modules = list(face.CLACOTO_TOOLS_API_MODULES)
    assert names == sorted(set(names))
    assert modules == sorted(set(modules))
    assert all(':' in one and not one.endswith(':') for one in names)
    assert all(one.startswith('clacoto_tools.') for one in names)
    assert all(one.startswith('clacoto_tools.') or one in ('clacoto_tools.path', 'clacoto_tools.api')
               for one in modules)


def test_every_face_name_exists_and_every_face_module_imports():
    modules = {}
    for module in face.CLACOTO_TOOLS_API_MODULES:
        modules[module] = importlib.import_module(module)
    missing = []
    for pair in face.CLACOTO_TOOLS_API_NAMES:
        module, name = pair.split(':', 1)
        try:
            obj = modules.get(module) or importlib.import_module(module)
            getattr(obj, name)
        except Exception as exc:  # noqa: BLE001 — report the exact missing address
            missing.append(f'{pair}: {type(exc).__name__}: {exc}')
    assert missing == []


def test_face_only_grows_within_one_major():
    baseline_major, baseline_names, baseline_modules = _baseline()
    if face.CLACOTO_TOOLS_API_MAJOR < baseline_major:
        raise AssertionError(f'tools major went down: {baseline_major} -> {face.CLACOTO_TOOLS_API_MAJOR}')
    if face.CLACOTO_TOOLS_API_MAJOR != baseline_major:
        return                                      # a major bump may remove or rename entries
    removed_names = sorted(baseline_names - set(face.CLACOTO_TOOLS_API_NAMES))
    removed_modules = sorted(baseline_modules - set(face.CLACOTO_TOOLS_API_MODULES))
    assert removed_names == []
    assert removed_modules == []


@pytest.mark.parametrize('module', ['clacoto_tools.path', 'clacoto_tools.api'])
def test_face_modules_do_not_import_the_core(module):
    source = importlib.import_module(module).__file__
    text = Path(source).read_text(encoding='utf-8')
    assert '\nfrom clacoto.' not in text and '\nimport clacoto.' not in text
