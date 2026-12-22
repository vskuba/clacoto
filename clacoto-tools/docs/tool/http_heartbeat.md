# HTTP heartbeat: someone else's session lives without a browser

The module `clacoto_tools/http_/http_heartbeat.py`. Keeps a web session on a **foreign**
site alive with a periodic HTTP request: the site sees activity and counts the user as
online, while the browser stays closed.

The task is narrow and repeats from project to project: logged in once with a browser, took
the cookies, afterward we support the presence ourselves. The module is responsible for the second part.

## 1. Why not with a browser

A site counts a person "online" while their open page sends a periodic
request. Keeping a tab for that is the most expensive of the possible ways:

| What we keep | Per one session | A thousand sessions |
|------------|----------------|---------------|
| a Chromium tab | ~143 MB | 143 GB — impossible |
| own HTTP client per session | ~707 KB | 690 MB — expensive and for no reason |
| **a shared client, cookies per request** | **~4.7 KB** | **4.5 MB** |

⚠ **Hence the main rule: the client is one for all sessions, cookies are passed with every
request.** A client per session seems natural — each has its own cookies — but each
carries its own connection pool: a thousand clients are a thousand pools and a thousand
TLS handshakes per round. A shared client reuses connections to the same host, and
only a cookie dictionary remains of the session.

The numbers in the table are a measurement, not an estimate: a thousand clients against a thousand cookie dictionaries
in one process.

⚠ **When a shared client cannot be created, `http_pool.py` lies nearby.** The rule
above stands on there being someone to create and close the client: the beating round does both
itself. Where calls are scattered through the code and there is no such owner, while the cookies
are still each one's own, what remains is to give a one-off client **someone else's transport** —
and assemble it with the same engine: `async with http_pool_client(timeout=…) as client:`.
The connections are then shared, and the client is just a set of call settings. The module
assembles it, not the caller, and deliberately: `httpx.AsyncClient(transport=http_pool_transport())`
closed on leaving the block — that is the same `aclose()`, and every call ends up with
its own pool; on a measurement of 5 requests to one address — 5 new TCP handshakes instead
of one. Such a client is **not closed**: `aclose()` would close the transport, that is
everyone else's pool — while exiting `async with http_pool_client(...)` closes
nothing at all.

**Where the session itself comes from.** Logging in without a browser is usually impossible: a form, a captcha,
a code from an email. The login is done once in `browser_` (`tool/browser_control.md`), `storage_state`
is taken and saved as a file (`tool/browser_page.md`, the section about login) — afterward
it lives here. ⚠ The cookie selection for a request exists in both places, and it is **different**:
`http_heartbeat_cookies` is softer (second-level domain, no path and no expiry, a dictionary for
the client), `browser_cookie_header` is stricter (browser rules, a header string).
A known duplicate: the softness here is no accident — a site puts cookies sometimes on `site.com`, sometimes
on `www.site.com` — so merging them needs a check on a live site.

## 2. ⚠ The ceiling is set by the foreign site, not by our memory

A thousand sessions cost a trifle in memory, and it is easy to draw wrong conclusions
from that. One must count something else:

| Beat period | A thousand sessions |
|--------------|---------------|
| 15 s | 67 requests/s |
| 30 s | 33 requests/s |
| 60 s | 17 requests/s |

All of this **from one address and under a thousand different accounts**. A site may rightly deem that
an attack, and what can be lost is not a request but the accounts. Therefore:

- the period is fitted to the site — by how fast it dims the presence;
- `HTTP_HEARTBEAT_PARALLEL` keeps the stream even: a thousand requests must not leave
  in a salvo, even if the period allows it;
- growth in the session count is a reason to revisit the period, not to leave it as is.

## 3. Configuring the site

The module knows not a single site. Where to go is said by the config — an ordinary dictionary
that the project stores wherever is convenient for it:

```json
{
  "base": "https://site.example",
  "headers": {"Referer": "https://site.example/lk"},
  "beat":   {"path": "/services/beat", "body": "mode=online"},
  "alive":  [{"path": "/services/state", "body": "mode=update", "auth_field": "auth"}],
  "unread": {"path": "/api/stats", "method": "GET", "field": "unreadMail"}
}
```

| Key | Why |
|------|-------|
| `base` | the site's root; all paths are assembled from it |
| `headers` | common headers: some sites check `Referer` |
| `beat` | that very periodic request — "I am here" |
| `alive` | by what it is visible the login is still alive |
| `unread` | an optional counter, if the site serves it along the way |

A step is described by a `{path, method, body, headers}` dictionary. Only `path` is mandatory;
the method is derived from the body — there is something to send, therefore `POST`.

