"""The authorization-server routes: metadata, /authorize, /token, /register, /revoke, consent.

Search: oauth routes authorization server, build oauth app endpoints, rfc 8414 metadata endpoint
Documentation: oauth

`/token`, `/register` and `/revoke` are the SDK's own handlers over the provider
(PKCE S256, client auth, single-use-code checks live there). `/authorize` is a thin
wrapper: the SDK's `validate_redirect_uri` is exact-match only, while OAuth 2.1 lets
a loopback redirect use any port (scheme, host, path and query must still match) —
the wrapper resolves loopback requests to the requested URI and delegates the rest to
`provider.authorize`, which parks the request
for the consent screen. Metadata is built here (not by `create_auth_routes`) to
advertise CIMD and the RFC 9207 `iss` parameter, which `build_metadata` omits, and
to serve the same document at the OpenID discovery path. `/token` and `/register`
are rate-limited per IP through an `mcp_limit` token bucket.
"""
from __future__ import annotations

import ipaddress
from importlib.metadata import version
from urllib.parse import parse_qs, urlparse

from pydantic import AnyHttpUrl, AnyUrl, ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route

from mcp.server.auth.handlers.metadata import MetadataHandler
from mcp.server.auth.handlers.register import RegistrationHandler
from mcp.server.auth.handlers.revoke import RevocationHandler
from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.json_response import PydanticJSONResponse
from mcp.server.auth.middleware.client_auth import ClientAuthenticator
from mcp.server.auth.provider import AuthorizationParams, AuthorizeError
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import InvalidRedirectUriError, InvalidScopeError, OAuthMetadata

from clacoto_tools.mcp_.mcp_limit import mcp_limit_new
from clacoto_tools.oauth_.oauth_consent import oauth_consent_get, oauth_consent_post
from clacoto_tools.oauth_.oauth_provider import OAuthProvider


def oauth_routes_new(provider: OAuthProvider, *, valid_scopes=(), limiter=None,
                     token_rate: float = 10.0, token_burst: float | None = None,
                     register_rate: float = 5.0, register_burst: float | None = None,
                     cimd_rate: float = 2.0, cimd_burst: float | None = None,
                     client_ip=None) -> list[Route]:
    """Starlette routes for the authorization server, under the issuer's base.

    Search: build oauth starlette routes, authorization server endpoints list

    Args:
        provider: an `oauth_provider_new` result.
        valid_scopes: scopes advertised in metadata and allowed at registration.
        limiter: one `mcp_limit` bucket shared by `/token` and `/register`; None —
            a fresh memory-store bucket (token: `token_rate`/s, register: `register_rate`/s).
            Pass a limiter built on a Redis store for multi-worker servers.
        token_rate / register_rate: per-IP token bucket rates when `limiter` is None.
        client_ip: `request -> str` naming the client for the rate-limit buckets; the
            default is the direct peer (`request.client.host`). Behind a reverse proxy
            pass one that reads `X-Forwarded-For` — but only when the proxy is trusted,
            since the header is whatever the client sent.
    """
    _sdk_check(version('mcp'))
    if client_ip is None:
        def client_ip(request):
            return request.client.host if request.client else 'unknown'
    if limiter is None:
        limiter = mcp_limit_new(rate=token_rate, burst=token_burst or max(token_rate, 1.0))
        register_limiter = mcp_limit_new(rate=register_rate,
                                         burst=register_burst or max(register_rate, 1.0))
    else:
        register_limiter = limiter
    cimd_limiter = mcp_limit_new(rate=cimd_rate, burst=cimd_burst or max(cimd_rate, 1.0))
    metadata = _metadata(provider, valid_scopes)
    authenticator = ClientAuthenticator(provider)
    routes = [
        Route('/.well-known/oauth-authorization-server',
              endpoint=MetadataHandler(metadata).handle, methods=['GET', 'OPTIONS']),
        Route('/.well-known/openid-configuration',
              endpoint=MetadataHandler(metadata).handle, methods=['GET', 'OPTIONS']),
        Route('/authorize', endpoint=_authorize_endpoint(provider, cimd_limiter, client_ip),
              methods=['GET', 'POST']),
        Route('/token', endpoint=_rate_limited(TokenHandler(provider, authenticator).handle,
                                               limiter, 'token', client_ip), methods=['POST', 'OPTIONS']),
        Route('/register', endpoint=_rate_limited(
            RegistrationHandler(provider, ClientRegistrationOptions(
                enabled=True, valid_scopes=list(valid_scopes) or None,
                default_scopes=list(valid_scopes) or None)).handle,
            register_limiter, 'register', client_ip), methods=['POST', 'OPTIONS']),
        Route('/revoke', endpoint=RevocationHandler(provider, authenticator).handle,
              methods=['POST', 'OPTIONS']),
        Route(provider.consent_path, endpoint=_consent_endpoint(provider), methods=['GET', 'POST']),
    ]
    return routes


