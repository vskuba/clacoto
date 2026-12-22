"""Whether the request came from inside: the address is private, and the proxy chain has no public hop.

Search: did the request come from inside, private address without a public hop, internal endpoint guard
Documentation: net_private

An internal endpoint (a login for the scheduler, a service webhook) is usually closed
at the proxy: the public entrance answers 403, the internal port is not forwarded
outward. But an application that trusts the network wholly opens up with one mistake in
the proxy config. The second line of defense is in the application itself: the endpoint
lets you in only if the request came from the loop or a private network **and**
`X-Forwarded-For` has not a single public address (a proxy that let the request in from
outside puts the real client's address there).

```python
from net_.net_private import net_private_request

if not net_private_request(request.client.host, request.headers.get('x-forwarded-for')):
    raise HTTPException(403)
```
"""
import ipaddress


def net_private_address(address: str) -> bool:
    """The address is from the loop, a private network, or link-local; a host name and junk — no.

    Search: is this ip private or loopback, address from an internal network, is the host internal

    Args:
        address: an IPv4/IPv6 string (IPv4 inside IPv6 `::ffff:10.0.0.1` is unfolded).

    Returns:
        True — the address is internal; False — public or not an address at all.
    """
    try:
        ip = ipaddress.ip_address(str(address).strip().split('%', 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_loopback or ip.is_link_local


def net_private_request(client_host: str, forwarded_for: str = None) -> bool:
    """Whether the request came from inside: the client itself is internal and the proxy chain has no public hops.

    Search: request from inside the network, client internal and no public proxy hop, guard an internal webhook

    Args:
        client_host: the address of whoever connected (`request.client.host`).
        forwarded_for: the `X-Forwarded-For` header as is; empty — there was no proxy.

    Returns:
        True — the request is internal; False — from outside, or an address cannot be parsed.
    """
    if not net_private_address(client_host):
        return False
    hops = [hop.strip() for hop in str(forwarded_for or '').split(',') if hop.strip()]
    return all(net_private_address(hop) for hop in hops)
