"""Walk the panel's pages and say which of them are dead.

Search: walk the panel pages and say which are dead, will a human see this page, green suite yet broken pages
Documentation: uvicorn_sweep

The suite checks the domain and the handlers, but does not answer the question "will a
human see this?". Between a green suite and a working page lies a layer where the most
unpleasant defects live: a JS error tears the module mid-way (the markup is already drawn
— the page looks alive and simply does not respond to clicks), the panel stays empty on a
full database, "Loading…" hangs forever.

```python
from uvicorn_.uvicorn_sweep import uvicorn_sweep

got = uvicorn_sweep(['/admin/orders', '/admin/data'])
for page, marks in got['pages'].items():
    print(page, marks or 'intact')
```

## ⚠⚠ The tabs are found BY THEMSELVES, they are not passed as a list

A list of tabs in a check is a second copy of the markup, and it drifts apart silently: a
tab was added to a page, the check does not know about it and says "intact". All nodes
with `data-tab`, however many the page has, are walked.

## ⚠ Three findings, and each was caught live

| Finding | How it looks to a human |
|---------|---------------------------|
| a JS error | the page is drawn and does not respond to clicks |
| "Loading…" | hangs forever; the server meanwhile answers in half a second |
| an empty panel | the tab opens into nothing |

A fourth finding — "slow" — is deliberately absent here: a slow page is a separate
question with separate thresholds, and mixed into one roster they would give noise in
which a dead page cannot be made out.

## ⚠ Every page opens with its own run

The browser is raised for a page and killed; ten pages — ten runs, a minute and a half.
One run with transitions would be faster, but the very first fallen page would carry the
rest away with it: a module error tears the navigation too.
"""

import argparse
import json
import sys

# How long to wait for the page to come alive before clicking the tabs.
#
# ⚠ Two seconds, not "until the DOM is ready": the panel's pages are drawn by their own
# request after the module loads, and `DOMContentLoaded` comes long before anything at all
# appears in the panel.
UVICORN_SWEEP_SETTLE_MS = 2000

# How long to wait after switching a tab.
#
# ⚠ A second and a half: a tab with its own handler (a summary, a history) has time to go
# to the server, and the sweep of ten tabs does not stretch into a minute.
UVICORN_SWEEP_TAB_MS = 1500

# Shorter than this, the panel's content counts as empty.
#
# ⚠ Twenty characters, not zero: an empty panel is rarely completely empty — a heading or
# a "—" stays inside. Twenty cuts those off and does not touch an honest "No cards".
UVICORN_SWEEP_EMPTY_CHARS = 20

# Whose broken answers we do not count as a finding — always.
#
# ⚠ The favicon is the mirror's own: it is absent there by construction, and a 404 for it
# comes on EVERY intact page. Without this the sweep would complain always and would stop
# meaning anything.
#
# ⚠⚠ The project names the rest ITSELF (`skip` of `uvicorn_sweep`). The panel can have
# handlers it deliberately does not have: `optionalList` in the common layer swallows
# their refusal, and the page lives without them. Knowing which ones exactly is a
# property of the installation, and a list of such addresses in the common layer would be
# project knowledge out of place.
UVICORN_SWEEP_SKIP = ('/favicon.ico',)

# What we count as a hung loading. ⚠ The ellipsis is part of the label: without it an
# ordinary word in the page's text would match too.
# ⚠ The value stays Russian: it must match the label the panel's own UI prints.
UVICORN_SWEEP_LOADING = 'Загрузка…'

# How much to give a page in total for the sweep. ⚠ Computed from the number of tabs: a
# sweep of a page with six tabs is honestly longer than of a page without them.
UVICORN_SWEEP_BUDGET_MS = 20000

# The sweep's JS: open the tabs one by one and return what is wrong with each.
#
# ⚠⚠ The listeners are attached in the FIRST lines. A module error happens at its parsing
# — that is, before we get here; but the `unhandledrejection` from the page's requests
# flies in later, and we catch that.
UVICORN_SWEEP_JS = """
const out = {tabs: [], errors: []};
window.addEventListener('error', e => out.errors.push(String(e.message)));
window.addEventListener('unhandledrejection',
                        e => out.errors.push('promise: ' + String(e.reason)));

await new Promise(r => setTimeout(r, %(settle)d));

const look = () => {
    const pane = [...document.querySelectorAll('.page-pane')]
        .find(p => !p.hidden);
    const text = (pane || document.body).innerText || '';

    return {chars: text.trim().length, loading: text.includes(%(loading)s)};
};

// ⚠⚠ Broken resources — FROM HERE, not from the console's text. The console says
// "Failed to load resource: 404" and does not name the address; telling a fallen page
// script from the mirror's favicon by such a line is impossible, and the sweep would
// complain on every intact page.
out.broken = performance.getEntriesByType('resource')
    .filter(r => r.responseStatus >= 400)
    .map(r => r.name.replace(location.origin, ''))
    .filter(name => !%(skip)s.some(one => name.includes(one)));

const tabs = [...document.querySelectorAll('[data-tab]')];
if (!tabs.length) {
    out.tabs.push({tab: '', ...look()});
} else {
    for (const btn of tabs) {
        btn.click();
        await new Promise(r => setTimeout(r, %(tab)d));
        out.tabs.push({tab: btn.dataset.tab || '?', ...look()});
    }
}

return out;
"""


