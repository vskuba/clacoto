"""The plugin_copies_within_keep release rule: one specification, findings when it does not hold.

Search: plugin_copies_within_keep rule, deploy lint plugin_copies_within_keep, release rule plugin_copies_within_keep.
Documentation: deploy_lint
"""
from pathlib import Path
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_plugin_keep(context):
    """No plugin copy the cleaner would move; its dry run is the answer, so the two never disagree.
    Search: release_rule_plugin_keep release rule, deploy lint release_rule_plugin_keep.
    """
    from clacoto.deploy_.deploy_plugin_cache import deploy_plugin_cache_sweep
    report = deploy_plugin_cache_sweep(context['claude_home'])
    cache = Path(report['cache'])
    return [_lint_finding(
        str(cache / row['plugin']),
        f'{row["dropped"]} old copies of {row["plugin"]} stay in the plugin cache',
        'a person runs `cct deploy_.deploy_plugin_cache --apply`: the lint never moves them')
        for row in report['rows'] if row['dropped']]
