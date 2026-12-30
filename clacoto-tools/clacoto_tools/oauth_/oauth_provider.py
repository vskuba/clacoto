"""The SDK's `OAuthAuthorizationServerProvider` over our store: codes, tokens, login hand-off.

Search: oauth authorization server provider, implement oauth provider mcp, authorization code single use
Documentation: oauth

The SDK owns `/authorize` parsing, `/token`, `/register` and `/revoke` (see
`oauth_routes`); this class owns what the SDK leaves to the product: where clients,
codes and tokens live, who is logged in, and how a consent screen becomes a code.

Flow: `authorize()` stores a pending authorization (state, scopes, PKCE challenge,
redirect_uri, resource, CSRF token) and answers with the consent URL. The consent
route (`oauth_consent`) calls `login_user(request)`; with no user it redirects to
`login_url?next=…`, with a user it shows the consent form. On approval,
`complete_authorization` pops the pending record, mints a single-use code (60 s,
bound to client, redirect_uri, challenge and resource) and redirects to the client
with `code` + `state` + `iss` (RFC 9207).

Tokens: opaque random strings, stored hashed. Access tokens live `access_ttl`
(default 1 h). Refresh tokens rotate: exchanging one marks it `rotated` and mints a
new pair in the same family; presenting an already-rotated token again means the
token was copied, so the whole family is revoked (reuse detection). Every token
carries the `resource` (RFC 8707) and scopes it was issued for, and `load_access_token`
is also the `TokenVerifier` (`verify_token`) for the resource server.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Any, Callable
from urllib.parse import quote, urlencode, urlparse

import anyio
from pydantic import AnyHttpUrl
from mcp.server.auth.provider import (AccessToken, AuthorizationCode, AuthorizationParams,
                                       AuthorizeError, OAuthAuthorizationServerProvider, RefreshToken,
                                       RegistrationError, TokenError)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from clacoto_tools.auth_.auth_primitive import auth_token_new
from clacoto_tools.oauth_.oauth_cimd import (CIMD_TIMEOUT_SECONDS, OAuthCimdCache,
                                             oauth_cimd_client_from_metadata,
                                             oauth_cimd_fetch_metadata, oauth_cimd_is_url)
from clacoto_tools.oauth_.oauth_redirect import oauth_redirect_uri_valid
from clacoto_tools.oauth_.oauth_store import (OAUTH_ACCESS_TTL, OAUTH_CODE_TTL, OAUTH_PENDING_TTL,
                                              OAUTH_REFRESH_TTL, oauth_token_hash)


def oauth_provider_new(issuer_url: str, store, *, login_user=None, login_url: str | None = None,
                       allowed_scopes=(), access_ttl: int = OAUTH_ACCESS_TTL,
                       refresh_ttl: int = OAUTH_REFRESH_TTL, code_ttl: int = OAUTH_CODE_TTL,
                       pending_ttl: int = OAUTH_PENDING_TTL, consent_path: str = '/oauth/consent',
                       cimd_cache: OAuthCimdCache | None = None, http_get=None, resolver=None,
                       cimd_limiter=None, clock: Callable[[], float] = time.time,
                       resource_urls=(), public_clients_only: bool = True) -> 'OAuthProvider':
    """An authorization-server provider for `oauth_routes_new` / `mcp_server_new(oauth_provider=…)`.

    Search: create oauth provider, authorization server with login consent

    Args:
        issuer_url: canonical issuer, e.g. `https://mcp.example.test` (no trailing
            slash); endpoint URLs and the RFC 9207 `iss` are built from it.
        store: an `oauth_store` (memory or MySQL).
        login_user: `request -> user dict | None` (sync or async) resolving the host
            app's session; None — every consent visit goes to `login_url`.
        login_url: where an anonymous consent visit is sent, with `?next=<consent URL>`.
        allowed_scopes: scopes clients may register for and request; empty allows none.
        access_ttl / refresh_ttl / code_ttl / pending_ttl: seconds, see `oauth_store`.
        consent_path: path of the consent screen, under the issuer.
        cimd_cache / http_get / resolver: CIMD fetch knobs, see `oauth_cimd`.
        resource_urls: this deployment's resource (RFC 8707) URLs; `/authorize` refuses
            any other `resource` (`invalid_target`) and, when exactly one is configured,
            binds omitted requests to it. Empty allows any (and binds none).
        public_clients_only: DCR issues only public clients (`token_endpoint_auth_method`
            `none`, no secret) — the safest shape for Claude-style PKCE clients, since
            the SDK's `ClientAuthenticator` compares a client secret in plain text.
    """
    return OAuthProvider(issuer_url, store, login_user=login_user, login_url=login_url,
                         allowed_scopes=tuple(allowed_scopes), access_ttl=access_ttl,
                         refresh_ttl=refresh_ttl, code_ttl=code_ttl, pending_ttl=pending_ttl,
                         consent_path=consent_path, cimd_cache=cimd_cache, http_get=http_get,
                         resolver=resolver, cimd_limiter=cimd_limiter, clock=clock,
                         resource_urls=tuple(resource_urls),
                         public_clients_only=public_clients_only)


class OAuthProvider:
    """Implements the SDK provider protocol plus `verify_token` and the consent seam."""

    def __init__(self, issuer_url: str, store, *, login_user=None, login_url: str | None = None,
                 allowed_scopes=(), access_ttl: int = OAUTH_ACCESS_TTL,
                 refresh_ttl: int = OAUTH_REFRESH_TTL, code_ttl: int = OAUTH_CODE_TTL,
                 pending_ttl: int = OAUTH_PENDING_TTL, consent_path: str = '/oauth/consent',
                 cimd_cache: OAuthCimdCache | None = None, http_get=None, resolver=None,
                 cimd_limiter=None, clock: Callable[[], float] = time.time, resource_urls=(),
                 public_clients_only: bool = True):
        if not issuer_url or not str(issuer_url).startswith(('https://', 'http://')):
            raise ValueError('oauth_provider_new: issuer_url must be an http(s) URL')
        self.issuer_url = str(issuer_url).rstrip('/')
        # One canonical form (AnyHttpUrl: a root issuer gains a trailing slash,
        # a path issuer is kept as given) shared by the metadata `issuer` and
        # every `iss` parameter, so clients comparing them exactly agree.
        self.issuer_canonical = str(AnyHttpUrl(issuer_url))
        self.store = store
        self.login_user = login_user
        self.login_url = (login_url.rstrip('/') if login_url else None)
        self.allowed_scopes = tuple(allowed_scopes)
        self.access_ttl = access_ttl
        self.refresh_ttl = refresh_ttl
        self.code_ttl = code_ttl
        self.pending_ttl = pending_ttl
        self.consent_path = consent_path if consent_path.startswith('/') else f'/{consent_path}'
        self._cimd_cache = cimd_cache or OAuthCimdCache()
        # CIMD fetches get their own small limiter: an abandoned (timed-out) fetch
        # must not eat the shared anyio thread slots the whole app relies on.
        self._cimd_limiter = cimd_limiter or anyio.CapacityLimiter(4)
        self._http_get = http_get
        self._resolver = resolver
        self._clock = clock
        self.resource_urls = tuple(resource_urls)
        self.public_clients_only = public_clients_only

    # ── clients ──

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        """A DCR client from the store, or a CIMD client fetched from its URL.

        Search: load oauth client by id, get client cimd or dcr
        """
        if not client_id:
            return None
        record = await self.store.get_client(client_id)
        if record is not None:
            return _client_from_record(record)
        if oauth_cimd_is_url(client_id):
            cached = self._cimd_cache.get(client_id)
            if cached is not None:
                return cached
            try:
                from functools import partial
                # Cap the whole fetch (getaddrinfo included) even if the socket
                # deadline inside the thread is missed.
                with anyio.fail_after(CIMD_TIMEOUT_SECONDS + 1.0):
                    document = await anyio.to_thread.run_sync(partial(
                        oauth_cimd_fetch_metadata, client_id,
                        http_get=self._http_get, resolver=self._resolver),
                        abandon_on_cancel=True, limiter=self._cimd_limiter)
                client = oauth_cimd_client_from_metadata(client_id, document,
                                                         allowed_scopes=self.allowed_scopes)
            except Exception:
                return None
            self._cimd_cache.put(client_id, client)
            return client
        return None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        """Store a DCR registration; a missing scope becomes the allowed set.

        Search: register oauth client dcr, store dynamic client
        """
        scope = client_info.scope
        if scope is None:
            scope = ' '.join(self.allowed_scopes) or None
        elif self.allowed_scopes and not set(scope.split()).issubset(set(self.allowed_scopes)):
            raise RegistrationError(error='invalid_client_metadata',
                                    error_description='Requested scopes are not valid')
        for redirect_uri in client_info.redirect_uris or []:
            if not oauth_redirect_uri_valid(str(redirect_uri)):
                raise RegistrationError(error='invalid_client_metadata',
                                        error_description=f'Redirect URI is not allowed: {redirect_uri}')
        if self.public_clients_only:
            # Mutate in place: the SDK handler returns this same object, so the
            # /register response agrees with what is stored.
            client_info.token_endpoint_auth_method = 'none'
            client_info.client_secret = None
            client_info.client_secret_expires_at = None
        record = _client_to_record(client_info, scope=scope, source='dcr')
        await self.store.put_client(record)

    # ── authorize: pending + consent ──

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        """Stash the authorization request and answer with the consent URL.

        Search: authorize oauth store pending consent redirect
        """
        resource = self._bind_resource(params.resource)
        now = int(self._clock())
        pending_id = secrets.token_hex(32)
        await self.store.put_pending({
            'pending_id': pending_id, 'csrf_secret': secrets.token_urlsafe(32),
            'client_id': client.client_id,
            'params': {'state': params.state, 'scopes': list(params.scopes or []),
                       'code_challenge': params.code_challenge,
                       'redirect_uri': str(params.redirect_uri),
                       'redirect_uri_provided_explicitly': bool(params.redirect_uri_provided_explicitly),
                       'resource': resource, 'issuer': self.issuer_canonical},
            'expires_at': now + self.pending_ttl, 'created_at': now})
        return self.consent_url(pending_id)

    def _bind_resource(self, resource: str | None) -> str | None:
        """Validate `resource` against this deployment's URLs; bind omitted to the single one."""
        if not self.resource_urls:
            return resource
        if resource is None:
            if len(self.resource_urls) == 1:
                return self.resource_urls[0]
            raise AuthorizeError(error='invalid_target',
                                 error_description='resource is required (RFC 8707)')
        if not any(_same_resource(resource, allowed) for allowed in self.resource_urls):
            raise AuthorizeError(error='invalid_target',
                                 error_description=f'Unknown resource: {resource}')
        return resource

    def consent_token_for(self, pending: dict, user: dict) -> str | None:
        """HMAC of the pending record's secret over the user's stable subject — None without one.

        Search: consent csrf token for user, user bound consent token
        """
        subject = _subject_of(user)
        if subject is None:
            return None
        secret = pending.get('csrf_secret') or ''
        return hmac.new(str(secret).encode(), subject.encode(), hashlib.sha256).hexdigest()

    def consent_url(self, pending_id: str) -> str:
        """The consent screen URL for a pending authorization (under the issuer)."""
        return f'{self.issuer_url}{self.consent_path}?pending={quote(pending_id)}'

    async def load_pending(self, pending_id: str) -> dict | None:
        """The pending authorization, or None when unknown / expired (not popped).

        Search: load pending authorization consent, peek pending oauth request
        """
        if not pending_id:
            return None
        record = await self.store.peek_pending(pending_id)
        if record is None or record['expires_at'] <= int(self._clock()):
            return None
        return record

    async def resolve_user(self, request) -> dict | None:
        """`login_user(request)`, sync or async; None when no login is wired."""
        if self.login_user is None:
            return None
        result = self.login_user(request)
        if hasattr(result, '__await__'):
            return await result
        return result

    async def complete_authorization(self, pending_id: str, csrf: str, user: dict,
                                     decision: str) -> str:
        """Consume a pending authorization after consent: a code redirect, or an error one.

        Search: complete oauth authorization mint code, consent approve redirect code

        Raises:
            AuthorizeError: unknown/expired pending, bad CSRF, or a denied consent.
        """
        # Verify the user-bound token against the peeked record BEFORE popping:
        # a wrong token leaves the pending record alive for the right session.
        peeked = await self.store.peek_pending(pending_id)
        if peeked is None or peeked['expires_at'] <= int(self._clock()):
            raise AuthorizeError(error='invalid_request', error_description='Authorization request expired')
        expected = self.consent_token_for(peeked, user)
        if not csrf or expected is None or not hmac.compare_digest(expected, str(csrf)):
            raise AuthorizeError(error='invalid_request', error_description='Consent form token does not match')
        record = await self.store.pop_pending(pending_id)
        if record is None or record['expires_at'] <= int(self._clock()):
            raise AuthorizeError(error='invalid_request', error_description='Authorization request expired')
        params = record['params']
        if decision != 'approve':
            return _redirect_with(record, error='access_denied', error_description='The user declined')
        code = auth_token_new()
        now = int(self._clock())
        await self.store.put_code({
            'code_hash': oauth_token_hash(code), 'client_id': record['client_id'],
            'redirect_uri': params['redirect_uri'],
            'redirect_uri_provided_explicitly': bool(params['redirect_uri_provided_explicitly']),
            'code_challenge': params['code_challenge'], 'scopes': list(params.get('scopes') or []),
            'resource': params.get('resource'), 'subject': _subject_of(user), 'user': user or {},
            'used': False, 'family_id': None,
            'expires_at': now + self.code_ttl, 'created_at': now})
        return _redirect_with(record, code=code)

    # ── codes and tokens ──

    async def load_authorization_code(self, client: OAuthClientInformationFull,
                                      authorization_code: str) -> AuthorizationCode | None:
        record = await self.store.get_code(oauth_token_hash(authorization_code))
        if record is None or record['client_id'] != client.client_id:
            return None
        if record['expires_at'] <= int(self._clock()):
            return None
        from pydantic import AnyUrl
        return AuthorizationCode(code=authorization_code, scopes=list(record['scopes']),
                                 expires_at=float(record['expires_at']),
                                 client_id=record['client_id'],
                                 code_challenge=record['code_challenge'],
                                 redirect_uri=AnyUrl(record['redirect_uri']),
                                 redirect_uri_provided_explicitly=bool(record['redirect_uri_provided_explicitly']),
                                 resource=record.get('resource'), subject=record.get('subject'))

    async def exchange_authorization_code(self, client: OAuthClientInformationFull,
                                          authorization_code: AuthorizationCode) -> OAuthToken:
        """Consume the code once and mint the first access + refresh pair.

        Search: exchange authorization code for tokens, single use code
        """
        family_id = secrets.token_hex(32)
        record = await self.store.consume_code(oauth_token_hash(authorization_code.code), family_id)
        if record is None or record['client_id'] != client.client_id:
            raise TokenError(error='invalid_grant', error_description='authorization code already used')
        if record['expires_at'] <= int(self._clock()):
            raise TokenError(error='invalid_grant', error_description='authorization code has expired')
        if record.get('used'):
            # Replayed: the family this code already minted is revoked, like a reused refresh.
            if record.get('family_id'):
                await self._revoke_family(record['family_id'])
            raise TokenError(error='invalid_grant', error_description='authorization code already used')
        oauth, _refresh_hash = await self._mint(client.client_id, record.get('user') or {},
                                                list(record['scopes']), record.get('resource'),
                                                family_id=family_id, generation=1)
        return oauth

    async def load_refresh_token(self, client: OAuthClientInformationFull,
                                 refresh_token: str) -> RefreshToken | None:
        record = await self.store.get_token(oauth_token_hash(refresh_token))
        if record is None or record['kind'] != 'refresh' or record['client_id'] != client.client_id:
            return None
        if await self.store.is_family_revoked(record.get('family_id')):
            return None
        if record['expires_at'] and record['expires_at'] <= int(self._clock()):
            return None
        return RefreshToken(token=refresh_token, client_id=record['client_id'],
                            scopes=list(record['scopes']), expires_at=record.get('expires_at'),
                            resource=record.get('resource'), subject=record.get('subject'))

    async def exchange_refresh_token(self, client: OAuthClientInformationFull,
                                    refresh_token: RefreshToken, scopes: list[str]) -> OAuthToken:
        """Rotate: a `rotated` token presented again revokes the whole family.

        Search: rotate refresh token reuse detection, refresh token family
        """
        record = await self.store.get_token(oauth_token_hash(refresh_token.token))
        if record is None or record['kind'] != 'refresh' or record['client_id'] != client.client_id:
            raise TokenError(error='invalid_grant', error_description='refresh token does not exist')
        if record['state'] == 'rotated':
            await self._revoke_family(record['family_id'])
            raise TokenError(error='invalid_grant', error_description='refresh token already used')
        if record['state'] != 'active' or (record['expires_at'] and record['expires_at'] <= int(self._clock())):
            raise TokenError(error='invalid_grant', error_description='refresh token is not active')
        # Compare-and-set BEFORE minting: only one concurrent exchange wins.
        if not await self.store.rotate_token(record['token_hash'], None):
            await self._revoke_family(record['family_id'])
            raise TokenError(error='invalid_grant', error_description='refresh token already used')
        oauth, refresh_hash = await self._mint(client.client_id, record.get('user') or {},
                                               list(scopes), record.get('resource'),
                                               family_id=record['family_id'],
                                               generation=int(record['generation']) + 1)
        await self.store.update_token(record['token_hash'], {'replaced_by': refresh_hash})
        return oauth

    async def load_access_token(self, token: str) -> AccessToken | None:
        record = await self.store.get_token(oauth_token_hash(token))
        if record is None or record['kind'] != 'access' or record['state'] != 'active':
            return None
        if await self.store.is_family_revoked(record.get('family_id')):
            return None
        if record['expires_at'] and record['expires_at'] <= int(self._clock()):
            return None
        return AccessToken(token=token, client_id=record['client_id'], scopes=list(record['scopes']),
                           expires_at=record.get('expires_at'), resource=record.get('resource'),
                           subject=record.get('subject'), claims=dict(record.get('user') or {}))

    async def verify_token(self, token: str) -> AccessToken | None:
        """The `TokenVerifier` view: same check as `load_access_token`, for the resource server."""
        return await self.load_access_token(token)

    async def revoke_token(self, token) -> None:
        """Revoke the whole family (RFC 7009): either token of a pair takes both down."""
        record = await self.store.get_token(oauth_token_hash(token.token))
        if record is None:
            return
        await self._revoke_family(record['family_id'])

    async def exchange_identity_assertion(self, client, params):
        raise TokenError(error='unsupported_grant_type',
                         error_description='The JWT bearer grant is not supported by this authorization server')

    # ── implementation details ──

    async def _mint(self, client_id: str, user: dict, scopes: list[str], resource,
                    *, family_id: str, generation: int) -> tuple[OAuthToken, str]:
        now = int(self._clock())
        access, refresh = auth_token_new(), auth_token_new()
        access_hash, refresh_hash = oauth_token_hash(access), oauth_token_hash(refresh)
        await self.store.put_token({
            'token_hash': access_hash, 'kind': 'access', 'client_id': client_id,
            'subject': _subject_of(user), 'user': user or {}, 'scopes': list(scopes),
            'resource': resource, 'expires_at': now + self.access_ttl, 'family_id': family_id,
            'generation': generation, 'state': 'active', 'replaced_by': None, 'created_at': now})
        await self.store.put_token({
            'token_hash': refresh_hash, 'kind': 'refresh', 'client_id': client_id,
            'subject': _subject_of(user), 'user': user or {}, 'scopes': list(scopes),
            'resource': resource, 'expires_at': now + self.refresh_ttl, 'family_id': family_id,
            'generation': generation, 'state': 'active', 'replaced_by': None, 'created_at': now})
        # A family revoked while this pair was minting: give it up, durably.
        if await self.store.is_family_revoked(family_id):
            await self.store.update_token(access_hash, {'state': 'revoked'})
            await self.store.update_token(refresh_hash, {'state': 'revoked'})
            raise TokenError(error='invalid_grant', error_description='token family was revoked')
        oauth = OAuthToken(access_token=access, token_type='Bearer', expires_in=self.access_ttl,
                           scope=' '.join(scopes) or None, refresh_token=refresh)
        return oauth, refresh_hash

    async def _revoke_family(self, family_id: str) -> None:
        # Marker first: a mint in flight sees it and gives up, no polling needed.
        await self.store.mark_family_revoked(family_id)
        for record in await self.store.tokens_in_family(family_id):
            if record['state'] == 'active':
                await self.store.update_token(record['token_hash'], {'state': 'revoked'})


