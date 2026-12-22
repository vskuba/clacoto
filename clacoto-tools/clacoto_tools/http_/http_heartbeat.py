"""HTTP heartbeat: keeping someone else's web session alive with a timed request, without a browser.

Search: keep a web session alive with timed requests, stay online on someone else site without a browser, http heartbeat of a session
Documentation: http_heartbeat

Many sites count a person as "online" while their open page sends them a periodic
request. The request goes — the person is in the online list; it stopped — in a minute
or two they are gone from it. There is no need to keep a browser tab up for this: the
browser is needed once, to **log in**, and after that cookies and one request every
half minute suffice.

The price of the difference is decisive, and it is measured:

| What we keep | Per one session | A thousand sessions |
|--------------|----------------|---------------|
| a Chromium tab | ~143 MB | 143 GB — impossible |
| our own `httpx.AsyncClient` per session | ~707 KB | 690 MB — expensive and pointless |
| **a shared client, cookies per request** | **~4.7 KB** | **4.5 MB** |

⚠ **Hence the module's main rule: the client is shared, cookies are passed with every
request.** A client per session seems natural — each has its own cookies — but each
carries its own connection pool: a thousand clients are a thousand pools and a thousand
TLS handshakes per round. A shared client reuses connections to the same host, and only
a cookie dictionary remains of the session.

⚠ **The ceiling here is not ours but the foreign site's.** A thousand sessions cost a
pittance of memory, but once a minute that is 17 requests a second from one address,
and the site is entitled to treat this as an attack. The frequency and
`HTTP_HEARTBEAT_PARALLEL` are tuned for the site, not for us.

## What the setting describes

The module knows no single site — where to go is told by the setting. The format:

    {
      "base": "https://site.example",
      "headers": {"Referer": "https://site.example/lk"},
      "beat":   {"path": "/services/beat", "body": "mode=online"},
      "alive":  [{"path": "/services/state", "body": "mode=update", "auth_field": "auth"}],
      "unread": {"path": "/api/stats", "method": "GET", "field": "unreadMail"}
    }

`beat` — that very "I am here". `alive` — by what you can tell the login is still
alive: the site answers `200` to a guest too, so a tell is needed (`http_heartbeat_step.py`
parses them). `unread` — an optional counter, if the site hands it out along the way.

`alive` may be a list: on one site different cabinets answer with different modules and
in different formats. If any check fits — the login is alive.

On sites where "I am here" is read from the address rather than cookies
(`/connection?user=...`), a step carries `{markers}` and may call its own host with the
`base` key — parsing the markers and the price of an unextinguished one are described in
`http_heartbeat_step.py`. The marker values come as the parameter `values` (one session)
or `values_map` (`{session key: values}`) — the module does not interpret them, it only
substitutes.

## What the module does not do

It does not log in or out: logging in is the browser's and the scenarios' business, and
those are each project's own. Ready cookies arrive here, and where they came from is not
its concern. It does not go to the base, knows no schedules and no accounts: it is about
the request and the answer.
"""

import asyncio
import time

import httpx

from clacoto_tools.logging_.logging_ import logger_info
from clacoto_tools.http_.http_heartbeat_step import (http_heartbeat_step_call,
                                       http_heartbeat_step_json,
                                       http_heartbeat_step_ok)

# A browser `User-Agent`: a site hands out its endpoints to whoever looks like its page.
HTTP_HEARTBEAT_UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                '(KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36')

# The answer comes in 0.4–2 seconds; waiting longer than ten is pointless — the round
# will repeat.
HTTP_HEARTBEAT_TIMEOUT = 10.0

# A site's error goes upward as a line, not a stack: people read it with their eyes.
HTTP_HEARTBEAT_ERROR_MAX = 500

# How many requests go at once. ⚠ The limit is about the **foreign** site, not about
# us: it tolerates an even flow, a volley of a thousand — no.
HTTP_HEARTBEAT_PARALLEL = 20


