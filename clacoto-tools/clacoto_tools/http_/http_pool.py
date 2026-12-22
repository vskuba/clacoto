"""httpx connection reuse: the transport is shared, the client is per call.

Search: httpx connection reuse with a fresh client, one transport shared per loop, one shot clients cheap connections
Documentation: http_pool

For those places where the client **must** be one-shot, and its connections — need not.
A one-shot client is needed where each call has its own cookies: one shared client for
all would be a single bag, and one account's login would leak into another's requests.
But with each client its pool is born anew as well: a round over a hundred accounts
means a hundred TCP and TLS handshakes to the very same host.

The decoupling — hand the client **someone else's transport**. The connections live in
it and get reused, and the client stays what it should be: a set of call settings
(timeout, headers, cookies) whose assembly costs microseconds.

⚠ **Such a client is not closed.** The client's `aclose()` closes the transport too,
and the transport is shared — all the other calls would be left without a pool. Nothing
leaks here: the client owns no sockets, they all belong to the transport.

⚠⚠ **And for that reason this module hands the client assembly outward, not the
caller.** `async with httpx.AsyncClient(transport=http_pool_transport())` looks right —
a block you exit neatly — and does exactly therefore kill the pool on every call:
`__aexit__` calls `aclose()`. A measurement on a live host, 5 requests to one address
through the very same transport: with `async with` — **5 new TCP handshakes**, without
closing — **1**. That is, the whole point of the decoupling is silently zeroed out by
the shape of brackets. What goes outward is `http_pool_client(...)` — in it, exiting the
block and not closing the pool are the same thing, no room for the mistake is left.

```python
async with http_pool_client(timeout=10, cookies=mine) as client:
    response = await client.get(url)      # exiting the block is enough, closing is not needed
```

⚠ **The outward exit is part of the transport's key.** `http_pool_transport(proxy)`
gives out its own transport per proxy: a connection is already established through a
concrete address, and reusing it for a request with another exit is impossible — the
site would see the same account from someone else's IP (`http_proxy.py`).

The border with the neighbour: `http_heartbeat_client()` solves the same task from the
other side — there it is **one** long-lived client for all sessions, and cookies are
passed with every request (`clacoto-tools/docs/tool/http_heartbeat.md`, §1). That is cheaper and more correct
where someone can keep such a client; here — where the calls are scattered across the
code and there is no one to keep it.
"""

import asyncio
import weakref
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import httpx

# Transports by event loops **and by outward exit**. An application usually lives on one
# loop, but a background shift or a suite raise their own `asyncio.run` — a transport
# born on a foreign loop will stay foreign: the connection pool is tied to the loop, and
# after it ends this is "Event loop is closed" in the very first call.
#
# ⚠ **The proxy is part of the key, not a client setting.** A connection is already
# established through a concrete exit, and handing it to a request with another proxy is
# impossible: the site would see the account from a foreign address. One transport per
# exit means both connection reuse inside the exit and the impossibility of mixing them
# up. The entries fade away together with the loop.
_transports: dict[tuple[int, str], httpx.AsyncHTTPTransport] = {}


def http_pool_transport(proxy: str = '') -> httpx.AsyncHTTPTransport:
    """The shared transport of the current event loop; httpx itself reuses the connections.

    Search: shared httpx transport of the loop, reuse connections across clients, the pool behind one shot clients

    Args:
        proxy: the proxy address (`http_proxy_url`) — then the transport is this exit's
            own. Empty — a direct exit, as before.

    Call only from a running loop — it is part of the key. We do not touch httpx's pool
    limit (100 connections per host): how many requests go at once is decided by the
    caller, and it usually has its own semaphore for that.

    ⚠ **An empty proxy and a set one are different transports, and mixing them up is
    forbidden.** Where the exit address is tied to an account (sites count logins by
    IP), a request past its own proxy looks like a login from another address — exactly
    the thing the proxy was set up against.
    """
    loop = asyncio.get_running_loop()
    key = (id(loop), str(proxy or ''))
    transport = _transports.get(key)

    if transport is None:
        transport = httpx.AsyncHTTPTransport(proxy=proxy or None)
        _transports[key] = transport
        # The loop dies — its entries die too: in a suite every test has its own loop,
        # and without this the dictionary would grow to the end of the process with junk
        # from closed pools.
        weakref.finalize(loop, _transports_drop, id(loop))

    return transport


@asynccontextmanager
async def http_pool_client(*, timeout: float = 10, proxy: str = '',
                           **kw: Any) -> AsyncIterator[httpx.AsyncClient]:
    """A one-shot client over the shared pool — assembled here, not at the caller's.

    Search: one shot client over the shared pool, fresh httpx client cheap connections, build the client with the pool

    Args:
        timeout: how long to wait for an answer, as in `httpx.AsyncClient`.
        proxy: the exit address (`http_proxy_url`) — then the transport is this exit's
            own; a direct exit is not affected by this.
        kw: the rest to `httpx.AsyncClient`'s taste: `headers`, `cookies`,
            `follow_redirects`, `base_url`.

    Returns:
        httpx.AsyncClient: ready for a request; it owns no connections of its own.

    The context-manager form is no ornament: exiting the block deliberately closes
    nothing here, so writing `async with` wrongly does not work out. A client assembled
    by hand (`httpx.AsyncClient(transport=http_pool_transport())`) reaches `aclose()`
    one way or another — in a block or at the function's end — and takes the pool away
    from everyone in this loop; the measurement figures are in the module header.
    """
    yield httpx.AsyncClient(transport=http_pool_transport(proxy), timeout=timeout, **kw)


def _transports_drop(loop_key: int) -> None:
    """Removes all the transports of a dead loop — one per each exit it saw.

    Earlier there was one entry per loop and it was removed with `dict.pop`. Now there
    are as many as the proxies the loop managed to see, and a `pop` of one key would
    leave the rest as junk until the end of the process.
    """
    for key in [key for key in _transports if key[0] == loop_key]:
        _transports.pop(key, None)
