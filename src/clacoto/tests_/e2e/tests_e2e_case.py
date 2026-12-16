"""E2E case: reading YAML and parsing it into what the run understands.

Search: e2e case yaml read and parsed, declarative browser case for acceptance, what a yaml acceptance case means

A case describes **one page**: what it is called for a human, what it guards, at
which widths to look at it, which areas to measure and what to check in the content.
Files lie in the project (`tests_e2e/*.yaml`), not in the layer: the selector lives in one
commit with the template it guards — renamed a class, fixed it nearby.

```yaml
name: Traces — no errors for today
description: The "Error" tab. Guards that there is not a single record for the current date.
page: /admin/workflow_trace
widths: [1440]
steps:
  - click: '.status-tab[data-status="error"]'
  - wait: 2000
areas:
  - name: Run feed
    selector: '#runsList'
    rules: [visible, inside]
checks:
  - name: errors for today
    expect: 0
    js: |
      const today = window.fmtTz(new Date().toISOString()).slice(0, 10);
      return [...document.querySelectorAll('.run-card .run-meta')]
        .filter(m => m.textContent.trim().startsWith(today)).length;
```

⚠ `areas` and `checks` answer different questions and both are needed. An area is about
**layout**: where the element stands and whether it is whole; a check is about **content**: what
the page shows. Green geometry of a page showing yesterday's data
is a green test on a broken page.

⚠⚠ `js` is a function body returning a NUMBER, and this restriction is deliberate.
The verdict must read as "expected 0, got 3", not as "true/false":
from a boolean answer you cannot tell how big the miss is, and the report loses meaning.
"""

import os

import yaml

# Default widths if the case is silent: narrow mobile, tablet, wide.
# The same three as in `frontend_check_rules.md`, § 7 — no reason to diverge.
TESTS_E2E_CASE_WIDTHS = (360, 768, 1440)

# Viewport height per width. The frame is taken by viewport, not the whole page:
# below the fold the page answers with scrolling, and there is nothing to measure there.
TESTS_E2E_CASE_HEIGHT = {360: 800, 768: 1024, 1440: 900}
TESTS_E2E_CASE_HEIGHT_DEFAULT = 900

# How long to wait for a `wait` step by default and how much — total for the probe.
TESTS_E2E_CASE_WAIT = 1500


def tests_e2e_case_load(path: str) -> dict:
    """Read one case from a YAML file.

    Search: read one e2e case from yaml, load an acceptance case file, parse a single case

    Args:
        path: path to the `.yaml`.

    Returns:
        dict: the case with defaults filled — `name`, `description`,
        `page`, `widths`, `steps`, `areas`, `checks`, `file`.

    Raises:
        ValueError: the case has no name or page — without them there is nothing
            to run or to show on the results page.
    """
    with open(path, encoding='utf-8') as fh:
        raw = yaml.safe_load(fh) or {}

    return tests_e2e_case_parse(raw, path)


def tests_e2e_case_list(folder: str) -> list:
    """All cases of a directory, by file name.

    Search: all e2e cases of a directory, list acceptance cases by file name, which cases exist for the folder

    Args:
        folder: directory with `*.yaml`.

    Returns:
        list: cases in file name order; no directory — empty list.

    ⚠ Order by name, not by edit time: the run must give the same
    row order, otherwise the results page "trembles" between runs.
    """
    if not os.path.isdir(folder):
        return []

    out = []
    for name in sorted(os.listdir(folder)):
        if name.endswith(('.yaml', '.yml')) and not name.startswith('_'):
            out.append(tests_e2e_case_load(os.path.join(folder, name)))
    return out


