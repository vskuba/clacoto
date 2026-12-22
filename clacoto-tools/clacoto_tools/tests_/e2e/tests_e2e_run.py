"""Case run: page → frame, measurements, verdicts. Result — as a dict.

Search: e2e case run page to verdicts, run the acceptance case and get a dict, e2e driver for one width
Documentation: tests_e2e

Here the common ends and the project begins. The run **knows nothing** about
the database or the results page: it gives a dict per case × width, and where
to put it is the project's business. So the frame goes to all projects whole, and
each has its own table.

```python
for width in case['widths']:
    result = tests_e2e_run_case(case, width, folder='/app/data/e2e/<run>', base=...)
    await e2e_row_write(run_uuid, result)
```

⚠⚠ The function is **synchronous**, and it is called from async code via `asyncio.to_thread`.
Inside, three Chrome launches in a row via `subprocess`, each blocking the thread for
seconds: call it straight from a cron job — and its whole event loop stops.

⚠ The panel page lives behind login, so the run goes not to its address but to
a copy (`uvicorn_mirror`): the copy carries the login cookie and proxies `/api/` to the panel.
Without this the login screen would be shot instead of the page — and the frame would look honest.
"""

import os
import time

from clacoto_tools.uvicorn_.uvicorn_mirror import uvicorn_mirror

from clacoto_tools.tests_.e2e.tests_e2e_case import tests_e2e_case_size
from clacoto_tools.tests_.e2e.tests_e2e_probe import tests_e2e_probe
from clacoto_tools.tests_.e2e.tests_e2e_rule import tests_e2e_rule_check, tests_e2e_rule_check_value
from clacoto_tools.tests_.e2e.tests_e2e_shot import tests_e2e_shot_marked


def tests_e2e_run_case(case: dict, width: int, folder: str, base: str = '',
                       names: tuple = (), chrome: str = '',
                       user: str = '', password: str = '') -> dict:
    """Run a case at one width.

    Search: run an e2e case at one width, drive login and probe for the case, full acceptance run of a page

    Args:
        case: the case (`tests_e2e_case_load`).
        width: viewport width.
        folder: where to put frames.
        base: panel address; empty — `uvicorn_panel_base()`.
        names: (plain file name, marked file name); empty — by case name.
        chrome: browser binary path.
        user, password: under whom to log into the panel; empty — `ADMIN_USERNAME`/
            `ADMIN_PASSWORD`. ⚠ With its own account — automation has one separate from
            the bootstrap administrator.

    Returns:
        dict: `name`, `description`, `page`, `width`, `status`, `areas`,
        `console`, `shot_path`, `shot_plain_path`, `error`, `duration_ms`.
        `status` — `ok`, `fail` (a defect found) or `error` (the run did not happen).

    ⚠ No exception is let out: a broken case is an `error` row
    in the report, not a fallen run. Otherwise one dead case would take
    all the rest with it, and the results page would stay yesterday's.
    """
    began = time.time()
    size = tests_e2e_case_size(width)
    plain_name, marked_name = names or (f'{width}_plain.png', f'{width}_marked.png')
    plain = os.path.join(folder, plain_name)
    marked = os.path.join(folder, marked_name)

    head = {'name': case['name'], 'description': case['description'],
            'page': case['page'], 'width': width}

    try:
        # ⚠⚠ Frame and measurement — ONE browser run: see the `tests_e2e_probe` header.
        # Spread them — and the frame shows the state before the case steps.
        with uvicorn_mirror(case['page'], base=base,
                            user=user, password=password) as url:
            seen = tests_e2e_probe(url, case, size, shot=plain, chrome=chrome)
    except Exception as err:
        return {**head, 'status': 'error', 'areas': [], 'console': [],
                'error': f'{type(err).__name__}: {err}',
                'duration_ms': int((time.time() - began) * 1000)}

    areas = tests_e2e_run_verdicts(case, seen)
    tests_e2e_shot_marked(plain, marked, areas)

    failed = sum(1 for area in areas if area['status'] != 'ok')
    return {
        **head,
        'status': 'fail' if failed else 'ok',
        'areas': areas,
        'console': seen.get('console') or [],
        'shot_path': marked,
        'shot_plain_path': plain,
        'duration_ms': int((time.time() - began) * 1000),
    }


def tests_e2e_run_verdicts(case: dict, seen: dict) -> list:
    """Probe measurements → list of areas with verdicts.

    Search: probe measurements to areas with verdicts, turn seen rects into pass fail list, verdicts for case areas

    Content checks (`checks`) come here too, as a separate area without
    coordinates: on the results page they read as the same list as
    geometry — a human has one question "what did not agree", not two.
    """
    viewport = int(seen.get('viewport') or 0)
    out = []

    for area in case.get('areas') or []:
        got = (seen.get('areas') or {}).get(area['selector'])
        rules = tests_e2e_rule_check(area['rules'], got, viewport)
        out.append({
            'name': area['name'],
            'selector': area['selector'],
            'rect': [got['x'], got['y'], got['w'], got['h']] if got else None,
            'rules': rules,
            'status': 'ok' if all(one['status'] == 'ok' for one in rules) else 'fail',
        })

    checks = case.get('checks') or []
    if checks:
        verdicts = [tests_e2e_rule_check_value(check, (seen.get('checks') or {}).get(check['name']))
                    for check in checks]
        out.append({
            'name': 'Content',
            'selector': '',
            'rect': None,
            'rules': verdicts,
            'status': 'ok' if all(one['status'] == 'ok' for one in verdicts) else 'fail',
        })

    # A step that failed is not a layout failure but an unchecked page:
    # the tab was not clicked — measured not what was asked.
    broken = seen.get('steps') or []
    if broken:
        out.append({
            'name': 'Steps before measurement',
            'selector': '',
            'rect': None,
            'rules': [{'name': one.get('step', 'step'), 'status': 'fail',
                       'detail': one.get('error', 'did not run')} for one in broken],
            'status': 'fail',
        })

    return out
