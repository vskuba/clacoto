"""HMAC-SHA256 signed, expiring URLs: hand out a download link without a session, revoke by letting it die.

Search: signed url expiring download link, hmac query signature for file download, verify signed url tampered expired
Documentation: auth_signed

A link like `https://host/files/report.pdf?exp=1767059000&sig=9f2c…` carries its own
permission: the signature covers the path and every query parameter, so the file is served
while the link lives and never after — no cookie, no token store, no cleanup. `..._sign`
builds such a link, `..._verify` answers with a verdict record (`ok`, `expired`, `invalid`,
`missing`), and `..._guard` turns a FastAPI request into that verdict as an `HTTPException`
— 403 for a tampered link, 410 for an old one — so a route is three lines.

The compare is `hmac.compare_digest`: a signature check that stops at the first differing
byte tells an attacker how far their guess got. The secret is a deployment secret — rot it
and every link ever handed out dies at once, which is exactly what revocation means here.

⚠ The signature authorizes **this path with these parameters only**: it is not a login,
and nothing here says *who* clicked the link. Keep `exp` short for anything private.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Query parameters this module owns; everything else travels inside the signature.
AUTH_SIGNED_PARAMS = ('exp', 'sig')


def auth_signed_sign(url: str, secret: str | bytes, ttl_seconds: float = 3600,
                     now: float | None = None) -> str:
    """Return `url` with `exp` and `sig` appended — a link that dies on its own.

    Search: sign a download url with expiry, make expiring hmac link, sign url with secret

    Args:
        url: absolute or path-only; any existing query parameters are kept and covered.
        secret: the deployment secret bytes or text.
        ttl_seconds: how long the link lives from `now`.
        now: override for tests; defaults to wall clock.

    Returns:
        str: the same url, plus `exp` (unix seconds) and `sig` (hex HMAC-SHA256).
    """
    expires_at = int((now if now is not None else time.time()) + ttl_seconds)
    parts = urlsplit(url)
    pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if k not in AUTH_SIGNED_PARAMS]
    pairs.append(('exp', str(expires_at)))
    signature = _hmac_hex(_canonical(parts.path, pairs), secret)
    pairs.append(('sig', signature))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(pairs), ''))


def auth_signed_verify(url_or_params: str | dict, secret: str | bytes,
                       now: float | None = None) -> dict:
    """Check a signed link (or its query dict): verdict, never a guess.

    Search: verify signed url hmac, is download link expired or tampered, constant time signature check

    Returns:
        dict: `{'status': 'ok' | 'expired' | 'invalid' | 'missing', 'path': str | None,
        'expires': int | None}` — `ok` also carries `params`, the signed query as a dict.
        `invalid` means bytes disagree (tampered or foreign secret); `missing` — no `exp`/`sig`.
    """
    if isinstance(url_or_params, dict):
        pairs, path = list(url_or_params.items()), ''
    else:
        parts = urlsplit(url_or_params)
        pairs, path = parse_qsl(parts.query, keep_blank_values=True), parts.path
    signed = dict(pairs)
    signature = signed.get('sig')
    expires = signed.get('exp')
    if not signature or not expires:
        return {'status': 'missing', 'path': path or None, 'expires': None}
    clean = _canonical(path, [(k, v) for k, v in pairs if k not in AUTH_SIGNED_PARAMS]
                       + [('exp', expires)])
    if not hmac.compare_digest(_hmac_hex(clean, secret), signature):
        return {'status': 'invalid', 'path': path or None, 'expires': _int_or(expires)}
    if int(expires) < int(now if now is not None else time.time()):
        return {'status': 'expired', 'path': path or None, 'expires': int(expires)}
    return {'status': 'ok', 'path': path or None, 'expires': int(expires),
            'params': {k: v for k, v in pairs if k not in AUTH_SIGNED_PARAMS}}


def auth_signed_guard(request, secret: str | bytes, root: str | os.PathLike | None = None,
                      now: float | None = None) -> str:
    """FastAPI/Starlette helper: pass the request through `verify` or raise `HTTPException`.

    Search: fastapi route serving file only with valid signature, 403 410 signed url dependency

    Args:
        request: the incoming `Request` (its full url — path and query — is verified).
        secret: the deployment secret.
        root: when given, the request path must resolve inside this directory (the classic
            `../../etc/passwd` walk is refused with 403, signed or not).
        now: clock override for tests.

    Returns:
        str: the verified path. With `root` it is the resolved file inside it: the URL path
        doubles as the storage-relative location, so `/files/a.txt` serves `<root>/files/a.txt`.

    ⚠ Raises: 403 for `invalid`/`missing` (or a path outside `root`), 410 for `expired`.
    """
    from fastapi import HTTPException
    verdict = auth_signed_verify(str(request.url), secret, now=now)
    if verdict['status'] == 'expired':
        raise HTTPException(status_code=410, detail='This download link has expired; ask for a new one.')
    if verdict['status'] != 'ok':
        raise HTTPException(status_code=403, detail='This download link is not valid.')
    path = verdict['path'] or '/'
    if root is not None:
        base = os.path.realpath(str(root))
        real = os.path.realpath(os.path.join(base, path.lstrip('/')))
        if not real.startswith(base + os.sep) and real != base:
            raise HTTPException(status_code=403, detail='This path is not served here.')
        return real
    return path


# ── implementation details ──

def _canonical(path: str, pairs: list[tuple[str, str]]) -> str:
    """What gets signed: the path plus every parameter pair in sorted order, query-encoded."""
    return f'{path}?{urlencode(sorted(pairs))}'


def _hmac_hex(canonical: str, secret: str | bytes) -> str:
    key = secret.encode('utf-8') if isinstance(secret, str) else secret
    return hmac.new(key, canonical.encode('utf-8'), hashlib.sha256).hexdigest()


def _int_or(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
