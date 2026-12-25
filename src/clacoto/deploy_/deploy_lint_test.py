"""Tests for `deploy_lint`: every rule has a good case and a breaking case."""


import json


import os
import re


import shutil


import subprocess


import sys


import threading
import time


from http.server import BaseHTTPRequestHandler, HTTPServer


from pathlib import Path


import pytest
from clacoto_tools.git_.git_command import git_command_ask


import clacoto.deploy_.deploy_lint as dl


import clacoto.deploy_.deploy_lint_machine as dm


import clacoto.deploy_.deploy_ship as ds


from clacoto.deploy_.deploy_lint import deploy_lint


from clacoto.deploy_.deploy_ship_test_helpers import (
    _add_registry_entry,
    _fake_bins,
    _hide_uv,
    _make_release_package,
    _make_release_repo,
    _make_service_package,
    _use_real_release_env,
)


FULL = 'a' * 40


OTHER = 'b' * 40


BREAKING = {
    'version_agrees': 'test_version_agrees_breaks_on_a_differing_place',
    'floors_cover_pins': 'test_floors_cover_pins_breaks_when_tools_floor_is_lower',
    'git_pins_agree': 'test_git_pins_agree_breaks',
    'core_pins_agree': 'test_core_pins_agree_breaks',
    'tests_started_uniformly': 'test_tests_started_uniformly_breaks',
    'declared_version_has_tag': 'test_declared_version_has_tag_breaks',
    'script_names_unique': 'test_script_names_unique_breaks',
    'entry_points_exist': 'test_entry_points_exist_breaks',
    'top_modules_unique': 'test_top_modules_unique_breaks',
    'release_tree_clean': 'test_release_tree_clean_breaks',
    'min_api_level_agrees': 'test_min_api_level_agree_breaks',
    'services_declare_cleanly': 'test_services_declare_cleanly_breaks',
    'runtime_paths_only_current': 'test_runtime_paths_only_current_breaks',
    'packages_declare_checks_and_data': 'test_packages_declare_checks_and_data_breaks',
    'unreleased_version_has_entry': 'test_unreleased_version_has_entry_breaks_without_entry',
    'rule_holders_exist': 'test_rule_holders_exist_breaks',
    'current_generation_complete': 'test_current_generation_complete_breaks',
    'installed_versions_match_list': 'test_installed_versions_match_list_breaks',
    'services_run_current': 'test_services_run_current_breaks',
    'service_unit_installed': 'test_service_unit_installed_breaks',
    'service_active': 'test_service_active_breaks',
    'service_health_live': 'test_service_health_live_breaks',
    'service_runtime': 'test_service_runtime_breaks',
    'previous_generation_complete': 'test_previous_generation_complete_breaks',
    'release_lists_not_orphaned': 'test_release_lists_not_orphaned_breaks_without_a_live_lock',
    'plugin_copies_match_list': 'test_plugin_copies_match_list_breaks',
    'no_bak_units': 'test_no_bak_units_breaks',
    'plugin_copies_within_keep': 'test_plugin_copies_within_keep_breaks',
    'registry_rows_have_folder': 'test_registry_rows_have_folder_breaks',
    'no_dropin_changes_execstart': 'test_no_dropin_changes_execstart_breaks',
    'no_masked_unit': 'test_no_masked_unit_breaks',
    'one_core_data_folder': 'test_one_core_data_folder_breaks',
    'current_moved_only_by_release': 'test_current_moved_only_by_release_breaks',
    'installed_copies_not_newer_than_list': 'test_installed_copies_not_newer_than_list_breaks',
}


def test_version_agrees_good(tmp_path):
    """Checks version agrees good."""
    _assert_ok(deploy_lint(str(_make_repo(tmp_path))))


@pytest.mark.parametrize('relative,text', [
    ('pyproject.toml', None),
    ('.claude-plugin/plugin.json', json.dumps({'name': 'clacoto', 'version': '9.9.9'})),
    ('src/clacoto/clacoto/clacoto_extensions.py', "CLACOTO_BASE_VERSION = '9.9.9'\n"),
    ('clacoto-tools/pyproject.toml',
     '[project]\nname = "clacoto-tools"\nversion = "9.9.9"\n'),
    ('clacoto-tools/clacoto_tools/__init__.py', '__version__ = "9.9.9"\n'),
    ('src/clacoto/__init__.py', '__version__ = "9.9.9"\n'),
    ('src/clacoto/docs_/about/clacoto_tools.json', json.dumps({'version': '9.9.9'})),
])
def test_version_agrees_breaks_on_a_differing_place(tmp_path, relative, text):
    """Checks version agrees breaks on a differing place."""
    root = _make_repo(tmp_path)
    if relative == 'pyproject.toml':
        path = root / relative
        path.write_text(path.read_text(encoding='utf-8').replace('0.1.0', '9.9.9'),
                        encoding='utf-8')
    else:
        _write(root / relative, text)
    res = deploy_lint(str(root))
    _assert_stop(res, 'version_agrees')


def test_version_agrees_treats_pep440_equivalent_versions_as_one(tmp_path):
    """1.0 and 1.0.0 are the same version, even when written differently."""
    root = _make_repo(tmp_path, core='1.0')
    _write(root / '.claude-plugin' / 'plugin.json',
           json.dumps({'name': 'clacoto', 'version': '1.0.0'}))
    _assert_ok(deploy_lint(str(root)))


def test_floors_cover_pins_good(tmp_path):
    """Checks floors cover pins good."""
    _assert_ok(deploy_lint(str(_make_repo(tmp_path))))


def test_floors_cover_pins_treats_equivalent_floor_and_pin_as_equal(tmp_path):
    """A 1.0 floor already covers the 1.0.0 release under PEP 440."""
    root = _make_repo(tmp_path, dependencies=['"clacoto-tools>=1.0"'])
    _assert_ok(deploy_lint(str(root)))


def test_floors_cover_pins_breaks_when_tools_floor_is_lower(tmp_path):
    """Checks floors cover pins breaks when tools floor is lower."""
    root = _make_repo(tmp_path)
    _write(root / 'requirements.txt', 'clacoto-tools>=0.9.0,<2\n')
    _assert_stop(deploy_lint(str(root)), 'floors_cover_pins')


def test_floors_cover_pins_breaks_when_core_floor_is_lower(tmp_path):
    """Checks floors cover pins breaks when core floor is lower."""
    lock = ('[[package]]\nname = "clacoto"\nversion = "0.2.0"\n'
            'source = { git = "https://example.com/core?rev=' + FULL + '#' + FULL + '" }\n'
            '[[package]]\nname = "clacoto-tools"\nversion = "1.0.0"\n'
            'source = { editable = "clacoto-tools" }\n')
    root = _make_repo(tmp_path, dependencies=['"clacoto>=0.1.0"'], uv_lock=lock)
    _assert_stop(deploy_lint(str(root)), 'floors_cover_pins')


def test_floors_cover_pins_breaks_on_a_non_numeric_floor(tmp_path):
    """Checks floors cover pins breaks on a non numeric floor."""
    root = _make_repo(tmp_path)
    _write(root / 'requirements.txt', 'clacoto-tools>=1.0.0rc1,<2\n')
    _assert_stop(deploy_lint(str(root)), 'floors_cover_pins')


def test_floors_cover_pins_breaks_when_export_pins_higher(tmp_path):
    """Checks floors cover pins breaks when the pinned export names a higher release."""
    root = _make_repo(tmp_path)
    _write(root / 'requirements-pinned.txt', 'clacoto-tools==1.1.0\n')
    _assert_stop(deploy_lint(str(root)), 'floors_cover_pins')


def test_git_pins_agree_good(tmp_path):
    """Checks git pins agree good."""
    _assert_ok(deploy_lint(str(_git_repo_for_pins(tmp_path))))


def test_git_pins_agree_accepts_core_omitted_by_uv_export(tmp_path):
    """The uv export header's --no-emit-package names a dependency the export may leave out."""
    root = _make_repo(tmp_path, dependencies=[], pinned=(
        '# This file was autogenerated by uv via the following command:\n'
        '#    uv export --no-emit-project --format requirements-txt '
        '--no-emit-package clacoto\n'))
    with (root / 'pyproject.toml').open('a', encoding='utf-8') as handle:
        handle.write('\n[tool.uv.sources]\nclacoto = { git = '
                     '"https://github.com/vskuba/clacoto", rev = "' + FULL + '" }\n')
    lock = ('[[package]]\nname = "clacoto"\nversion = "0.1.0"\n'
            'source = { git = "https://github.com/vskuba/clacoto?rev=' + FULL + '#' +
            FULL + '" }\n[[package]]\nname = "clacoto-tools"\nversion = "1.0.0"\n'
            'source = { editable = "clacoto-tools" }\n')
    _write(root / 'uv.lock', lock)
    _assert_ok(deploy_lint(str(root)))


@pytest.mark.parametrize('dynamic', [True, False])
def test_git_pins_agree_reads_the_files_pyproject_names(tmp_path, dynamic):
    """With `dynamic` dependencies a git pin in a requirement file is pyproject's own; else it is not."""
    pin = 'checker @ git+https://github.com/vskuba/checker@' + FULL
    root = _make_repo(tmp_path, dependencies=[], pinned=pin + '\n')
    _write(root / 'requirements-dev.txt', pin + ' ; python_version >= "3.11"\n')
    if dynamic:
        path = root / 'pyproject.toml'
        path.write_text(re.sub(r'(?m)^dependencies = .*$', 'dynamic = ["dependencies"]',
                               path.read_text(encoding='utf-8'), count=1), encoding='utf-8')
    _write(root / 'uv.lock', '[[package]]\nname = "checker"\nversion = "1.0.0"\n'
           'source = { git = "https://github.com/vskuba/checker?rev=' + FULL + '#' + FULL + '" }\n')
    result = deploy_lint(str(root))
    if dynamic:
        _assert_ok(result)
    else:
        _assert_stop(result, 'git_pins_agree')


