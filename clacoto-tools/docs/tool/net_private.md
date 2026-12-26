# Net private — decide whether a request came from inside

> Accept an internal endpoint only when the client address is private and no hop in the proxy chain is public.

Search: request from private network, x-forwarded-for public hop, internal endpoint guard, loopback request check, reject external client

## 1. What it is for

`net_private_request(client_host, forwarded_for)` is the application-level second line of
defense for an internal endpoint. It checks that the immediate client is loopback, private or
link-local and that `X-Forwarded-For` contains no public address (an unparseable hop counts as
not internal). `net_private_address` classifies one address.

This does not replace a proxy rule. It catches the case where a proxy forwards an external
request into an endpoint that trusts its network.

## 2. How to call

```python
from clacoto_tools.net_.net_private import net_private_request

if not net_private_request(request.client.host, request.headers.get('x-forwarded-for')):
    raise HTTPException(403)
```

`client_host` is the immediate peer. `forwarded_for` is the raw header value, or `None`.
The function returns a boolean.

## 3. Worked example

Check a scheduler login or a service webhook:

```python
from clacoto_tools.net_.net_private import net_private_request

def allow_internal(request):
    return net_private_request(
        request.client.host,
        request.headers.get('x-forwarded-for'),
    )
```

An empty header is normal for a direct request. A header with a public address is refused even
when the immediate peer is a local proxy.

## 4. Known problems

- A proxy that appends to `X-Forwarded-For` can leave a public address in the chain. The guard
  refuses such a request; do not strip the header at the application.
- `client_host` must be the actual peer. Taking it from a user-supplied header defeats the
  check.
- Private addresses are not proof of a trusted user. Authenticate the caller separately.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          2462d78a
net_private   6eac6137
-->
