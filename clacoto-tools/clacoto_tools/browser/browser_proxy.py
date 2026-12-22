"""Is an exit **fit for a browser**: open a page with it and answer honestly.

Search: is an exit fit for a browser, open a page through a proxy honestly, test a proxy in a real browser
Documentation: browser_proxy

## ⚠⚠ A free exit dies FASTER than a run lasts

Measured: picking found a fit address, forty seconds later the browser used it on the
same page — and got `ERR_TIMED_OUT`. A re-measure explained why: of
twenty "anonymous" addresses the page opened on **one**, and they live for minutes.
A check done in advance goes stale by the time of the work.

Hence this module's main property: the check **leaves the session alive**
(`keep=True`) and hands out its id. The scenario continues in that very session — between
"the address works" and "we work with the address" no gap is left in which it
could have died.

**You must check with what you will then use, and without letting go.** A browser also
does not do what an HTTP client does: it holds a CONNECT tunnel and pulls dozens of page
resources with parallel connections, and an exit that handles one request
dies on twenty.

## ⚠ The price of a check

A browser check costs many times more than HTTP: the container spins up a context,
Chromium pulls the whole page. That is why it is not run over the whole registry —
first HTTP cuts off the plainly dead ones (they are the majority), and only the survivors
are checked for real.

## ⚠⚠ A left-behind session must have an owner

The session is closed under any outcome — except success with `keep=True`, where its id
goes out. A dropped session is a Chromium tab until the container
restarts: after a hundred addresses the browser turns slow, and the cause will be
looked for anywhere but in the exit checks.

That is why `keep=True` is a deal: took the id, obliged to close it
(`browser_session_close`), whatever the work ended with.
"""

import asyncio
import time

from clacoto_tools.browser.browser_upstream import browser_upstream_request
from clacoto_tools.logging_.logging_ import logger_info

# How long we wait for the page.
#
# ⚠⚠ Twenty seconds, not forty-five. Measured: a live exit opens a product
# page in 4–5 seconds, and everything that takes longer than twenty turns out
# dead in practice. Forty-five cost four times more time per
# corpse — and they are the majority, and while the sweep crawls, the live ones die in time.
#
# ⚠ This is a check, not work: the scenario later gets its own allowance
# (`ORDERS_RUN_STEP_MS`), and it is larger.
BROWSER_PROXY_TIMEOUT_MS = 20000

# What we wait for. ⚠ `domcontentloaded`, not `load`: waiting for the last picture
# means rejecting exits on which the page works great. The scenario
# later waits for its own elements explicitly anyway.
BROWSER_PROXY_WAIT = 'domcontentloaded'

# How many addresses we check at once. ⚠ The ceiling is not out of politeness: each
# check is a live Chromium tab in the container, and two tens at once eat
# its memory. The container is also shared with neighbors.
BROWSER_PROXY_PARALLEL = 4


async def browser_proxy_reach(proxy: str, target: str,
                              timeout_ms: int = BROWSER_PROXY_TIMEOUT_MS,
                              keep: bool = False,
                              agent: dict | None = None,
                              base: str = '') -> dict:
    """Will the BROWSER open this page through this exit.

    Search: will the browser open this page through the exit, proxy reachability in browser, does the proxy work for browsing

    Args:
        proxy: the exit address (`http_proxy_url`). Empty — a check without a proxy:
            with the same code we answer "does this open at all".
        target: what we open — that very page the work is ahead
            with, not the site's home page.
        timeout_ms: how long we wait for the page.
        keep: leave the session alive on success and return its id. ⚠⚠ For
            work this is the only right way: a free exit dies in
            minutes, and a session opened by the check is proof it is alive
            **right now**. Close it, and in half a minute we again know nothing.
        agent: the session's fingerprint — the open fields as is (`user_agent`,
            `extra_headers`, `viewport`, `locale`, `timezone_id`). ⚠⚠ Set
            ONLY here: these are context properties, and an opened session
            cannot have them changed in Playwright (`browser_scenario_run._session_take`).
            Whoever opened the session named the fingerprint — there is no other place.
        base: the container address for all trips of this check (see
            `browser_upstream_request`); empty — the shared `BROWSER_UPSTREAM_URL`.

    Returns:
        dict: `ok` — whether it opened, `ms` — how long the trip took, `error` —
        the reason in words (empty on success), `session_id` — the id of the live session
        with `keep=True` and success, empty otherwise.

    ⚠⚠ We check with the VERY link the scenario will go by later. A site's home page
    is lighter than an inner page, and an exit that coped with it falls by
    timeout on a product card — verified live.

    ⚠ **Throws nothing.** Checks are run over a list, and one dead row
    must not drop the rest: a refusal is a check result, not
    an incident. The same deal as in `http_proxy_check`.

    ⚠ The session is closed under any outcome, **except** success with `keep=True`:
    a dropped one holds a Chromium tab until the container restarts. A left-behind one
    must have an owner who will close it.
    """
    started = time.monotonic()
    session_id, held = '', False

    try:
        # ⚠ An empty exit goes as an empty STRING, not `None`: the container's schema
        # expects a string and rejects `None` with 422 "Input should be a valid
        # string" — which meant the no-proxy check promised above did not work.
        #
        # ⚠⚠ The fingerprint is laid out HERE, at opening. There was a place where
        # the session was opened with one exit and the fingerprint was passed by the
        # next trip, the scenario steps — and it silently did not apply: the platform saw
        # `HeadlessChrome/151` instead of the assembled "Safari 18.6 · iPhone".
        made = await browser_upstream_request(
            'POST', '/browser/session', {'proxy': proxy, **(agent or {})}, base=base)
        session_id = str((made.get('session') or {}).get('session_id') or '')
        if not session_id:
            return _fail('the container started no session', started)

        await browser_upstream_request(
            'POST', f'/browser/session/{session_id}/goto',
            {'url': target, 'wait_until': BROWSER_PROXY_WAIT,
             'timeout_ms': int(timeout_ms)}, base=base)
        held = bool(keep)
    except Exception as error:  # noqa: BLE001 — the reason comes back in words
        return _fail(_why(error), started)
    finally:
        # ⚠ We close everything we do not hand out: both the failed session and
        # the successful one if nobody needs its id.
        if session_id and not held:
            await _close(session_id, base)

    return {'ok': True, 'ms': _ms(started), 'error': '',
            'session_id': session_id if keep else ''}