def test_git_pins_agree_stops_when_omitted_package_is_exported_with_other_commit(tmp_path):
    """Omission from the export does not excuse a present pin that disagrees."""
    root = _make_repo(tmp_path, dependencies=[], pinned=(
        '#    uv export --no-emit-package clacoto\n'
        'clacoto @ git+https://github.com/vskuba/clacoto@' + OTHER + '\n'))
    with (root / 'pyproject.toml').open('a', encoding='utf-8') as handle:
        handle.write('\n[tool.uv.sources]\nclacoto = { git = '
                     '"https://github.com/vskuba/clacoto", rev = "' + FULL + '" }\n')
    lock = ('[[package]]\nname = "clacoto"\nversion = "0.1.0"\n'
            'source = { git = "https://github.com/vskuba/clacoto?rev=' + FULL + '#' +
            FULL + '" }\n[[package]]\nname = "clacoto-tools"\nversion = "1.0.0"\n'
            'source = { editable = "clacoto-tools" }\n')
    _write(root / 'uv.lock', lock)
    _assert_stop(deploy_lint(str(root)), 'git_pins_agree')


@pytest.mark.parametrize('case', [
    'pyproject_short', 'lock_short', 'pinned_short', 'lock_missing', 'pinned_missing',
    'lock_mismatch', 'tag_not_commit',
])
def test_git_pins_agree_breaks(tmp_path, case):
    """Checks git pins agree breaks."""
    if case == 'pyproject_short':
        root = _git_repo_for_pins(tmp_path, pyproject_rev=FULL[:12])
    elif case == 'lock_short':
        root = _git_repo_for_pins(tmp_path, lock_rev=FULL[:12])
    elif case == 'pinned_short':
        root = _git_repo_for_pins(tmp_path, pinned_rev=FULL[:12])
    elif case == 'lock_missing':
        root = _git_repo_for_pins(tmp_path, skip_lock=True)
    elif case == 'pinned_missing':
        root = _git_repo_for_pins(tmp_path, skip_pinned=True)
    elif case == 'lock_mismatch':
        root = _git_repo_for_pins(tmp_path, lock_rev=OTHER)
    else:
        root = _git_repo_for_pins(tmp_path, pyproject_rev='v1.0.0',
                                  lock_rev='v1.0.0', pinned_rev='v1.0.0')
    _assert_stop(deploy_lint(str(root)), 'git_pins_agree')


def test_services_declare_cleanly_good(tmp_path):
    """Checks services declare cleanly good."""
    root = _make_repo(tmp_path)
    _append_service(
        root,
        "ServiceRecord(name='demo', description='Demo', command='demo-serve', "
        "port=9001, health='/health', replaces=('other.service',))")
    _assert_ok(deploy_lint(str(root)))


@pytest.mark.parametrize('case', [
    'duplicate_name', 'duplicate_port', 'replaces_declared', 'syntax', 'non_literal',
    'invalid_fields',
])
def test_services_declare_cleanly_breaks(tmp_path, case):
    """Checks services declare cleanly breaks."""
    root = _make_repo(tmp_path)
    if case == 'duplicate_name':
        _append_service(root,
                        "ServiceRecord(name='demo', description='Demo', command='one', port=9001)",
                        "ServiceRecord(name='demo', description='Demo', command='two', port=9002)")
    elif case == 'duplicate_port':
        _append_service(root,
                        "ServiceRecord(name='one', description='One', command='one', port=9001)",
                        "ServiceRecord(name='two', description='Two', command='two', port=9001)")
    elif case == 'replaces_declared':
        _append_service(root,
                        "ServiceRecord(name='one', description='One', command='one', port=9001)",
                        "ServiceRecord(name='two', description='Two', command='two', port=9002, "
                        "replaces=('one.service',))")
    elif case == 'syntax':
        _write(root / 'src' / 'demo' / 'service_' / 'service.py', 'def broken(:\n')
    elif case == 'non_literal':
        _write(root / 'src' / 'demo' / 'service_' / 'service.py',
               _service_text('ServiceRecord(name=NAME, description="Demo", command="one")'))
    else:
        _append_service(root, "ServiceRecord(name='demo', description='Demo', command='one', port='no')")
    _assert_stop(deploy_lint(str(root)), 'services_declare_cleanly')


def test_runtime_paths_only_current_good(tmp_path):
    """Checks a project .venv, a current path and the required legacy launcher fallback are ok."""
    root = _make_repo(tmp_path)
    _write(root / 'deploy' / 'demo.service',
           'ExecStart=/srv/app/venvs/current/bin/python -m demo\n')
    _write(root / 'scripts' / 'run.sh',
           '#!/bin/sh\nproject=$PWD/.venv/bin/python\n'
           'plugin=$CLAUDE_PLUGIN_DATA/venv/bin/python\n'
           'live=$HOME/.claude/plugins/data/demo/venvs/current/bin/python\n')
    _write(root / 'settings_' / 'settings.py',
           "ConfigSetting(key='python', default='$HOME/project/.venv/bin/python')\n")
    _assert_ok(deploy_lint(str(root)))


@pytest.mark.parametrize('case', ['unit', 'script', 'setting', 'script_lib', 'legacy_unit',
                                  'current_old'])
def test_runtime_paths_only_current_breaks(tmp_path, case):
    """Checks runtime paths only current breaks."""
    root = _make_repo(tmp_path)
    if case == 'unit':
        _write(root / 'deploy' / 'demo.service',
               'ExecStart=$HOME/.claude/plugins/data/demo/venvs/old/bin/python -m demo\n')
    elif case == 'script':
        _write(root / 'scripts' / 'run.sh',
               '#!/bin/sh\npython=$HOME/.local/share/other/venv/bin/python\n')
    elif case == 'setting':
        _write(root / 'settings_' / 'settings.py',
               "ConfigSetting(key='python', default='$HOME/.local/share/other/venv/bin/python')\n")
    elif case == 'script_lib':
        _write(root / 'scripts' / 'run.sh',
               '#!/bin/sh\npython=$HOME/.local/share/other/venv/lib/python3.11/site-packages\n')
    elif case == 'legacy_unit':
        _write(root / 'deploy' / 'demo.service',
               'ExecStart=$CLAUDE_PLUGIN_DATA/venv/bin/python -m demo\n')
    else:
        _write(root / 'scripts' / 'run.sh',
               '#!/bin/sh\npython=$HOME/.claude/plugins/data/demo/venvs/current-old/bin/python\n')
    _assert_stop(deploy_lint(str(root)), 'runtime_paths_only_current')


def test_unreleased_version_has_entry_without_changelog(tmp_path):
    """Checks unreleased version has entry without changelog."""
    _assert_ok(deploy_lint(str(_git_repo(
        tmp_path, tags=['v0.1.0', 'v0.2.0', 'clacoto-tools-v1.0.0']))))


def test_unreleased_version_has_entry_when_version_is_tagged(tmp_path):
    """Checks unreleased version has entry when version is tagged."""
    root = _make_repo(tmp_path, core='0.2.0')
    _git(root, 'init', '-q')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'base')
    _git(root, 'tag', 'v0.2.0')
    _git(root, 'tag', 'clacoto-tools-v1.0.0')
    _assert_ok(deploy_lint(str(root)))


def test_unreleased_version_has_entry_treats_pep440_tag_as_current(tmp_path):
    """Tag v1.0.0 is the current 1.0 version, so no changelog entry is required."""
    root = _make_repo(tmp_path, core='1.0')
    _write(root / 'CHANGELOG.md', '## 0.9.0\n- old release\n')
    _git(root, 'init', '-q')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'base')
    _git(root, 'tag', 'v1.0.0')
    _git(root, 'tag', 'clacoto-tools-v1.0.0')
    _assert_ok(deploy_lint(str(root)))


def test_unreleased_version_has_entry_good_entry(tmp_path):
    """Checks unreleased version has entry good entry."""
    root = _git_repo(tmp_path, tags=['v0.1.0', 'v0.2.0', 'clacoto-tools-v1.0.0'])
    _write(root / 'CHANGELOG.md', '## 0.1.0\n- first release\n')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'changelog')
    _assert_ok(deploy_lint(str(root)))


def test_unreleased_version_has_entry_breaks_without_entry(tmp_path):
    """Checks unreleased version has entry breaks without entry."""
    root = _git_repo(tmp_path, tags=['v0.2.0'])
    _write(root / 'CHANGELOG.md', '## 0.0.9\n- old release\n')
    _assert_stop(deploy_lint(str(root)), 'unreleased_version_has_entry')


def test_unreleased_version_has_entry_breaks_for_tools_tag(tmp_path):
    """Checks unreleased version has entry breaks for tools tag."""
    root = _git_repo(tmp_path, tags=['clacoto-tools-v1.1.0'])
    _write(root / 'CHANGELOG.md', '## 0.9.0\n')
    _assert_stop(deploy_lint(str(root)), 'unreleased_version_has_entry')


def test_current_generation_complete_good(tmp_path):
    """Checks current generation complete good."""
    _assert_ok(deploy_lint(machine=True, data_dir=str(_make_machine(tmp_path)['data']),
                         claude_home=str(tmp_path / 'claude')))


@pytest.mark.parametrize('case', [
    'absolute', 'missing_target', 'missing_stamp', 'missing_python', 'missing_release',
    'stamp_mismatch', 'not_symlink', 'link_escapes', 'missing_release_list',
])
def test_current_generation_complete_breaks(tmp_path, case):
    """Checks current generation complete breaks."""
    fix = _make_machine(tmp_path)
    current = fix['data'] / 'venvs' / 'current'
    generation = fix['data'] / 'venvs' / fix['stamp']
    if case == 'absolute':
        current.unlink()
        current.symlink_to(generation.resolve())
    elif case == 'missing_target':
        current.unlink()
        current.symlink_to('0.9.9@missing')
    elif case == 'missing_stamp':
        (generation / '.clacoto-plugin-stamp').unlink()
    elif case == 'missing_python':
        (generation / 'bin' / 'python').unlink()
    elif case == 'missing_release':
        (generation / '.clacoto-release.json').unlink()
    elif case == 'stamp_mismatch':
        payload = dict(fix['payload'])
        payload['stamp'] = '9.9.9@other'
        _write(generation / '.clacoto-release.json', json.dumps(payload))
    elif case == 'not_symlink':
        current.unlink()
        current.mkdir()
    elif case == 'missing_release_list':
        (fix['data'] / 'releases' / f"{fix['stamp']}.json").unlink()
    else:
        current.unlink()
        current.symlink_to('../venvs/' + fix['stamp'])
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'current_generation_complete')


