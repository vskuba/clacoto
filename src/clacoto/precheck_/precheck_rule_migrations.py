"""The `migrations` precheck rule: one check, one answer.

Search: migrations precheck rule, alter before create, yoyo migration order.
Documentation: deploy_precheck
"""
from clacoto_tools.mysql_.migration.mysql_migration_check import mysql_migration_check_check
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_STOP, DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_MIGRATION_STOP, DEPLOY_PRECHECK_MIGRATION_MUTE

def precheck_rule_migrations(base: Path, going) -> list[dict]:
    """The migrations directory through yoyo's eyes: order, markers, dangerous spots.

    Search: migrations precheck rule, deploy precheck migrations check.

    ⚠⚠ The **whole** directory is parsed, and findings are selected for departing
    files: "`ALTER` before `CREATE`" and "marker taken" are properties of the set,
    and from a single file they are invisible altogether.
    """
    where = base / precheck_base.DEPLOY_PRECHECK_MIGRATIONS
    if not where.is_dir():
        return [precheck_base.precheck_base_note('migrations', f'{precheck_base.DEPLOY_PRECHECK_MIGRATIONS}/ missing — skipped')]

    out = []
    for one in mysql_migration_check_check(where):
        if one['kind'] in DEPLOY_PRECHECK_MIGRATION_MUTE:
            continue
        if not precheck_base.precheck_base_going(base, where / one['file'], going):
            continue

        level = (DEPLOY_PRECHECK_STOP
                 if one['kind'] in DEPLOY_PRECHECK_MIGRATION_STOP
                 else DEPLOY_PRECHECK_LOOK)
        out.append({'check': 'migrations', 'level': level, 'where': one['file'],
                    'what': f"{one['kind']}: {one['detail']}"})

    return out

