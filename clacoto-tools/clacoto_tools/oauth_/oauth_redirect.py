"""The one redirect-URI scheme rule, shared by DCR registration and CIMD documents.

Search: oauth redirect uri valid scheme, native app redirect uri, redirect uri https loopback
Documentation: oauth

A redirect URI is `https://…`; `http://…` only for loopback hosts (native clients,
OAuth 2.1 §7.1); or a private-use scheme for native apps (`cursor://…`,
`com.example.app:/…`). The markup schemes that never name an app — `javascript:`,
`data:`, `file:`, `vbscript:`, `blob:` — and fragments / userinfo are refused, so a
registration cannot smuggle an extra authority into the redirect.
"""
from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlparse

OAUTH_REDIRECT_RESERVED_SCHEMES = frozenset(
    {'https', 'http', 'javascript', 'data', 'file', 'vbscript', 'blob'})
_SCHEME_RE = re.compile(r'^[a-z][a-z0-9+.\-]*$')


def oauth_redirect_uri_valid(uri: str) -> bool:
    """True when a redirect URI is an `https` URL, a loopback `http` URL, or a native private-use scheme.

    Search: is redirect uri valid, check redirect uri scheme loopback native
    """
    if not isinstance(uri, str) or not uri:
        return False
    try:
        parsed = urlparse(uri)
    except ValueError:
        return False
    scheme = (parsed.scheme or '').lower()
    if not _SCHEME_RE.match(scheme) or parsed.fragment or parsed.username or parsed.password:
        return False
    if scheme == 'https':
        return bool(parsed.hostname)
    if scheme == 'http':
        return _is_loopback_host(parsed.hostname)
    if scheme in OAUTH_REDIRECT_RESERVED_SCHEMES:
        return False
    # Private-use native scheme: `cursor://app/cb` or `com.example.app:/cb`.
    return bool(parsed.netloc or parsed.path)


def oauth_redirect_uri_is_loopback(uri: str) -> bool:
    """True when the URI names a loopback host (127.0.0.0/8, ::1, localhost)."""
    try:
        return _is_loopback_host(urlparse(str(uri)).hostname)
    except ValueError:
        return False


def _is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
