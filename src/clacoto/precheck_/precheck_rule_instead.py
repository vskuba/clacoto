"""The `instead` precheck rule: one check, one answer.

Search: instead precheck rule, own code on top of the shared layer.
Documentation: deploy_precheck
"""
from clacoto.tool_.tool_instead import tool_instead
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_LOOK

def precheck_rule_instead(base: Path, going) -> list[dict]:
    """Your own code on top of what exists: what the departing code already has in the shared layer.

    Search: instead precheck rule, deploy precheck instead check.

    ⚠ `look` by design: `tool_instead` returns candidates, and whether they fit — a
    human decides. A deploy must not be held by a guess.

    ⚠⚠ This check looks only at the departing changes **always**, even with `whole`:
    across the whole project it would answer with pages of candidates for code written
    years ago and long working.
    """
    files = going if going is not None else precheck_base.precheck_base_changed(base)
    if not files:
        return [precheck_base.precheck_base_note('instead', 'no departing files visible — skipped')]

    out = []
    for one in files:
        path = base / one
        if not path.is_file():
            continue

        for got in tool_instead(path.read_text(encoding='utf-8', errors='replace')):
            best = got['tools'][0]
            out.append({'check': 'instead', 'level': DEPLOY_PRECHECK_LOOK,
                        'where': one,
                        'what': f"{got['mark']} → {best['where']}:{best['name']}"})

    return out

