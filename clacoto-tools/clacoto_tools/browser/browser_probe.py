"""Recon of a page for a scenario: what fields and buttons it has and what to call them by.

Search: recon of a page for a scenario, what fields and buttons it has, discover page controls for a scenario
Documentation: browser_probe

Scenarios are written against a live page, not a guess from its HTML. The markup
of online shops is half assembled by script: the quick-order form lies
in a modal that is not in the source code at all, and the theme has its own class names.
Open, click, look — the only reliable way, and this module
cuts it down to one call.

## ⚠⚠ Answers with SELECTORS, not text

Page text (`read`) answers "what a person sees", but a scenario
needs "what to call it by". The accessibility snapshot gives the latter: every element has
a role (`textbox`, `button`), a name (a label or placeholder), and a ready selector.
A scenario assembles from this almost mechanically.

## ⚠ Preparatory steps are part of the question

Half of the forms do not exist before a click: "Швидке замовлення" opens a modal,
the cart — a side panel. That is why `steps` run **before** the snapshot, in the same
session, and they are the ordinary scenario step list (`browser_scenario.py`).

## ⚠ Roles, not tags

A `<div contenteditable>` is an input field too, and an `<a>` with a handler is a
button too. The accessibility snapshot sees them as a person and a
screen reader see them; parsing by tag names trips on this regularly.
"""

from clacoto_tools.browser.browser_session import browser_session_close
from clacoto_tools.browser.browser_upstream import browser_upstream_request

# What interests the one writing the scenario. ⚠ The list is open: an extra role here
# is cheaper than a missing one — a person can prune what is shown by themselves, but what was not
# shown, they will never learn of.
BROWSER_PROBE_ROLES = (
    'textbox', 'searchbox', 'button', 'link', 'combobox', 'checkbox',
    'radio', 'listbox', 'option', 'switch', 'spinbutton',
)

# How long we wait for an answer. Recon goes over a live site with its scripts and
# modals — it is slower than an ordinary request, and that is normal.
BROWSER_PROBE_TIMEOUT = 120.0


async def browser_probe_page(url: str, steps: list | None = None,
                             roles: tuple = BROWSER_PROBE_ROLES,
                             proxy: str = '', selector: str = '') -> dict:
    """What is on the page: fields, buttons, and what to call them by in a scenario.

    Search: fields buttons and what to call them, probe the page controls, what can a scenario act on

    Args:
        url: the page address.
        steps: steps to run before the snapshot — the same kind as in a
            scenario (`[{'action': 'click', 'selector': '.btn-fastorder'}]`).
            Empty — a snapshot of the page as it opened.
        roles: which roles to show; empty — all there are.
        selector: the subtree root — snapshot only it. ⚠ Not a convenience: the shop
            page's snapshot **is cut** at the sixth dozen elements by a container, and the form
            in the modal simply does not make it in. Caught at the
            very first parse: the steps ran, the modal opened, and the answer
            was the menu and the footer.
        proxy: the exit address as an `ip:port` string. ⚠ Recon goes to the same place
            the scenario will go later: the site may serve different markup to different
            countries, and writing a scenario off another one's — means writing the wrong one.

    Returns:
        `{'url', 'title', 'elements': [{'role', 'name', 'selector'}, …],
          'error'}`. A refusal comes as a field, not an exception: recon is called from
        a panel page, and a foreign site is not obliged to answer.

    ⚠ Elements are filtered by roles but **not** sorted: the snapshot's order is
    the page's order, and it shows what comes after what.
    """
    try:
        # The steps and the snapshot go in one session: a modal opened by a step must
        # still be on screen by the time of the snapshot.
        session_id = ''
        if steps:
            # ⚠ The navigation is added here, not expected from the caller: the function
            # got an address — so it is the one that opens it. The first run without this
            # died with "Locator.click: Timeout" on an empty tab, and it looked like
            # a wrong selector, not an unloaded page.
            walk = [{'action': 'goto', 'url': str(url or '')}] + list(steps)
            run = await browser_upstream_request(
                'POST', '/browser/scenario/run',
                {'scenario': {'name': 'probe', 'goal': '', 'steps': walk},
                 'variables': {}, 'secrets': {}, 'session_id': '',
                 'keep_session': True, 'proxy': proxy},
                timeout=BROWSER_PROBE_TIMEOUT)
            # ⚠ We read the number BEFORE checking the status: a refusal at the steps comes from
            # an already-open session (`keep_session`), and one not closed in `finally`
            # holds a Chromium tab until the container restarts.
            session_id = str(run.get('session_id') or '')
            if run.get('status') != 'ok':
                return {'url': url, 'title': '', 'elements': [],
                        'error': str(run.get('error') or 'steps did not pass')}

        # ⚠ The proxy goes into the snapshot too: without steps `body` with the proxy was assembled
        # but not sent, and recon showed another country's markup — exactly
        # what the docstring promises never to show.
        shot_payload = {'session_id': session_id, 'url': '' if session_id else url,
                        'selector': selector}
        if proxy:
            shot_payload['proxy'] = proxy
        shot = await browser_upstream_request(
            'POST', '/browser/snapshot', shot_payload,
            timeout=BROWSER_PROBE_TIMEOUT)
    except Exception as fault:
        return {'url': url, 'title': '', 'elements': [], 'error': str(fault)[:200]}
    finally:
        if steps and (session_id := locals().get('session_id', '')):
            # ⚠ We close the session always: a dropped one holds a Chromium tab until
            # the container restarts, and by the twentieth recon it runs out.
            await browser_session_close(session_id)

    return {'url': shot.get('url') or url, 'title': shot.get('title') or '',
            'elements': _probe_fit(shot.get('elements') or [], roles),
            'error': ''}


# ── implementation details ─────────────────────────────────────────────────

def _probe_fit(elements: list, roles: tuple) -> list:
    """Keep what scenarios are written from, and only the needed fields of the record."""
    return [{'role': row.get('role', ''), 'name': row.get('name', ''),
             'selector': row.get('selector', '')}
            for row in elements
            if (not roles or row.get('role') in roles) and row.get('selector')]

