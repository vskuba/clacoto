"""Client Identifier Metadata Document (CIMD): a `client_id` that is an HTTPS URL.

Search: client identifier metadata document, cimd fetch client metadata, oauth client_id url
Documentation: oauth

When `client_id` is an `https://…` URL, the document at that URL *is* the client
metadata (RFC 7591 fields: `redirect_uris`, `token_endpoint_auth_method`, `scope`,
`client_name`, …). Claude uses this instead of dynamic registration for first-party
clients. The fetch is the security-critical part: a client can name any host, so the
document is fetched only over HTTPS, every resolved address must be public (no
private / loopback / link-local / reserved), the body is size- and time-limited, and
redirect hops are re-checked. Results are cached with a TTL; a failed fetch is not
cached, so a client that was down a minute ago can come back.
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import ssl
import threading
import time
from urllib.parse import urlparse

from mcp.shared.auth import OAuthClientInformationFull

from clacoto_tools.oauth_.oauth_redirect import oauth_redirect_uri_valid

CIMD_MAX_BYTES = 64 * 1024
CIMD_TIMEOUT_SECONDS = 5.0
CIMD_MAX_REDIRECTS = 3
CIMD_CACHE_TTL = 300


def oauth_cimd_is_url(client_id: str) -> bool:
    """True when `client_id` looks like a CIMD URL: an `https://` address, no userinfo.

    Search: is client id a url, cimd client_id detection
    """
    try:
        parsed = urlparse(client_id or '')
    except ValueError:
        return False
    return parsed.scheme == 'https' and bool(parsed.hostname) and not parsed.username


def oauth_cimd_ip_is_public(address: str) -> bool:
    """True for a routable address: `is_global`, with embedded IPv4 checked recursively.

    Search: ip is public address, ssrf safe ip check
    """
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    # Embedded IPv4 forms hide a second address: IPv4-mapped, 6to4 (2002::/16,
    # first 32 bits) and NAT64 (64:ff9b::/96 and the local 64:ff9b:1::/48).
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = ip.ipv4_mapped
        if embedded is not None:
            return oauth_cimd_ip_is_public(str(embedded))
        if ip in ipaddress.IPv6Network('2002::/16'):
            return oauth_cimd_ip_is_public(
                str(ipaddress.IPv4Address((int(ip) >> 80) & 0xFFFFFFFF)))
        for network in ('64:ff9b::/96', '64:ff9b:1::/48'):
            if ip in ipaddress.IPv6Network(network):
                return oauth_cimd_ip_is_public(str(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)))
    if isinstance(ip, ipaddress.IPv4Address) and ip in ipaddress.IPv4Network('100.64.0.0/10'):
        return False  # shared address space: is_private says False in CPython, is_global does not
    return bool(ip.is_global)


def oauth_cimd_resolve_addresses(host: str, resolver=None) -> list[str]:
    """All A/AAAA addresses for a host, via `resolver(host) -> list[str]` or `getaddrinfo`.

    Search: resolve host to ips, dns lookup addresses list
    """
    if resolver is not None:
        return [str(address) for address in resolver(host)]
    addresses = []
    for info in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP):
        address = info[4][0]
        if address not in addresses:
            addresses.append(address)
    return addresses


class OAuthCimdCache:
    """URL -> (client, expiry) with a TTL; thread-safe, no negative entries."""

    def __init__(self, ttl: int = CIMD_CACHE_TTL):
        self._ttl = ttl
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[OAuthClientInformationFull, float]] = {}

    def get(self, url: str) -> OAuthClientInformationFull | None:
        with self._lock:
            entry = self._entries.get(url)
            if entry and entry[1] > time.monotonic():
                return entry[0]
            self._entries.pop(url, None)
            return None

    def put(self, url: str, client: OAuthClientInformationFull) -> None:
        with self._lock:
            self._entries[url] = (client, time.monotonic() + self._ttl)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


def oauth_cimd_new_cache(ttl: int = CIMD_CACHE_TTL) -> OAuthCimdCache:
    """A CIMD document cache with a TTL (default 300 s)."""
    return OAuthCimdCache(ttl)


def oauth_cimd_client_from_metadata(url: str, document: dict, *, allowed_scopes=()) -> OAuthClientInformationFull:
    """Validate a CIMD document and present it as an SDK client record.

    Search: parse cimd document, cimd metadata to client

    Raises:
        ValueError: the document is not a CIMD document for this URL (missing
            `redirect_uris`, a `client_id` that names another URL, bad types).
    """
    if not isinstance(document, dict):
        raise ValueError('CIMD document is not a JSON object')
    if document.get('client_id') not in (None, url):
        raise ValueError('CIMD document client_id does not match its URL')
    redirect_uris = document.get('redirect_uris')
    if not isinstance(redirect_uris, list) or not redirect_uris or not all(
            isinstance(item, str) for item in redirect_uris):
        raise ValueError('CIMD document needs a non-empty redirect_uris list')
    for item in redirect_uris:
        if not oauth_redirect_uri_valid(item):
            raise ValueError(f'CIMD redirect_uri is not allowed: {item!r}')
    scope = document.get('scope')
    if scope:
        requested = str(scope).split()
        scope = ' '.join(item for item in requested if not allowed_scopes or item in allowed_scopes) or None
    fields = {'client_id': url, 'redirect_uris': redirect_uris,
              'token_endpoint_auth_method': document.get('token_endpoint_auth_method') or 'none',
              'grant_types': document.get('grant_types') or ['authorization_code', 'refresh_token'],
              'response_types': document.get('response_types') or ['code'],
              'scope': scope}
    for key in ('client_name', 'client_uri', 'logo_uri', 'contacts', 'tos_uri', 'policy_uri',
                'jwks_uri', 'jwks', 'software_id', 'software_version', 'application_type'):
        if key in document:
            fields[key] = document[key]
    return OAuthClientInformationFull.model_validate(fields)


def oauth_cimd_fetch_metadata(url: str, *, http_get=None, resolver=None,
                              timeout: float = CIMD_TIMEOUT_SECONDS,
                              max_bytes: int = CIMD_MAX_BYTES) -> dict:
    """Fetch and parse a CIMD document, with the SSRF guard applied to every hop.

    Search: fetch cimd document ssrf, get client metadata document by url

    Args:
        http_get: `url -> bytes` callable (sync) returning the raw body; the default
            follows at most `CIMD_MAX_REDIRECTS` hops, re-resolves and re-checks each
            hop's host, connects to the exact checked IP (no second DNS lookup, so no
            rebinding), and reads at most `max_bytes`. Tests inject a fake.
        resolver: `host -> [ip, …]`; the default is `socket.getaddrinfo`.

    Raises:
        ValueError: not an HTTPS URL, a host resolves to no public address, the
            body is too large / not JSON, or the fetch failed.
    """
    if not oauth_cimd_is_url(url):
        raise ValueError(f'CIMD client_id is not an https URL: {url!r}')
    if urlparse(url).port not in (None, 443):
        raise ValueError('CIMD client_id port must be 443')
    oauth_cimd_check_host(urlparse(url).hostname, resolver)
    if http_get is not None:
        body = http_get(url)
    else:
        body = _default_http_get(url, resolver=resolver, timeout=timeout, max_bytes=max_bytes)
    if len(body) > max_bytes:
        raise ValueError(f'CIMD document exceeds {max_bytes} bytes')
    try:
        return json.loads(body)
    except (TypeError, ValueError) as err:
        raise ValueError('CIMD document is not valid JSON') from err


def oauth_cimd_check_host(host: str, resolver=None) -> None:
    """Raise ValueError unless every address `host` resolves to is public.

    Search: check ssrf host public, validate host addresses public
    """
    addresses = oauth_cimd_resolve_addresses(host, resolver)
    if not addresses:
        raise ValueError(f'CIMD host {host} does not resolve')
    for address in addresses:
        if not oauth_cimd_ip_is_public(address):
            raise ValueError(f'CIMD host {host} resolves to a non-public address {address}')


# ── implementation details ──

def _make_connection(hostname: str, ip: str, *, timeout: float, context,
                     deadline: float | None = None) -> http.client.HTTPSConnection:
    """An HTTPS connection to the checked `ip`, with TLS SNI and Host on `hostname`."""
    return _CimdHTTPSConnection(hostname, ip, timeout=timeout, context=context,
                                deadline=deadline)


class _DeadlineRaw:
    """RawIO over a socket that re-arms the socket timeout to the fetch deadline per read."""

    def __init__(self, sock, deadline: float):
        self._sock = sock
        self._deadline = deadline

    def _rearm(self) -> None:
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise socket.timeout('CIMD document fetch timed out')
        self._sock.settimeout(remaining)

    def readinto(self, buffer) -> int:
        self._rearm()
        return self._sock.recv_into(buffer)

    def readable(self) -> bool:
        return True

    def writable(self) -> bool:
        return False

    def seekable(self) -> bool:
        return False

    @property
    def closed(self) -> bool:
        return False

    def fileno(self) -> int:
        return self._sock.fileno()

    def close(self) -> None:
        pass  # the connection owns the socket; closing happens via connection.close()


class _DeadlineSocket:
    """Socket proxy whose `makefile('rb')` reads through `_DeadlineRaw` (headers included).

    `http.client` reads response headers and body from the file `makefile` returns, so
    re-arming there bounds every raw recv — a dripping server cannot stretch each one
    to the full remaining timeout and outlive the deadline.
    """

    def __init__(self, sock, deadline: float):
        self._sock = sock
        self._deadline = deadline

    def __getattr__(self, name):
        return getattr(self._sock, name)

    def makefile(self, mode='r', buffering=-1, *, encoding=None, errors=None, newline=None):
        if mode != 'rb':
            return self._sock.makefile(mode, buffering, encoding=encoding, errors=errors,
                                       newline=newline)
        import io
        return io.BufferedReader(_DeadlineRaw(self._sock, self._deadline))


class _CimdHTTPSConnection(http.client.HTTPSConnection):
    """Connect to a pre-checked IP: no second DNS lookup, certificate for the hostname."""

    def __init__(self, hostname: str, ip: str, *, timeout: float, context,
                 deadline: float | None = None):
        self._hostname = hostname
        self._ip = ip
        self._deadline = deadline
        super().__init__(ip, timeout=timeout, context=context)
        self.host = hostname  # Host header + SNI name stay the hostname, not the IP

    def connect(self) -> None:
        self.sock = socket.create_connection((self._ip, self.port), timeout=self.timeout)
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self._hostname)
        if self._deadline is not None:
            self.sock = _DeadlineSocket(self.sock, self._deadline)


def _default_http_get(url: str, *, resolver, timeout: float, max_bytes: int) -> bytes:
    """Follow at most `CIMD_MAX_REDIRECTS` hops; `timeout` bounds the whole fetch."""
    deadline = time.monotonic() + timeout
    current = url
    for _hop in range(CIMD_MAX_REDIRECTS + 1):
        parsed = urlparse(current)
        if parsed.scheme != 'https' or not parsed.hostname:
            raise ValueError(f'CIMD document is not an https URL: {current!r}')
        if parsed.port not in (None, 443):
            raise ValueError('CIMD document port must be 443')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('CIMD document fetch timed out')
        addresses = oauth_cimd_resolve_addresses(parsed.hostname, resolver)
        if not addresses:
            raise ValueError(f'CIMD host {parsed.hostname} does not resolve')
        for address in addresses:
            if not oauth_cimd_ip_is_public(address):
                raise ValueError(f'CIMD host {parsed.hostname} resolves to a non-public address {address}')
        connection = _make_connection(parsed.hostname, addresses[0], timeout=remaining,
                                      context=ssl.create_default_context(), deadline=deadline)
        try:
            path = parsed.path or '/'
            if parsed.query:
                path += f'?{parsed.query}'
            connection.request('GET', path, headers={
                'Accept': 'application/json', 'User-Agent': 'clacoto-oauth/1.0'})
            _shrink_socket_timeout(connection, deadline)
            try:
                response = connection.getresponse()
            except socket.timeout as err:
                raise ValueError('CIMD document fetch timed out') from err
            if response.status in (301, 302, 303, 307, 308):
                location = response.headers.get('Location')
                if not location:
                    raise ValueError('CIMD redirect without a Location')
                from urllib.parse import urljoin
                current = urljoin(current, location)
                if _hop == CIMD_MAX_REDIRECTS:
                    raise ValueError('CIMD document has too many redirects')
                continue
            if response.status != 200:
                raise ValueError(f'CIMD document fetch answered {response.status}')
            if int(response.headers.get('Content-Length') or 0) > max_bytes:
                raise ValueError(f'CIMD document exceeds {max_bytes} bytes')
            # read1 returns after one raw recv, so the loop re-shrinks the timeout
            # per chunk instead of letting read() wait to fill 8192 bytes.
            read_one = getattr(response, 'read1', None) or response.read
            chunks, total = [], 0
            while total <= max_bytes:
                _shrink_socket_timeout(connection, deadline)
                try:
                    chunk = read_one(min(8192, max_bytes + 1 - total))
                except socket.timeout as err:
                    raise ValueError('CIMD document fetch timed out') from err
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
            if total > max_bytes:
                raise ValueError(f'CIMD document exceeds {max_bytes} bytes')
            return b''.join(chunks)
        finally:
            connection.close()
    raise ValueError('CIMD document has too many redirects')


def _shrink_socket_timeout(connection, deadline: float) -> None:
    """Bound the next socket operation by the whole-fetch deadline, headers included."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError('CIMD document fetch timed out')
    sock = getattr(connection, 'sock', None)
    if sock is not None:
        sock.settimeout(remaining)