def test_missing_release_list_stops_once_and_dependants_wait(tmp_path):
    """Checks the missing-list cause is reported once and the three dependants wait."""
    fix = _make_machine(tmp_path, with_release=False)
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    stops = [one['rule'] for one in res['rules'] if one['status'] == 'stop']
    assert stops == ['current_generation_complete']
    for name in ('installed_versions_match_list', 'previous_generation_complete',
                 'plugin_copies_match_list', 'current_moved_only_by_release',
                 'installed_copies_not_newer_than_list'):
        row = _rule(res, name)
        assert row['status'] == 'wait', row
        assert row['findings'] == [], row
        assert row['waiting_for'] == 'current_generation_complete', row
    assert not res['ok'] and res['result'] == 'stop'
    text = dl.deploy_lint_format(res)
    assert 'wait installed_versions_match_list' in text
    assert 'waits for current_generation_complete' in text


def test_installed_plugin_versions_treat_pep440_equivalents_as_equal(tmp_path):
    """Installed 0.2.0 and list/plugin 0.2 are the same version."""
    fix = _make_machine(tmp_path)
    payload = dict(fix['payload'])
    payload['packages'] = [dict(one, version='0.2') if one['name'] == 'clacoto' else one
                           for one in payload['packages']]
    _rewrite_release(fix, payload)
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                         claude_home=str(fix['claude'])))


def test_installed_versions_match_list_good(tmp_path):
    """Checks installed versions match list good."""
    _assert_ok(deploy_lint(machine=True, data_dir=str(_make_machine(tmp_path)['data']),
                         claude_home=str(tmp_path / 'claude')))


@pytest.mark.parametrize('case', ['package_version', 'missing', 'locked_version'])
def test_installed_versions_match_list_breaks(tmp_path, case):
    """Checks installed versions match list breaks."""
    fix = _make_machine(tmp_path)
    generation = fix['data'] / 'venvs' / fix['stamp']
    dist = generation / 'lib' / 'python3.11' / 'site-packages' / 'clacoto-0.2.0.dist-info'
    if case == 'package_version':
        _write(dist / 'METADATA', 'Name: clacoto\nVersion: 0.9.9\n')
    elif case == 'missing':
        shutil.rmtree(dist)
    else:
        payload = dict(fix['payload'])
        payload['locked'] = {'dep': '2.0.0'}
        _rewrite_release(fix, payload)
        _write(fix['claude'] / 'plugins' / 'cache' / 'clacoto' / FULL /
               'pyproject.toml', '[project]\nname = "clacoto"\nversion = "0.2.0"\n')
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'installed_versions_match_list')


def test_installed_versions_match_list_breaks_on_an_extra_package(tmp_path):
    """An installed distribution the release list does not name breaks the equality."""
    fix = _make_machine(tmp_path)
    generation = fix['data'] / 'venvs' / fix['stamp']
    _write(generation / 'lib' / 'python3.11' / 'site-packages' / 'extra-9.9.dist-info' /
           'METADATA', 'Name: extra\nVersion: 9.9\n')

    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))

    _assert_stop(res, 'installed_versions_match_list')
    assert any('extra' in one['fact'] for one in _rule(
        res, 'installed_versions_match_list')['findings'])


def test_installed_versions_match_list_ignores_the_bootstrap_packages(tmp_path):
    """pip and setuptools are the venv's own bootstrap, not release-list extras."""
    fix = _make_machine(tmp_path)
    generation = fix['data'] / 'venvs' / fix['stamp']
    for name, version in (('pip', '25.1.1'), ('setuptools', '68.0.0')):
        _write(generation / 'lib' / 'python3.11' / 'site-packages' /
               f'{name}-{version}.dist-info' / 'METADATA',
               f'Name: {name}\nVersion: {version}\n')

    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                           claude_home=str(fix['claude'])))


def test_services_run_current_good(tmp_path, monkeypatch):
    """A console-script shebang in the active generation is current, not another environment."""
    fix = _service_machine(tmp_path)
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    _patch_service(monkeypatch, [
        f'{fix["data"]}/venvs/{fix["stamp"]}/bin/python',
        f'{fix["data"]}/venvs/current/bin/svc-cli', 'serve',
        f'--python={fix["data"]}/venvs/{fix["stamp"]}/bin/python'])
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                         claude_home=str(fix['claude'])))


def test_services_run_current_good_with_only_the_active_generation_path(tmp_path, monkeypatch):
    """A process pointing at the generation current resolves to is current even without the link text."""
    fix = _service_machine(tmp_path)
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    _patch_service(monkeypatch, [f'{fix["data"]}/venvs/{fix["stamp"]}/bin/python', '-m', 'svc'])
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                         claude_home=str(fix['claude'])))


@pytest.mark.parametrize('case', [
    'unit_old', 'unit_foreign', 'process_old', 'process_mixed_old', 'missing_unit',
    'inactive', 'settings_old', 'command_old', 'undeclared_data_old', 'current_old',
    'missing_timer', 'replaces_old',
])
def test_services_run_current_breaks(tmp_path, monkeypatch, case):
    """Checks services run current breaks."""
    schedule = 'hourly' if case == 'missing_timer' else ''
    fix = _service_machine(tmp_path, schedule=schedule)
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    old = f'{fix["data"]}/venvs/0.1.0@old/bin/python'
    _patch_service(monkeypatch, [f'{fix["data"]}/venvs/current/bin/python', '-m', 'svc'])
    if case == 'unit_old':
        _write(fix['units'] / 'svc.service', f'[Service]\nExecStart={old} -m svc\n')
    elif case == 'unit_foreign':
        _write(fix['units'] / 'svc.service',
               '[Service]\nExecStart=$HOME/.local/share/other/venv/bin/python -m svc\n')
    elif case == 'current_old':
        _write(fix['units'] / 'svc.service',
               f'[Service]\nExecStart={fix["data"]}/venvs/current-old/bin/python -m svc\n')
    elif case == 'process_old':
        _patch_service(monkeypatch, [old, '-m', 'svc'])
    elif case == 'process_mixed_old':
        _patch_service(monkeypatch, [
            old, f'{fix["data"]}/venvs/current/bin/svc-cli', 'serve'])
    elif case == 'missing_unit':
        (fix['units'] / 'svc.service').unlink()
    elif case == 'inactive':
        monkeypatch.setattr(dm, 'systemd_status_get',
                            lambda unit, user=True: {'state': 'inactive', 'pid': 0})
    elif case == 'settings_old':
        _write(fix['claude'] / 'settings.json',
               json.dumps({'plugins': {'options': {'PYTHON': old}}}))
    elif case == 'command_old':
        _write(fix['claude'] / 'commands' / 'run.md', f'Run {old} -m svc\n')
    elif case == 'undeclared_data_old':
        _write(fix['units'] / 'other.service', f'[Service]\nExecStart={old} -m other\n')
    elif case == 'replaces_old':
        payload = dict(fix['payload'])
        payload['services'] = {'records': [{
            'name': 'svc', 'command': 'svc-cli', 'schedule': '',
            'replaces': ['legacy.service']}]}
        _rewrite_release(fix, payload)
        _write(fix['units'] / 'legacy.service',
               f'[Service]\nExecStart={old} -m legacy\n')
    else:
        pass
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'services_run_current')


def test_services_run_current_stops_when_the_process_generation_cannot_be_told(
        tmp_path, monkeypatch):
    """A command line saying venvs/current is not evidence when /proc cannot name the generation."""
    fix = _service_machine(tmp_path)
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    _patch_service(monkeypatch, [f'{fix["data"]}/venvs/current/bin/python', '-m', 'svc'])
    monkeypatch.setattr(dm, '_lint_process_generation', lambda pid, data, cmdline: None)

    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))

    _assert_stop(res, 'services_run_current')


def test_services_run_current_ignores_foreign_unit_settings_and_commands(tmp_path, monkeypatch):
    """Checks files outside the declared or data-directory scope vanish from the report."""
    fix = _service_machine(tmp_path)
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    _patch_service(monkeypatch, [f'{fix["data"]}/venvs/{fix["stamp"]}/bin/python', '-m', 'svc'])
    foreign = '/home/other-product/.venv/bin/python'
    _write(fix['units'] / 'foreign.service', f'[Service]\nExecStart={foreign} -m foreign\n')
    _write(fix['claude'] / 'settings.json',
           json.dumps({'plugins': {'options': {'PYTHON': foreign}}}))
    _write(fix['claude'] / 'commands' / 'run.md', f'Run {foreign} -m foreign\n')
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                           claude_home=str(fix['claude'])))


def test_services_run_current_scheduled_good(tmp_path, monkeypatch):
    """Checks a scheduled service is checked by its timer, not by a persistent process."""
    fix = _service_machine(tmp_path, schedule='hourly')
    _write(fix['units'] / 'svc.timer',
           '[Timer]\nOnCalendar=hourly\nUnit=svc.service\n')
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    monkeypatch.setattr(dm, 'systemd_status_get',
                        lambda unit, user=True: {'state': 'inactive', 'pid': 0})
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    assert _rule(res, 'services_run_current')['status'] == 'ok'


def test_service_unit_installed_good(tmp_path, monkeypatch):
    """The installed unit and timer equal the text rendered from the release record."""
    fix = _live_service_machine(tmp_path)
    _live_patch_service(fix, monkeypatch)
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                           claude_home=str(fix['claude'])))


def test_service_unit_installed_breaks(tmp_path, monkeypatch):
    """A missing installed unit stops the machine lint."""
    fix = _live_service_machine(tmp_path)
    _live_patch_service(fix, monkeypatch)
    (fix['units'] / 'clacoto-svc.service').unlink()
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'service_unit_installed')
    assert any('is missing' in one['fact']
               for one in _rule(res, 'service_unit_installed')['findings'])


def test_service_active_good(tmp_path, monkeypatch):
    """An active unit passes the live active rule."""
    fix = _live_service_machine(tmp_path)
    _live_patch_service(fix, monkeypatch)
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                           claude_home=str(fix['claude'])))


def test_service_active_breaks(tmp_path, monkeypatch):
    """An inactive unit stops the machine lint."""
    fix = _live_service_machine(tmp_path)
    _live_patch_service(fix, monkeypatch)
    monkeypatch.setattr(dm, 'systemd_status_get',
                        lambda unit, user=True: {'state': 'inactive', 'pid': 0})
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'service_active')
    assert any('not active' in one['fact']
               for one in _rule(res, 'service_active')['findings'])


