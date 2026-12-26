"""The `cyrillic` precheck rule: one check, one answer.

Search: cyrillic precheck rule, latin identifiers, cyrillic dict keys.
Documentation: deploy_precheck
"""
from clacoto.code_.code_cyrillic import CODE_CYRILLIC_SKIP, code_cyrillic
from clacoto.code_.code_change import code_change_map, code_change_stops
from clacoto.project.project import CLACOTO_ARTIFACT_DIRS, CLACOTO_DIR, CLACOTO_LEGACY_DIR
from clacoto.tool_.tool_typo import tool_typo_cyrillic
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_STOP, DEPLOY_PRECHECK_LOOK

def precheck_rule_cyrillic(base: Path, going) -> list[dict]:
    """Cyrillic in code identifiers and dict keys: names in Latin, Russian in prose.

    Search: cyrillic precheck rule, deploy precheck cyrillic check.

    ## ⚠⚠ Two checks under one line, and the second appeared later

    `code_cyrillic` judges **identifiers** — `ast` sees them as nodes. A dict key
    is an ordinary string literal for it and is invisible there: `{'текст': ''}`
    stood in a table parser for years with a green check. Keys are judged by
    `tool_typo_cyrillic`, called right here — the code_latin.md §1 rule covers names and keys
    alike, and splitting it across two report lines would split attention too.

    ⚠ A foreign key (a scenario step name, a protocol field) is marked in code with
    `# cyrillic-key: reason` — a mark without a reason **remains** a finding.
    """
    spots = [base / one for one in precheck_base.precheck_base_code_dir_names(base, *precheck_base.DEPLOY_PRECHECK_SRCS,
                                                    precheck_base.DEPLOY_PRECHECK_HOOKS)]
    if not spots:
        return [precheck_base.precheck_base_note('cyrillic', f'{precheck_base.DEPLOY_PRECHECK_SRCS[0]}/ missing — skipped')]

    moved = code_change_map(base, precheck_base.precheck_base_base_ref(base)) or {}

    out = []

    for spot in spots:
        for one in code_cyrillic(str(spot), skip=_check_cyrillic_skip(spot)):
            if not precheck_base.precheck_base_going(base, one['file'], going):
                continue

            out.append({'check': 'cyrillic',
                        'level': _cyrillic_level(base, moved, one['file'], one['line']),
                        'where': f"{precheck_base.precheck_base_short(base, one['file'])}:{one['line']}",
                        'what': f"name `{one['name']}`"})

    for spot in spots:
        for one in tool_typo_cyrillic(str(spot)):
            # ⚠ The `where` of this check is a path **relative to its own root**, not
            # to the project root: we build the full one, otherwise the selection by
            # departing files will not match.
            where = str(spot / one['where'])
            if not precheck_base.precheck_base_going(base, where, going):
                continue

            out.append({'check': 'cyrillic',
                        'level': _cyrillic_level(base, moved, where, one['line']),
                        'where': f"{precheck_base.precheck_base_short(base, where)}:{one['line']}",
                        'what': f"{one['hint']}: `{one['word']}`"})

    return out

def _cyrillic_level(base: Path, moved: dict, where: str, line: int) -> str:
    """The level of one Cyrillic finding: `stop` on a line the change really touched.

    A line that only moved keeps its old debt at `look`; a new file owes the whole —
    the same move-aware reading `code_lint` gives its own findings.
    """
    change = moved.get(str((base / where).resolve()), {'new': True, 'ranges': []})

    return DEPLOY_PRECHECK_STOP if code_change_stops(change, line) else DEPLOY_PRECHECK_LOOK

def _check_cyrillic_skip(spot: Path) -> tuple:
    """What is not code inside the tools directory: under `.clacoto/` artifacts are not checked."""
    return (CODE_CYRILLIC_SKIP + CLACOTO_ARTIFACT_DIRS
            if spot.name in (CLACOTO_DIR, CLACOTO_LEGACY_DIR) else CODE_CYRILLIC_SKIP)

