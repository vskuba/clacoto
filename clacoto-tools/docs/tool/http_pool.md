# HTTP pool — shared transport, loopback guard, and a live-HTTP ban for tests

> Reuse one httpx transport across one-shot clients, gate a loopback server with a token and origin allowlist, and fail tests that reach the real network.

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

For a loopback server, create the token once and pass the same file to `http_guard_allow` on
every state-changing request. A missing token fails closed; read-only routes stay open.

## 4. Known problems

- Do not wrap `http_pool_client` in a manual `AsyncClient` block. Closing a client closes the
  shared transport and the pool is gone. Use the context manager the module provides.
- `http_pool_transport(proxy)` keeps a separate transport per proxy. Reusing a connection with
  another exit would show a different IP for the same session.
- The loopback guard checks both origin and token. A foreign web origin is refused even with a
  valid token.
- `http_mock_guard` only denies; it does not stub. Tests must provide their own fake transport
  for the allowed path.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          beebafa3
http_guard    ca0e98bc  unverified
http_mock     ecf01b12  unverified
http_pool     aa5ca470  unverified
-->
