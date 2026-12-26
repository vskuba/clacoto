"""The registry_rows_have_folder release rule: one specification, findings when it does not hold.

Search: registry_rows_have_folder rule, deploy lint registry_rows_have_folder, release rule registry_rows_have_folder.
Documentation: deploy_lint
"""
from pathlib import Path
import json
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_registry_rows(context):
    """Every registry row's install folder exists.
    Search: release_rule_registry_rows release rule, deploy lint release_rule_registry_rows.
    """
    from clacoto.deploy_.deploy_plugin import deploy_plugin_registry_file
    registry = deploy_plugin_registry_file(context['claude_home'])
    if registry is None:
        return []
    try:
        with open(registry, encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError) as bad:
        return [_lint_finding(str(registry), f'installed plugin registry unreadable: {bad}',
                              'repair the plugin registry')]
    plugins = data.get('plugins') if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        return []
    found = []
    for key in sorted(plugins):
        entries = plugins[key]
        if isinstance(entries, dict):
            entries = [entries]
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            install = str(entry.get('installPath') or '').strip()
            if install and not Path(install).is_dir():
                found.append(_lint_finding(
                    str(registry), f'installed plugin copy {key!r} folder is gone: {install}',
                    'reinstall the plugin, or drop the registry row'))
    return found