def test_service_health_live_good(tmp_path, monkeypatch):
    """A ported service answers 200 with its name and the installed runtime version."""
    fix = _live_service_machine(tmp_path, port=18997)
    _live_patch_service(fix, monkeypatch)
    monkeypatch.setattr(dm, 'systemd_service_record_health_ask', lambda record: {
        'ok': True, 'status': 200, 'url': 'http://127.0.0.1:18997/health', 'reason': '',
        'json': {'service': 'clacoto-svc', 'version': '0.2.0'}})
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                           claude_home=str(fix['claude'])))


def test_service_health_live_breaks(tmp_path, monkeypatch):
    """A health answer other than 200 stops the machine lint with the real reason."""
    fix = _live_service_machine(tmp_path, port=18997)
    _live_patch_service(fix, monkeypatch)
    monkeypatch.setattr(dm, 'systemd_service_record_health_ask', lambda record: {
        'ok': False, 'status': 503, 'url': 'http://127.0.0.1:18997/health',
        'reason': 'HTTP 503'})
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'service_health_live')
    assert any('HTTP 503' in one['fact']
               for one in _rule(res, 'service_health_live')['findings'])


def test_service_runtime_good(tmp_path, monkeypatch):
    """A process running the current generation passes the runtime rule."""
    fix = _live_service_machine(tmp_path)
    _live_patch_service(fix, monkeypatch)
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                           claude_home=str(fix['claude'])))


def test_service_runtime_breaks(tmp_path, monkeypatch):
    """A process running an older generation stops the machine lint."""
    fix = _live_service_machine(tmp_path)
    _live_patch_service(fix, monkeypatch)
    monkeypatch.setattr(dm, '_lint_process_generation',
                        lambda pid, data, cmdline: '0.1.0@old')
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'service_runtime')
    assert any('0.1.0@old' in one['fact']
               for one in _rule(res, 'service_runtime')['findings'])


def test_previous_generation_complete_good(tmp_path):
    """Checks previous generation complete good."""
    _assert_ok(deploy_lint(machine=True, data_dir=str(_make_machine(tmp_path)['data']),
                         claude_home=str(tmp_path / 'claude')))


@pytest.mark.parametrize('case', [
    'missing', 'missing_stamp', 'missing_python', 'no_previous', 'wrong_list_stamp',
])
def test_previous_generation_complete_breaks(tmp_path, case):
    """Checks previous generation complete breaks."""
    fix = _make_machine(tmp_path)
    previous = fix['data'] / 'venvs' / '0.1.0@old'
    if case == 'missing':
        shutil.rmtree(previous)
    elif case == 'missing_stamp':
        (previous / '.clacoto-plugin-stamp').unlink()
    elif case == 'missing_python':
        (previous / 'bin' / 'python').unlink()
    elif case == 'no_previous':
        payload = dict(fix['payload'])
        payload['previous'] = ''
        _rewrite_release(fix, payload)
    else:
        _write(previous / '.clacoto-release.json',
               json.dumps({'stamp': '9.9.9@other', 'packages': [{'name': 'x'}],
                           'locked': {}}))
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'previous_generation_complete')


def test_release_lists_not_orphaned_live_list_is_ok(tmp_path):
    """Checks release lists not orphaned live list is ok."""
    _assert_ok(deploy_lint(machine=True, data_dir=str(_make_machine(tmp_path)['data']),
                         claude_home=str(tmp_path / 'claude')))


@pytest.mark.parametrize('result', ['planned', 'built', 'checked'])
def test_release_lists_not_orphaned_breaks_without_a_live_lock(tmp_path, result, monkeypatch):
    """Checks release lists not orphaned breaks without a live lock."""
    fix = _make_machine(tmp_path, result=result)
    monkeypatch.setattr(dm, '_lint_release_lock_held', lambda data: False)
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'release_lists_not_orphaned')


@pytest.mark.parametrize('result', ['planned', 'built', 'checked'])
def test_release_lists_not_orphaned_passes_with_a_live_lock(tmp_path, result, monkeypatch):
    """Checks release lists not orphaned passes with a live lock."""
    fix = _make_machine(tmp_path, result=result)
    monkeypatch.setattr(dm, '_lint_release_lock_held', lambda data: True)
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    assert _rule(res, 'release_lists_not_orphaned')['status'] == 'ok'


@pytest.mark.parametrize('result', ['planned', 'built', 'checked'])
def test_release_lists_not_orphaned_accepts_a_continuing_ship(tmp_path, result, monkeypatch):
    """A continuing --resume/--update is the living process that owns its list."""
    fix = _make_machine(tmp_path, result=result)
    monkeypatch.setattr(dm, '_lint_release_lock_held', lambda data: False)
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']), release_live=True)
    assert _rule(res, 'release_lists_not_orphaned')['status'] == 'ok'


def test_release_lists_not_orphaned_unreadable_list_stops(tmp_path):
    """Checks release lists not orphaned unreadable list stops."""
    fix = _make_machine(tmp_path)
    _write(fix['data'] / 'releases' / 'broken.json', '{not json')
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'release_lists_not_orphaned')


def test_release_lock_held_sees_a_live_process(tmp_path):
    """Checks release lock held sees a live process."""
    data = tmp_path / 'data'
    data.mkdir()
    script = ('import fcntl, os, sys, time\n'
              'fd = os.open(sys.argv[1], os.O_RDONLY)\n'
              'fcntl.flock(fd, fcntl.LOCK_EX)\n'
              'print("locked", flush=True)\n'
              'time.sleep(30)\n')
    child = subprocess.Popen([sys.executable, '-c', script, str(data)],
                             stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == 'locked'
        assert dm._lint_release_lock_held(data) is True
    finally:
        child.terminate()
        child.wait(timeout=10)
    assert dm._lint_release_lock_held(data) is False


def test_plugin_copies_match_list_good(tmp_path):
    """Checks plugin copies match list good."""
    _assert_ok(deploy_lint(machine=True, data_dir=str(_make_machine(tmp_path)['data']),
                         claude_home=str(tmp_path / 'claude')))


def test_plugin_copies_match_list_accepts_a_library_with_plugin_copy_false(tmp_path):
    """A git library marked plugin_copy false needs no installed plugin copy."""
    fix = _make_machine(tmp_path)
    _add_listed_library(fix, fact=False)
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                         claude_home=str(fix['claude'])))


def test_plugin_copies_match_list_stops_missing_plugin_copy_fact(tmp_path):
    """A list without the fact cannot decide a library; the stop names the field to write."""
    fix = _make_machine(tmp_path)
    _add_listed_library(fix, fact=None)
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'plugin_copies_match_list')
    row = _rule(res, 'plugin_copies_match_list')
    assert any('plugin_copy' in one['fix'] for one in row['findings'])


def test_plugin_copies_match_list_stops_a_plugin_copy_true_row_without_copy(tmp_path):
    """A row that says plugin_copy true still needs an installed plugin copy."""
    fix = _make_machine(tmp_path)
    _add_listed_library(fix, fact=True)
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                            claude_home=str(fix['claude'])), 'plugin_copies_match_list')


@pytest.mark.parametrize('case', [
    'version', 'commit', 'extra_copy', 'missing_copy', 'extra_listed', 'bad_registry',
])
def test_plugin_copies_match_list_breaks(tmp_path, case):
    """Checks plugin copies match list breaks."""
    fix = _make_machine(tmp_path)
    registry = fix['claude'] / 'plugins' / 'installed_plugins.json'
    if case == 'version':
        _write(fix['root'] / 'pyproject.toml',
               '[project]\nname = "clacoto"\nversion = "0.3.0"\n')
    elif case == 'commit':
        data = json.loads(registry.read_text(encoding='utf-8'))
        data['plugins']['clacoto@clacoto'][0]['gitCommitSha'] = OTHER
        registry.write_text(json.dumps(data), encoding='utf-8')
    elif case == 'extra_copy':
        extra = fix['claude'] / 'plugins' / 'cache' / 'extra' / FULL
        _write(extra / 'pyproject.toml',
               '[project]\nname = "extra"\nversion = "1.0.0"\n')
        data = json.loads(registry.read_text(encoding='utf-8'))
        data['plugins']['extra@extra'] = [{
            'installPath': str(extra), 'gitCommitSha': FULL, 'version': '1.0.0'}]
        registry.write_text(json.dumps(data), encoding='utf-8')
    elif case == 'missing_copy':
        registry.write_text(json.dumps({'plugins': {}}), encoding='utf-8')
    elif case == 'extra_listed':
        payload = dict(fix['payload'])
        payload['packages'] = list(payload['packages']) + [{
            'name': 'extra', 'version': '1.0.0', 'source': 'https://example.com/extra',
            'commit': FULL}]
        _rewrite_release(fix, payload)
    else:
        registry.write_text('{not json', encoding='utf-8')
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'plugin_copies_match_list')


def test_real_release_machine_lint_is_ok_with_all_six_rules_decided(tmp_path, monkeypatch):
    """A real two-release machine with a port service, a timer and a library is fit to release."""
    fix = _real_release_machine(tmp_path, monkeypatch)
    try:
        _patch_real_service(fix, monkeypatch, fix['stamp'])
        res = deploy_lint(machine=True, data_dir=str(fix['data']),
                          claude_home=str(fix['claude']))
        assert res['ok'], res
        assert all(one['status'] == 'ok' for one in res['rules'])
        assert not any(one.get('waiting_for') for one in res['rules'])
        assert {one['rule'] for one in res['rules']} == {
            'current_generation_complete', 'installed_versions_match_list',
            'services_run_current', 'previous_generation_complete',
            'release_lists_not_orphaned', 'plugin_copies_match_list',
            'no_bak_units', 'plugin_copies_within_keep', 'registry_rows_have_folder',
            'no_dropin_changes_execstart', 'no_masked_unit', 'one_core_data_folder',
            'current_moved_only_by_release', 'installed_copies_not_newer_than_list',
            'service_unit_installed', 'service_active', 'service_health_live',
            'service_runtime'}
    finally:
        fix['server'].shutdown()
        fix['server'].server_close()


