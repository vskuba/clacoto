"""Browser pool: one Chromium per process, a session is a separate BrowserContext.

Search: browser pool one chromium per process, session is a separate context, manage pooled browser sessions
Documentation: browser_control

Why a context and not a separate browser per session: a context isolates cookies,
localStorage and cache completely — sessions don't see each other, — yet costs
single megabytes, while a Chromium process costs ~150 MB. Memory is eaten by open
pages, so it is their number that must be limited.

State is module-level, not in a class: Chromium is one per process, and the container
is exactly this pool. The registry lives in memory — the container fell, so the sessions
are gone too, and a DB row would lie until the first cleanup.

⚠ **A session record is a shared notebook.** Besides the page and the context, neighbours
keep their state in it: the action recorder (`record`), the inspector (`inspect_*`), the
DOM watcher (`watch`), the console journal (`console`). That way the state dies with the
session by itself and doesn't spawn a second registry that would need synchronizing.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from urllib.parse import unquote

# playwright is imported inside `browser_pool_start`: the library costs ~20 MB RSS, and
# this module is imported by the whole browser family — a top-level import would load it
# into every process that merely touches the pool (including every pytest worker at
# collection). The type names below live in annotations only (strings, via __future__).

from clacoto_tools.config_.config_ import config_get
from clacoto_tools.http_.http_proxy import http_proxy_hide
from clacoto_tools.logging_.logging_ import logger_info

# A cap on the number of live pages. The limit is not Chromium's — it survives more, —
# but the container's memory limit. Measurement over 10 sessions: the browser itself ~200 MB,
# an empty session +14 MB, an encyclopedia article +83 MB. So 4 GB is ~45 pages of that
# weight, and a chat page (an SPA lives longer and grows) costs twice as much. 25 —
# half of the computed maximum: headroom for long-lived pages to grow into.
# Changed by env var; take measurements via `GET /browser/session`, it has memory there.
BROWSER_POOL_SESSION_LIMIT = int(config_get('BROWSER_SESSION_LIMIT', '25'))

# How long a session may live untouched, after which the pool closes it itself.
# 0 — never close.
#
# ⚠⚠ The rule against tabs that outlived the runs. A scenario with `keep_session`
# leaves its tab open behind — and while it is open, the site counts the profile
# as "online". Live: one run's tab kept a profile online for six hours after the job,
# when the run itself had long succeeded and had nothing to do with it.
#
# ⚠ A session you need is not threatened by the rule: any touch — a navigation, a run
# step, a live window, any request via `browser_pool_session_get` —
# refreshes `used_at`. Only what nobody has touched for a long time closes;
# sessions with a live listener (recording, watching) are out of reach, see `_pool_busy`.
BROWSER_POOL_IDLE_SEC = int(config_get('BROWSER_SESSION_IDLE_MIN', '60')) * 60

# How often to sweep for idle ones. A minute — not hours, not seconds: the overdue
# must not grow to days, but there's no reason to spin faster than a minute
# for a number that is rounded to minutes anyway.
BROWSER_POOL_SWEEP_SEC = 60

# Sacrifice threshold on overflow: a session touched less than a minute ago
# is not evicted — someone is working with it right now.
BROWSER_POOL_EVICT_GRACE_SEC = 60

BROWSER_POOL_VIEWPORT_WIDTH = 1280
BROWSER_POOL_VIEWPORT_HEIGHT = 800
BROWSER_POOL_GOTO_TIMEOUT_MS = 30000

# `--disable-dev-shm-usage` is deliberately absent here: it moves Chromium off /dev/shm
# onto disk and slows rendering. The same disease (the default 64 MB of shm, on which
# a heavy page kills the tab) is cured by the container's `shm_size` — correctly.
BROWSER_POOL_LAUNCH_ARGS = [
    '--no-sandbox',  # the container is isolated by itself, and user namespaces inside it are unavailable
    '--disable-gpu',
    # ⚠⚠ Without this Chromium declares itself a bot BY ITSELF: `navigator.webdriver`
    # equals `true`, and there is nothing left to check — neither fingerprint nor proxy will
    # help anymore. The cost is known and described in `x11_fingerprint_eval`: "a dumb captcha
    # refusal with no error". Measurement on a live install: thirty orders went through,
    # the thirty-first got a captcha.
    #
    # ⚠ This is a LAUNCH flag, not a context one: it applies to the whole browser, and for it
    # to take effect the container must be restarted, not just a session opened.
    '--disable-blink-features=AutomationControlled',
]

# What is added to launch args when the browser is up WITH A WINDOW
# (`BROWSER_POOL_HEADLESS=0`) — for finishing a scenario by eye by hand: captcha,
# a live window a person can reach themselves.
#
# ⚠ `--window-size` is fitted to the context viewport (the constants above): a window smaller
# than the viewport crops the frame, larger — draws a dead strip.
BROWSER_POOL_HEADFUL_ARGS = [
    f'--window-size={BROWSER_POOL_VIEWPORT_WIDTH},{BROWSER_POOL_VIEWPORT_HEIGHT}',
    '--use-fake-device-for-media-stream',
    '--use-fake-ui-for-media-stream',
]

# Values of `BROWSER_POOL_HEADLESS` that mean "with a window". Everything else — including
# garbage and unset — is headless: backward compatibility matters more than guessing, nobody
# ever silently raised a window.
BROWSER_POOL_HEADLESS_OFF = ('0', 'false', 'no', 'off')

# Fingerprint headers that MUST NOT be hung on the context.
#
# ⚠⚠ They are meaningful for navigation only, while `extra_http_headers` goes out with
# EVERY request — with styles, scripts, images, XHR. A page after
# this opens without styles and without its own JS: markup is in place, elements
# are found, clicks go through — and do nothing. Analysis and measurement —
# `_pool_headers`.
#
# ⚠ Names are lowercase: headers are case-insensitive, and in a capture they come
# as `Sec-Fetch-Dest` sometimes, `sec-fetch-dest` other times.
BROWSER_POOL_HEADERS_SKIP = frozenset({
    # ⚠⚠ Chromium considers these four its own: it doesn't send a subrequest with a manually
    # set `Sec-Fetch-*` at all — `net::ERR_INVALID_ARGUMENT`
    # even before going out to the network. These are exactly what kill styles and scripts.
    'sec-fetch-dest', 'sec-fetch-mode', 'sec-fetch-site', 'sec-fetch-user',
    # ⚠ These two don't break the request but lie about it: `Accept: text/html` on
    # a stylesheet and `Upgrade-Insecure-Requests` on an XHR happen in no
    # real browser, so they work against the disguise, not for it.
    'accept',
    'upgrade-insecure-requests',
    # ⚠ `User-Agent` goes here too: it is set by the context's own argument
    # (`user_agent`), and a second copy in the headers would argue with it.
    'user-agent',
})

# What the page sees about itself before its very first line.
#
# ⚠⚠ Installed ONLY together with `user_agent` — see `_pool_mask`. Without it
# there is nothing to align to, and an invented `platform` under an honest UA creates the very
# contradiction whose removal the whole thing was about.
#
# ⚠ Three edits, not twenty. `window.chrome` and a non-empty `navigator.plugins`
# exist in any real Chrome, and `platform` must answer its own UA —
# "Macintosh" in the string while the property says `Linux x86_64` happens to nobody.
# Beyond that starts a race (canvas, WebGL, fonts) that is not won
# by spoofing properties: that is process level, and the Chromium process is one for all sessions.
BROWSER_POOL_MASK_JS = """(() => {
  const plat = %(platform)s;
  if (plat) Object.defineProperty(navigator, 'platform', {get: () => plat});
  if (!window.chrome) window.chrome = {runtime: {}};
  if (!navigator.plugins || !navigator.plugins.length) {
    const made = [1, 2, 3, 4, 5].map(n => ({name: 'Plugin ' + n}));
    Object.defineProperty(navigator, 'plugins', {get: () => made});
  }
})()"""

_playwright: Playwright | None = None
_browser: Browser | None = None
_sessions: dict[str, dict] = {}
_lock = asyncio.Lock()
_sweeper: asyncio.Task | None = None


async def browser_pool_start():
    """Starts Chromium and the idle sweep. Called once from the container's lifespan.

    Search: start chromium and the idle sweep, begin the browser pool, launch the pooled browser

    Window mode is set by `BROWSER_POOL_HEADLESS` (see `_pool_headless`): by default
    and on any unset — headless, as it was before this variable; `0` — the browser
    comes up with a 1280x800 window (the container's own X display). The context viewport
    doesn't change then: `BROWSER_POOL_VIEWPORT_*` — the same 1280x800.
    """
    global _playwright, _browser, _sweeper

    if _browser is not None:
        return

    from playwright.async_api import async_playwright   # lazily: the import costs ~20 MB RSS

    headless = _pool_headless()
    args = BROWSER_POOL_LAUNCH_ARGS + ([] if headless else BROWSER_POOL_HEADFUL_ARGS)

    _playwright = await async_playwright().start()
    _browser = await _playwright.chromium.launch(headless=headless, args=args)
    idle = (f', idle timeout {BROWSER_POOL_IDLE_SEC // 60} min' if BROWSER_POOL_IDLE_SEC
            else ', idle closing disabled')
    logger_info(f'[browser] Chromium started: {_browser.version}, '
                f'{"headless" if headless else "windowed"} mode, session limit '
                f'{BROWSER_POOL_SESSION_LIMIT}{idle}')

    if BROWSER_POOL_IDLE_SEC:
        _sweeper = asyncio.create_task(_idle_sweep())


async def browser_pool_stop():
    """Shuts down the sweep, all sessions, and the browser itself.

    Search: shut down sweep sessions and browser, stop the browser pool, tear down the pooled browser
    """
    global _playwright, _browser, _sweeper

    if _sweeper is not None:
        _sweeper.cancel()
        _sweeper = None

    for session_id in list(_sessions):
        await browser_pool_session_close(session_id)

    if _browser is not None:
        await _browser.close()
        _browser = None
    if _playwright is not None:
        await _playwright.stop()
        _playwright = None

    logger_info('[browser] Chromium stopped')


async def browser_pool_session_open(name: str = '', url: str = '', storage_state: dict | None = None,
                                    viewport: dict | None = None, site_id: int = 0,
                                    locale: str = '', timezone_id: str = '',
                                    proxy: str = '', user_agent: str = '',
                                    extra_headers: dict | None = None) -> dict:
    """Spawns a session: its own context, one page in it.

    Search: spawn a session with its own context, open a pooled session, create a browser context session

    `storage_state` — cookies and localStorage saved from a past session: with it
    the page opens already authorized, without walking the login form again.

    `locale` and `timezone_id` are not decoration: the UI language decides which markup
    the site serves, and with it whether the scenario's selectors match and whether the
    text is found by `assert_text`. Empty — as the image is configured.

    `site_id` — the caller's label: how it marks this session for itself (for us — a site
    bookmark in its database). The pool doesn't check it and knows nothing about it; it doesn't
    go to the database and must not — the session lives in memory and dies with the process.

    `proxy` — the way out for **this** session: `socks5://user:pass@host:1080`.

    `user_agent` and `extra_headers` — who this session pretends to be. ⚠⚠ Take them
    **together**: a `User-Agent` string without matching `Sec-CH-UA` and
    `Accept-Language` looks worse than an honest default — the site watches the set,
    not the string (`useragent_.py`). Empty — as in the image.

    ⚠⚠ The pool **drops** the navigational half of the set (`Accept`,
    `Sec-Fetch-*`, `Upgrade-Insecure-Requests`, `User-Agent` — it is set by its own
    argument): context headers go out with EVERY request of the page, and a subrequest
    with a manual `Sec-Fetch-*` Chromium doesn't send at all — the page
    arrives without styles and without its own JS. Analysis and measurement — `_pool_headers`.
    Nothing is lost: on the requests themselves `Sec-Fetch-*` is set by Chromium, and set correctly.

    ⚠ **Proxy on the context, not on the browser.** Chromium here is one per process, and
    had we set the exit at launch — all sessions would go through it at once. Consumer
    sites need the opposite: accounts are counted by external address, and each
    profile must have its own. That is exactly what a context gives without a second browser.

    ⚠ **The password arrives here in the clear** — otherwise you can't pass through the proxy. It does not
    land in the journal: the session line writes the address without it.
    """
    if _browser is None:
        raise RuntimeError('browser is not running')

    evicted: tuple[str, dict] | None = None

    async with _lock:
        if len(_sessions) >= BROWSER_POOL_SESSION_LIMIT:
            # ⚠ The limit is a memory limit, not a refusal to work. Before
            # refusing, we free the session that sat untouched the longest:
            # tabs that outlived the runs accumulate silently, and a refusal
            # dooms every booking at once, not one. The refusal itself stays
            # honest then: if there is nothing to evict — everything is busy.
            evicted = _pool_stale_session()
            if evicted is None:
                raise RuntimeError(f'session limit reached: {BROWSER_POOL_SESSION_LIMIT}')
            _sessions.pop(evicted[0], None)

        session_id = uuid.uuid4().hex[:12]
        options = {
            'viewport': viewport or {'width': BROWSER_POOL_VIEWPORT_WIDTH,
                                     'height': BROWSER_POOL_VIEWPORT_HEIGHT},
            'storage_state': storage_state,
            # Downloading is enabled explicitly, though Playwright defaults to it:
            # `browser_file` relies on it, and a silent default change in
            # the library would break the `download` step without a single error in code.
            'accept_downloads': True,
        }
        if locale:
            options['locale'] = locale
        if timezone_id:
            options['timezone_id'] = timezone_id
        if proxy:
            options['proxy'] = _proxy_options(proxy)
        if user_agent:
            options['user_agent'] = user_agent
        headers = _pool_headers(extra_headers)
        if headers:
            # ⚠ Headers on the context, not on the request: in-site navigations and
            # the page's subrequests must carry them too, otherwise the first
            # XHR leaves with the image's default and gives the disguise away.
            options['extra_http_headers'] = headers

        context = await _browser.new_context(**options)

        # ⚠⚠ The mask is hung on the CONTEXT and before the first page: the script
        # must run before any site code, or the site gets to ask
        # `navigator.platform` before the substitution. `add_init_script`
        # runs on every navigation, including navigations within the site.
        mask = _pool_mask(user_agent)
        if mask:
            await context.add_init_script(mask)

        page = await context.new_page()

        _sessions[session_id] = {
            'session_id': session_id,
            'name': name or session_id,
            'site_id': int(site_id or 0),
            'context': context,
            'page': page,
            'created_at': time.time(),
            'used_at': time.time(),
        }

    # The exit goes into the journal line, but **without the password**: `http_proxy_hide` keeps
    # the scheme, login and host — by them you can see whether the session opened through the right proxy.
    through = f', exit {http_proxy_hide(proxy)}' if proxy else ''
    logger_info(f'[browser] session opened: {session_id} ({name or "unnamed"})'
                f'{through}, total {len(_sessions)}')

    if evicted is not None:
        # ⚠ We kill the victim only after opening: we freed the registry under the lock,
        # but closing a context is slow, and holding the lock for it would mean
        # pausing the whole opening queue because of someone else's tab.
        victim_id, victim = evicted
        logger_info(f'[browser] session {victim_id} evicted for space: "{victim["name"]}", '
                    f'untouched for {(time.time() - victim["used_at"]) / 60:.0f} min')
        await _pool_close_context(victim, victim_id)

    if url:
        try:
            await browser_pool_session_goto(session_id, url)
        except Exception as e:
            # ⚠ **We clean up the session behind ourselves.** A typo in the address and an unavailable host are
            # common, and the caller does not hold its id yet: it has nothing to kill it
            # with, and every such attempt would eat a slot in the pool until
            # the container restarts. Live, that is exactly what happened: a 500 in response and an unclosed
            # tab on `chrome-error://chromewebdata/`.
            #
            # ConnectionError, not the original Playwright exception: "page did not open" is a failure
            # of someone else's host, and the API answers it with 502, just as
            # on a standalone navigation.
            await browser_pool_session_close(session_id)
            raise ConnectionError(f'page did not open: {e}')

    return _session_info(_sessions[session_id])


async def browser_pool_session_close(session_id: str) -> bool:
    """Closes a session. Returns False if there was no such session.

    Search: close a session returning false if absent, close a pooled session, end a browser context
    """
    async with _lock:
        entry = _sessions.pop(session_id, None)

    if entry is None:
        return False

    # Closing the context closes its pages too; crashing on an already-dead
    # context (the browser dropped the tab) is pointless — the registry entry is already removed.
    await _pool_close_context(entry, session_id)

    logger_info(f'[browser] session closed: {session_id}, {len(_sessions)} left')
    return True


def browser_pool_session_get(session_id: str) -> dict | None:
    """The session's internal record (with page and context) or None.

    Search: session internal record with page and context, get the session record, look up a pooled session

    ⚠ The mere fact of asking for the record counts as a touch: it refreshes
    `used_at`. Clicks and reads don't go through `goto`, and without a mark here
    a session being worked through the API right now would look idle —
    the timed sweep would cut it mid-flight.
    """
    entry = _sessions.get(session_id)
    if entry is not None:
        entry['used_at'] = time.time()

    return entry


def browser_pool_session_list() -> list[dict]:
    """The session list for the API — without Playwright objects.

    Search: session list for the api without playwright objects, list pooled sessions, sessions for the api
    """
    return [_session_info(entry) for entry in _sessions.values()]


async def browser_pool_session_goto(session_id: str, url: str, wait_until: str = 'domcontentloaded',
                                    timeout_ms: int = BROWSER_POOL_GOTO_TIMEOUT_MS) -> dict:
    """Navigates the session's page to a URL.

    Search: navigate the session page to a url, goto in a pooled session, open a url in the session
    """
    entry = _sessions.get(session_id)
    if entry is None:
        raise KeyError(session_id)

    page = entry['page']
    if page.is_closed():
        raise RuntimeError('session page is closed')

    await page.goto(url, wait_until=wait_until, timeout=timeout_ms)
    entry['used_at'] = time.time()

    return {**_session_info(entry), 'title': await page.title()}


async def browser_pool_storage_state(session_id: str) -> dict:
    """Cookies and localStorage of the session — to open the next one already authorized.

    Search: cookies and localstorage of the session, export pooled session auth, session storage state
    """
    entry = _sessions.get(session_id)
    if entry is None:
        raise KeyError(session_id)

    return await entry['context'].storage_state()


def browser_pool_pages(entry: dict) -> list:
    """The session's live pages: the first is the session itself, then popped-up children.

    Search: session live pages including popped up children, pages of a session, list session pages

    A separate function because everyone who puts listeners on every page of
    a session asks for it (recorder, inspector, DOM watcher, console journal), and
    each party's copy of this traversal would drift from the others at the first edit.
    """
    try:
        return browser_pool_context_pages(entry['context'])
    except Exception:
        return []


def browser_pool_context_pages(context) -> list:
    """The same, but from the context itself — for those who don't have the session's record
    at hand (the live window works with a context, not with the registry).

    Search: pages from the context itself, context pages without the session record, pages of a context

    A closed context gives an empty list, not an exception: there may have been no
    pages left by the time a listener got to them.
    """
    try:
        return [page for page in context.pages if not page.is_closed()]
    except Exception:
        return []


def browser_pool_stat() -> dict:
    """Pool summary: whether the browser is running and how many of the limited sessions are taken.

    Search: pool summary running and sessions taken, browser pool status, how many sessions are in use
    """
    return {
        'running': _browser is not None,
        'version': _browser.version if _browser is not None else '',
        'sessions': len(_sessions),
        'session_limit': BROWSER_POOL_SESSION_LIMIT,
    }


def _session_info(entry: dict) -> dict:
    """The session record in a JSON-ready form.

    `page.url` is a property, not a round trip to the browser: the session list must not hang
    on a page busy with its JavaScript. For the same reason there is no
    `title()` here — it goes to the browser and waits for the answer.
    """
    page = entry['page']
    now = time.time()

    return {
        'session_id': entry['session_id'],
        'name': entry['name'],
        'site_id': entry.get('site_id', 0),
        'url': page.url,
        'alive': not page.is_closed(),
        'uptime_sec': round(now - entry['created_at']),
        # Calendar time of opening, besides `uptime_sec`. Not a duplicate: "alive
        # for 17 hours" answers "was it a while ago", while "opened at 06:27" answers
        # "when", and by it the tab is matched against what was being done then.
        'opened_at': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(entry['created_at'])),
        'idle_sec': round(now - entry['used_at']),
        # Neighbours keep their state in this same record (see the module docstring).
        # Here — only the facts "recording in progress", "watcher attached", for the buttons
        # in the list: the accumulated data itself is asked from the owning handles.
        'recording': entry.get('record') is not None,
        'watching': entry.get('watch') is not None,
    }


async def _idle_sweep():
    """Closes sessions nobody touched for longer than the timeout.

    Lives next to the pool since `browser_pool_start` and walks minute by
    minute. Spinning up such a loop in each calling project means spawning a
    loop per project, and the hole of outlived tabs is the same for everyone.
    """
    while True:
        await asyncio.sleep(BROWSER_POOL_SWEEP_SEC)

        now = time.time()
        stale = [(session_id, entry) for session_id, entry in _sessions.items()
                 if now - entry['used_at'] > BROWSER_POOL_IDLE_SEC
                 and not _pool_busy(entry)]

        for session_id, entry in stale:
            logger_info(f'[browser] session {session_id} closed on idle timeout: '
                        f'"{entry["name"]}", {round((now - entry["used_at"]) / 60)} min '
                        'untouched')
            await browser_pool_session_close(session_id)


def _pool_busy(entry: dict) -> bool:
    """Whether the session carries live listener state — that does not close.

    Recording, DOM watching, the console journal and network capture accumulate
    between visits (`net_watch` in one, `net_dump` in another) and live in the session
    record on purpose, even when nobody touches the session. Silently removing them means
    cutting someone's work short; such sessions live until closed by hand.
    """
    net = (entry.get('scenario_watch') or {}).get('net') or {}

    return (entry.get('record') is not None or entry.get('watch') is not None
            or entry.get('console') is not None or net.get('handler') is not None)


def _pool_stale_session() -> tuple[str, dict] | None:
    """The session sitting untouched the longest — the sacrifice on overflow.

    None — there is no sacrifice: everything is busy with work or listeners, and then
    the overflow answers with an honest refusal.
    """
    now = time.time()
    idle = [(session_id, entry) for session_id, entry in _sessions.items()
            if not _pool_busy(entry)
            and now - entry['used_at'] >= BROWSER_POOL_EVICT_GRACE_SEC]

    if not idle:
        return None

    return min(idle, key=lambda pair: pair[1]['used_at'])


async def _pool_close_context(entry: dict, session_id: str = '') -> None:
    """Kills the record's context; a closed context closes its pages too.

    An exception is a line in the journal, not something raised: we kill what the
    registry no longer holds, and there is nothing to crash with here.
    """
    try:
        await entry['context'].close()
    except Exception as e:
        logger_info(f'[browser] session {session_id} closed with error: {e}')


def _pool_headers(extra_headers: dict | None) -> dict:
    """Fingerprint headers fit for ALL requests; unfit ones are dropped.

    ⚠⚠ The costliest mistake of this module, and it cost a day. A fingerprint
    is captured from a NAVIGATION, and in it lie headers that are meaningful
    only for navigation: `Accept: text/html,…`, `Sec-Fetch-Dest: document`, `Sec-Fetch-Mode:
    navigate`, `Upgrade-Insecure-Requests`. Playwright hangs
    `extra_http_headers` on EVERY request of the context — so on styles, and on
    scripts, and on XHR.

    How it looks: the page opens, but without styles and without its own JS.
    Markup is in place, elements are found, clicks go through — and do
    nothing, because handlers never bound. Measurement on a live store:

        with these headers   4 requests (just images), cart empty
        without them         18 requests, POST checkout/cart/add 200

    ⚠⚠ What breaks it is **`Sec-Fetch-*`, and not on the server side**: Chromium considers
    them its own and does not send a subrequest with manual ones at all. Measurement on a
    local server, one header per run (a page with a style and a script):

        `Sec-Fetch-Dest` only       one page arrived, style and
        `Sec-Fetch-Mode` only       script — `net::ERR_INVALID_ARGUMENT`
        `Accept: text/html` only    everything arrived
        `Upgrade-Insecure-Requests` only  everything arrived

    That is, there is no request in the network — and none in the server journal either. No error, no
    empty response: the scenario honestly failed on a form step, and the mobile
    markup looked guilty.

    ⚠ `Accept` and `Upgrade-Insecure-Requests` don't break the request but are dropped
    along with them: `Accept: text/html` on a stylesheet and `document` on an image happen
    in no real browser — that is not the caller's choice, but a leaked
    capture detail working against the disguise.

    ⚠ Nothing is lost: on the navigation itself `Sec-Fetch-*` is set by Chromium itself, and
    set correctly — `document`/`navigate` on a page, `style`/`no-cors` on
    a style. Meanwhile `Accept-Language` and `Sec-CH-UA*` are meaningful everywhere
    and stay — they hold all the point of the disguise.
    """
    return {str(k): str(v) for k, v in (extra_headers or {}).items()
            if str(k).lower() not in BROWSER_POOL_HEADERS_SKIP}


def _pool_mask(user_agent: str) -> str:
    """A script fitting browser properties to the claimed UA; empty — not needed.

    Args:
        user_agent: who the session claimed to be. Empty — no masking.

    Returns:
        Ready JS for `add_init_script`; empty string — nothing to align to.

    ⚠⚠ An empty UA gives an empty script, and that is the main rule here. A session without
    a disguise presents itself honestly: Chromium on Linux, `navigator.platform`
    matches it, and there is no contradiction. Append "Win32" to it — a contradiction
    appears where there was none, and the masking works against itself.

    ⚠ `platform` is derived from the UA, not passed as a separate argument: two
    independent sources of one fact drift apart — it is a matter of time, and
    the cost of drift here is exactly the one we are curing.
    """
    if not user_agent:
        return ''

    low = user_agent.lower()
    if 'android' in low:
        platform = 'Linux armv8l'
    elif 'iphone' in low or 'ipad' in low:
        platform = 'iPhone'
    elif 'windows' in low:
        platform = 'Win32'
    elif 'macintosh' in low or 'mac os x' in low:
        platform = 'MacIntel'
    else:
        # ⚠ An unrecognized UA is no reason to invent: `platform` stays native,
        # while `window.chrome` and plugins get fixed up. An invented platform under
        # an unfamiliar string is more likely to create a contradiction than remove one.
        platform = ''

    return BROWSER_POOL_MASK_JS % {'platform': json.dumps(platform)}


def _proxy_options(url: str) -> dict:
    """An exit address → what Playwright expects: `{server, username, password}`.

    ⚠ **Login and password as separate fields, not inside the address.** Playwright
    passes `server` to Chromium as is, and Chromium ignores credentials in the proxy
    URL: the exit would silently turn out unauthorized, and the provider would answer
    407 to every page request.

    ⚠ **SOCKS5 with a password is entirely beyond Chromium** — its longtime limitation,
    not ours. Such an exit suits our HTTP layer (httpx can), but not the browser,
    so the case is named in the journal in words: otherwise it looks like "the site
    doesn't open", and the cause would be searched in the scenario.
    """
    raw = str(url or '')
    scheme, rest = raw.split('://', 1) if '://' in raw else ('http', raw)

    username = password = ''
    if '@' in rest:
        auth, rest = rest.rsplit('@', 1)
        username, _, password = auth.partition(':')
        username, password = unquote(username), unquote(password)

    if username and scheme.startswith('socks'):
        logger_info(f'[browser] ⚠ {scheme} with a login: Chromium does not do SOCKS auth — '
                    f'the session will go around the exit or take a provider refusal')

    options = {'server': f'{scheme}://{rest}'}
    if username:
        options['username'] = username
    if password:
        options['password'] = password

    return options


def _pool_headless() -> bool:
    """Whether to run Chromium without a window — via `BROWSER_POOL_HEADLESS` (default '1').

    Read at every `browser_pool_start`, not at module level: the variable
    arrives from the container's environment, which isn't assembled by import time.

    ⚠ A value "not in the off list" keeps headless. Windowed mode
    requires an X display, which a stock image doesn't have — nobody should silently
    raise a browser on a nonexistent screen after a typo in the setting.
    """
    return str(config_get('BROWSER_POOL_HEADLESS', '1')).strip().lower() \
        not in BROWSER_POOL_HEADLESS_OFF
