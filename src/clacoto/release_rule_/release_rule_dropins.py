"""The no_dropin_changes_execstart release rule: one specification, findings when it does not hold.

Search: no_dropin_changes_execstart rule, deploy lint no_dropin_changes_execstart, release rule no_dropin_changes_execstart.
Documentation: deploy_lint
"""
from clacoto.release_rule_.release_rule_generation import _lint_unit_dir
from clacoto.release_rule_.release_rule_service_live import _lint_declared_units
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_dropins(context):
    """No drop-in of our units changes ExecStart: the record renders the unit.
    Search: release_rule_dropins release rule, deploy lint release_rule_dropins.
    """
    unit_dir = _lint_unit_dir()
    found = []
    for unit in sorted(_lint_declared_units(context)):
        if not unit.endswith('.service'):
            continue
        drop_dir = unit_dir / f'{unit}.d'
        try:
            confs = sorted(drop_dir.glob('*.conf'))
        except OSError:
            continue
        for conf in confs:
            try:
                lines = conf.read_text(encoding='utf-8').splitlines()
            except OSError:
                continue
            for line in lines:
                if line.strip().startswith('ExecStart='):
                    found.append(_lint_finding(
                        str(conf), f'drop-in {conf.name} sets ExecStart for {unit}',
                        'remove the drop-in, or render its command into the record'))
                    break
    return found