def _subject_of(user: dict | None) -> str | None:
    # Stable subject only: `id` / `subject` — names and emails can change or repeat.
    if not isinstance(user, dict):
        return None
    value = user.get('id') or user.get('subject')
    return str(value) if value else None


def _same_resource(first: str, second: str) -> bool:
    """Canonical URL comparison: trailing slash and default port do not matter."""
    from pydantic import AnyHttpUrl, ValidationError
    try:
        return str(AnyHttpUrl(first)).removesuffix('/') == str(AnyHttpUrl(second)).removesuffix('/')
    except ValidationError:
        return False


def _redirect_with(record: dict, **params) -> str:
    from urllib.parse import parse_qsl, urlunparse
    parsed = urlparse(record['params']['redirect_uri'])
    query = parse_qsl(parsed.query, keep_blank_values=True)
    for key, value in params.items():
        if value is not None:
            query.append((key, str(value)))
    if record['params'].get('state') is not None:
        query.append(('state', str(record['params']['state'])))
    issuer = record.get('_issuer') or record['params'].get('issuer')
    if issuer:
        query.append(('iss', str(issuer)))
    return urlunparse(parsed._replace(query=urlencode(query)))


def _client_to_record(client_info: OAuthClientInformationFull, *, scope: str | None,
                      source: str) -> dict:
    dumped = client_info.model_dump(mode='json')
    redirect_uris = [str(item) for item in (dumped.get('redirect_uris') or [])]
    record = {
        'client_id': client_info.client_id, 'client_name': dumped.get('client_name'),
        'client_uri': dumped.get('client_uri'), 'logo_uri': dumped.get('logo_uri'),
        'contacts': list(dumped.get('contacts') or []), 'tos_uri': dumped.get('tos_uri'),
        'policy_uri': dumped.get('policy_uri'), 'jwks_uri': dumped.get('jwks_uri'),
        'jwks': dumped.get('jwks'), 'software_id': dumped.get('software_id'),
        'software_version': dumped.get('software_version'),
        'application_type': dumped.get('application_type'),
        'token_endpoint_auth_method': dumped.get('token_endpoint_auth_method'),
        'grant_types': list(dumped.get('grant_types') or []),
        'response_types': list(dumped.get('response_types') or []),
        'scope': scope, 'redirect_uris': redirect_uris,
        'client_secret': dumped.get('client_secret'),
        'client_secret_expires_at': dumped.get('client_secret_expires_at'),
        'client_id_issued_at': dumped.get('client_id_issued_at'), 'source': source,
        'extra': {key: value for key, value in dumped.items()
                  if key not in ('client_id', 'client_name', 'client_uri', 'logo_uri', 'contacts',
                                 'tos_uri', 'policy_uri', 'jwks_uri', 'jwks', 'software_id',
                                 'software_version', 'application_type',
                                 'token_endpoint_auth_method', 'grant_types', 'response_types',
                                 'scope', 'redirect_uris', 'client_secret',
                                 'client_secret_expires_at', 'client_id_issued_at', 'issuer')},
        'created_at': int(time.time())}
    return record


def _client_from_record(record: dict) -> OAuthClientInformationFull:
    fields = {key: record.get(key) for key in (
        'client_id', 'client_name', 'client_uri', 'logo_uri', 'contacts', 'tos_uri',
        'policy_uri', 'jwks_uri', 'jwks', 'software_id', 'software_version',
        'application_type', 'token_endpoint_auth_method', 'grant_types', 'response_types',
        'scope', 'redirect_uris', 'client_secret', 'client_secret_expires_at',
        'client_id_issued_at')}
    fields.update(record.get('extra') or {})
    return OAuthClientInformationFull.model_validate(fields)
