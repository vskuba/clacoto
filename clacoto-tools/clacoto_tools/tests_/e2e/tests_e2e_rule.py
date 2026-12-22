"""Area rules: measurement → verdict with a number.

Search: area rules verdict with a number, visible inside whole filled checks, acceptance rules for a page area
Documentation: tests_e2e

A rule answers not "yes/no" but **with a number**: "right edge 1147 at viewport
360". Without a number the verdict cannot be checked or compared in the next
run, and "did not stick out" without a number is indistinguishable from "not checked".

The set is open: a new rule is a function in `TESTS_E2E_RULE_ALL` and a line in
the case `rules:`.

⚠ **Rule name = its function suffix**: `inside` → `tests_e2e_rule_inside`.
The link is not formal but working: only the name is visible in YAML, and from it to the code
computing the verdict there must be one step without a dictionary search.

⚠⚠ The names used to be Russian (`видна`, `не_вылезла`) — the consideration was that a human
reads them on the results page. The consideration was wrong: on the page
the rule is shown together with its number ("right edge 1147 at viewport
360"), and it is understood from there, not from the name. The price was that dictionary
keys did not pass the name check (`tool_typo --cyrillic`) and YAML carried
Cyrillic mixed with selectors.

⚠⚠ The change breaks old cases: an unfamiliar name gives `fail` with its own text, not
silence. Therefore **the `clacoto` pointer and the project YAML go in one
commit** — otherwise the run after a submodule shift goes red whole. Already
recorded runs are not touched: names lie there as a copy, and yesterday's
report must read in yesterday's words.

⚠ A dead selector gives `fail` with its own text, not zero. Zero from a dead
selector is indistinguishable from a broken element (`rule/frontend_check_live.md`, §4):
a stale `id` otherwise gives "the element does not work" on a working element.
"""


def tests_e2e_rule_check(names: list, got: dict, viewport: int) -> list:
    """Check an area with all its rules.

    Search: check an area against all its rules, run visible inside whole filled checks, verdict for one page area

    Args:
        names: rule names from the case.
        got: area measurement from the probe (`None` — the selector found no node).
        viewport: viewport width of this run.

    Returns:
        list: a dict per rule — `name`, `status` (`ok`/`fail`), `detail`.
    """
    out = []
    for name in names:
        if got is None:
            out.append({'name': name, 'status': 'fail',
                        'detail': 'the element did not render: the selector found no node'})
            continue

        rule = TESTS_E2E_RULE_ALL.get(name)
        if not rule:
            # ⚠ List the known ones right in the verdict. This is where a case
            # lagging behind a rule rename hits, and "no rule with such
            # a name" would force going to the source for the list — while
            # the answer is short and always the same.
            known = ', '.join(sorted(TESTS_E2E_RULE_ALL))
            out.append({'name': name, 'status': 'fail',
                        'detail': f'no rule with such name; available: {known}'})
            continue

        out.append({'name': name, **rule(got, viewport)})
    return out


def tests_e2e_rule_visible(got: dict, viewport: int) -> dict:
    """The element takes place on the screen.

    Search: element takes place on screen, is the element visible in the viewport, non zero rect check
    """
    ok = got['w'] > 0 and got['h'] > 0
    return {'status': 'ok' if ok else 'fail',
            'detail': f"{got['w']}×{got['h']} px"}


def tests_e2e_rule_inside(got: dict, viewport: int) -> dict:
    """The element right edge does not go beyond the viewport.

    Search: right edge inside the viewport, nothing runs off the screen, horizontal overflow check

    ⚠ The 1 px tolerance is deliberate: `getBoundingClientRect` returns fractional
    coordinates, and rounding alone would give a false failure.
    """
    right = got['x'] + got['w']
    return {'status': 'ok' if right <= viewport + 1 else 'fail',
            'detail': f'right edge {right} at viewport {viewport}'}


def tests_e2e_rule_whole(got: dict, viewport: int) -> dict:
    """The content fit into its block — the text is not cut.

    Search: content fits its block, text not cut inside the element, clipped text check
    """
    ok = not got['clipped']
    return {'status': 'ok' if ok else 'fail',
            'detail': ('content fits' if ok
                       else f"content wider than the block by {got['over']} px")}


def tests_e2e_rule_filled(got: dict, viewport: int) -> dict:
    """The element has text: an empty container in place of a widget cannot be
    told by eye from "data still loading".

    Search: element has text not an empty container, empty widget versus loading, is the widget filled

    ⚠⚠ **This rule is not set on input fields.** `innerText` is measured, and
    `<input>` and `<textarea>` filled from JS (`box.value = …`) have no text
    node at all: the rule answers "0 text characters" on a frame where the value
    reads by eye. Non-emptiness of such a field is guarded by `checks` with its own `js`,
    looking into `value` — that is, where the text actually lies.
    """
    return {'status': 'ok' if got['text'] > 0 else 'fail',
            'detail': f"text characters {got['text']}"}


def tests_e2e_rule_check_value(check: dict, seen: dict) -> dict:
    """Content check: expected number versus received.

    Search: expected number versus seen value, content check of a count, compare a measured check against expectation

    Args:
        check: `name`, `expect`, `js` from the case.
        seen: what the probe returned for this name — `{'value': n}` or `{'error': …}`.

    Returns:
        dict: `name`, `status`, `detail` — as for an area rule.
    """
    if not seen:
        return {'name': check['name'], 'status': 'fail',
                'detail': 'the probe gave no answer for this check'}
    if 'error' in seen:
        return {'name': check['name'], 'status': 'fail',
                'detail': f"the check fell: {seen['error']}"}

    value = seen.get('value')
    expect = check.get('expect', 0)
    ok = value == expect
    return {'name': check['name'], 'status': 'ok' if ok else 'fail',
            'detail': f'expected {expect}, got {value}'}


# ⚠ Key = function suffix (see header). Checking the correspondence is cheaper than
# searching: `visible` → `tests_e2e_rule_visible` in this same file.
TESTS_E2E_RULE_ALL = {
    'visible': tests_e2e_rule_visible,
    'inside': tests_e2e_rule_inside,
    'whole': tests_e2e_rule_whole,
    'filled': tests_e2e_rule_filled,
}
