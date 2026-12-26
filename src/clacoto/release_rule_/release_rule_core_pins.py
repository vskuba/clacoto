"""The core_pins_agree release rule: one specification, findings when it does not hold.

Search: core_pins_agree rule, deploy lint core_pins_agree, release rule core_pins_agree.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_dependent import deploy_dependent_roots
from clacoto_tools.git_.git_command import git_command_run
from pathlib import Path
from clacoto.release_rule_.release_rule_pins import _lint_core_checkout, _lint_core_pin, _lint_project_name
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_core_pins(context):
    """No add-on falls behind: it pins the newest core commit that any other add-on pins, or a newer one.
    Search: release_rule_core_pins release rule, deploy lint release_rule_core_pins.

    One add-on is released at a time, so the first of a set may go ahead and the others catch up at their
    own release. An installed copy of the repository itself is its past, not another add-on.
    """
    root = context['repo']
    own = _lint_core_pin(root)
    if not own:
        return []
    core = _lint_core_checkout(root)
    behind = {}
    for candidate in deploy_dependent_roots():
        rev = _lint_core_pin(candidate)
        if not rev or rev == own or _lint_project_name(candidate) == _lint_project_name(root):
            continue
        if not core or git_command_run(core, 'merge-base', '--is-ancestor', rev, own)[0] != 0:
            behind[_lint_project_name(candidate)] = rev
    return [_lint_finding(
        str(Path(root) / 'pyproject.toml'),
        f'pins clacoto at {own}, while the add-on {name} pins {rev}, which is not older',
        f'pin clacoto at {rev} or newer and regenerate the lock')
        for name, rev in sorted(behind.items())]
