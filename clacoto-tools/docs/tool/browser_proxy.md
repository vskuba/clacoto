# browser_proxy — check an exit and keep the session that proved it

> A free proxy dies faster than a run lasts. `browser_proxy` checks whether the browser really opens the target through an exit and, with `keep=True`, returns the live session that did it.

Search: check a proxy with the real browser, pick a working exit for a browser session, keep a proxy session alive, browser proxy fingerprint

## 1. Purpose

`browser_proxy` answers “will this browser open this page through this exit”. `browser_proxy_reach` checks one exit; `browser_proxy_pick` walks a list and returns the first one that worked, with the session id when `keep=True`.

Use it before a scenario that must run through a proxy. An HTTP-only check is cheaper, but it does not prove that the browser can render the page through that exit.

## 2. Commands

```python
from clacoto_tools.browser.browser_proxy import browser_proxy_reach, browser_proxy_pick
from clacoto_tools.browser.browser_session import browser_session_close

got = await browser_proxy_pick(candidates, 'https://shop.example/product/', keep=True, agent={
    'user_agent': profile['user_agent'],
    'extra_headers': profile['headers'],
    'viewport': {'width': 430, 'height': 932},
    'locale': 'en-US',
    'timezone_id': 'Europe/Kyiv',
})
try:
    session_id = got['session_id']
    # run the scenario in this session
finally:
    await browser_session_close(session_id)
```

`keep=True` leaves the proven session open; `limit` bounds how many candidates are checked at once (batches of four by default); `agent` is the fingerprint installed on the new context.

## 3. How it works

`browser_proxy_reach` opens a session with the proxy, navigates to the target and reports `ok`, `ms`, `error` and, with `keep=True`, the `session_id`. It waits for `domcontentloaded`, not `load`, and gives the page 20 s: a live exit opens a product page in 4–5 s, and anything slower turned out dead anyway. An empty `proxy` is a legitimate call — the same code answers “does this open at all”. `browser_proxy_pick` runs that check over the candidate list in batches of four, and a batch goes to its end even when the first row already succeeded: cancelling opened sessions costs more than waiting. The winner is the **first fit address in list order**, not the one that answered faster; the other successes of the batch get their sessions closed. With `keep=True` the session that loaded the page is the one returned; there is no gap between “the exit works” and “the work uses it”. The module lives in `clacoto_tools/browser/browser_proxy.py` and talks to the browser container over `browser_upstream_request`; without a live container every check honestly says it could not reach.

The fingerprint must be passed when the session is created: `user_agent`, `extra_headers`, `viewport`, `locale` and `timezone_id` are context properties and cannot be changed on an open session. The string and the client hints are taken together — `Sec-CH-UA` and `Accept-Language` must be consistent with the user agent; a Safari user agent with Chrome hints is a contradiction. Omitting `agent` is neither a refusal nor a warning: the session goes to work as a bare `HeadlessChrome`, and the page sees `Headless` on the wire.

The HTTP sifting is not inside this module: the caller runs the cheap `http_proxy_reach` over the registry first and hands `browser_proxy_pick` the survivors, because a browser check costs a context and a full page. Second-stage checks run in batches of `BROWSER_PROXY_PARALLEL` (4), because each is a live tab and the container may be shared. An HTTP check is not enough: the browser keeps a CONNECT tunnel and pulls the page with dozens of parallel resources through the same exit; an exit that answers one request can die on twenty. Still, the HTTP check does not lie about what it measures, it only answers a lighter question and goes stale.

The target must be the exact URL of the first scenario step, not the site's main page, and it must include the scheme: `Page.goto` refuses an invalid URL, and the HTTP stage answers `UnsupportedProtocol` — a loop then rejects live addresses while blaming the proxies. Neither `browser_proxy_reach` nor `browser_proxy_pick` throws: a dead row returns the same keys as success with `ok: False` and an `error` string, so one row does not drop the rest. The error text is cut to the first line, because `Page.goto` brings a long call log.

## 4. Known problems

- **A pre-checked proxy can be dead by the time of the run.** On a live registry of two thousand addresses, 209 were elite or anonymous and only one of twenty freshly checked opened a product page; about 40 seconds after picking, the browser said `ERR_TIMED_OUT`. Always pass `keep=True` and use the returned session immediately.
- **An open session is a Chromium tab.** Close it in `finally`; a hundred checks leave a hundred tabs and the browser slows down.
- **Omitting `agent` presents a bare HeadlessChrome.** The page sees `Headless` in the user agent and may turn on a captcha; the fingerprint cannot be added later. On one measured run, 32 orders went out with assembled card fingerprints and a `Headless` user agent, and the platform then turned on the captcha.
- **A mismatched user agent and headers is worse than an honest default.** Take the whole profile from `useragent_headers`.
- **An exit address wants a scheme.** `http://host:port`, `https://host:port`, `socks5://host:port`, with the login inside the address or not. A bare `host:port` is not refused — it is read as plain `http://`, which sends the traffic out through the wrong door quietly; and a SOCKS5 exit with a login is beyond Chromium: the journal names the case, and the session either goes around the exit or takes a 407 from the provider.
- **The target may be blocked by the site, not the proxy.** A 403 from the target does not mean the exit is dead; compare with a direct request.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          bdd54486
browser_proxy b56be665
-->