def test_real_release_machine_lint_breaks_on_old_generation_and_missing_fact(tmp_path, monkeypatch):
    """The healthy real release becomes a stop on an old generation and on a missing copy fact."""
    fix = _real_release_machine(tmp_path, monkeypatch)
    try:
        _patch_real_service(fix, monkeypatch, fix['first_stamp'])
        old = deploy_lint(machine=True, data_dir=str(fix['data']),
                          claude_home=str(fix['claude']))
        _assert_stop(old, 'services_run_current')
        _patch_real_service(fix, monkeypatch, fix['stamp'])
        payload = json.loads((fix['data'] / 'releases' / f'{fix["stamp"]}.json').read_text(
            encoding='utf-8'))
        payload['packages'] = [dict(one, version='0.2') if one['name'] == 'clacoto' else one
                               for one in payload['packages']]
        _rewrite_real_release(fix, payload)
        equivalent = deploy_lint(machine=True, data_dir=str(fix['data']),
                                 claude_home=str(fix['claude']))
        assert equivalent['ok'], equivalent
        payload['packages'] = [dict({key: value for key, value in one.items()
                                     if key != 'plugin_copy'})
                               if one['name'] == 'ui-kit' else one
                               for one in payload['packages']]
        _rewrite_real_release(fix, payload)
        no_fact = deploy_lint(machine=True, data_dir=str(fix['data']),
                              claude_home=str(fix['claude']))
        _assert_stop(no_fact, 'plugin_copies_match_list')
        row = _rule(no_fact, 'plugin_copies_match_list')
        assert any('plugin_copy' in one['fix'] for one in row['findings'])
    finally:
        fix['server'].shutdown()
        fix['server'].server_close()


def test_every_rule_has_a_breaking_test():
    """Checks every rule has a breaking test."""
    names = {name for name, _scope, _stage, _check, _wait in dl._DEPLOY_LINT_RULES}
    assert names == set(BREAKING)
    assert all(callable(globals()[name]) for name in BREAKING.values())


# ——— new repository rules ———

def test_tests_started_uniformly_breaks(tmp_path):
    """An old test command in the profile stops: one launcher starts every test."""
    root = _make_repo(tmp_path)
    _write(root / '.clacoto' / 'dsh.json', json.dumps({'test': 'pytest'}))
    _assert_stop(deploy_lint(str(root)), 'tests_started_uniformly')


def test_core_pins_agree_good(tmp_path, monkeypatch):
    """All add-ons pin the same core commit: no finding."""
    import clacoto.deploy_.deploy_lint_repo as dr
    root = _pin_repo(tmp_path, 'self', 'a' * 40)
    monkeypatch.setattr(dr, 'deploy_dependent_roots',
                        lambda: [_pin_repo(tmp_path, 'other', 'a' * 40)])
    _assert_ok(deploy_lint(str(root)))


def test_core_pins_agree_breaks(tmp_path, monkeypatch):
    """One add-on pinning another core commit stops the set."""
    import clacoto.deploy_.deploy_lint_repo as dr
    root = _pin_repo(tmp_path, 'self', 'a' * 40)
    monkeypatch.setattr(dr, 'deploy_dependent_roots',
                        lambda: [_pin_repo(tmp_path, 'other', 'b' * 40)])
    res = deploy_lint(str(root))
    _assert_stop(res, 'core_pins_agree')
    assert any('b' * 40 in one['fact'] for one in _rule(res, 'core_pins_agree')['findings'])


def test_core_pins_go_ahead_one_by_one(tmp_path, monkeypatch):
    """The first add-on may pin a newer core than the rest; one that fell behind stops until it catches up."""
    import clacoto.deploy_.deploy_lint_repo as dr
    (tmp_path / 'work').mkdir()
    core = _git_repo(tmp_path / 'work')
    (core / 'src' / 'clacoto' / 'clacoto').mkdir(parents=True, exist_ok=True)
    old = git_command_ask(core, 'rev-parse', 'HEAD')
    _git(core, 'commit', '-q', '--allow-empty', '-m', 'next')
    new = git_command_ask(core, 'rev-parse', 'HEAD')
    first, second = _pin_repo(core.parent, 'first', new), _pin_repo(core.parent, 'second', old)
    past = _pin_repo(tmp_path / 'cache', 'first', old)
    for one in (first, second):
        _git(one, 'init', '-q')
    monkeypatch.setattr(dr, 'deploy_dependent_roots', lambda: [past, second])
    assert dr._lint_rule_core_pins_agree({'repo': first}) == []
    monkeypatch.setattr(dr, 'deploy_dependent_roots', lambda: [first])
    [found] = dr._lint_rule_core_pins_agree({'repo': second})
    assert new in found['fact'] and new in found['fix']
    assert [name for name, _scope, stage, _check, _wait in dl._DEPLOY_LINT_RULES
            if name == 'core_pins_agree' and stage == 'land'], 'said before the landing, not after it'


def test_declared_version_has_tag_good(tmp_path):
    """Both declared versions carry their tags."""
    root = _git_repo(tmp_path, tags=('v0.1.0', 'clacoto-tools-v1.0.0'))
    _assert_ok(deploy_lint(str(root)))


def test_declared_version_has_tag_breaks(tmp_path):
    """A declared version with no tag stops, once the repository has tags."""
    root = _git_repo(tmp_path, tags=('v0.0.9', 'clacoto-tools-v1.0.0'))
    _assert_stop(deploy_lint(str(root)), 'declared_version_has_tag')


def test_script_names_unique_good(tmp_path):
    """Different script names in the two packages are fine."""
    root = _make_repo(tmp_path)
    _write(root / 'src' / 'clacoto' / 'check_' / 'checks.py', 'CHECKS = []\n')
    _write(root / 'clacoto-tools' / 'clacoto_tools' / 'check_' / 'checks.py',
           'CHECKS = []\n')
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.scripts]\ncore-tool = "clacoto:main"\n'
           '\n[project.entry-points."clacoto.checks"]\n'
           'clacoto = "clacoto.check_.checks:CHECKS"\n')
    _write(root / 'clacoto-tools' / 'pyproject.toml',
           '[project]\nname = "clacoto-tools"\nversion = "1.0.0"\n\n'
           '[project.scripts]\ntools-tool = "clacoto_tools:main"\n\n'
           '[project.entry-points."clacoto.checks"]\n'
           'clacoto-tools = "clacoto_tools.check_.checks:CHECKS"\n')
    _assert_ok(deploy_lint(str(root)))


def test_script_names_unique_breaks(tmp_path):
    """One console script name declared by two packages stops."""
    root = _make_repo(tmp_path)
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.scripts]\nshared-tool = "clacoto:main"\n')
    _write(root / 'clacoto-tools' / 'pyproject.toml',
           '[project]\nname = "clacoto-tools"\nversion = "1.0.0"\n\n'
           '[project.scripts]\nshared-tool = "clacoto_tools:main"\n')
    _assert_stop(deploy_lint(str(root)), 'script_names_unique')


def test_packages_declare_checks_and_data_good(tmp_path):
    """A package with commands declares a check, and a writer declares its data."""
    root = _make_repo(tmp_path)
    _write(root / 'src' / 'clacoto' / 'cct.py', 'def cct_main():\n    return 0\n')
    _write(root / 'src' / 'clacoto' / 'check_' / 'checks.py', 'CHECKS = []\n')
    _write(root / 'src' / 'clacoto' / 'settings_' / 'settings.py',
           "def save():\n    return 'config_setting_set'\n")
    _write(root / 'src' / 'clacoto' / 'data_' / 'data.py', 'DATA = []\n')
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.scripts]\ncct = "clacoto.cct:cct_main"\n'
           '\n[project.entry-points."clacoto.checks"]\n'
           'clacoto = "clacoto.check_.checks:CHECKS"\n'
           '\n[project.entry-points."clacoto.data"]\n'
           'clacoto = "clacoto.data_.data:DATA"\n')
    _write(root / 'clacoto-tools' / 'clacoto_tools' / 'settings_' / 'settings.py',
           "def save():\n    return 'config_setting_set'\n")
    _write(root / 'clacoto-tools' / 'clacoto_tools' / 'data_' / 'data.py', 'DATA = []\n')
    _write(root / 'clacoto-tools' / 'pyproject.toml',
           (root / 'clacoto-tools' / 'pyproject.toml').read_text() +
           '\n[project.entry-points."clacoto.data"]\n'
           'clacoto-tools = "clacoto_tools.data_.data:DATA"\n')
    _assert_ok(deploy_lint(str(root)))


@pytest.mark.parametrize('case', ['commands_no_check', 'data_no_declaration'])
def test_packages_declare_checks_and_data_breaks(tmp_path, case):
    """Commands without a check, or a writer without a data record, stops."""
    root = _make_repo(tmp_path)
    if case == 'commands_no_check':
        _write(root / 'src' / 'clacoto' / 'cct.py', 'def cct_main():\n    return 0\n')
        _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
               '\n[project.scripts]\ncct = "clacoto.cct:cct_main"\n')
    else:
        _write(root / 'src' / 'clacoto' / 'settings_' / 'settings.py',
               "def save():\n    return 'config_setting_set'\n")
    _assert_stop(deploy_lint(str(root)), 'packages_declare_checks_and_data')


def test_entry_points_exist_good(tmp_path):
    """An entry point that leads to a module, or to a name in it, is fine."""
    root = _make_repo(tmp_path)
    _write(root / 'src' / 'my_pkg' / '__init__.py', 'def thing():\n    return 1\n')
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.entry-points."demo.group"]\nthing = "my_pkg:thing"\nbare = "my_pkg"\n')
    _assert_ok(deploy_lint(str(root)))


@pytest.mark.parametrize('case', ['missing_module', 'missing_name', 'bad_shape'])
def test_entry_points_exist_breaks(tmp_path, case):
    """A missing module, a missing name, or a bad `module:name` shape stops."""
    root = _make_repo(tmp_path)
    _write(root / 'src' / 'my_pkg' / '__init__.py', 'def thing():\n    return 1\n')
    if case == 'missing_module':
        entry = 'thing = "no_such_module:thing"'
    elif case == 'missing_name':
        entry = 'thing = "my_pkg:other"'
    else:
        entry = 'thing = "my_pkg:"'
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.entry-points."demo.group"]\n' + entry + '\n')
    _assert_stop(deploy_lint(str(root)), 'entry_points_exist')