def http_heartbeat_ready(config: dict) -> bool:
    """Whether this site has a heartbeat configured.

    Search: is a heartbeat configured for the site, does this site have a beat, heartbeat config present

    Without a setting it is fairer to stay silent than to show "not online": these are
    different things, and the second would lie about a site we simply have not yet told
    where to go.
    """
    data = config or {}

    return bool(data.get('base') and (data.get('beat') or data.get('alive')))


def http_heartbeat_client(proxy: str = '') -> httpx.AsyncClient:
    """A shared client for all sessions of **one exit**. Closing is the caller's.

    Search: shared http client for one exit, client for heartbeat sessions, reuse the connection for beats

    Args:
        proxy: the proxy address (`http_proxy.py`). Empty — a direct exit, as before.

    ⚠ It is **cookieless**: cookies are each session's own and go out with the request.
    The client is here for connection reuse, not for state.

    ⚠ **A client per exit, not one for everyone.** Where a site counts accounts by the
    external address, each session goes through its own proxy — and a shared client
    would send them all through one. The caller groups sessions by exit and keeps a
    client per group; connection reuse does not suffer — it only ever made sense inside
    one exit anyway.
    """
    return httpx.AsyncClient(
        timeout=HTTP_HEARTBEAT_TIMEOUT, follow_redirects=True,
        proxy=proxy or None,
        headers={'User-Agent': HTTP_HEARTBEAT_UA},
        limits=httpx.Limits(max_connections=HTTP_HEARTBEAT_PARALLEL * 2,
                            max_keepalive_connections=HTTP_HEARTBEAT_PARALLEL))


async def http_heartbeat_send(client: httpx.AsyncClient, cookies: dict,
                         config: dict, values: dict = None) -> bool:
    """One beat — "I am on the site". It checks nothing and reads nothing.

    Search: send one heartbeat beat, tell the site i am here, single beat without checks

    Separate from `http_heartbeat_check` because the price differs: here one request per
    session, there up to three. A thousand sessions every half minute — 33 requests a
    second versus a hundred.

    Args:
        values: what the caller uses to tell sessions apart in the address (the step's
            `{markers}`).

    Returns:
        bool: whether the request went. `False` — either there is nothing to send with
        (no setting or no cookies), or the site did not answer; figuring out the reason
        is not the beat's lot, `http_heartbeat_check` is for that.
    """
    step = (config or {}).get('beat')
    if not step or not cookies:
        return False

    try:
        await http_heartbeat_step_call(client, config, step, cookies, values)
    except Exception as e:
        logger_info(f'[http_heartbeat] the beat did not go through: {e}')

        return False

    return True


async def http_heartbeat_send_many(client: httpx.AsyncClient, sessions: dict,
                                   config: dict, values_map: dict = None) -> dict:
    """A beat over many sessions at once: `{key: cookie}` → `{key: whether it got through}`.

    Search: beat many sessions at once, batch heartbeats by cookie, which sessions got through

    ⚠ **With one client and watching out for the site.** The module was written for
    this: a thousand sessions pass through one connection pool, but not in one volley —
    `HTTP_HEARTBEAT_PARALLEL` keeps the flow even. A volley of a thousand requests the
    site will read as an attack, an even seventeen a second — as ordinary traffic.

    ⚠ **A failed beat does not drop the rest.** Each session has its own answer, and one
    rotted one must not deprive the site of all the others; that is why an exception
    here turns into `False` instead of flying upward.

    The key is anything the caller uses to tell its sessions apart: the module does not
    interpret it and returns it as is.

    Args:
        values_map: `{the same key: address marker values}`; no keys — there is nothing
            to extinguish the markers with, and the step will refuse in words, not with
            a broken address.
    """
    limit = asyncio.Semaphore(HTTP_HEARTBEAT_PARALLEL)

    async def one(key, cookies):
        async with limit:
            try:
                return key, await http_heartbeat_send(
                    client, cookies, config, (values_map or {}).get(key))
            except Exception as e:
                logger_info(f'[http_heartbeat] session {key}: {e}')

                return key, False

    done = await asyncio.gather(*(one(key, cookies)
                                  for key, cookies in (sessions or {}).items()))

    return dict(done)


