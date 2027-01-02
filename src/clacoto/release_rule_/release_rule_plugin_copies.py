"""The plugin_copies_match_list release rule: one specification, findings when it does not hold.

Search: plugin_copies_match_list rule, deploy lint plugin_copies_match_list, release rule plugin_copies_match_list.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_meta import deploy_meta_normalize_name
from clacoto.deploy_.deploy_ship_release import DEPLOY_SHIP_RELEASE_DIR, _ship_current_release, _ship_installed_rows
from clacoto.release_rule_.release_rule_base import _lint_finding, _lint_versions_equal

def release_rule_plugin_copies(context):
    """Installed plugin copies equal the current release list.

    Search: plugin_copies_match_list rule, deploy lint plugin_copies_match_list.

    The fact `plugin_copy` of a list row decides; a `subdirectory` row without the fact is a library.
    """
    data = context['data']
    payload = _ship_current_release(data)
    if not payload:
        return [_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR),
            'no current release list is readable to compare installed plugin copies',
            'release the repository once so the list and plugin copies can be compared')]
    listed_rows = [one for one in payload.get('packages') or []
                   if isinstance(one, dict) and one.get('name')]
    names = [str(one.get('name')) for one in listed_rows]
    try:
        installed = _ship_installed_rows(context['claude_home'], known_names=names)
    except Exception as bad:                         # noqa: BLE001 — a broken registry is a stop
        return [_lint_finding(
            str(context['claude_home']), f'installed plugin registry cannot be read: {bad}',
            'repair the plugin registry before releasing')]
    by_name = {}
    for one in installed:
        if one.get('name') and one.get('plugin_copy') is not False:
            by_name[deploy_meta_normalize_name(one['name'])] = one
    listed_by_name = {deploy_meta_normalize_name(one['name']): one
                      for one in listed_rows}
    expected, unbounded = {}, []
    for one in listed_rows:
        fact = one.get('plugin_copy')
        name = deploy_meta_normalize_name(one['name'])
        if fact is True:
            expected[name] = one
        elif fact is None and not one.get('subdirectory'):
            unbounded.append(one)
    found = []
    for name, row in sorted(by_name.items()):
        listed = listed_by_name.get(name)
        fact = listed.get('plugin_copy') if isinstance(listed, dict) else None
        if listed is None or fact is False or (fact is None and listed.get('subdirectory')):
            found.append(_lint_finding(
                str(context['claude_home']),
                f'installed plugin copy {row.get("name")!r} is not a plugin copy in the '
                'release list',
                'update the plugin copies to the released set or mark the package '
                'plugin_copy true in the release list'))
            continue
        if not _lint_versions_equal(row.get('version'), listed.get('version')):
            found.append(_lint_finding(
                str(context['claude_home']),
                f'installed plugin copy {row.get("name")!r} is at version '
                f"{row.get('version')!r}, while the list names {listed.get('version')!r}",
                'update the plugin copies to the release list'))
        if str(row.get('commit') or '') != str(listed.get('commit') or ''):
            found.append(_lint_finding(
                str(context['claude_home']),
                f'installed plugin copy {row.get("name")!r} is at commit '
                f"{str(row.get('commit') or '')[:12]!r}, while the list names "
                f"{str(listed.get('commit') or '')[:12]!r}",
                'update the plugin copies to the release list'))
    for name, listed in sorted(expected.items()):
        if name not in by_name:
            found.append(_lint_finding(
                str(context['claude_home']),
                f'release list package {listed.get("name")!r} has no installed plugin copy',
                'update the plugin copies to the release list'))
    source = data / DEPLOY_SHIP_RELEASE_DIR / f'{payload.get("stamp", "")}.json'
    for listed in unbounded:
        name = deploy_meta_normalize_name(listed['name'])
        if name not in by_name:
            found.append(_lint_finding(
                str(source),
                f'release list package {listed.get("name")!r} has no plugin_copy fact and '
                'no installed plugin copy',
                'write plugin_copy true on a plugin copy row and plugin_copy false on a '
                'library row in the release list'))
    return found
