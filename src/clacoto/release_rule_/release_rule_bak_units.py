"""The no_bak_units release rule: one specification, findings when it does not hold.

Search: no_bak_units rule, deploy lint no_bak_units, release rule no_bak_units.
Documentation: deploy_lint
"""
from clacoto.release_rule_.release_rule_generation import _lint_unit_dir
from clacoto.release_rule_.release_rule_service_live import _lint_declared_units
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_bak_units(context):
    """No `*.bak*` file beside our units: the release renders units, a hand edit leaves one.
    Search: release_rule_bak_units release rule, deploy lint release_rule_bak_units.
    """
    unit_dir = _lint_unit_dir()
    try:
        entries = sorted(unit_dir.iterdir())
    except OSError:
        return []
    declared = _lint_declared_units(context)
    found = []
    for path in entries:
        if not (path.is_file() and '.bak' in path.name):
            continue
        base = path.name.split('.bak', 1)[0]
        if base not in declared:
            continue
        found.append(_lint_finding(
            str(path),
            f'backup file {path.name} beside unit {base or "?"!r}',
            'remove the backup: the release renders the unit from its record'))
    return found
