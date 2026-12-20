"""`clacoto_tools_face_test`: the frozen tools face exists, imports, and only grows.

Search: tools face test, frozen universal API names, tools API growth, core API targets on tools face.
"""
import importlib
from pathlib import Path

import clacoto_tools_api as face

BASELINE = Path(__file__).with_name('clacoto_tools_face_baseline.txt')

# The core's frozen API entries that target universal tools; they keep resolving after the split.
BASE_UNIVERSAL_API_NAMES = {
    'clacoto.http_.http_guard:http_guard_token',
    'clacoto.http_.http_guard:http_guard_allow',
    'clacoto.file_.file_walk:file_walk_defaults',
    'clacoto.image_.image_font_pick:image_font_pick_defaults',
    'clacoto_path:clacoto_path_bootstrap',
    'clacoto.text_.text_short:text_short',
    'clacoto.tests_.tests_plugin_seams:tests_plugin_seams_allow_patterns',
    'clacoto.tests_.tests_plugin_seams:tests_plugin_seams_api_mismatch_speaks_one_line',
    'clacoto.tests_.tests_plugin_seams:tests_plugin_seams_card_says_what_the_wiring_says',
    'clacoto.tests_.tests_plugin_seams:tests_plugin_seams_fake_systemctl',
    'clacoto.tests_.tests_plugin_seams:tests_plugin_seams_floors_point_at_the_repository',
    'clacoto.tests_.tests_plugin_seams:tests_plugin_seams_hook_context',
    'clacoto.tests_.tests_plugin_seams:tests_plugin_seams_never_raises_without_base',
    'clacoto.tests_.tests_plugin_seams:tests_plugin_seams_no_base',
    'clacoto.file_.file_write_atomic:file_write_atomic',
    'clacoto.systemd_.systemd_service:systemd_service_install',
}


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


def test_core_api_universal_targets_are_on_the_tools_face():
    from clacoto.clacoto.clacoto_api import CLACOTO_API_LEVEL, CLACOTO_API_NAMES
    from clacoto.clacoto.code_.code_deps_graph import CODE_DEPS_CORE

    core_heads = set(CODE_DEPS_CORE)
    universal = set()
    for pair in CLACOTO_API_NAMES:
        module = pair.split(':', 1)[0]
        parts = module.split('.')
        if module.startswith('clacoto.'):
            if len(parts) > 1 and (parts[1] in core_heads or parts[1] == 'clacoto'):
                continue
        elif parts[0] in core_heads:
            continue
        universal.add(pair)
    assert BASE_UNIVERSAL_API_NAMES <= set(CLACOTO_API_NAMES)
    assert BASE_UNIVERSAL_API_NAMES <= universal
    assert universal <= set(face.CLACOTO_TOOLS_API_NAMES)
    assert CLACOTO_API_LEVEL >= 15


def test_precheck_tools_face_stops_production_and_looks_at_tests(tmp_path):
    from clacoto.deploy_.deploy_precheck import DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_STOP, _check_tools_face

    (tmp_path / 'clacoto_tools_api.py').write_text(
        "CLACOTO_TOOLS_API_MAJOR = 1\n"
        "CLACOTO_TOOLS_API_NAMES = ('clacoto.file_.file_walk:file_walk',)\n"
        "CLACOTO_TOOLS_API_MODULES = ('clacoto.file_.file_walk',)\n", encoding='utf-8')
    production = tmp_path / 'src' / 'clacoto' / 'deploy_' / 'deploy_off.py'
    production.parent.mkdir(parents=True)
    production.write_text('from clacoto.file_.file_walk import off_face\n', encoding='utf-8')
    test_file = production.with_name('deploy_off_test.py')
    test_file.write_text('from clacoto.file_.file_walk import off_face\n', encoding='utf-8')
    rows = _check_tools_face(tmp_path, None)
    levels = {(one['where'].split(':', 1)[0].rsplit('/', 1)[-1], one['level']) for one in rows}
    assert ('deploy_off.py', DEPLOY_PRECHECK_STOP) in levels
    assert ('deploy_off_test.py', DEPLOY_PRECHECK_LOOK) in levels
    assert all(one['level'] in (DEPLOY_PRECHECK_STOP, DEPLOY_PRECHECK_LOOK) for one in rows)
