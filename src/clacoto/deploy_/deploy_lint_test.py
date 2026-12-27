"""Tests for `deploy_lint` as a whole: the rule table, stages and the real release.

Search: deploy lint tests, rule table tests, real release machine lint.
"""
import clacoto.deploy_.deploy_lint as dl
import clacoto.deploy_.deploy_ship as ds
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *
from clacoto.release_rule_.release_rule_generation import _lint_release_lock_held

import json
import subprocess
import sys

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

def test_missing_release_list_stops_once_and_dependants_wait(tmp_path, monkeypatch):
    """Checks the missing-list cause is reported once and the three dependants wait."""
    for rule in ('release_rule_services_current', 'release_rule_service_live'):
        monkeypatch.setattr(f'clacoto.release_rule_.{rule}.systemd_service_record_discover',
                            lambda: {'records': [], 'errors': []})   # not the services installed here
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
        assert _lint_release_lock_held(data) is True
    finally:
        child.terminate()
        child.wait(timeout=10)
    assert _lint_release_lock_held(data) is False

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
    import importlib
    stems = {
        'release_rule_versions', 'release_rule_floors', 'release_rule_git_pins',
        'release_rule_core_pins', 'release_rule_test_commands', 'release_rule_version_tag',
        'release_rule_script_names', 'release_rule_entry_points', 'release_rule_top_modules',
        'release_rule_release_tree', 'release_rule_api_levels',
        'release_rule_service_declarations', 'release_rule_runtime_paths',
        'release_rule_package_declarations', 'release_rule_changelog_entry',
        'release_rule_holders', 'release_rule_current_generation',
        'release_rule_installed_versions', 'release_rule_services_current',
        'release_rule_service_units', 'release_rule_service_active',
        'release_rule_service_health', 'release_rule_service_runtime',
        'release_rule_previous_generation', 'release_rule_release_lists',
        'release_rule_plugin_copies', 'release_rule_bak_units', 'release_rule_plugin_keep',
        'release_rule_registry_rows', 'release_rule_dropins', 'release_rule_masked_units',
        'release_rule_core_data_folder', 'release_rule_current_moved',
        'release_rule_installed_copies',
    }
    assert all(any(callable(getattr(importlib.import_module(f'clacoto.release_rule_.{stem}_test'), name, None))
                   for stem in stems) for name in BREAKING.values())

def test_stage_filter_runs_only_named_rules(tmp_path):
    """The stage filter selects the explicit rule stage, not a rule name."""
    root = _make_repo(tmp_path)
    land = deploy_lint(str(root), stage='land')
    assert [one['rule'] for one in land['rules']] == [
        name for name, scope, stage, _check, _wait in dl._DEPLOY_LINT_RULES
        if scope == 'repo' and stage == 'land']
    assert 'rule_holders_exist' in {one['rule'] for one in land['rules']}
    assert 'release_tree_clean' not in {one['rule'] for one in land['rules']}
