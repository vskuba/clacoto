"""The `js` precheck rule: one check, one answer.

Search: js precheck rule, page module parse, node check.
Documentation: deploy_precheck
"""
from clacoto_tools.js_.js_check import js_check
from clacoto_tools.file_.file_walk import file_walk
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_STOP

def precheck_rule_js(base: Path, going) -> list[dict]:
    """Every page module must parse: a typo is a dead page.

    Search: js precheck rule, deploy precheck js check.

    ⚠⚠ This is where `node` is a system dependency. Without it the report says
    "not checked": that is not the same as "checked and intact".
    """
    files = [one for one in file_walk(base / 'data', ('.js',))
             if '/public/js/' in str(one).replace('\\', '/')
             and precheck_base.precheck_base_going(base, one, going)]
    if not files:
        return [precheck_base.precheck_base_note('js', 'no departing page modules — skipped')]

    out = []
    for one in files:
        try:
            got = js_check(one)
        except FileNotFoundError:
            return [precheck_base.precheck_base_note('js', 'no node — NOT CHECKED')]

        if not got['intact']:
            out.append({'check': 'js', 'level': DEPLOY_PRECHECK_STOP,
                        'where': got['where'] or precheck_base.precheck_base_short(base, one),
                        'what': got['what']})

    return out