def oauth_app_new(provider: OAuthProvider, **kwargs):
    """A standalone Starlette app for the authorization server (tests, small servers).

    Search: oauth starlette app standalone, test oauth authorization server
    """
    from starlette.applications import Starlette
    return Starlette(routes=oauth_routes_new(provider, **kwargs))


def oauth_redirect_uri_resolve(client, redirect_uri: AnyUrl | None) -> AnyUrl:
    """Resolve a requested redirect_uri against a client's registered URIs.

    Search: oauth redirect uri loopback any port, validate redirect uri native client

    Exact match wins. A loopback request (127.0.0.1 / [::1] / localhost, any port)
    is accepted when the client registered any loopback URI — OAuth 2.1 §7.1 for
    native clients. Otherwise the SDK's exact-match rule decides.
    """
    if redirect_uri is None:
        return client.validate_redirect_uri(None)
    if _is_loopback(redirect_uri):
        for registered in client.redirect_uris or []:
            if _loopback_same_but_port(str(redirect_uri), str(registered)):
                return redirect_uri
    return client.validate_redirect_uri(redirect_uri)


def _loopback_same_but_port(requested: str, registered: str) -> bool:
    """Only the port may differ: scheme, host, path and query must match exactly."""
    if not _is_loopback(requested) or not _is_loopback(registered):
        return False
    want, have = urlparse(requested), urlparse(registered)
    return (want.scheme.lower() == have.scheme.lower()
            and (want.hostname or '').lower() == (have.hostname or '').lower()
            and want.path == have.path and want.query == have.query)


# ── implementation details ──

def _metadata(provider: OAuthProvider, valid_scopes) -> OAuthMetadata:
    base = provider.issuer_url  # slash-less base, so endpoint paths get no double slash
    scopes = list(valid_scopes) or None
    return OAuthMetadata(
        issuer=AnyHttpUrl(getattr(provider, 'issuer_canonical', None) or base),
        authorization_endpoint=AnyHttpUrl(f'{base}/authorize'),
        token_endpoint=AnyHttpUrl(f'{base}/token'),
        registration_endpoint=AnyHttpUrl(f'{base}/register'),
        revocation_endpoint=AnyHttpUrl(f'{base}/revoke'),
        scopes_supported=scopes,
        response_types_supported=['code'],
        grant_types_supported=['authorization_code', 'refresh_token'],
        token_endpoint_auth_methods_supported=(
            ['none'] if getattr(provider, 'public_clients_only', True)
            else ['client_secret_post', 'client_secret_basic', 'none']),
        code_challenge_methods_supported=['S256'],
        client_id_metadata_document_supported=True,
        authorization_response_iss_parameter_supported=True)


def _sdk_check(installed: str) -> None:
    """Refuse an SDK whose `/revoke` turns public clients away: their tokens could not be revoked."""
    if tuple(int(part) for part in installed.split('.')[:2]) < (2, 4):
        raise RuntimeError(f'The authorization server needs mcp 2.4.1 or newer, installed is {installed}: '
                           'older versions refuse token revocation to public clients. '
                           'Python 3.11 or newer is required for it.')