def tests_e2e_case_parse(raw: dict, path: str = '') -> dict:
    """Raw YAML → case with defaults; see `tests_e2e_case_load`.

    Search: raw yaml to case with defaults, turn a case dict into the run shape, validate case fields
    """
    name = str(raw.get('name') or '').strip()
    page = str(raw.get('page') or '').strip()
    if not name or not page:
        raise ValueError(f'case without name or page: {path or raw}')

    widths = [int(one) for one in (raw.get('widths') or TESTS_E2E_CASE_WIDTHS)]

    case = {
        'name': name,
        'description': str(raw.get('description') or '').strip(),
        'page': page,
        'widths': widths,
        'steps': list(raw.get('steps') or []),
        'areas': _tests_e2e_case_areas(raw),
        'checks': _tests_e2e_case_checks(raw),
        'file': path,
    }

    peer = raw.get('peer')
    if peer:
        case['peer'] = tests_e2e_case_peer(peer, name, path)

    return case


def tests_e2e_case_peer(raw: dict, name: str, path: str = '') -> dict:
    """The second side of a case — the same check on a NEIGHBOUR installation.

    Search: second side of a case for a peer install, two sided acceptance on neighbours, compare case on another install

    Args:
        raw: the `peer` block from YAML — own `page`, `steps`, `areas`, `checks`.
        name: case name; goes into the side name for the report.
        path: case file — for the refusal text.

    Returns:
        dict: the case in the same form as the main one — it is run by the same
        `tests_e2e_run_case`, only with the neighbour address and account.

    Raises:
        ValueError: the side has no page.

    ## ⚠⚠ Why a second side if two cases are possible

    Because the proof here is a **pair of frames**, not two separate
    shots. The question "a letter delivered there is marked delivered here"
    requires seeing both sides of the same event; spread them over two
    cases on two installations — and they will be shot at different times, lie in different
    runs and different tables, and a human will compare them by eye across
    two tabs. That is exactly the work the test should remove.

    ⚠ The side has no widths of its own: the case sets them. Side frames must
    be of one width, otherwise they are inconvenient to put side by side.

    ⚠ The neighbour address and account are **not written** in YAML — they come from the installation
    environment (`E2E_PEER_URL`, `E2E_PEER_USER`, `E2E_PEER_PASSWORD`). The case
    is one for all installations, and each has its own neighbour: a developer has a container
    nearby, prod has a public address.
    """
    page = str((raw or {}).get('page') or '').strip()
    if not page:
        raise ValueError(f'neighbour side without page: {path or name}')

    return {
        # ⚠⚠ The side name is THE SAME as the case's, and it is not allowed its own.
        # The results page assembles a card by name: give the side its own —
        # and the pair splits into two cards, that is, exactly into what it was
        # created to avoid. The side is distinguished by `page`, it is already in the schema.
        'name': name,
        'description': str((raw or {}).get('description') or '').strip(),
        'page': page,
        'steps': list((raw or {}).get('steps') or []),
        'areas': _tests_e2e_case_areas(raw or {}),
        'checks': _tests_e2e_case_checks(raw or {}),
        'file': path,
    }


def tests_e2e_case_size(width: int) -> tuple:
    """Viewport per width: (width, height).

    Search: viewport pair from a width, e2e height for the width, browser window size of the check
    """
    return int(width), TESTS_E2E_CASE_HEIGHT.get(int(width),
                                                 TESTS_E2E_CASE_HEIGHT_DEFAULT)


def _tests_e2e_case_areas(raw: dict) -> list:
    """The `areas` block with defaults; shared by the case and the neighbour side."""
    return [{
        'name': str(area.get('name') or area.get('selector') or '—'),
        'selector': str(area.get('selector') or ''),
        'rules': list(area.get('rules') or []),
    } for area in (raw.get('areas') or [])]


def _tests_e2e_case_checks(raw: dict) -> list:
    """The `checks` block with defaults; shared by the case and the neighbour side."""
    return [{
        'name': str(check.get('name') or '—'),
        'expect': int(check.get('expect') or 0),
        'js': str(check.get('js') or ''),
    } for check in (raw.get('checks') or [])]
