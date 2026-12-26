"""The `deploy_lint` precheck rule: one check, one answer.

Search: deploy_lint precheck rule, repository rules land stage.
Documentation: deploy_precheck
"""
from clacoto.deploy_.deploy_lint import deploy_lint
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_STOP

def precheck_rule_deploy_lint(base: Path, going) -> list[dict]:
    """Repository rules of `deploy_lint` in the `land` stage: the ones a landing can hold.

    Search: deploy_lint precheck rule, deploy precheck deploy_lint check.

    Release-only rules (`release_tree_clean`, tags, core pins across repositories and the
    unreleased changelog entry) are left to `deploy_ship`, so a local commit or an unlanded
    dependency never blocks a land. The machine rules are wired into `deploy_ship` instead.
    """
    res = deploy_lint(str(base), stage='land')
    if res.get('error'):
        return [{'check': 'deploy_lint', 'level': DEPLOY_PRECHECK_STOP,
                 'where': '', 'what': res['error']}]
    found = []
    for row in res.get('rules') or []:
        if row.get('status') != 'stop':
            continue
        for finding in row.get('findings') or []:
            where = str(finding.get('file') or '')
            what = f"{row['rule']}: {finding.get('fact', '')}"
            fix = str(finding.get('fix') or '')
            if fix:
                what += f' — {fix}'
            found.append({'check': 'deploy_lint', 'level': DEPLOY_PRECHECK_STOP,
                          'where': where, 'what': what})
    return found

