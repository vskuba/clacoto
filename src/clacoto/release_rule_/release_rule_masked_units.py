"""The no_masked_unit release rule: one specification, findings when it does not hold.

Search: no_masked_unit rule, deploy lint no_masked_unit, release rule no_masked_unit.
Documentation: deploy_lint
"""
import os
from clacoto.release_rule_.release_rule_generation import _lint_unit_dir
from clacoto.release_rule_.release_rule_service_live import _lint_declared_units
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_masked_units(context):
    """No masked unit of ours: a link to /dev/null the release must not unmask.
    Search: release_rule_masked_units release rule, deploy lint release_rule_masked_units.
    """
    unit_dir = _lint_unit_dir()
    found = []
    for unit in sorted(_lint_declared_units(context)):
        path = unit_dir / unit
        try:
            if path.is_symlink() and os.readlink(path) == '/dev/null':
                found.append(_lint_finding(
                    str(path), f'unit {unit} is masked (linked to /dev/null)',
                    'unmask the unit, or remove it from the release'))
        except OSError:
            continue
    return found
