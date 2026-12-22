# Exit for the browser: check and not let go

Module: `clacoto_tools/browser/browser_proxy.py`. Answers one question — **will the
browser open this page through this exit**, and, if needed, keeps the open
session for work.

Neighbors on the topic: `tool/http_proxy.md` (cheap HTTP check and anonymity),
`tool/browser_control.md` (container sessions).

## 1. ⚠⚠ A free exit dies faster than a run lasts

Measured on a live registry of two thousand addresses:

| What was measured | Result |
|------------|------|
| addresses with the verdict `elite`/`anonymous` | 209 |
| of twenty freshly checked, opened a product page | **1** |
| time between picking the exit and the first scenario step | ~40 s |
| what the browser said on the picked exit | `ERR_TIMED_OUT` |

A check done in advance has time to go stale by the moment of work. This is not a code
bug — it is a property of free proxies, and it must be fought not with persistence but with
design.

## 2. How it is built: the check does not let the session go

```python
from browser_.browser_proxy import browser_proxy_pick
from browser_.browser_session import browser_session_close

got = await browser_proxy_pick(candidates, product_url, keep=True)
if not got['proxy']:
    raise ValueError('no proxy opened the page')

try:
    ...  # the scenario goes in THE SAME session: got['session_id']
finally:
    await browser_session_close(got['session_id'])
```

⚠⚠ `keep=True` is the main thing here. A session opened by the check **is**
the proof that the exit is alive: between "the address works" and "we work through the address" there
is no gap in which it could have died. Closing it, we know nothing again after
half a minute.

⚠⚠ Took the number — must close. A thrown-away session is a Chromium tab until
the container restarts; after a hundred checks the browser becomes slow, and
the cause will be looked for anywhere but here.

## 3. ⚠⚠ The fingerprint is set HERE — there is no other place

Whoever opened the session also named whom it presents itself as. Later — impossible:
`user_agent`, language, locale and viewport are properties of the **context**, and an open
Playwright session cannot change them.

```python
got = await browser_proxy_pick(candidates, product_url, keep=True, agent={
    'user_agent': row['user_agent'],
    'extra_headers': row['headers'],      # Sec-CH-UA consistent with it
    'viewport': {'width': 430, 'height': 932},
    'locale': 'uk-UA',
    'timezone_id': 'Europe/Kyiv',
})
```

⚠⚠ Omitting `agent` here is neither a refusal nor a warning — the session simply goes into work as a bare
`HeadlessChrome`. The price is measured: thirty-two orders went out with
assembled fingerprints in the cards and **the word `Headless` in the User-Agent on
the wire**, after which the platform turned on the captcha. Passing the fingerprint on the next
trip (scenario steps, into an already open session) looks like it works and does
nothing.

⚠ The string and the headers are taken **together**. A single `User-Agent` without consistent
`Sec-CH-UA` and `Accept-Language` is worse than an honest default: the site looks at the
set, and "Safari on iPhone" with Chrome-ish client hints is a contradiction
a real browser never has.

## 4. ⚠ Two stages: first cheap, then for real

A browser check costs many times more than HTTP — the container starts a context,
Chromium pulls the whole page. Therefore it is not run over the whole registry:

1. `http_proxy_reach` in a batch — cuts off the certainly dead (they are the majority:
   the measurement gave one live out of twenty);
2. `browser_proxy_pick` over the survivors — answers the real question and leaves
   the winner's session.

⚠ Second-stage checks run in batches by `BROWSER_PROXY_PARALLEL` (four):
each is a live tab in the container, and the container may be shared with neighbors.

## 5. ⚠⚠ Check with THE SAME link you will go by

The site's main page is lighter than an inner page. An address that coped with the main page
fell on the product card by timeout — caught live. `target` gets exactly
the URL the first scenario step will open.

⚠ The scheme is mandatory. The platform address is usually stored as a human typed
it — a bare domain; on such a string httpx falls with `UnsupportedProtocol`, and
the loop honestly rejects two dozen live addresses in a row, blaming the proxies.

## 6. Why an HTTP check is not enough

The browser does not do what an HTTP client does: it keeps a CONNECT tunnel, pulls the page and
follows with dozens of its resources over parallel connections through the same proxy.
An exit that copes with one request dies on twenty.

⚠ Meanwhile the measurement also showed the opposite: when the address is **really** alive, both
pass (HTTP 200 in 6 s, browser in 4.4 s). That is, the HTTP check does not lie — it
just answers a lighter question and goes stale.

## 7. The refusals contract

Neither `browser_proxy_reach` nor `browser_proxy_pick` throws: they are called
by a list, and one dead row must not drop the rest. The refusal comes
with the same keys as success (`ok: False`, `error` in words) — the same contract
as `http_proxy_check`.

⚠ The error text is cut to the first line: `Page.goto` brings a call log of
twenty lines, while the journal and the answer to a human need the gist.

## 8. What to check after an edit

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_find "check proxy with browser"
```

Live — only with a browser container up: the module goes to it over HTTP
(`browser_upstream_request`), and without it every check will honestly say "could not
reach".