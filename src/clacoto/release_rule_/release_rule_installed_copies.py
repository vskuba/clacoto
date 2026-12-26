"""The installed_copies_not_newer_than_list release rule: one specification, findings when it does not hold.

Search: installed_copies_not_newer_than_list rule, deploy lint installed_copies_not_newer_than_list, release rule installed_copies_not_newer_than_list.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_meta import deploy_meta_normalize_name
from clacoto.deploy_.deploy_ship_release import DEPLOY_SHIP_RELEASE_DIR, _ship_current_release, _ship_installed_rows
from clacoto.release_rule_.release_rule_base import _lint_finding, _lint_version_key

def release_rule_installed_copies(context):
    """Installed copies are not newer than the release list they run from.
    Search: release_rule_installed_copies release rule, deploy lint release_rule_installed_copies.
    """
    data = context['data']
    payload = _ship_current_release(data)
    if not payload:
        return [_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR),
            'no current release list is readable to compare installed copies',
            'release the repository once so the list and plugin copies can be compared')]
    listed = {deploy_meta_normalize_name(one['name']): one
              for one in payload.get('packages') or []
              if isinstance(one, dict) and one.get('name')}
    try:
        installed = _ship_installed_rows(context['claude_home'], known_names=list(listed))
    except Exception as bad:                         # noqa: BLE001 — a broken registry is a stop
        return [_lint_finding(
            str(context['claude_home']), f'installed plugin registry cannot be read: {bad}',
            'repair the plugin registry before releasing')]
    found = []
    for one in installed:
        if not one.get('name') or one.get('plugin_copy') is False or one.get('subdirectory'):
            continue
        row = listed.get(deploy_meta_normalize_name(one['name']))
        if not row:
            continue
        installed_key, listed_key = _lint_version_key(one.get('version')), \
            _lint_version_key(row.get('version'))
        if installed_key is not None and listed_key is not None and installed_key > listed_key:
            found.append(_lint_finding(
                str(context['claude_home']),
                f'installed plugin copy {one["name"]!r} is at version '
                f'{one.get("version")!r}, newer than the release list '
                f'{row.get("version")!r} — the environment silently gets the older one',
                'release the plugin copy, then run the update command'))
    return found
