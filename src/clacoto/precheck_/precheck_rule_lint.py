"""The `lint` precheck rule: one check, one answer.

Search: lint precheck rule, tool pattern of departing files.
Documentation: deploy_precheck
"""
from pathlib import Path
from clacoto.precheck_ import precheck_base

def precheck_rule_lint(base: Path, going) -> list[dict]:
    """The tool pattern of the departing files: order, names, docstrings, Search lines.

    Search: lint precheck rule, deploy precheck lint check.

    ⚠ `cyrillic=False`: the `cyrillic` check above already reports that lane, and the
    same finding under two headings is two findings for one problem. The `base` ref is
    passed so "changed" means here what it means in `_changed`: committed-but-not-pushed
    code deploys too, and it owes the pattern rules.
    """
    spots = precheck_base.precheck_base_code_dir_names(base, *precheck_base.DEPLOY_PRECHECK_SRCS, precheck_base.DEPLOY_PRECHECK_HOOKS)
    if not spots:
        return [precheck_base.precheck_base_note('lint', f'{precheck_base.DEPLOY_PRECHECK_SRCS[0]}/ missing — skipped')]

    return [{'check': 'lint', 'level': one['level'],
             'where': f"{precheck_base.precheck_base_short(base, one['file'])}:{one['line']}",
             'what': f"{one['kind']} [{one['name']}]: {one['what']}"}
            for one in precheck_base.precheck_base_lint_rows(base, spots) if precheck_base.precheck_base_going(base, one['file'], going)]

