"""The `layers` precheck rule: one check, one answer.

Search: layers precheck rule, core tools boundary.
Documentation: deploy_precheck
"""
from clacoto.clacoto.code_.code_deps import code_deps_is_test, code_deps_layers
from clacoto.project.project import CLACOTO_TOOLS_DIR, PROJECT_LEGACY_TOOLS_DIR, project_code_packages
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_STOP, DEPLOY_PRECHECK_LOOK

def precheck_rule_layers(base: Path, going) -> list[dict]:
    """The core/tools boundary: references from tools into the core, the layer-rule check.

    Search: layers precheck rule, deploy precheck layers check.

    ⚠ The graph is walked over the whole tree, but the rows are the departing files'
    — as in `lint`: the deploy answers for what leaves. A **production** file reaching
    the core is always `stop`: the universal side is kept free of core reaches, so any
    new one blocks. A **test** file stays `look`: test debt does not block the move.
    """
    if not ((base / PROJECT_LEGACY_TOOLS_DIR / 'clacoto').is_dir()
            or (base / CLACOTO_TOOLS_DIR).is_dir()
            or project_code_packages(base)):
        return [precheck_base.precheck_base_note('layers', 'no code directory to walk — skipped')]

    return [{'check': 'layers',
             'level': (DEPLOY_PRECHECK_LOOK if code_deps_is_test(one['file'])
                       else DEPLOY_PRECHECK_STOP),
             'where': f"{precheck_base.precheck_base_short(base, one['file'])}:{one['line']}",
             'what': f"{one['from']} -> core `{one['to']}`: {one['what']}"}
            for one in code_deps_layers(base, base=precheck_base.precheck_base_base_ref(base))
            if precheck_base.precheck_base_going(base, one['file'], going)]