def uvicorn_sweep(pages: list, base: str = '', user: str = '',
                  password: str = '', size: tuple = (1700, 900),
                  skip: tuple = ()) -> dict:
    """Walk the panel's pages; return which of them are dead.

    Search: walk all panel pages for dead ones, which pages of the admin are broken, sweep the panel for errors

    Args:
        pages: the page paths (`['/admin/orders', '/']`).
        base: the panel's address; empty — from `.env`.
        user, password: whom to log in as; empty — from `.env`.
        size: the sweep's viewport.
        skip: addresses whose 404 not to count as a finding — handlers this installation
            deliberately does not have (`/node/list` on a panel without nodes).

    Returns:
        `{'pages': {path: [findings in words]}, 'bad': how many pages with
        findings}`. An empty list of findings — the page is intact.

    ⚠ Does not raise on a fallen page: its refusal is a finding, not the sweep's trouble.
    One dead page must not hide the state of the rest.
    """
    out, bad = {}, 0
    for page in pages:
        marks = uvicorn_sweep_page(page, base, user, password, size, skip)
        out[page] = marks
        bad += 1 if marks else 0

    return {'pages': out, 'bad': bad}


def uvicorn_sweep_page(page: str, base: str = '', user: str = '',
                       password: str = '', size: tuple = (1700, 900),
                       skip: tuple = ()) -> list:
    """Walk one page and its tabs; return the findings in words.

    Search: walk one page and its tabs, findings in words for a single page, check a panel page and its tabs

    Returns:
        A list of findings (`['stat: STUCK on "Загрузка…"']`); empty — intact.

    ⚠ A browser's refusal comes as a finding, not an exception: "the page did not open" is
    the same kind of answer about its state as "the tab is empty".
    """
    from clacoto_tools.uvicorn_.uvicorn_mirror import uvicorn_mirror
    from clacoto_tools.web_.web_drive import web_drive_eval

    script = UVICORN_SWEEP_JS % {'settle': UVICORN_SWEEP_SETTLE_MS,
                                 'tab': UVICORN_SWEEP_TAB_MS,
                                 'loading': json.dumps(UVICORN_SWEEP_LOADING),
                                 'skip': json.dumps(
                                     list(UVICORN_SWEEP_SKIP) + list(skip))}
    try:
        with uvicorn_mirror(page, base, user, password) as url:
            got = web_drive_eval(url, script, size=size,
                                 wait_ms=UVICORN_SWEEP_BUDGET_MS)
    except Exception as fault:  # noqa: BLE001 — a page's refusal is a finding
        # ⚠ For a refusal with no text `splitlines()` is an empty list, and `[0]` threw
        # IndexError: the sweep fell on a page instead of the finding "did not open".
        return [f'did not open: {(str(fault).splitlines() or [""])[0][:120]}']

    return _sweep_marks(got)


# ── implementation details ─────────────────────────────────────────────────

def _sweep_marks(got: dict) -> list:
    """The browser's answer — into findings in words; empty when everything is intact.

    ⚠⚠ An empty `value` is itself a finding: the sweep script did not finish, that is, the
    page died before it had time to tell about itself. Silence here is easily taken for
    "intact" — and we would have been taking it.
    """
    value = got.get('value')
    if not isinstance(value, dict):
        where = got.get('where') or ''
        return [f'the sweep did not finish{f" ({where})" if where else ""}']

    marks = []
    for row in value.get('tabs') or []:
        name = row.get('tab') or '(single)'
        if row.get('loading'):
            marks.append(f'{name}: STUCK on "{UVICORN_SWEEP_LOADING}"')
        elif int(row.get('chars') or 0) < UVICORN_SWEEP_EMPTY_CHARS:
            marks.append(f'{name}: EMPTY')

    marks += [f'JS: {one[:100]}' for one in value.get('errors') or []]
    marks += [f'did not load: {one}' for one in value.get('broken') or []]
    marks += _sweep_crashed(got)

    return marks


def _sweep_crashed(got: dict) -> list:
    """A page's module that fell at parsing; empty — there are none.

    ⚠⚠ This is the sweep's MAIN finding, and it is caught only here. The error happens
    before our script attached the listener: `window.onerror` does not see it, and the
    markup is drawn by that moment — the tabs and panels are in place, there is text, and
    the page passes all the other checks as intact. Caught on ourselves: a deliberately
    broken page got "intact".

    ⚠ The `page-error` level, not `error`. The latter means broken resources ("Failed to
    load resource"), and filtering by it missed exactly what the sweep was set up for.
    """
    return [f'MODULE DIED: {_sweep_short(one.get("text"))}'
            for one in got.get('console') or []
            if one.get('level') == 'page-error']


def _sweep_short(text) -> str:
    """The message's first line — the gist is in it, after it goes the address and the stack."""
    return str(text or '').strip().splitlines()[0][:120]


def _sweep_main() -> int:
    """CLI: walk the listed pages and print the roster."""
    ap = argparse.ArgumentParser(
        description="Walk the panel's pages: which of them are dead.")
    ap.add_argument('pages', nargs='+', help='the page paths')
    ap.add_argument('--base', default='', help="the panel's address")
    ap.add_argument('--size', default='1700x900', help='viewport, WxH')
    ap.add_argument('--skip', action='append', default=[], metavar='ADDRESS',
                    help='a handler the installation deliberately lacks; repeatable')
    ns = ap.parse_args()

    width, _, height = ns.size.partition('x')
    got = uvicorn_sweep(ns.pages, ns.base,
                        size=(int(width), int(height or 900)),
                        skip=tuple(ns.skip))

    for page, marks in got['pages'].items():
        print(('✗ ' if marks else '✓ ') + page
              + ('  ' + '; '.join(marks) if marks else ''))

    print(f'\npages with findings: {got["bad"]} of {len(got["pages"])}')

    return 1 if got['bad'] else 0


if __name__ == '__main__':
    sys.exit(_sweep_main())
