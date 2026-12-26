"""The one_core_data_folder release rule: one specification, findings when it does not hold.

Search: one_core_data_folder rule, deploy lint one_core_data_folder, release rule one_core_data_folder.
Documentation: deploy_lint
"""
from pathlib import Path
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_core_data_folder(context):
    """One folder under `plugins/data` holds the core's environments, not several.
    Search: release_rule_core_data_folder release rule, deploy lint release_rule_core_data_folder.

    Only the core keeps environments (`venvs/`, or `venv/` of an old install) in its data
    folder. An extension's own folder starts with `clacoto-` too, so the name says nothing.
    """
    home = context['claude_home']
    plugins = Path(home) / 'plugins' / 'data'
    try:
        folders = sorted(p.name for p in plugins.iterdir()
                         if (p.name == 'clacoto' or p.name.startswith('clacoto-'))
                         and ((p / 'venvs').is_dir() or (p / 'venv').is_dir()))
    except OSError:
        return []
    if len(folders) <= 1:
        return []
    return [_lint_finding(
        str(plugins),
        f'{len(folders)} data folders hold core environments: {", ".join(folders)}',
        'find which one the services and the registry use before touching the others')]
