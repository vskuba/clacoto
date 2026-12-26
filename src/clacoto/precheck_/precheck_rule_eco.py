"""The `eco` precheck rule: one check, one answer.

Search: eco precheck rule, base naming a graduated extension.
Documentation: deploy_precheck
"""
from clacoto.clacoto.code_.code_eco import code_eco_reverse
from clacoto.project.project import CLACOTO_TOOLS_DIR, PROJECT_LEGACY_TOOLS_DIR, project_code_packages
from pathlib import Path
from clacoto.precheck_ import precheck_base

def precheck_rule_eco(base: Path, going) -> list[dict]:
    """The reverse-leak name guard (rule 6): the base names no graduated extension.

    Search: eco precheck rule, deploy precheck eco check.

    ⚠ As in `layers`, the rows are the departing files' — the deploy answers for what
    leaves. A known site (`code_eco_allow.txt`) is `look`; an extension name on a new or
    changed line that no entry covers is `stop`. The watched names come from the allow-list
    manifest, never from this check (`docs/rule/ecosystem.md` §1.1).
    """
    if not ((base / PROJECT_LEGACY_TOOLS_DIR / 'clacoto').is_dir()
            or (base / CLACOTO_TOOLS_DIR).is_dir()
            or project_code_packages(base)):
        return [precheck_base.precheck_base_note('eco', 'no code directory to walk — skipped')]

    return [{'check': 'eco', 'level': one['level'],
             'where': f"{precheck_base.precheck_base_short(base, one['file'])}:{one['line']}",
             'what': f"extension name `{one['name']}`: {one['what']}"}
            for one in code_eco_reverse(base, base=precheck_base.precheck_base_base_ref(base))
            if precheck_base.precheck_base_going(base, one['file'], going)]

