"""Deploy lint — one table of rules that says whether a repository and a machine are fit to release.

Search: release lint, repository release rules, machine release audit, fit to release, deploy lint,
version floors git pins services current generation.
Documentation: deploy_lint

Every rule is a small function returning findings; each finding names the file, the fact and the
fix. A decided rule has two outcomes: no findings — `ok`, or at least one finding — `stop`. A rule
that cannot be decided from files is not in the table; there is no `not_checked` row. A rule that
needs the release list carries `waiting_for` and is printed as `wait` while that list is missing:
the current-generation rule reports the one cause and the result stays `stop`.

    cct deploy_.deploy_lint <repo>
    cct deploy_.deploy_lint --machine
"""
import argparse
import sys
from pathlib import Path

from clacoto.deploy_.deploy_lint_machine import (
    _lint_claude_home,
    _lint_rule_current_generation_complete,
    _lint_rule_current_moved_only_by_release,
    _lint_rule_installed_copies_not_newer_than_list,
    _lint_rule_installed_versions_match_list,
    _lint_rule_no_bak_units,
    _lint_rule_no_dropin_changes_execstart,
    _lint_rule_no_masked_unit,
    _lint_rule_one_core_data_folder,
    _lint_rule_plugin_copies_match_list,
    _lint_rule_plugin_copies_within_keep,
    _lint_rule_previous_generation_complete,
    _lint_rule_registry_rows_have_folder,
    _lint_rule_release_lists_not_orphaned,
    _lint_rule_service_active,
    _lint_rule_service_health_live,
    _lint_rule_service_runtime,
    _lint_rule_service_unit_installed,
    _lint_rule_services_run_current,
)
from clacoto.deploy_.deploy_lint_repo import (
    _lint_finding,
    _lint_rule_core_pins_agree,
    _lint_rule_declared_version_has_tag,
    _lint_rule_entry_points_exist,
    _lint_rule_floors_cover_pins,
    _lint_rule_git_pins_agree,
    _lint_rule_min_api_level_agrees,
    _lint_rule_packages_declare_checks_and_data,
    _lint_rule_release_tree_clean,
    _lint_rule_rule_holders_exist,
    _lint_rule_tests_started_uniformly,
    _lint_rule_runtime_paths_only_current,
    _lint_rule_script_names_unique,
    _lint_rule_services_declare_cleanly,
    _lint_rule_top_modules_unique,
    _lint_rule_unreleased_version_has_entry,
    _lint_rule_version_agrees,
)
from clacoto.deploy_.deploy_ship_release import _ship_current_release, _ship_data_dir


def deploy_lint(repo='', machine=False, data_dir='', claude_home=None, stage='',
                release_live=False) -> dict:
    """Run the repository or machine release rules and return one report with only ok or stop.

    Search: run deploy lint, repository release lint, machine release audit, fit to release.

    Args:
        repo: the repository root for repository rules; empty — the current directory.
        machine: True — run the machine rules against the runtime data directory.
        data_dir: the runtime data directory; empty — discover it from the Claude home.
        claude_home: the Claude home holding settings and the plugin registry; None — the default.
        stage: empty — every rule; otherwise only rules whose explicit stage matches.
        release_live: True — a continuing ship (--resume or --update) is the living release
            process, so an intermediate release list is being continued, not orphaned.

    Returns:
        dict: `{ok, result, machine, repo, data_dir, claude_home, rules, error}`; `result` is
        `ok` or `stop`. Every rule row carries `rule`, `status` and `findings`; a row that waits
        for the missing release list carries `status: "wait"`, `waiting_for` and no findings.
    """
    out = {
        'ok': False,
        'result': 'stop',
        'machine': bool(machine),
        'repo': '',
        'data_dir': '',
        'claude_home': '',
        'rules': [],
        'error': '',
    }
    context = {'repo': None, 'data': None, 'claude_home': None,
               'release_live': bool(release_live)}
    if machine:
        data = _ship_data_dir(data_dir, claude_home)
        home = _lint_claude_home(claude_home)
        try:
            current_release = _ship_current_release(data)
        except Exception:                            # noqa: BLE001 — the rule reports the cause
            current_release = None
        context.update(data=data, claude_home=home, current_release=current_release)
        out.update(data_dir=str(data), claude_home=str(home))
    else:
        root = Path(repo) if str(repo or '').strip() else Path.cwd()
        try:
            root = root.resolve()
        except OSError as bad:
            out['error'] = f'cannot resolve repository {root}: {bad}'
            return out
        if not root.is_dir():
            out['error'] = f'repository {root} is not a directory'
            return out
        context['repo'] = root
        out['repo'] = str(root)
    rows = []
    for name, scope, rule_stage, check, waits_for in _DEPLOY_LINT_RULES:
        if scope != ('machine' if machine else 'repo'):
            continue
        if stage and rule_stage != stage:
            continue
        if waits_for and not context.get('current_release'):
            rows.append({
                'rule': name,
                'status': 'wait',
                'findings': [],
                'waiting_for': waits_for,
            })
            continue
        try:
            findings = check(context) or []
        except Exception as bad:                     # noqa: BLE001 — an unreadable rule stops
            findings = [_lint_finding(
                context.get('data') or context.get('repo') or '',
                f'rule could not be decided: {type(bad).__name__}: {bad}',
                'make the input readable, or fix the rule that failed')]
        rows.append({
            'rule': name,
            'status': 'stop' if findings else 'ok',
            'findings': list(findings),
        })
    out['rules'] = rows
    out['ok'] = not any(one['status'] == 'stop' for one in rows)
    out['result'] = 'ok' if out['ok'] else 'stop'
    return out


