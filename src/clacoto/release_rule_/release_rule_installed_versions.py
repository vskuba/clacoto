"""The installed_versions_match_list release rule: one specification, findings when it does not hold.

Search: installed_versions_match_list rule, deploy lint installed_versions_match_list, release rule installed_versions_match_list.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_meta import deploy_meta_normalize_name
from clacoto.deploy_.deploy_ship_release import DEPLOY_SHIP_CURRENT_LINK, DEPLOY_SHIP_RELEASE_DIR, DEPLOY_SHIP_VENVS_DIR, _ship_current_release
from clacoto.release_rule_.release_part_generation import DEPLOY_LINT_BOOTSTRAP_PACKAGES, _lint_installed_versions
from clacoto.release_rule_.release_part_base import _lint_finding, _lint_versions_equal

def release_rule_installed_versions(context):
    """Search: installed_versions_match_list rule, deploy lint installed_versions_match_list."""
    data = context['data']
    payload = _ship_current_release(data)
    if not payload:
        return [_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR),
            'no current release list is readable for the active generation',
            'release the repository once so venvs/current has a release list')]
    python = data / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK / 'bin' / 'python'
    if not python.is_file():
        return [_lint_finding(
            str(python), 'the active generation has no bin/python',
            'switch to a complete generation built from the release list')]
    installed = _lint_installed_versions(python)
    expected = {}
    for one in payload.get('packages') or []:
        if isinstance(one, dict) and one.get('name'):
            expected[deploy_meta_normalize_name(one['name'])] = str(one.get('version') or '')
    for name, version in (payload.get('locked') or {}).items():
        if name:
            expected[deploy_meta_normalize_name(name)] = str(version or '')
    found = []
    for name, version in sorted(expected.items()):
        have = installed.get(name)
        if have is None:
            found.append(_lint_finding(
                str(python),
                f'{name} {version} from the list is not installed in the active generation',
                'rebuild the generation from the release list and switch to it'))
        elif not _lint_versions_equal(have, version):
            found.append(_lint_finding(
                str(python),
                f'{name} is installed at {have}, while the release list names {version}',
                'rebuild the generation from the release list and switch to it'))
    for name, version in sorted(installed.items()):
        if name in expected or name in DEPLOY_LINT_BOOTSTRAP_PACKAGES:
            continue
        found.append(_lint_finding(
            str(python),
            f'{name} {version} is installed in the active generation but the release '
            f'list does not name it (only {", ".join(DEPLOY_LINT_BOOTSTRAP_PACKAGES)} are '
            'bootstrap exceptions)',
            'rebuild the generation from the release list and switch to it'))
    return found