def test_entry_points_exist_finds_modules_through_setuptools_package_dir(tmp_path):
    """A package whose modules live under the pyproject package-dir folder is found."""
    root = _make_repo(tmp_path)
    _write(root / 'scripts' / 'my_pkg' / '__init__.py', 'def thing():\n    return 1\n')
    _write(root / 'scripts' / 'top_mod.py', 'value = 1\n')
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.entry-points."demo.group"]\n'
           'thing = "my_pkg:thing"\ntop = "top_mod:value"\n'
           '\n[tool.setuptools]\npackage-dir = { "" = "scripts" }\n'
           'packages = ["my_pkg"]\npy-modules = ["top_mod"]\n')
    _assert_ok(deploy_lint(str(root)))


def test_entry_points_exist_finds_modules_through_setuptools_find_where(tmp_path):
    """A package under the pyproject packages.find.where folder is found."""
    root = _make_repo(tmp_path)
    _write(root / 'lib' / 'my_pkg' / '__init__.py', 'def thing():\n    return 1\n')
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.entry-points."demo.group"]\nthing = "my_pkg:thing"\n'
           '\n[tool.setuptools.packages.find]\nwhere = ["lib"]\n')
    _assert_ok(deploy_lint(str(root)))


def test_entry_points_exist_finds_a_mapped_package_directory(tmp_path):
    """A named package-dir mapping locates that package's module tree."""
    root = _make_repo(tmp_path)
    _write(root / 'lib' / 'my_pkg' / '__init__.py', 'def thing():\n    return 1\n')
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.entry-points."demo.group"]\nthing = "my_pkg:thing"\n'
           '\n[tool.setuptools.package-dir]\nmy_pkg = "lib/my_pkg"\n')
    _assert_ok(deploy_lint(str(root)))


def test_top_modules_unique_good(tmp_path):
    """A top module in one package only is fine."""
    root = _make_repo(tmp_path)
    _write(root / 'src' / 'only_core' / '__init__.py', '')
    _assert_ok(deploy_lint(str(root)))


def test_top_modules_unique_breaks(tmp_path):
    """The same top module in `src/` and in the tools member stops."""
    root = _make_repo(tmp_path)
    _write(root / 'src' / 'shared_mod' / '__init__.py', '')
    _write(root / 'clacoto-tools' / 'shared_mod' / '__init__.py', '')
    _assert_stop(deploy_lint(str(root)), 'top_modules_unique')


def test_release_tree_clean_good(tmp_path):
    """A committed tree is fit to release."""
    root = _git_repo(tmp_path, tags=('v0.1.0', 'clacoto-tools-v1.0.0'))
    _assert_ok(deploy_lint(str(root)))


def test_release_tree_clean_breaks(tmp_path):
    """An uncommitted file stops the release."""
    root = _git_repo(tmp_path, tags=('v0.1.0', 'clacoto-tools-v1.0.0'))
    _write(root / 'uncommitted.txt', 'work in progress\n')
    _assert_stop(deploy_lint(str(root)), 'release_tree_clean')


def test_release_tree_clean_breaks_on_a_commit_not_pushed(tmp_path):
    """A local commit the default branch does not have stops the release."""
    root = _make_repo(tmp_path)
    _git(root, 'init', '-q', '-b', 'master')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'base')
    bare = tmp_path / 'origin.git'
    _git(tmp_path, 'init', '-q', '--bare', str(bare))
    _git(root, 'remote', 'add', 'origin', str(bare))
    _git(root, 'push', '-q', '-u', 'origin', 'master')
    _write(root / 'ahead.txt', 'not pushed\n')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'ahead')
    _assert_stop(deploy_lint(str(root)), 'release_tree_clean')


def test_release_tree_clean_accepts_a_checkout_behind_its_branch(tmp_path):
    """Nothing is unpushed when local HEAD is an ancestor of the pushed branch."""
    root = _make_repo(tmp_path)
    _git(root, 'init', '-q', '-b', 'master')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'base')
    bare = tmp_path / 'origin.git'
    _git(tmp_path, 'init', '-q', '--bare', str(bare))
    _git(root, 'remote', 'add', 'origin', str(bare))
    _git(root, 'push', '-q', '-u', 'origin', 'master')
    _write(root / 'later.txt', 'pushed later\n')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'later')
    _git(root, 'push', '-q', 'origin', 'master')
    _git(root, 'reset', '--hard', 'HEAD~1')
    _assert_ok(deploy_lint(str(root)))


def test_min_api_level_agree_good(tmp_path):
    """One number in both places, covering the frozen names the extension imports."""
    root = _extension_repo(
        tmp_path, 16, 16,
        'from clacoto.clacoto.clacoto_machine import clacoto_machine_stamp\n')
    _assert_ok(deploy_lint(str(root)))


def test_min_api_level_agree_breaks(tmp_path):
    """`plugin.json` and the registration disagree (16 and 2)."""
    root = _extension_repo(tmp_path, 16, 2)
    _assert_stop(deploy_lint(str(root)), 'min_api_level_agrees')


def test_min_api_level_agree_breaks_on_an_uncovered_frozen_name(tmp_path):
    """A frozen name frozen at level 21 needs min_api_level at least 21."""
    root = _extension_repo(
        tmp_path, 16, 16,
        'from clacoto.clacoto.clacoto_journal import clacoto_journal_append\n')
    res = deploy_lint(str(root))
    _assert_stop(res, 'min_api_level_agrees')
    assert any('21' in one['fact'] for one in _rule(res, 'min_api_level_agrees')['findings'])


# ——— new machine rules ———

def test_no_bak_units_breaks(tmp_path, monkeypatch):
    """A `*.bak` file beside a unit stops the machine lint."""
    fix = _service_machine(tmp_path)
    _unit_env(monkeypatch, fix)
    _write(fix['units'] / 'svc.service.bak.20260101-120000', 'old\n')
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'no_bak_units')


def test_no_bak_units_ignores_backups_of_foreign_units(tmp_path, monkeypatch):
    """A backup beside a unit we do not declare or replace is not our finding."""
    fix = _service_machine(tmp_path)
    _unit_env(monkeypatch, fix)
    _patch_service(monkeypatch, [f'{fix["data"]}/venvs/{fix["stamp"]}/bin/python', '-m', 'svc'])
    _write(fix['units'] / 'other-product.service.bak.20260101-120000', 'old\n')

    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                           claude_home=str(fix['claude'])))


def test_no_bak_units_stops_for_a_replaced_unit_backup(tmp_path, monkeypatch):
    """A backup of a unit named in `replaces` is still a backup beside our units."""
    fix = _service_machine(tmp_path)
    _unit_env(monkeypatch, fix)
    payload = dict(fix['payload'])
    payload['services'] = {'records': [{
        'name': 'svc', 'command': 'svc-cli', 'schedule': '',
        'replaces': ['legacy.service']}]}
    _rewrite_release(fix, payload)
    _write(fix['units'] / 'legacy.service.bak', 'old\n')

    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'no_bak_units')


def test_plugin_copies_within_keep_breaks(tmp_path):
    """More than two old copies stop; one touched in the last day is not old, as for the cleaner."""
    fix = _make_machine(tmp_path)
    copies = [fix['claude'] / 'plugins' / 'cache' / 'clacoto' / 'clacoto' / sha
              for sha in ('c' * 40, 'd' * 40, 'e' * 40)]
    week_ago = time.time() - 7 * 86400
    for copy in copies:
        _write(copy / 'pyproject.toml', '[project]\nname = "clacoto"\nversion = "0.9.0"\n')
        for one in (copy / 'pyproject.toml', copy):
            os.utime(one, (week_ago, week_ago))
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'plugin_copies_within_keep')
    os.utime(copies[0])
    res = deploy_lint(machine=True, data_dir=str(fix['data']), claude_home=str(fix['claude']))
    assert _rule(res, 'plugin_copies_within_keep')['status'] == 'ok'


def test_registry_rows_have_folder_breaks(tmp_path):
    """A registry row whose install folder is gone stops."""
    fix = _make_machine(tmp_path)
    shutil.rmtree(fix['claude'] / 'plugins' / 'cache' / 'clacoto' / FULL)
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'registry_rows_have_folder')


def test_no_dropin_changes_execstart_breaks(tmp_path, monkeypatch):
    """A drop-in that sets ExecStart of a declared unit stops."""
    fix = _service_machine(tmp_path)
    _unit_env(monkeypatch, fix)
    _write(fix['units'] / 'svc.service.d' / 'override.conf',
           '[Service]\nExecStart=\nExecStart=/old/env/bin/svc\n')
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'no_dropin_changes_execstart')


def test_no_masked_unit_breaks(tmp_path, monkeypatch):
    """A declared unit masked to /dev/null stops."""
    fix = _service_machine(tmp_path)
    _unit_env(monkeypatch, fix)
    (fix['units'] / 'svc.service').unlink()
    (fix['units'] / 'svc.service').symlink_to('/dev/null')
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'no_masked_unit')


def test_one_core_data_folder_breaks(tmp_path):
    """Two folders with core environments stop; an extension's own folder does not."""
    fix = _make_machine(tmp_path)
    folders = fix['claude'] / 'plugins' / 'data'
    (folders / 'clacoto-clacoto' / 'venvs').mkdir(parents=True)
    (folders / 'clacoto-demo-clacoto-demo').mkdir(parents=True)
    rows = deploy_lint(machine=True, data_dir=str(fix['data']), claude_home=str(fix['claude']))
    assert 'data folders hold core environments' not in json.dumps(rows, default=str)
    (folders / 'clacoto-backup' / 'venvs').mkdir(parents=True)
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'one_core_data_folder')


def test_current_moved_only_by_release_breaks(tmp_path):
    """A current generation whose list is not live was moved by hand, not by a release."""
    fix = _make_machine(tmp_path, result='rolled_back')
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'current_moved_only_by_release')


def test_current_moved_only_by_release_accepts_checked_only_with_the_lock(
        tmp_path, monkeypatch):
    """A checked list is in flight only while the release lock is really held."""
    fix = _make_machine(tmp_path, result='checked')
    monkeypatch.setattr(dm, '_lint_release_lock_held', lambda data: False)
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']), release_live=True)
    _assert_stop(res, 'current_moved_only_by_release')

    monkeypatch.setattr(dm, '_lint_release_lock_held', lambda data: True)
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    assert _rule(res, 'current_moved_only_by_release')['status'] == 'ok'


