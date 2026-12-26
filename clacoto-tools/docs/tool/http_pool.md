# HTTP pool — shared transport, loopback guard, and a live-HTTP ban for tests

> Reuse one httpx transport across one-shot clients, check a loopback server with a token and origin allowlist, and fail tests that reach the real network.

Search: shared httpx transport, one-shot client without closing pool, loopback server token guard, origin allowlist for local server, ban live http in tests

## 1. What it is for

`http_pool` decouples a client from its connection pool. `http_pool_client` yields a fresh
client with its own cookies but a shared transport, so a hundred accounts do not cause a
hundred TLS handshakes. `http_guard` protects state-changing routes of a loopback server with
a per-machine token and an origin allowlist. `http_mock` bans real HTTP for a test run, leaving
only explicitly allowed hosts and ports.

## 2. How to call

```python
from clacoto_tools.http_.http_pool import http_pool_client

async with http_pool_client(timeout=10, cookies=mine) as client:
    response = await client.get(url)
```

Everything after `timeout` and `proxy` goes straight to `httpx.AsyncClient` (`headers`,
`cookies`, `follow_redirects`, `base_url`). Leaving the block closes nothing on purpose: the
client owns no sockets, they all belong to the shared transport.

```python
from clacoto_tools.http_.http_guard import http_guard_allow, http_guard_token

token = http_guard_token('~/.local/state/app/action-token')
allowed = http_guard_allow(origin, presented, token_file, origins)
```

```python
from clacoto_tools.http_.http_mock import http_mock_guard

with http_mock_guard(allow=[('localhost', 8021)]):
    ...
```

## 3. Worked example

A test suite should not reach the outside. Put the guard at session scope so background tasks
started by one test remain covered until the run ends:

```python
import pytest
from clacoto_tools.http_.http_mock import http_mock_guard

@pytest.fixture(scope='session', autouse=True)
def no_outside_http():
    with http_mock_guard(allow=[('localhost', 8021), ('127.0.0.1', 8021)]):
        yield
```

For a loopback server, pass the same token file to `http_guard_allow` on every state-changing
request; `http_guard_token` reads it and creates it on first use — 32 hex characters in a 0600
file inside a 0700 folder, written through a temporary name and moved into place, so two starters
at once still return the token that ended up standing. `http_guard_allow` answers `''` when the
request may act and the reason when it may not: a foreign origin is refused before the token is
even read, and an absent or wrong token is refused after. A place that cannot be read or written
answers an empty token, and the check fails closed. Read-only routes are the caller's own code and
stay open.

## 4. Known problems

- Do not hand-build the client inside an `async with httpx.AsyncClient(transport=…)` block.
  Exiting such a block calls `aclose()`, which closes the shared transport and takes the pool from
  everyone in the loop. Five requests to one address that way measured 5 new TCP handshakes, the
  same five through `http_pool_client` — 1.
- `http_pool_transport(proxy)` keys its transports by event loop and by outward exit, so there is
  one per loop per proxy. Reusing a connection with another exit would show a different IP for the
  same session, and a transport carried onto a foreign loop answers "Event loop is closed" on the
  first call. Call it only from a running loop; the entries fade away with the loop that made them.
  httpx's own limit — 100 connections per host — is left alone.
- The loopback guard checks both origin and token. A foreign web origin is refused even with a
  valid token. An absent `Origin` (curl, a link opened from a terminal) and `null` (a local
  `file://` page) pass straight to the token question, so for those the token is the whole check.
- `http_mock_guard` only denies; it does not stub. Tests must provide their own fake transport
  for the allowed path.
- The ban stands in the httpx transport door (async and sync alike) and, when the library is
  present, in `websockets.connect`. A client built on another stack — urllib3, `requests` — walks
  past it. Nothing is allowed by default; in `allow`, a port of `0` means any port on that host,
  and an address written without a port counts as 443 for https and wss, 80 otherwise. The refusal
  is an `AssertionError` subclass on purpose, so pytest reports it as a failed check rather than a
  broken environment.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          8b166167
http_guard    962bcfcd
http_mock     ecf01b12
http_pool     aa5ca470
-->
