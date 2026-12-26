"""The `collate` precheck rule: one check, one answer.

Search: collate precheck rule, migration collation risks.
Documentation: deploy_precheck
"""
from clacoto_tools.mysql_.mysql_collate import mysql_collate_risks
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_LOOK

def precheck_rule_collate(base: Path, going) -> list[dict]:
    """Migration spots that fail when prod and local use different collations.

    Search: collate precheck rule, deploy precheck collate check.

    ⚠ `look`, not `stop`: it searches by pattern, and for databases with a single
    collation a finding means nothing. But it earned its keep on a prod copy — twice.
    """
    where = base / precheck_base.DEPLOY_PRECHECK_MIGRATIONS
    if not where.is_dir():
        return [precheck_base.precheck_base_note('collate', f'{precheck_base.DEPLOY_PRECHECK_MIGRATIONS}/ missing — skipped')]

    out = []
    for one in sorted(where.glob('*.sql')):
        if not precheck_base.precheck_base_going(base, one, going):
            continue

        text = one.read_text(encoding='utf-8', errors='replace')
        for line, chunk, why in mysql_collate_risks(text):
            out.append({'check': 'collate', 'level': DEPLOY_PRECHECK_LOOK,
                        'where': f'{one.name}:{line}', 'what': f'{chunk} — {why}'})

    return out