def test_installed_copies_not_newer_than_list_breaks(tmp_path):
    """An installed copy newer than the release list stops."""
    fix = _make_machine(tmp_path)
    _write(fix['claude'] / 'plugins' / 'cache' / 'clacoto' / FULL / 'pyproject.toml',
           '[project]\nname = "clacoto"\nversion = "0.3.0"\n')
    data = json.loads((fix['claude'] / 'plugins' / 'installed_plugins.json')
                      .read_text(encoding='utf-8'))
    data['plugins']['clacoto@clacoto'][0]['version'] = '0.3.0'
    _write(fix['claude'] / 'plugins' / 'installed_plugins.json', json.dumps(data))
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])),
                 'installed_copies_not_newer_than_list')


def test_rule_holders_exist_breaks(tmp_path):
    """Missing ids/holders, bad holders, duplicate ids and unnamed lint rules all stop."""
    cases = [
        ('missing id', ['| | rule | deploy_lint:version_agrees |'], 'no id'),
        ('missing holder', ['| r0 | rule | |'], 'no holder'),
        ('missing by-hand reason', ['| r0 | rule | by hand: |'], 'no reason'),
        ('unknown lint', ['| r0 | rule | deploy_lint:not_a_rule |'], 'not a deploy_lint rule'),
        ('unknown step', ['| r0 | rule | deploy_ship:not_a_step |'], 'not a deploy_ship step'),
        ('missing test file', ['| r0 | rule | tests/nope_test.py::test_x |'],
         'does not exist'),
        ('missing test name', ['| r0 | rule | tests/sample_test.py::test_nope |'],
         'no top-level test'),
        ('duplicate id', ['| r0 | one | deploy_lint:version_agrees |',
                          '| r0 | two | deploy_lint:version_agrees |'], 'already used'),
    ]
    for index, (label, extra, expected) in enumerate(cases):
        root = _make_repo(tmp_path / f'case{index}')
        rows = _holder_rows()
        if label == 'duplicate id':
            rows = [rows[0]] + [rows[0]] + rows[1:]
        else:
            rows = extra + rows[1:]
        _write(root / 'docs' / 'rule' / 'deploy.md', _holder_table(rows))
        if 'test file' in label or 'test name' in label:
            _write(root / 'tests' / 'sample_test.py', 'def test_nope_placeholder():\n    pass\n')
        res = deploy_lint(str(root))
        _assert_stop(res, 'rule_holders_exist')
        row = _rule(res, 'rule_holders_exist')
        assert any(expected in one['fact'] for one in row['findings']), (label, row)

    root = _make_repo(tmp_path / 'orphan')
    rows = _holder_rows(skip=('version_agrees',))
    _write(root / 'docs' / 'rule' / 'deploy.md', _holder_table(rows))
    res = deploy_lint(str(root))
    _assert_stop(res, 'rule_holders_exist')
    assert any('version_agrees' in one['fact'] and 'no rule holder' in one['fact']
               for one in _rule(res, 'rule_holders_exist')['findings'])


def test_rule_holders_exist_good_with_test_and_by_hand(tmp_path):
    """A page with all lint rules, a real test holder and a by-hand reason is green."""
    root = _make_repo(tmp_path)
    _write(root / 'tests' / 'sample_test.py', 'def test_ok():\n    pass\n')
    rows = _holder_rows() + [
        '| test-row | a test-held rule | tests/sample_test.py::test_ok |',
        '| hand-row | a hand-held rule | by hand: a person reads this |',
    ]
    _write(root / 'docs' / 'rule' / 'deploy.md', _holder_table(rows))
    res = deploy_lint(str(root))
    _assert_ok(res)


def test_rule_holders_exist_skips_without_rule_pages(tmp_path):
    """A repository without deploy rule pages is not checked by the holder rule."""
    root = _make_repo(tmp_path)
    res = deploy_lint(str(root))
    _assert_ok(res)


def test_stage_filter_runs_only_named_rules(tmp_path):
    """The stage filter selects the explicit rule stage, not a rule name."""
    root = _make_repo(tmp_path)
    land = deploy_lint(str(root), stage='land')
    assert [one['rule'] for one in land['rules']] == [
        name for name, scope, stage, _check, _wait in dl._DEPLOY_LINT_RULES
        if scope == 'repo' and stage == 'land']
    assert 'rule_holders_exist' in {one['rule'] for one in land['rules']}
    assert 'release_tree_clean' not in {one['rule'] for one in land['rules']}


def _write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def _make_repo(tmp_path, core='0.1.0', tools='1.0.0', uv_lock=None, pinned=None,
               dependencies=None):
    root = tmp_path / 'repo'
    deps = ['"clacoto-tools>=1.0.0,<2"'] if dependencies is None else dependencies
    _write(root / 'pyproject.toml', (
        '[project]\nname = "clacoto"\nversion = "' + core + '"\n'
        'requires-python = ">=3.10"\ndependencies = [' + ', '.join(deps) + ']\n'))
    _write(root / '.claude-plugin' / 'plugin.json',
           json.dumps({'name': 'clacoto', 'version': core}))
    _write(root / 'src' / 'clacoto' / 'clacoto' / 'clacoto_extensions.py',
           f"CLACOTO_BASE_VERSION = '{core}'\n")
    _write(root / 'clacoto-tools' / 'pyproject.toml',
           '[project]\nname = "clacoto-tools"\nversion = "' + tools + '"\n')
    _write(root / 'clacoto-tools' / 'clacoto_tools' / '__init__.py',
           f'__version__ = "{tools}"\n')
    _write(root / 'src' / 'clacoto' / 'docs_' / 'about' / 'clacoto_tools.json',
           json.dumps({'version': tools}))
    _write(root / 'requirements.txt', f'clacoto-tools>={tools},<2\n')
    if uv_lock is None:
        uv_lock = ('[[package]]\nname = "clacoto-tools"\nversion = "' + tools + '"\n'
                   'source = { editable = "clacoto-tools" }\n')
    _write(root / 'uv.lock', uv_lock)
    if pinned is not None:
        _write(root / 'requirements-pinned.txt', pinned)
    return root


def _rule(res, name):
    return next(one for one in res['rules'] if one['rule'] == name)


def _assert_stop(res, name):
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row


def _assert_ok(res):
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _git(root, *args):
    env = dict(os.environ)
    env.update(GIT_AUTHOR_NAME='Test', GIT_AUTHOR_EMAIL='test@example.com',
               GIT_COMMITTER_NAME='Test', GIT_COMMITTER_EMAIL='test@example.com')
    done = subprocess.run(['git', '-C', str(root), *args], capture_output=True,
                          text=True, env=env)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _git_repo(tmp_path, tags=()):
    root = _make_repo(tmp_path)
    _git(root, 'init', '-q')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'base')
    for tag in tags:
        _git(root, 'tag', tag)
    return root


def _git_repo_for_pins(tmp_path, full=FULL, pyproject_rev=None, lock_rev=None,
                       pinned_rev=None, skip_lock=False, skip_pinned=False):
    pyproject_rev = full if pyproject_rev is None else pyproject_rev
    lock_rev = full if lock_rev is None else lock_rev
    pinned_rev = full if pinned_rev is None else pinned_rev
    lock = ''
    if not skip_lock:
        lock = ('[[package]]\nname = "clacoto-tools"\nversion = "1.0.0"\n'
                'source = { git = "https://github.com/vskuba/clacoto-tools?rev='
                + lock_rev + '#' + lock_rev + '" }\n')
    else:
        lock = ('[[package]]\nname = "clacoto-tools"\nversion = "1.0.0"\n'
                'source = { editable = "clacoto-tools" }\n')
    pinned = '' if skip_pinned else (
        'clacoto-tools @ git+https://github.com/vskuba/clacoto-tools@' + pinned_rev + '\n')
    root = _make_repo(tmp_path, uv_lock=lock, pinned=pinned)
    with (root / 'pyproject.toml').open('a', encoding='utf-8') as handle:
        handle.write('\n[tool.uv.sources]\nclacoto-tools = { git = '
                     '"https://github.com/vskuba/clacoto-tools", rev = "'
                     + pyproject_rev + '" }\n')
    return root


def _service_text(*records):
    head = ('from clacoto_tools.systemd_.systemd_service_record import ServiceRecord\n\n'
            'SERVICES = [\n')
    return head + ''.join('    ' + one + ',\n' for one in records) + ']\n'


def _append_service(root, *records):
    _write(root / 'src' / 'demo' / 'service_' / 'service.py', _service_text(*records))
    return root


def _make_machine(tmp_path, result='live', previous='0.1.0@old',
                  packages=None, locked=None, services=None, with_previous=True,
                  with_release=True):
    data = tmp_path / 'data'
    claude = tmp_path / 'claude'
    units = tmp_path / 'units'
    stamp = '0.2.0@new'
    packages = packages if packages is not None else [
        {'name': 'clacoto', 'version': '0.2.0', 'source': 'https://example.com/clacoto',
         'commit': FULL},
        {'name': 'clacoto-tools', 'version': '1.0.0', 'source': 'https://example.com/clacoto',
         'commit': FULL, 'subdirectory': 'clacoto-tools'},
    ]
    locked = locked if locked is not None else {'dep': '1.0.0'}
    payload = {
        'stamp': stamp, 'created': '2025-01-01T00:00:00Z', 'packages': packages,
        'locked': locked, 'result': result, 'reason': '', 'journal': [],
        'previous': previous, 'services': {'records': services or []},
    }
    generation = data / 'venvs' / stamp
    _write(generation / 'bin' / 'python', '')
    _write(generation / '.clacoto-plugin-stamp', stamp)
    _write(generation / '.clacoto-release.json', json.dumps(payload))
    if with_release:
        _write(data / 'releases' / f'{stamp}.json', json.dumps(payload))
    (data / 'venvs').mkdir(parents=True, exist_ok=True)
    (data / 'venvs' / 'current').symlink_to(stamp)
    if with_previous:
        old = data / 'venvs' / previous
        _write(old / 'bin' / 'python', '')
        _write(old / '.clacoto-plugin-stamp', previous)
    for one in list(packages) + [{'name': key, 'version': value}
                                 for key, value in locked.items()]:
        name = str(one['name']).replace('-', '_')
        version = str(one['version'])
        _write(generation / 'lib' / 'python3.11' / 'site-packages' /
               f'{name}-{version}.dist-info' / 'METADATA',
               f'Name: {one["name"]}\nVersion: {version}\n')
    root = claude / 'plugins' / 'cache' / 'clacoto' / FULL
    _write(root / 'pyproject.toml',
           '[project]\nname = "clacoto"\nversion = "0.2.0"\n')
    _write(claude / 'plugins' / 'installed_plugins.json', json.dumps({'plugins': {
        'clacoto@clacoto': [{
            'installPath': str(root), 'gitCommitSha': FULL, 'version': '0.2.0'}]}}))
    return {'data': data, 'claude': claude, 'units': units, 'stamp': stamp,
            'payload': payload, 'root': root}