def _is_loopback(uri) -> bool:
    try:
        host = urlparse(str(uri)).hostname or ''
    except ValueError:
        return False
    if host in ('localhost', '127.0.0.1', '::1'):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _authorize_endpoint(provider: OAuthProvider, cimd_limiter=None, client_ip=None):
    async def handle(request: Request):
        params = request.query_params if request.method == 'GET' else await request.form()
        def _get(key):
            value = params.get(key)
            return value if isinstance(value, str) else None
        state = _get('state')
        async def _error(code: str, description: str, redirect_to=None):
            body = {'error': code, 'error_description': description}
            if state:
                body['state'] = state
            if redirect_to:
                from urllib.parse import urlencode, urlunparse
                body['iss'] = getattr(provider, 'issuer_canonical', None) or provider.issuer_url
                parsed = urlparse(str(redirect_to))
                query = dict(parse_qs(parsed.query))
                query.update({k: [v] for k, v in body.items()})
                return RedirectResponse(urlunparse(parsed._replace(query=urlencode(query, doseq=True))),
                                        status_code=302)
            return JSONResponse(body, status_code=400)
        client_id = _get('client_id')
        if _get('response_type') != 'code':
            return await _error('unsupported_response_type', 'only response_type=code is supported')
        if not client_id:
            return await _error('invalid_request', 'client_id is required')
        if cimd_limiter is not None and client_ip is not None:
            from clacoto_tools.oauth_.oauth_cimd import oauth_cimd_is_url
            cache = getattr(provider, '_cimd_cache', None)
            # Only a first fetch costs anything: cached CIMD clients are never limited,
            # and a plain DCR client_id never triggers a fetch at all.
            if oauth_cimd_is_url(client_id) and (cache is None or cache.get(client_id) is None):
                verdict = cimd_limiter.check(f'cimd:{client_ip(request)}')
                if not verdict['allowed']:
                    return JSONResponse({'error': 'invalid_request',
                                         'error_description': 'Too many requests'},
                                        status_code=429,
                                        headers={'Retry-After': str(int(verdict['retry_after']) + 1)})
        client = await provider.get_client(client_id)
        if client is None:
            return await _error('invalid_request', f'Client ID {client_id!r} not found')
        raw_redirect = _get('redirect_uri')
        try:
            requested = AnyUrl(raw_redirect) if raw_redirect else None
        except ValidationError:
            return await _error('invalid_request', 'redirect_uri is not a valid URL')
        try:
            redirect_uri = oauth_redirect_uri_resolve(client, requested)
        except InvalidRedirectUriError as err:
            return await _error('invalid_request', err.message)
        challenge = _get('code_challenge')
        if not challenge or _get('code_challenge_method') not in (None, 'S256'):
            return await _error('invalid_request', 'PKCE code_challenge with S256 is mandatory')
        if _get('code_challenge_method') is None:
            return await _error('invalid_request', 'PKCE code_challenge_method S256 is mandatory')
        try:
            scopes = client.validate_scope(_get('scope') or None)
        except InvalidScopeError as err:
            return await _error('invalid_scope', err.message, redirect_to=redirect_uri)
        try:
            return RedirectResponse(
                await provider.authorize(client, AuthorizationParams(
                    state=state, scopes=scopes, code_challenge=challenge,
                    redirect_uri=redirect_uri,
                    redirect_uri_provided_explicitly=requested is not None,
                    resource=_get('resource'))), status_code=302)
        except AuthorizeError as err:
            return await _error(err.error, err.error_description or '', redirect_to=redirect_uri)
    return handle


def _consent_endpoint(provider: OAuthProvider):
    async def handle(request: Request):
        if request.method == 'POST':
            return await oauth_consent_post(provider, request)
        return await oauth_consent_get(provider, request)
    return handle


def _rate_limited(handler, limiter, kind: str, client_ip):
    async def handle(request: Request):
        verdict = limiter.check(f'{kind}:{client_ip(request)}')
        if not verdict['allowed']:
            return JSONResponse({'error': 'invalid_request', 'error_description': 'Too many requests'},
                                status_code=429,
                                headers={'Retry-After': str(int(verdict['retry_after']) + 1)})
        return await handler(request)
    return handle