async def browser_proxy_pick(proxies: list, target: str,
                             limit: int = BROWSER_PROXY_PARALLEL,
                             keep: bool = False,
                             agent: dict | None = None) -> dict:
    """The first exit from the list with which the browser **really** opened the page.

    Search: first exit with which the browser really opened, pick a working browser proxy, choose a proxy that loads the page

    Args:
        proxies: exit addresses in order of preference.
        target: the page we open.
        limit: how many checks go at once.
        keep: leave the winner's session alive and return its id — so the
            work goes in that very session, with no gap in which the exit could
            die. ⚠ Took the id — obliged to close it.
        agent: the fingerprint of the check sessions (see `browser_proxy_reach`). ⚠ Needed
            exactly with `keep=True`: the winner's session leaves into work, and
            the fingerprint can no longer be set on it after opening.

    Returns:
        dict: `proxy` — the fit address (empty if none fit), `ms` —
        how long it took, `tried` — how many were checked, `errors` — pairs
        "address → reason" of the unfit ones, `session_id` — the winner's
        live session with `keep=True`.

    ⚠⚠ The list's order is kept: we take the first fit one, not whoever
    answered faster. The list arrives already ordered (freshness of the check,
    the anonymity verdict), and reordering it by one trip's speed
    means throwing away knowledge the check round collected.

    ⚠ The checks go in batches of `limit`: each is a live Chromium tab, and
    twenty at once eat the container's memory, which is also shared with
    neighbors.

    ⚠ A batch is run to its end even if a fit one was found at its start: cancelling
    already-opened sessions costs more than waiting for them to close, and a check
    dropped midway leaves a tab behind.
    """
    rows = [str(one) for one in (proxies or []) if one]
    errors, tried = {}, 0

    for at in range(0, len(rows), max(1, int(limit))):
        batch = rows[at:at + max(1, int(limit))]
        checks = await asyncio.gather(*(
            browser_proxy_reach(one, target, keep=keep, agent=agent)
            for one in batch))
        tried += len(batch)

        winner = None
        for one, got in zip(batch, checks):
            if not got['ok']:
                errors[one] = got['error']
                logger_info(f'[browser] exit {one} did not open {target}: '
                            f'{got["error"]}')
                continue
            # ⚠⚠ The winner is one, and it is the FIRST fit one by list order.
            # The other successful sessions of this batch we close: they are already opened
            # (the batch went at once), and dropping them would mean leaving Chromium
            # tabs hanging until the container restarts.
            if winner is None:
                winner = (one, got)
            elif got['session_id']:
                await _close(got['session_id'])

        if winner:
            one, got = winner
            return {'proxy': one, 'ms': got['ms'], 'tried': tried,
                    'errors': errors, 'session_id': got['session_id']}

    return {'proxy': '', 'ms': 0, 'tried': tried, 'errors': errors,
            'session_id': ''}


# ── implementation details ─────────────────────────────────────────────────

async def _close(session_id: str, base: str = '') -> None:
    """Close a session without dropping the check with its own failure.

    ⚠ The close keeps silent about its troubles on purpose: the session could already have died
    together with the container, and telling the caller who asked about
    proxies about it means replacing their answer.
    """
    try:
        await browser_upstream_request(
            'DELETE', f'/browser/session/{session_id}', None, base=base)
    except Exception:  # noqa: BLE001 — see the docstring
        pass


def _why(error: Exception) -> str:
    """The failure reason in words, without the Playwright stack sheet.

    ⚠ The text is cut: `Page.goto` brings a twenty-line call log, and the
    journal and the answer to a human need the gist — "we did not get there" and by what exactly.
    """
    text = str(error).strip().split('\n')[0]

    return (text or type(error).__name__)[:200]


def _fail(error: str, started: float) -> dict:
    return {'ok': False, 'ms': _ms(started), 'error': error, 'session_id': ''}


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
