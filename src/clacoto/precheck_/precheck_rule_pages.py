"""The `pages` precheck rule: one check, one answer.

Search: pages precheck rule, router template navigation holes.
Documentation: deploy_precheck
"""
from clacoto_tools.page_.page_wire import page_wire_check
from pathlib import Path
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_base import DEPLOY_PRECHECK_LOOK

def precheck_rule_pages(base: Path, going) -> list[dict]:
    """Three places of a page: router endpoint, template file, navigation entry.

    Search: pages precheck rule, deploy precheck pages check.

    ⚠ `look`: a page outside navigation can be deliberate (a service one, reached by
    link). But a template that does not exist is never deliberate — still it is a
    `look` here: the router sometimes assembles the template literal in pieces, and
    the parse sees a fragment.
    """
    routers = next((base / one / 'uvicorn' / 'routers' for one in precheck_base.DEPLOY_PRECHECK_SRCS
                    if (base / one / 'uvicorn' / 'routers').exists()),
                   base / precheck_base.DEPLOY_PRECHECK_SRCS[0] / 'uvicorn' / 'routers')
    templates = base / 'data' / 'uvicorn' / 'template'
    nav = templates / 'base.html'

    if not (routers.exists() and templates.is_dir() and nav.is_file()):
        return [precheck_base.precheck_base_note('pages', 'no routers or templates by convention — skipped')]

    # ⚠ The departing selection here is different: `page_wire_check` returns pages,
    # not files, and does not say which router declared one. So the check either runs
    # entirely (routers or the header touched) or not at all.
    if going is not None and not any(
            one.startswith(tuple(f'{one}/uvicorn/routers' for one in precheck_base.DEPLOY_PRECHECK_SRCS)
                           + ('data/uvicorn/template',))
            for one in going):
        return [precheck_base.precheck_base_note('pages', 'routers and templates untouched — skipped')]

    out = []
    for one in page_wire_check(routers, templates, nav):
        holes = [name for name, ok in (('no template', one['file']),
                                       ('not in navigation', one['nav'])) if not ok]
        if holes:
            out.append({'check': 'pages', 'level': DEPLOY_PRECHECK_LOOK,
                        'where': one['url'],
                        'what': f"{one['template']}: {', and '.join(holes)}"})

    return out