def deploy_lint_format(res) -> str:
    """Render a deploy lint report as text: one rule row and file/fact/fix for every stop.

    Search: format deploy lint report, print release lint findings, lint text output.
    """
    target = ('machine ' + (res.get('data_dir') or '(no data dir)')) if res.get('machine') \
        else (res.get('repo') or '(no repo)')
    lines = [f"deploy lint {target}: {res.get('result') or ('ok' if res.get('ok') else 'stop')}"]
    if res.get('error'):
        lines.append(f"error: {res['error']}")
    for one in res.get('rules') or []:
        suffix = (f" (waits for {one['waiting_for']})" if one.get('waiting_for') else '')
        lines.append(f"{one.get('status'):<4} {one.get('rule')}{suffix}")
        for find in one.get('findings') or []:
            lines.append(f"  file: {find.get('file', '')}")
            lines.append(f"  fact: {find.get('fact', '')}")
            lines.append(f"  fix:  {find.get('fix', '')}")
    return '\n'.join(lines)


_DEPLOY_LINT_RULES = (
    ('version_agrees', 'repo', 'land', _lint_rule_version_agrees, ''),
    ('floors_cover_pins', 'repo', 'land', _lint_rule_floors_cover_pins, ''),
    ('git_pins_agree', 'repo', 'land', _lint_rule_git_pins_agree, ''),
    ('core_pins_agree', 'repo', 'release', _lint_rule_core_pins_agree, ''),
    ('declared_version_has_tag', 'repo', 'release', _lint_rule_declared_version_has_tag, ''),
    ('script_names_unique', 'repo', 'land', _lint_rule_script_names_unique, ''),
    ('entry_points_exist', 'repo', 'land', _lint_rule_entry_points_exist, ''),
    ('top_modules_unique', 'repo', 'land', _lint_rule_top_modules_unique, ''),
    ('release_tree_clean', 'repo', 'release', _lint_rule_release_tree_clean, ''),
    ('min_api_level_agrees', 'repo', 'land', _lint_rule_min_api_level_agrees, ''),
    ('services_declare_cleanly', 'repo', 'land', _lint_rule_services_declare_cleanly, ''),
    ('runtime_paths_only_current', 'repo', 'land', _lint_rule_runtime_paths_only_current, ''),
    ('unreleased_version_has_entry', 'repo', 'release',
     _lint_rule_unreleased_version_has_entry, ''),
    ('packages_declare_checks_and_data', 'repo', 'land',
     _lint_rule_packages_declare_checks_and_data, ''),
    ('rule_holders_exist', 'repo', 'land', _lint_rule_rule_holders_exist, ''),
    ('tests_started_uniformly', 'repo', 'land', _lint_rule_tests_started_uniformly, ''),
    ('current_generation_complete', 'machine', 'after',
     _lint_rule_current_generation_complete, ''),
    ('installed_versions_match_list', 'machine', 'after',
     _lint_rule_installed_versions_match_list, 'current_generation_complete'),
    ('services_run_current', 'machine', 'after', _lint_rule_services_run_current, ''),
    ('service_unit_installed', 'machine', 'after',
     _lint_rule_service_unit_installed, ''),
    ('service_active', 'machine', 'after', _lint_rule_service_active, ''),
    ('service_health_live', 'machine', 'after', _lint_rule_service_health_live, ''),
    ('service_runtime', 'machine', 'after', _lint_rule_service_runtime, ''),
    ('previous_generation_complete', 'machine', 'after',
     _lint_rule_previous_generation_complete, 'current_generation_complete'),
    ('release_lists_not_orphaned', 'machine', 'before',
     _lint_rule_release_lists_not_orphaned, ''),
    ('plugin_copies_match_list', 'machine', 'after',
     _lint_rule_plugin_copies_match_list, 'current_generation_complete'),
    ('no_bak_units', 'machine', 'after', _lint_rule_no_bak_units, ''),
    ('plugin_copies_within_keep', 'machine', 'after',
     _lint_rule_plugin_copies_within_keep, ''),
    ('registry_rows_have_folder', 'machine', 'before',
     _lint_rule_registry_rows_have_folder, ''),
    ('no_dropin_changes_execstart', 'machine', 'before',
     _lint_rule_no_dropin_changes_execstart, ''),
    ('no_masked_unit', 'machine', 'before', _lint_rule_no_masked_unit, ''),
    ('one_core_data_folder', 'machine', 'before', _lint_rule_one_core_data_folder, ''),
    ('current_moved_only_by_release', 'machine', 'after',
     _lint_rule_current_moved_only_by_release, 'current_generation_complete'),
    ('installed_copies_not_newer_than_list', 'machine', 'after',
     _lint_rule_installed_copies_not_newer_than_list, 'current_generation_complete'),
)


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog='deploy_lint',
        description='Check whether a repository or this machine is fit to release: one rule '
                    'table, only ok or stop.')
    ap.add_argument('repo', nargs='?', default='',
                    help='the repository to lint (default: current directory)')
    ap.add_argument('--machine', action='store_true',
                    help='lint the runtime machine instead of a repository')
    ap.add_argument('--data-dir', default='',
                    help='the runtime data directory (machine mode)')
    ap.add_argument('--claude-home', default='',
                    help='the Claude home holding the plugin registry and settings')
    ap.add_argument('--stage', default='',
                    help='only rules of this stage: land, release, before or after')
    ns = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if ns.repo and ns.machine:
        ap.error('give either a repository or --machine, not both')
    res = deploy_lint(ns.repo, machine=ns.machine, data_dir=ns.data_dir,
                      claude_home=ns.claude_home or None, stage=ns.stage)
    print(deploy_lint_format(res))
    return 0 if res.get('ok') else 1


if __name__ == '__main__':
    raise SystemExit(_main())
