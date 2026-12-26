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

from clacoto.release_rule_.release_part_base import _lint_finding
from clacoto.release_rule_.release_part_generation import _lint_claude_home
from clacoto.release_rule_.release_rule_versions import release_rule_versions
from clacoto.release_rule_.release_rule_floors import release_rule_floors
from clacoto.release_rule_.release_rule_git_pins import release_rule_git_pins
from clacoto.release_rule_.release_rule_core_pins import release_rule_core_pins
from clacoto.release_rule_.release_rule_version_tag import release_rule_version_tag
from clacoto.release_rule_.release_rule_script_names import release_rule_script_names
from clacoto.release_rule_.release_rule_entry_points import release_rule_entry_points
from clacoto.release_rule_.release_rule_top_modules import release_rule_top_modules
from clacoto.release_rule_.release_rule_release_tree import release_rule_release_tree
from clacoto.release_rule_.release_rule_api_levels import release_rule_api_levels
from clacoto.release_rule_.release_rule_service_declarations import release_rule_service_declarations
from clacoto.release_rule_.release_rule_runtime_paths import release_rule_runtime_paths
from clacoto.release_rule_.release_rule_changelog_entry import release_rule_changelog_entry
from clacoto.release_rule_.release_rule_package_declarations import release_rule_package_declarations
from clacoto.release_rule_.release_rule_holders import release_rule_holders
from clacoto.release_rule_.release_rule_test_commands import release_rule_test_commands
from clacoto.release_rule_.release_rule_current_generation import release_rule_current_generation
from clacoto.release_rule_.release_rule_installed_versions import release_rule_installed_versions
from clacoto.release_rule_.release_rule_services_current import release_rule_services_current
from clacoto.release_rule_.release_rule_service_units import release_rule_service_units
from clacoto.release_rule_.release_rule_service_active import release_rule_service_active
from clacoto.release_rule_.release_rule_service_health import release_rule_service_health
from clacoto.release_rule_.release_rule_service_runtime import release_rule_service_runtime
from clacoto.release_rule_.release_rule_previous_generation import release_rule_previous_generation
from clacoto.release_rule_.release_rule_release_lists import release_rule_release_lists
from clacoto.release_rule_.release_rule_plugin_copies import release_rule_plugin_copies
from clacoto.release_rule_.release_rule_bak_units import release_rule_bak_units
from clacoto.release_rule_.release_rule_plugin_keep import release_rule_plugin_keep
from clacoto.release_rule_.release_rule_registry_rows import release_rule_registry_rows
from clacoto.release_rule_.release_rule_dropins import release_rule_dropins
from clacoto.release_rule_.release_rule_masked_units import release_rule_masked_units
from clacoto.release_rule_.release_rule_core_data_folder import release_rule_core_data_folder
from clacoto.release_rule_.release_rule_current_moved import release_rule_current_moved
from clacoto.release_rule_.release_rule_installed_copies import release_rule_installed_copies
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
    ('version_agrees', 'repo', 'land', release_rule_versions, ''),
    ('floors_cover_pins', 'repo', 'land', release_rule_floors, ''),
    ('git_pins_agree', 'repo', 'land', release_rule_git_pins, ''),
    ('core_pins_agree', 'repo', 'land', release_rule_core_pins, ''),
    ('declared_version_has_tag', 'repo', 'release', release_rule_version_tag, ''),
    ('script_names_unique', 'repo', 'land', release_rule_script_names, ''),
    ('entry_points_exist', 'repo', 'land', release_rule_entry_points, ''),
    ('top_modules_unique', 'repo', 'land', release_rule_top_modules, ''),
    ('release_tree_clean', 'repo', 'release', release_rule_release_tree, ''),
    ('min_api_level_agrees', 'repo', 'land', release_rule_api_levels, ''),
    ('services_declare_cleanly', 'repo', 'land', release_rule_service_declarations, ''),
    ('runtime_paths_only_current', 'repo', 'land', release_rule_runtime_paths, ''),
    ('unreleased_version_has_entry', 'repo', 'release',
     release_rule_changelog_entry, ''),
    ('packages_declare_checks_and_data', 'repo', 'land',
     release_rule_package_declarations, ''),
    ('rule_holders_exist', 'repo', 'land', release_rule_holders, ''),
    ('tests_started_uniformly', 'repo', 'land', release_rule_test_commands, ''),
    ('current_generation_complete', 'machine', 'after',
     release_rule_current_generation, ''),
    ('installed_versions_match_list', 'machine', 'after',
     release_rule_installed_versions, 'current_generation_complete'),
    ('services_run_current', 'machine', 'after', release_rule_services_current, ''),
    ('service_unit_installed', 'machine', 'after',
     release_rule_service_units, ''),
    ('service_active', 'machine', 'after', release_rule_service_active, ''),
    ('service_health_live', 'machine', 'after', release_rule_service_health, ''),
    ('service_runtime', 'machine', 'after', release_rule_service_runtime, ''),
    ('previous_generation_complete', 'machine', 'after',
     release_rule_previous_generation, 'current_generation_complete'),
    ('release_lists_not_orphaned', 'machine', 'before',
     release_rule_release_lists, ''),
    ('plugin_copies_match_list', 'machine', 'after',
     release_rule_plugin_copies, 'current_generation_complete'),
    ('no_bak_units', 'machine', 'after', release_rule_bak_units, ''),
    ('plugin_copies_within_keep', 'machine', 'after',
     release_rule_plugin_keep, ''),
    ('registry_rows_have_folder', 'machine', 'before',
     release_rule_registry_rows, ''),
    ('no_dropin_changes_execstart', 'machine', 'before',
     release_rule_dropins, ''),
    ('no_masked_unit', 'machine', 'before', release_rule_masked_units, ''),
    ('one_core_data_folder', 'machine', 'before', release_rule_core_data_folder, ''),
    ('current_moved_only_by_release', 'machine', 'after',
     release_rule_current_moved, 'current_generation_complete'),
    ('installed_copies_not_newer_than_list', 'machine', 'after',
     release_rule_installed_copies, 'current_generation_complete'),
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
