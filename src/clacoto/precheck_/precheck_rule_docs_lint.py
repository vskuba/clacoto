"""The `docs_lint` precheck rule: one check, one answer.

Search: docs_lint precheck rule, documentation pattern stops.
Documentation: deploy_precheck
"""
from clacoto.docs_.docs_lint import DOCS_LINT_STOP, docs_lint, docs_lint_switch
from pathlib import Path
from clacoto.precheck_ import precheck_base

def precheck_rule_docs_lint(base: Path, going) -> list[dict]:
    """The documentation pattern (`docs_lint`): stops only, whole tree.

    Search: docs_lint precheck rule, deploy precheck docs_lint check.

    ⚠ Applicability is the repository's own: `docs_lint_switch` — every docs root has
    only `readme.md` and the four folders. A repository that has not moved its docs
    skips with a note; where it has, every stop holds the deploy, so a docs breakage
    is caught here, before the suite runs, not three minutes into it.
    """
    if not docs_lint_switch(base):
        return [precheck_base.precheck_base_note('docs_lint', 'docs not moved — skipped')]
    return [{'check': 'docs_lint', 'level': one['level'],
             'where': f"{precheck_base.precheck_base_short(base, one['file'])}:{one['line']}",
             'what': f"{one['kind']}: {one['what']}"}
            for one in docs_lint(base) if one.get('level') == DOCS_LINT_STOP]

