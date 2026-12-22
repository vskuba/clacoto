# HTTP heartbeat: someone else's session lives without a browser — keep a remote web session alive with periodic requests

> Keep a foreign web session alive with a periodic HTTP request from one shared client, cookies passed per request.

Search: keep web session alive without browser, periodic http heartbeat, shared client cookies per request, session presence request, heartbeat config and marks

## 1. Why not with a browser

A site counts a person online while an open page sends a periodic request. A Chromium tab costs
about 143 MB per session; an HTTP client per session costs about 707 KB; a shared client with a
cookie dictionary per session costs about 4.7 KB. The measurements are for a thousand sessions in
one process.

The main rule follows: one shared client per exit for all sessions, cookies passed with every
request. A client per session carries its own connection pool and TLS handshakes; a thousand
clients are a thousand pools and a thousand TLS handshakes per round, while a shared client
reuses connections to the same host and only a cookie dictionary remains of each session. When
calls are scattered and no
owner exists, `http_pool_client` gives a one-off client someone else's transport; closing that
client does not close the shared transport. A hand-built `httpx.AsyncClient` with
`http_pool_transport()` measured 5 requests to one address as 5 new TCP handshakes instead of
one. `http_heartbeat_client` is a plain `httpx.AsyncClient` of its own: a 10 s timeout, redirects
followed, a browser `User-Agent`, an optional proxy, and a pool of 40 connections with 20 kept
alive — that is `HTTP_HEARTBEAT_PARALLEL` doubled, so the even flow has somewhere to sit. Where
sessions leave through different
proxies, group them by exit and keep one client per group; a single client would send them all
through one address.

Logging in without a browser is usually impossible: a form, a captcha, an email code. The login
is done once in a browser, the storage state is saved, and the cookies come here; login and
storage state live in `tool/browser_control.md` and `tool/browser_page.md`. The cookie
selection here is softer than the browser's: second-level domain, no path or expiry.
`browser_cookie_header` is the stricter counterpart (browser rules, a header string). A site puts
cookies on `site.com` and `www.site.com`, so the softer dictionary is deliberate; merging the two
needs a check on a live site.

## 2. Commands

There is no CLI. The module is a small API:

```python
from clacoto_tools.http_.http_heartbeat import (
    http_heartbeat_check, http_heartbeat_client, http_heartbeat_cookies,
    http_heartbeat_ready, http_heartbeat_send_many,
)

if http_heartbeat_ready(config):
    client = http_heartbeat_client()
    try:
        sessions = {key: http_heartbeat_cookies(state, config['base']) for key, state in states.items()}
        done = await http_heartbeat_send_many(client, sessions, config)
    finally:
        await client.aclose()
```

`http_heartbeat_ready` says whether the site is configured. The caller creates and closes the
shared client. `http_heartbeat_send` sends one beat; `send_many` sends a beat over many;
`check` sends a beat, checks the login, and reads the counter.

## 3. The ceiling is set by the foreign site, not by our memory

A thousand sessions cost little memory, so one must count the request rate. At a 15-second beat
that is 67 requests per second, at 30 seconds 33, at 60 seconds 17, all from one address under a
thousand accounts. A site may rightly treat that as an attack, and the accounts can be lost.

The period is fitted to the site by how fast it dims presence. `HTTP_HEARTBEAT_PARALLEL` (20) is a
semaphore over requests in flight: `send_many` starts a thousand but keeps twenty of them moving,
so a thousand requests do not leave in a salvo. Growth in session count is a
reason to revisit the period.

## 4. Configuring the site

```json
{
  "base": "https://site.example",
  "headers": {"Referer": "https://site.example/lk"},
  "beat": {"path": "/services/beat", "body": "mode=online"},
  "alive": [{"path": "/services/state", "body": "mode=update", "auth_field": "auth"}],
  "unread": {"path": "/api/stats", "method": "GET", "field": "unreadMail"}
}
```

`base` is the site root; all paths are assembled from it. `headers` are common headers; some
sites check `Referer`. `beat` is the periodic request. `alive` is what shows the login is still
alive. `unread` is an optional counter. A step is `{path, method, body, headers, no_redirect,
base}`; only `path` is mandatory, and the method is derived from the body — `GET` without one,
`POST` with it, unless `method` says otherwise. The body goes out as raw text: nothing here adds
`Content-Type`, so a site that reads `mode=online` as a form needs that header in `headers`.
Step headers win over the common ones.