async def http_heartbeat_check(client: httpx.AsyncClient, cookies: dict,
                          config: dict, values: dict = None) -> dict:
    """A full check: mark in, make sure the login is alive, take the counter.

    Search: full heartbeat check login alive counter, log in and beat and read the counter, one clean heartbeat cycle

    Args:
        values: what the caller uses to tell sessions apart in the address (the steps'
            `{markers}`).

    Returns:
        dict: `status` — `online` | `offline` | `error`; `unread` — unread messages
        (`-1` — we did not ask, and that is not the same as zero); `error` — the reason
        on `error`; `ms` — how long the visit took.

    ⚠ `offline` and `error` are different outcomes. The first means "the site did not
    accept us, a re-login is needed", the second — "we could not reach the site". Merging
    them into one, we would be running a browser login because of someone else's network
    outage.
    """
    if not cookies:
        return _result('offline', error='not logged in: no cookies')

    started = time.monotonic()
    try:
        # The beat first: it is exactly "I am on the site". Its answer is usually
        # empty, so we only look at the request having happened.
        if (config or {}).get('beat'):
            await http_heartbeat_step_call(client, config, config['beat'], cookies,
                                           values)

        if not await _alive(client, config, cookies, values):
            return _result('offline', ms=_ms(started),
                           error='the site did not accept the login: re-login needed')

        unread = await _unread(client, config, cookies, values)
    except Exception as e:
        return _result('error', ms=_ms(started), error=f'{type(e).__name__}: {e}')

    return _result('online', unread=unread, ms=_ms(started))


def http_heartbeat_cookies(storage_state, base: str) -> dict:
    """The needed host's cookies from the browser's `storage_state` — "name → value".

    Search: cookies for the host from storage state, cookie name to value of a saved session, take the session cookie for beating

    ⚠ Selecting by domain is mandatory. The state also holds foreign cookies
    (analytics, CDN), and leaving for the site in a lump gives away a client that
    "knows too much": a real page has none of those names in the request.
    """
    host = str(base or '').split('//')[-1].split('/')[0].lower()
    if not host:
        return {}

    # The second-level domain: a site puts its cookie sometimes on `site.com`, sometimes
    # on `www.site.com`.
    root = '.'.join(host.split('.')[-2:])

    found = {}
    for cookie in (storage_state or {}).get('cookies') or []:
        domain = str(cookie.get('domain') or '').lstrip('.').lower()
        if domain and root not in domain:
            continue

        found[str(cookie.get('name'))] = str(cookie.get('value'))

    return found


# ── Private ──────────────────────────────────────────────────────────────────

async def _alive(client: httpx.AsyncClient, config: dict, cookies: dict,
                 values: dict = None) -> bool:
    """Whether the login is alive. No check — we trust the beat and count it alive.

    There may be several checks: on one site different cabinets answer with different
    modules. If any fit — the login is alive; a refusal on the others means nothing,
    and we walk to the end of the list exactly for that.
    """
    steps = (config or {}).get('alive')
    if not steps:
        return True

    for step in steps if isinstance(steps, list) else [steps]:
        if http_heartbeat_step_ok(step, await http_heartbeat_step_call(client, config,
                                                             step, cookies, values)):
            return True

    return False


async def _unread(client: httpx.AsyncClient, config: dict, cookies: dict,
                  values: dict = None) -> int:
    """The unread counter. Not configured — `-1`: "we did not ask" ≠ "zero"."""
    step = (config or {}).get('unread')
    if not step:
        return -1

    response = await http_heartbeat_step_call(client, config, step, cookies, values)
    value = http_heartbeat_step_json(response).get(str(step.get('field') or 'unread'))

    return int(value) if str(value).isdigit() else -1


def _result(status: str, unread: int = -1, error: str = '', ms: int = 0) -> dict:
    """One answer form for all outcomes: the caller has one parser."""
    return {'status': status, 'unread': int(unread),
            'error': str(error)[:HTTP_HEARTBEAT_ERROR_MAX], 'ms': int(ms)}


def _ms(started: float) -> int:
    """How much passed, in milliseconds."""
    return int((time.monotonic() - started) * 1000)