### ⚠ The live-login sign is mandatory

A site answers `200` to a guest too: a thrown-out session gets the login page with the same code
a working one does. Without a sign such a site looks alive always, and this will be discovered
on the day when all sessions have long stale and the panel shows them online.

There are three signs, by answer kind:

| Sign | When |
|---------|-------|
| `auth_field` | the answer is JSON and has a field about the user |
| `ok_mark` | the answer is not JSON at all — we look for a substring |
| nothing set | the site refuses a guest with a code — "it answered, therefore alive" |

The last is the weakest, and worth choosing last.

`alive` may be a list: one site's different cabinets answer with different
modules and in different formats. If any check fit — the login is alive; the refusal of the
rest means nothing.

### ⚠ A step can be per session: `{marks}` in the address and body

One site tells questionnaires apart not by cookies but by address: a beat like
`/connection?userID={profile_id}&sessionID={cookie:clientSessionID}` — one handle
for a thousand accounts. The step carries `{marks}`, the engine resolves them on the fly:

| Mark | Resolved by |
|-------|-------------|
| `{cookie:NAME}` | the `NAME` cookie's value from the session |
| `{profile_id}`, `{login}`, … | the caller's `values` dictionary — one questionnaire per call |

The marks live in the step's `base`, `path`, `body` and `headers`.

⚠ **An unresolved mark — a refusal in words**, not a request with `{profile_id}` inside
the address: the site would answer such a request with "its own" answer, and all questionnaires
would beat into one. Hence the requirement to the caller: the column that resolves a mark must
be in the `SELECT` of the place the beat or the poll is called from (for `{profile_id}` that is
`profile.profile_id`).

## 4. How to use it

```python
from http_.http_heartbeat import (http_heartbeat_client, http_heartbeat_cookies,
                                  http_heartbeat_ready, http_heartbeat_send_many)

if not http_heartbeat_ready(config):
    return                                   # the site has not been told where to go yet

client = http_heartbeat_client()             # one for all sessions
try:
    sessions = {key: http_heartbeat_cookies(state, config['base'])
                for key, state in states.items()}
    done = http_heartbeat_send_many(client, sessions, config)   # {key: got through}
finally:
    await client.aclose()
```

| Function | What it does |
|---------|-----------|
| `http_heartbeat_ready(config)` | whether it is configured — without this one does not start |
| `http_heartbeat_client()` | the shared client; closing it is the caller's |
| `http_heartbeat_send(client, cookies, config)` | one beat |
| `http_heartbeat_send_many(client, sessions, config)` | a beat over many at once |
| `http_heartbeat_check(client, cookies, config)` | a beat + a login check + the counter |
| `http_heartbeat_cookies(storage_state, base)` | the needed host's cookies from the browser state |

### A beat and a check are different things

`send` sends one request and answers "got through / did not". `check` makes up to three and
answers with analysis. The difference is in price: a thousand sessions every half minute — that is 33 requests per
second against a hundred, therefore the round lives on `send`, and `check` is called on occasion: at
login, by a button, when investigating a complaint.

⚠ **`offline` and `error` in `check` are different outcomes.** The first means "the site did not recognize
the login, a re-login is needed", the second — "we could not reach the site". Merging them into one,
a project would run a browser login because of someone else's network outage.

### ⚠ Cookies are selected by domain

`http_heartbeat_cookies` takes from `storage_state` only the needed host's cookies.
Sending them in a heap is impossible: the state also holds foreign ones (analytics, CDN), and together
they give away a client that "knows too much" — a real page has none of these names in
its request.

## 5. The module's boundaries

**Does not enter and does not exit.** Logging in is the browser's and scenarios' business, they are each project's
own. Ready cookies come here, and where they came from is not its concern.

**Knows neither databases, nor schedules, nor accounts.** It is about a request and an answer. Whom to keep
online and when — the project decides: it has the tables, the shifts, and the journal.

**Does not keep state between calls.** The client is created by the caller and the caller closes it;
module singletons are deliberately absent here — otherwise two rounds in one process would share
one pool without knowing about each other.

## 6. ⚠ Why the folder is named `http_`, not `http`

`http` is a standard-library package. The `clacoto` root also lies in the project's
`PYTHONPATH`, therefore an `http` folder would override the standard package **in all
projects at once**, and it would break not here but in someone else's code that imports
`http.client`. That is exactly why the common layer already has `logging_`, `datetime_`, `json_`.

The trailing underscore does not enter the functions' prefix: `clacoto_tools/http_/http_heartbeat.py` →
`http_heartbeat_send()`.