### 4.1 The live-login sign is mandatory

A site answers 200 to a guest too: a thrown-out session gets a login page with the same code.
Without a sign, the site looks alive forever. Three signs exist: `auth_field` for a JSON field
about the user (a truthy value — alive), `ok_mark` for a substring in a non-JSON answer, and
neither, which means "any `2xx` is alive". The last is the weakest and works only together with
`no_redirect` on the same step: a client that follows redirects gets `200` from a login form, while
with redirects off a guest answers `302` and a live session `200`. A `3xx` is never counted as
alive — "go authorize yourself" is not the same as "you are authorized".

`alive` may be a list: different cabinets answer in different formats. If any check fits, the
login is alive; the refusal of the rest means nothing.

### 4.2 A step can be per session: `{marks}` in the address and body

One site tells questionnaires apart by address, for example
`/connection?userID={profile_id}&sessionID={cookie:clientSessionID}`. A step carries `{marks}`;
the engine resolves `{cookie:NAME}` from the session and `{profile_id}`, `{login}`, and similar
names from the caller's `values` dictionary. Marks live in `path` and `body`; `base` chooses the
host but is not substituted. A step may set its own `base` for a subdomain where presence is
counted.

An unresolved mark is a refusal in words, not a request with `{profile_id}` in the address: the
site would answer with its own answer and all questionnaires would beat into one. The caller must
include the column that resolves a mark in the `SELECT` of the place that calls the beat or poll
(for `{profile_id}` that is `profile.profile_id`). A brace group the mark pattern does not
recognize — a space or a dash inside the name — is not a mark at all: it goes out in the address
untouched and without a word of complaint.

## 5. How to use it

`send` makes one request and answers "got through or not". `check` makes up to three requests and
answers with analysis. A thousand sessions every half minute is 33 requests per second against a
hundred, so the regular round lives on `send`; `check` is called at login, by a button, or when
investigating a complaint. `send` turns a failure into `False` and a note in the log — a rotted
session must not cost the site the others.

`check` answers `{status, unread, error, ms}`. `unread` is `-1` when the counter is not configured
and also when the answer's value is not a plain run of digits: `-1` means "we did not ask", which
is not zero. `error` is a line cut to 500 characters, `ms` is the whole visit. Empty cookies end
the check before any request. A config without `alive` trusts the beat alone — on a site that
answers everybody the same, that is an always-online verdict.

`offline` and `error` in `check` are different outcomes. `offline` means the site did not
recognize the login and a re-login is needed; `error` means the site could not be reached.
Merging them would start a browser login because of a network outage.

`http_heartbeat_cookies` selects only the needed host's cookies from `storage_state`. Sending the
whole state also sends analytics and CDN cookies, which a real page would not send. The match is
by the last two labels of the host, a record without a domain field is taken as it stands, and a
later cookie of the same name replaces an earlier one.

The `http_heartbeat_step` module runs one step through `http_heartbeat_step_call`;
`http_heartbeat_step_ok` and `http_heartbeat_step_json` read its answer.

## 6. The module's boundaries

The module does not log in or log out. Login belongs to the browser and the scenarios; ready
cookies come here. It knows no databases, schedules, or accounts: whom to keep online and when is
the project's decision. It keeps no state between calls. The client is created and closed by the
caller; module singletons are absent, so two rounds in one process do not share a pool unknown to
each other.

## 7. Why the folder is named `http_`, not `http`

`http` is a standard-library package. The `clacoto` root also lies on the project's `PYTHONPATH`,
so an `http` folder would override the standard package in every project and break code that
imports `http.client`. The trailing underscore does not enter function names:
`clacoto_tools/http_/http_heartbeat.py` gives `http_heartbeat_send()`.

## 8. Pitfalls

- A shared client must be closed by its owner. A client built with `http_pool_client` is not
  closed, because `aclose()` would close everyone else's transport.
- A site can answer 200 with a login page. Without an `alive` sign the session looks healthy.
- A missing `--workflow` equivalent does not exist here; the caller decides which sessions to
  beat. Keep the session list bounded by the site's tolerance.
- An unresolved mark is refused before a request. Do not bypass that check.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          ea706991
http_heartbeat ed9883fb
http_heartbeat_step f8c95e6a
-->