def _add_listed_library(fix, fact=None):
    """Add one git-library row to the fixture release list and its installed metadata."""
    payload = dict(fix['payload'])
    row = {'name': 'ui-kit', 'version': '1.0.0',
           'source': 'https://example.com/ui-kit', 'commit': FULL}
    if fact is not None:
        row['plugin_copy'] = fact
    payload['packages'] = list(payload['packages']) + [row]
    _rewrite_release(fix, payload)
    _write(fix['data'] / 'venvs' / fix['stamp'] / 'lib' / 'python3.11' / 'site-packages' /
           'ui_kit-1.0.0.dist-info' / 'METADATA',
           'Name: ui-kit\nVersion: 1.0.0\n')
    return payload


def _rewrite_release(fix, payload=None):
    payload = payload or fix['payload']
    _write(fix['data'] / 'releases' / f'{fix["stamp"]}.json', json.dumps(payload))
    return payload


class _HealthHandler(BaseHTTPRequestHandler):
    """A minimal health answer for the real-release machine fixture."""

    def do_GET(self):
        body = json.dumps({'service': 'ext', 'version': self.server.version}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _start_health_server(version):
    server = HTTPServer(('127.0.0.1', 0), _HealthHandler)
    server.version = version
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


def _real_release_machine(tmp_path, monkeypatch):
    """Build two real releases with a port service, a timer, a previous generation and a library."""
    for key, value in {
        'HOME': str(tmp_path / 'home'),
        'CLAUDE_CONFIG_DIR': str(tmp_path / 'claude'),
        'GIT_AUTHOR_NAME': 'Test Author',
        'GIT_AUTHOR_EMAIL': 'author@example.com',
        'GIT_COMMITTER_NAME': 'Test Author',
        'GIT_COMMITTER_EMAIL': 'author@example.com',
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv('PYTHONPATH', raising=False)
    monkeypatch.delenv('CLACOTO_SHIP_WORKTREE_ROOT', raising=False)
    home, claude = tmp_path / 'home', tmp_path / 'claude'
    home.mkdir()
    claude.mkdir()
    repo, _remote = _make_release_repo(tmp_path)
    _library, library_bare, library_head = _make_release_package(
        tmp_path / 'ui-kit', 'ui-kit', '1.0.0')
    with (repo / 'pyproject.toml').open('a', encoding='utf-8') as handle:
        handle.write('\n[tool.uv.sources]\nui-kit = { git = "' + str(library_bare) +
                     '", rev = "' + library_head + '" }\n')
    _write(repo / 'uv.lock',
           'version = 1\n[[package]]\nname = "ui-kit"\nversion = "1.0.0"\n'
           'source = { git = "' + str(library_bare) + '?rev=' + library_head + '#' +
           library_head + '" }\n')
    _write(repo / 'requirements-pinned.txt',
           'ui-kit @ git+' + library_bare.as_uri() + '@' + library_head + '\n')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'add the ui-kit library')
    _git(repo, 'push', '-q', 'origin', 'master')
    server, port = _start_health_server('1.0.0')
    try:
        extension, _extension_remote, extension_head = _make_service_package(
            tmp_path / 'ext', 'ext', '1.0.0', port=port)
        timer, _timer_remote, timer_head = _make_service_package(
            tmp_path / 'cron', 'cron', '1.0.0', schedule='*:0/5')
        _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
        _add_registry_entry(claude, 'cron@cron', timer_head, '1.0.0', timer)
        _use_real_release_env(monkeypatch)
        bin_dir = _fake_bins(tmp_path, monkeypatch)
        _hide_uv(monkeypatch, bin_dir)
        first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                               claude_home=claude)
        assert first['ok'], first['error']
        pyproject = repo / 'pyproject.toml'
        pyproject.write_text(pyproject.read_text(encoding='utf-8').replace(
            'version = "0.1.0"', 'version = "0.2.0"'), encoding='utf-8')
        init = repo / 'clacoto' / '__init__.py'
        init.write_text(init.read_text(encoding='utf-8').replace(
            '__version__ = "0.1.0"', '__version__ = "0.2.0"'), encoding='utf-8')
        _git(repo, 'add', '-A')
        _git(repo, 'commit', '-qm', 'bump the core')
        _git(repo, 'push', '-q', 'origin', 'master')
        second = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                                claude_home=claude)
        assert second['ok'], second['error']
        data = Path(second['data_dir'])
        units = home / '.config' / 'systemd' / 'user'
        monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(units))
        return {'data': data, 'claude': claude, 'units': units,
                'stamp': second['release']['stamp'],
                'first_stamp': first['release']['stamp'], 'server': server}
    except Exception:
        server.shutdown()
        server.server_close()
        raise


def _patch_real_service(fix, monkeypatch, process_stamp):
    monkeypatch.setattr(dm, 'systemd_status_get',
                        lambda unit, user=True: {'state': 'active', 'pid': 4242})
    cmdline = (f'{fix["data"]}/venvs/{process_stamp}/bin/python '
               f'{fix["data"]}/venvs/current/bin/ext-serve serve')
    monkeypatch.setattr(dm, 'proc_ps_list',
                        lambda limit=0: ([{'pid': 4242, 'cmdline': cmdline}], None))


def _rewrite_real_release(fix, payload):
    text = json.dumps(payload)
    _write(fix['data'] / 'releases' / f'{fix["stamp"]}.json', text)
    _write(fix['data'] / 'venvs' / fix['stamp'] / '.clacoto-release.json', text)


def _service_machine(tmp_path, schedule=''):
    fix = _make_machine(tmp_path, services=[{
        'name': 'svc', 'command': 'svc-cli', 'schedule': schedule}])
    fix['units'].mkdir(parents=True, exist_ok=True)
    _write(fix['units'] / 'svc.service',
           f'[Service]\nExecStart={fix["data"]}/venvs/current/bin/python -m svc\n')
    return fix


def _live_service_machine(tmp_path, schedule='', port=0):
    """A machine fixture with one complete service record, rendered unit and timer."""
    record = {
        'name': 'clacoto-svc', 'description': 'Demo service', 'command': 'svc-cli',
        'port': port, 'health': '/health' if port else '', 'schedule': schedule,
    }
    fix = _make_machine(tmp_path, services=[record])
    _write(fix['data'] / 'venvs' / fix['stamp'] / 'bin' / 'svc-cli', '')
    fix['units'].mkdir(parents=True, exist_ok=True)
    runtime = fix['data'] / 'venvs' / 'current'
    parsed = dm.ServiceRecord(**record)
    _write(fix['units'] / 'clacoto-svc.service',
           dm.systemd_service_record_unit(parsed, runtime))
    if schedule:
        _write(fix['units'] / 'clacoto-svc.timer',
               dm.systemd_service_record_timer(parsed, runtime))
    return fix


def _live_patch_service(fix, monkeypatch):
    """Point the fixture's unit dir at its units and give it a current process."""
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    _patch_service(monkeypatch, [
        f'{fix["data"]}/venvs/{fix["stamp"]}/bin/python', '-m', 'svc'])


def _patch_service(monkeypatch, argv):
    monkeypatch.setattr(dm, 'systemd_status_get',
                        lambda unit, user=True: {'state': 'active', 'pid': 4242})
    monkeypatch.setattr(dm, 'proc_ps_list',
                        lambda limit=0: ([{'pid': 4242, 'cmdline': ' '.join(argv)}], None))


def _pin_repo(tmp_path, name, rev):
    root = tmp_path / name
    _write(root / 'pyproject.toml',
           '[project]\nname = "' + name + '"\nversion = "0.1.0"\n\n'
           '[tool.uv.sources]\nclacoto = { git = "https://example.com/clacoto.git", '
           'rev = "' + rev + '" }\n')
    _write(root / 'uv.lock',
           'version = 1\n[[package]]\nname = "clacoto"\nversion = "0.1.0"\n'
           'source = { git = "https://example.com/clacoto.git?rev=' + rev + '#' + rev + '" }\n')
    _write(root / 'requirements-pinned.txt',
           'clacoto @ git+https://example.com/clacoto.git@' + rev + '\n')
    return root


def _extension_repo(tmp_path, manifest_level, registered_level, imports=''):
    root = tmp_path / 'ext'
    _write(root / 'pyproject.toml',
           '[project]\nname = "ext"\nversion = "0.1.0"\n\n'
           '[project.entry-points."clacoto.extensions"]\n'
           'ext = "ext_mod.extension:extension"\n')
    _write(root / '.claude-plugin' / 'plugin.json',
           json.dumps({'name': 'ext', 'version': '0.1.0',
                       'clacoto': {'min_api_level': manifest_level}}))
    _write(root / 'src' / 'ext_mod' / 'extension.py',
           f"extension = {{'contract': 1, 'name': 'ext', "
           f"'min_api_level': {registered_level}}}\n")
    if imports:
        _write(root / 'src' / 'ext_mod' / 'use.py', imports)
    return root


def _unit_env(monkeypatch, fix):
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))


def _holder_table(rows):
    return '\n'.join(['# Rules', '', '| id | rule | holder |', '|---|---|---|'] + rows) + '\n'


def _holder_rows(skip=()):
    rows = []
    for index, (name, *_rest) in enumerate(dl._DEPLOY_LINT_RULES):
        if name in skip:
            continue
        rows.append(f'| r{index} | rule {index} | deploy_lint:{name} |')
    return rows
