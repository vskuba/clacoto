"""Checks for the OAuth flow end-to-end over the AS app: no network, CIMD fetch mocked."""
import sys
from pathlib import Path

_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import asyncio
import base64
import hashlib
import json
import re
from urllib.parse import parse_qs, urlparse

import pytest
from starlette.testclient import TestClient

from clacoto_tools.mcp_.mcp_limit import mcp_limit_new, mcp_limit_store_new_memory
from clacoto_tools.oauth_.oauth_provider import oauth_provider_new
from clacoto_tools.oauth_.oauth_routes import oauth_app_new
from clacoto_tools.oauth_.oauth_store import oauth_store_new_memory

ISSUER = 'https://mcp.example.test'
CLAUDE_CALLBACK = 'https://claude.ai/api/mcp/auth_callback'
RESOURCE = 'https://mcp.example.test/mcp'
VERIFIER = 'a-very-long-code-verifier-value-0123456789abcdef'


def _challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')


def _provider(**kwargs):
    kwargs.setdefault('login_user', lambda request: {'id': 'user-1', 'email': 'user@example.test'})
    kwargs.setdefault('allowed_scopes', ['read', 'write'])
    return oauth_provider_new(ISSUER, oauth_store_new_memory(), **kwargs)


def _client(app=None, **kwargs):
    if app is not None:
        return TestClient(app, follow_redirects=False)
    return TestClient(oauth_app_new(_provider(**kwargs), valid_scopes=['read', 'write']),
                      follow_redirects=False)


def _register(client, redirect_uris, **extra):
    body = {'redirect_uris': redirect_uris, 'token_endpoint_auth_method': 'none',
            'grant_types': ['authorization_code', 'refresh_token'], 'response_types': ['code'],
            'scope': 'read', **extra}
    response = client.post('/register', json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _authorize_url(client_id, redirect_uri, **extra):
    params = {'client_id': client_id, 'redirect_uri': redirect_uri, 'response_type': 'code',
              'code_challenge': _challenge(VERIFIER), 'code_challenge_method': 'S256',
              'state': 'state-1', 'scope': 'read', 'resource': RESOURCE}
    params.update(extra)
    from urllib.parse import urlencode
    return f'/authorize?{urlencode(params)}'


def _consent_csrf(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match, response.text
    return match.group(1)


def _flow(client, redirect_uri, **extra):
    """Register + authorize + consent approve; return the code from the final redirect."""
    registration = _register(client, [redirect_uri], **extra)
    response = client.get(_authorize_url(registration['client_id'], redirect_uri))
    assert response.status_code == 302 and '/oauth/consent?pending=' in response.headers['location'], response.text
    pending = parse_qs(urlparse(response.headers['location']).query)['pending'][0]
    consent = client.get(f'/oauth/consent?pending={pending}')
    assert consent.status_code == 200, consent.text
    response = client.post(f'/oauth/consent?pending={pending}',
                           data={'pending': pending, 'csrf_token': _consent_csrf(consent),
                                 'decision': 'approve'})
    assert response.status_code == 302, response.text
    query = parse_qs(urlparse(response.headers['location']).query)
    assert query['state'] == ['state-1'] and query['iss'] == [ISSUER + '/']  # canonical AnyHttpUrl form
    return registration, query['code'][0]


def _token(client, registration, code, redirect_uri=CLAUDE_CALLBACK, verifier=VERIFIER, **extra):
    return client.post('/token', data={'grant_type': 'authorization_code', 'code': code,
                                       'redirect_uri': redirect_uri,
                                       'client_id': registration['client_id'],
                                       'code_verifier': verifier, **extra})


def test_metadata_advertises_cimd_iss_and_endpoints():
    with _client(oauth_app_new(_provider(), valid_scopes=['read'])) as client:
        response = client.get('/.well-known/oauth-authorization-server')
    assert response.status_code == 200
    body = response.json()
    assert body['client_id_metadata_document_supported'] is True
    assert body['authorization_response_iss_parameter_supported'] is True
    assert body['code_challenge_methods_supported'] == ['S256']
    assert body['registration_endpoint'].endswith('/register')
    assert body['revocation_endpoint'].endswith('/revoke')
    assert body['scopes_supported'] == ['read']


def test_metadata_issuer_matches_iss_and_sdk_validates_it():
    """One canonical issuer string: metadata `issuer` and the redirect `iss` agree exactly."""
    from mcp.client.auth.utils import validate_authorization_response_iss
    from mcp.shared.auth import OAuthMetadata
    with _client(oauth_app_new(_provider(), valid_scopes=['read', 'write'])) as client:
        body = client.get('/.well-known/oauth-authorization-server').json()
        assert body['issuer'] == ISSUER + '/'
        metadata = OAuthMetadata.model_validate(body)
        registration = _register(client, [CLAUDE_CALLBACK])
        response = client.get(_authorize_url(registration['client_id'], CLAUDE_CALLBACK))
        pending = parse_qs(urlparse(response.headers['location']).query)['pending'][0]
        consent = client.get(f'/oauth/consent?pending={pending}')
        response = client.post(f'/oauth/consent?pending={pending}',
                               data={'pending': pending, 'csrf_token': _consent_csrf(consent),
                                     'decision': 'approve'})
        iss = parse_qs(urlparse(response.headers['location']).query)['iss'][0]
        assert iss == str(metadata.issuer)
        validate_authorization_response_iss(iss, metadata)  # the SDK client's own check


def test_authorize_error_redirect_carries_iss():
    with _client(oauth_app_new(_provider(), valid_scopes=['read', 'write'])) as client:
        registration = _register(client, [CLAUDE_CALLBACK])  # registered for scope read only
        response = client.get(_authorize_url(registration['client_id'], CLAUDE_CALLBACK,
                                             scope='write'))
    assert response.status_code == 302
    query = parse_qs(urlparse(response.headers['location']).query)
    assert query['error'] == ['invalid_scope'] and query['iss'] == [ISSUER + '/']
    assert query['state'] == ['state-1']


def test_issuer_with_path_keeps_endpoints_and_iss_single_slashed():
    from clacoto_tools.oauth_.oauth_provider import _redirect_with
    provider = oauth_provider_new('https://mcp.example.test/oauth', oauth_store_new_memory())
    assert provider.issuer_canonical == 'https://mcp.example.test/oauth'
    with _client(oauth_app_new(provider, valid_scopes=['read'])) as client:
        body = client.get('/.well-known/oauth-authorization-server').json()
    assert body['issuer'] == 'https://mcp.example.test/oauth'
    assert body['authorization_endpoint'] == 'https://mcp.example.test/oauth/authorize'
    assert body['token_endpoint'] == 'https://mcp.example.test/oauth/token'
    record = {'params': {'redirect_uri': CLAUDE_CALLBACK, 'state': 's1',
                         'issuer': provider.issuer_canonical}}
    query = parse_qs(urlparse(_redirect_with(record, code='c1')).query)
    assert query['iss'] == ['https://mcp.example.test/oauth']


def test_full_flow_code_pkce_and_refresh_rotation():
    with _client(oauth_app_new(_provider(), valid_scopes=['read', 'write'])) as client:
        registration, code = _flow(client, CLAUDE_CALLBACK, client_name='Claude Test')
        response = _token(client, registration, code)
        assert response.status_code == 200, response.text
        tokens = response.json()
        assert tokens['token_type'] == 'Bearer' and tokens['refresh_token']
        assert tokens['expires_in'] == 3600
        # Refresh rotation: old refresh token works once, then reuse revokes the family.
        # (A reused code is covered by test_reused_code_single_use; replaying it here
        # would revoke the family before the refresh step.)
        rotated = client.post('/token', data={'grant_type': 'refresh_token',
                                              'refresh_token': tokens['refresh_token'],
                                              'client_id': registration['client_id']})
        assert rotated.status_code == 200, rotated.text
        assert rotated.json()['access_token'] != tokens['access_token']
        assert rotated.json()['refresh_token'] != tokens['refresh_token']
        reused = client.post('/token', data={'grant_type': 'refresh_token',
                                             'refresh_token': tokens['refresh_token'],
                                             'client_id': registration['client_id']})
        assert reused.json()['error'] == 'invalid_grant'
        family_dead = client.post('/token', data={'grant_type': 'refresh_token',
                                                  'refresh_token': rotated.json()['refresh_token'],
                                                  'client_id': registration['client_id']})
        assert family_dead.json()['error'] == 'invalid_grant'


def test_wrong_pkce_verifier_and_redirect_mismatch():
    with _client(oauth_app_new(_provider(), valid_scopes=['read'])) as client:
        registration, code = _flow(client, CLAUDE_CALLBACK)
        assert _token(client, registration, code, verifier='wrong-verifier-value-0123456789abcdef').json()['error'] == 'invalid_grant'
        assert _token(client, registration, code, redirect_uri='https://claude.ai/other').json()['error'] == 'invalid_request'


def test_consent_post_without_csrf_refused_and_unknown_pending():
    with _client(oauth_app_new(_provider(), valid_scopes=['read'])) as client:
        registration = _register(client, [CLAUDE_CALLBACK])
        response = client.get(_authorize_url(registration['client_id'], CLAUDE_CALLBACK))
        pending = parse_qs(urlparse(response.headers['location']).query)['pending'][0]
        response = client.post(f'/oauth/consent?pending={pending}',
                               data={'pending': pending, 'csrf_token': 'forged', 'decision': 'approve'})
        assert response.status_code == 400 and response.json()['error'] == 'invalid_request'
        assert client.get('/oauth/consent?pending=nope').status_code == 400


def test_loopback_any_port_accepted_and_claude_callback_accepted():
    with _client(oauth_app_new(_provider(), valid_scopes=['read'])) as client:
        registration = _register(client, ['http://127.0.0.1:8000/callback'])
        response = client.get(_authorize_url(registration['client_id'], 'http://127.0.0.1:9999/callback'))
        assert response.status_code == 302 and '/oauth/consent' in response.headers['location']
        # Token exchange uses the same (non-registered) port the client sent at authorize.
        pending = parse_qs(urlparse(response.headers['location']).query)['pending'][0]
        consent = client.get(f'/oauth/consent?pending={pending}')
        done = client.post(f'/oauth/consent?pending={pending}',
                           data={'pending': pending, 'csrf_token': _consent_csrf(consent),
                                 'decision': 'approve'})
        code = parse_qs(urlparse(done.headers['location']).query)['code'][0]
        assert _token(client, registration, code, redirect_uri='http://127.0.0.1:9999/callback').status_code == 200
        # A non-loopback redirect is still exact-match only.
        assert client.get(_authorize_url(registration['client_id'], 'https://example.test/callback')).status_code == 400


def test_expired_code_refused():
    provider = _provider()
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        registration, _code = _flow(client, CLAUDE_CALLBACK)
        from clacoto_tools.oauth_.oauth_store import oauth_token_hash
        # Put a code that already expired; the handler answers invalid_grant.
        asyncio.run(provider.store.put_code({
            'code_hash': oauth_token_hash('expired-code'), 'client_id': registration['client_id'],
            'redirect_uri': CLAUDE_CALLBACK, 'redirect_uri_provided_explicitly': True,
            'code_challenge': _challenge(VERIFIER), 'scopes': ['read'], 'resource': RESOURCE,
            'subject': 'user-1', 'user': {'id': 'user-1'}, 'expires_at': 1, 'created_at': 1}))
        assert _token(client, registration, 'expired-code').json()['error'] == 'invalid_grant'


def test_cimd_client_authorizes_and_private_ip_refused():
    document = {'client_name': 'CIMD Client',
                'redirect_uris': [CLAUDE_CALLBACK], 'token_endpoint_auth_method': 'none',
                'scope': 'read'}
    provider = oauth_provider_new(
        ISSUER, oauth_store_new_memory(), login_user=lambda request: {'id': 'user-1'},
        allowed_scopes=['read'],
        http_get=lambda url: json.dumps(document).encode(),
        resolver=lambda host: ['93.184.216.34'])
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        response = client.get(_authorize_url('https://client.example.test/client.json', CLAUDE_CALLBACK))
        assert response.status_code == 302 and '/oauth/consent' in response.headers['location']
    provider = oauth_provider_new(
        ISSUER, oauth_store_new_memory(), login_user=lambda request: {'id': 'user-1'},
        allowed_scopes=['read'], http_get=lambda url: json.dumps(document).encode(),
        resolver=lambda host: ['10.0.0.1'])
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        assert client.get(_authorize_url('https://client.example.test/client.json', CLAUDE_CALLBACK)).status_code == 400


def test_cimd_fetch_uses_its_own_limiter_not_the_shared_one():
    import anyio
    document = {'client_name': 'CIMD Client', 'redirect_uris': [CLAUDE_CALLBACK],
                'token_endpoint_auth_method': 'none', 'scope': 'read'}
    own = anyio.CapacityLimiter(1)
    provider = oauth_provider_new(
        ISSUER, oauth_store_new_memory(), login_user=lambda request: {'id': 'user-1'},
        allowed_scopes=['read'], http_get=lambda url: json.dumps(document).encode(),
        resolver=lambda host: ['93.184.216.34'], cimd_limiter=own)
    assert provider._cimd_limiter is own
    assert own.total_tokens == 1
    default = _provider()
    assert isinstance(default._cimd_limiter, anyio.CapacityLimiter)
    assert default._cimd_limiter.total_tokens == 4
    assert default._cimd_limiter is not _provider()._cimd_limiter  # per-provider, not shared


def test_authorize_rate_limits_only_uncached_cimd_urls():
    document = {'client_name': 'CIMD Client', 'redirect_uris': [CLAUDE_CALLBACK],
                'token_endpoint_auth_method': 'none', 'scope': 'read'}
    calls = []

    def http_get(url):
        calls.append(url)
        return json.dumps(document).encode()

    provider = oauth_provider_new(
        ISSUER, oauth_store_new_memory(), login_user=lambda request: {'id': 'user-1'},
        allowed_scopes=['read'], http_get=http_get, resolver=lambda host: ['93.184.216.34'])
    with TestClient(oauth_app_new(provider, valid_scopes=['read'], cimd_rate=0.01, cimd_burst=1,
                                  client_ip=lambda request: '203.0.113.9'),
                    follow_redirects=False) as client:
        url = _authorize_url('https://client.example.test/client.json', CLAUDE_CALLBACK)
        assert client.get(url).status_code == 302  # first fetch: cached afterwards
        assert len(calls) == 1
        # A different (uncached) CIMD URL from the same IP is over the bucket — no fetch.
        other = _authorize_url('https://other.example.test/client.json', CLAUDE_CALLBACK)
        assert client.get(other).status_code == 429
        assert len(calls) == 1
        # The cached URL is never limited, even with a spent bucket.
        assert client.get(url).status_code == 302
        assert len(calls) == 1


def test_token_and_register_rate_limited_per_ip():
    limiter = mcp_limit_new(rate=1.0, burst=1, store=mcp_limit_store_new_memory())
    provider = _provider()
    with TestClient(oauth_app_new(provider, valid_scopes=['read'], limiter=limiter),
                    follow_redirects=False) as client:
        assert client.post('/register', json={'redirect_uris': [CLAUDE_CALLBACK],
                                              'token_endpoint_auth_method': 'none'}).status_code == 201
        assert client.post('/register', json={'redirect_uris': [CLAUDE_CALLBACK],
                                              'token_endpoint_auth_method': 'none'}).status_code == 429


def test_oauth_verifier_resource_and_caller_claims():
    from clacoto_tools.mcp_.mcp_auth import mcp_auth_oauth_verifier_new
    provider = _provider()
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        registration, code = _flow(client, CLAUDE_CALLBACK)
        tokens = _token(client, registration, code).json()
    verifier = mcp_auth_oauth_verifier_new(provider, RESOURCE)
    access = asyncio.run(verifier.verify_token(tokens['access_token']))
    assert access is not None and access.claims['id'] == 'user-1' and access.resource == RESOURCE
    assert asyncio.run(verifier.verify_token('unknown')) is None
    other = mcp_auth_oauth_verifier_new(provider, 'https://other.example.test/mcp')
    assert asyncio.run(other.verify_token(tokens['access_token'])) is None


def test_mcp_server_new_with_oauth_provider_pairs_auth_settings():
    from clacoto_tools.mcp_.mcp_server import mcp_server_new
    provider = _provider()
    server = mcp_server_new('notes', '0.1', hosts=['mcp.example.test'],
                            oauth_provider=provider, resource_url=RESOURCE, scopes=['read'])
    auth = server.settings.auth
    assert str(auth.issuer_url).startswith('https://mcp.example.test')
    assert str(auth.resource_server_url).rstrip('/') == RESOURCE
    assert auth.validate_token_resource is True
    assert auth.client_registration_options.enabled is True
    assert auth.revocation_options.enabled is True
    assert server._token_verifier is not None  # SDK ProviderTokenVerifier over the provider
    with pytest.raises(ValueError, match='either a verifier or an oauth_provider'):
        mcp_server_new('notes', '0.1', hosts=['mcp.example.test'], oauth_provider=provider,
                       verifier=__import__('clacoto_tools.mcp_.mcp_auth', fromlist=['mcp_auth_verifier_new']).mcp_auth_verifier_new(lambda k: None))


def test_consent_csrf_bound_to_user_and_origin():
    def login_by_header(request):
        return {'id': request.headers.get('x-user') or 'user-1'}
    provider = oauth_provider_new(ISSUER, oauth_store_new_memory(), login_user=login_by_header,
                                  allowed_scopes=['read'])
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        registration = _register(client, [CLAUDE_CALLBACK])
        response = client.get(_authorize_url(registration['client_id'], CLAUDE_CALLBACK))
        pending = parse_qs(urlparse(response.headers['location']).query)['pending'][0]
        consent_a = client.get(f'/oauth/consent?pending={pending}', headers={'x-user': 'user-a'})
        assert consent_a.status_code == 200, consent_a.text
        csrf_a = _consent_csrf(consent_a)
        # The same token rendered for user A must not work in user B's session.
        posted_b = client.post(f'/oauth/consent?pending={pending}',
                               data={'pending': pending, 'csrf_token': csrf_a, 'decision': 'approve'},
                               headers={'x-user': 'user-b'})
        assert posted_b.status_code == 400, posted_b.text
        # A foreign Origin (cross-site POST) is refused even for the right user.
        posted_origin = client.post(f'/oauth/consent?pending={pending}',
                                    data={'pending': pending, 'csrf_token': csrf_a, 'decision': 'approve'},
                                    headers={'x-user': 'user-a', 'Origin': 'https://evil.example.test'})
        assert posted_origin.status_code == 400, posted_origin.text
        # The pending record survived both refusals; user A can still approve.
        done = client.post(f'/oauth/consent?pending={pending}',
                           data={'pending': pending, 'csrf_token': csrf_a, 'decision': 'approve'},
                           headers={'x-user': 'user-a'})
        assert done.status_code == 302, done.text


def test_consent_responses_have_security_headers():
    with _client(oauth_app_new(_provider(), valid_scopes=['read'])) as client:
        registration = _register(client, [CLAUDE_CALLBACK])
        response = client.get(_authorize_url(registration['client_id'], CLAUDE_CALLBACK))
        pending = parse_qs(urlparse(response.headers['location']).query)['pending'][0]
        consent = client.get(f'/oauth/consent?pending={pending}')
        assert consent.status_code == 200
        assert consent.headers['Content-Security-Policy'] == "frame-ancestors 'none'"
        assert 'form-action' not in consent.headers['Content-Security-Policy']
        assert consent.headers['X-Frame-Options'] == 'DENY'
        assert consent.headers['Cache-Control'] == 'no-store'
        assert consent.headers['Referrer-Policy'] == 'same-origin'


def test_refresh_rotation_concurrent_memory_store():
    from mcp.server.auth.provider import RefreshToken
    provider = _provider()
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        registration, code = _flow(client, CLAUDE_CALLBACK)
        tokens = _token(client, registration, code).json()

        async def scenario():
            refresh = RefreshToken(token=tokens['refresh_token'], client_id=registration['client_id'],
                                   scopes=['read'])
            client_record = await provider.get_client(registration['client_id'])
            results = await asyncio.gather(
                provider.exchange_refresh_token(client_record, refresh, ['read']),
                provider.exchange_refresh_token(client_record, refresh, ['read']),
                return_exceptions=True)
            assert sum(1 for item in results if not isinstance(item, Exception)) == 1, results
            assert sum(1 for item in results if isinstance(item, Exception)) == 1, results
            winner = next(item for item in results if not isinstance(item, Exception))
            # The loser treated the race as reuse: the whole family (winner's pair too) is dead.
            assert await provider.load_access_token(winner.access_token) is None
            return winner
        winner = asyncio.run(scenario())
        assert winner.refresh_token != tokens['refresh_token']


def test_token_without_resource_refused_by_verifier():
    from clacoto_tools.mcp_.mcp_auth import mcp_auth_oauth_verifier_new
    from clacoto_tools.oauth_.oauth_store import oauth_token_hash
    provider = _provider()
    asyncio.run(provider.store.put_token({
        'token_hash': oauth_token_hash('no-resource-token'), 'kind': 'access',
        'client_id': 'c1', 'subject': 'user-1', 'user': {'id': 'user-1'}, 'scopes': ['read'],
        'resource': None, 'expires_at': 9999999999, 'family_id': 'f1', 'generation': 1,
        'state': 'active', 'replaced_by': None, 'created_at': 1}))
    verifier = mcp_auth_oauth_verifier_new(provider, RESOURCE)
    assert asyncio.run(verifier.verify_token('no-resource-token')) is None


def test_authorize_binds_single_configured_resource_and_rejects_unknown():
    provider = oauth_provider_new(ISSUER, oauth_store_new_memory(),
                                  login_user=lambda request: {'id': 'user-1'},
                                  allowed_scopes=['read'], resource_urls=[RESOURCE])
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        registration = _register(client, [CLAUDE_CALLBACK])
        # No resource in the request: exactly one configured resource -> bound to it.
        params = {'client_id': registration['client_id'], 'redirect_uri': CLAUDE_CALLBACK,
                  'response_type': 'code', 'code_challenge': _challenge(VERIFIER),
                  'code_challenge_method': 'S256', 'state': 'state-1', 'scope': 'read'}
        from urllib.parse import urlencode
        response = client.get(f'/authorize?{urlencode(params)}')
        assert response.status_code == 302 and '/oauth/consent' in response.headers['location']
        pending = parse_qs(urlparse(response.headers['location']).query)['pending'][0]
        consent = client.get(f'/oauth/consent?pending={pending}')
        done = client.post(f'/oauth/consent?pending={pending}',
                           data={'pending': pending, 'csrf_token': _consent_csrf(consent),
                                 'decision': 'approve'})
        code = parse_qs(urlparse(done.headers['location']).query)['code'][0]
        tokens = _token(client, registration, code).json()
        assert asyncio.run(provider.load_access_token(tokens['access_token'])).resource == RESOURCE
        # An unknown resource is refused before consent.
        response = client.get(_authorize_url(registration['client_id'], CLAUDE_CALLBACK,
                                             resource='https://other.example.test/mcp'))
        assert response.status_code == 302
        assert 'invalid_target' in urlparse(response.headers['location']).query


def test_sdk_bearer_backend_refuses_token_without_resource():
    from pydantic import AnyHttpUrl
    from starlette.requests import HTTPConnection
    from mcp.server.auth.middleware.bearer_auth import BearerAuthBackend
    from clacoto_tools.mcp_.mcp_server import mcp_server_new
    from clacoto_tools.oauth_.oauth_store import oauth_token_hash
    provider = _provider()
    asyncio.run(provider.store.put_token({
        'token_hash': oauth_token_hash('no-resource-token'), 'kind': 'access',
        'client_id': 'c1', 'subject': 'user-1', 'user': {'id': 'user-1'}, 'scopes': ['read'],
        'resource': None, 'expires_at': 9999999999, 'family_id': 'f1', 'generation': 1,
        'state': 'active', 'replaced_by': None, 'created_at': 1}))
    server = mcp_server_new('notes', '0.1', hosts=['mcp.example.test'],
                            oauth_provider=provider, resource_url=RESOURCE, scopes=['read'])
    backend = BearerAuthBackend(server._token_verifier, resource_server_url=AnyHttpUrl(RESOURCE))
    conn = HTTPConnection({'type': 'http', 'method': 'GET', 'path': '/mcp',
                           'headers': [(b'authorization', b'Bearer no-resource-token')]})
    assert asyncio.run(backend.authenticate(conn)) is None


def test_dcr_redirect_uri_scheme_rules():
    with _client(oauth_app_new(_provider(), valid_scopes=['read'],
                               limiter=mcp_limit_new(rate=1000.0, burst=1000.0))) as client:
        for bad in ('javascript:alert(1)', 'data:text/plain,x', 'file:///etc/passwd', 'vbscript:x',
                    'blob:https://x.test/1', 'http://example.test/cb', 'https://example.test/cb#frag',
                    'https://user@example.test/cb', 'http://example.test/cb'):
            response = client.post('/register', json={'redirect_uris': [bad],
                                                      'token_endpoint_auth_method': 'none',
                                                      'grant_types': ['authorization_code'],
                                                      'response_types': ['code'], 'scope': 'read'})
            assert response.status_code == 400, (bad, response.text)
        for good in ('https://example.test/cb', 'http://127.0.0.1:8000/cb', 'cursor://app/cb',
                     'com.example.app:/cb'):
            response = client.post('/register', json={'redirect_uris': [good],
                                                      'token_endpoint_auth_method': 'none',
                                                      'grant_types': ['authorization_code'],
                                                      'response_types': ['code'], 'scope': 'read'})
            assert response.status_code == 201, (good, response.text)


def test_loopback_match_only_port_varies():
    with _client(oauth_app_new(_provider(), valid_scopes=['read'])) as client:
        registration = _register(client, ['http://127.0.0.1:8000/callback?x=1'])
        ok = client.get(_authorize_url(registration['client_id'],
                                       'http://127.0.0.1:9999/callback?x=1'))
        assert ok.status_code == 302 and '/oauth/consent' in ok.headers['location']
        for bad in ('http://127.0.0.1:9999/other?x=1', 'http://127.0.0.1:9999/callback?x=2',
                    'https://127.0.0.1:9999/callback?x=1'):
            assert client.get(_authorize_url(registration['client_id'], bad)).status_code == 400, bad


def test_revoke_whole_family_and_replayed_code_revokes_family():
    provider = _provider()
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        registration, code = _flow(client, CLAUDE_CALLBACK)
        tokens = _token(client, registration, code).json()
        # Revoking the refresh token kills the access token too.
        client.post('/revoke', data={'token': tokens['refresh_token'],
                                     'client_id': registration['client_id']})
        assert asyncio.run(provider.load_access_token(tokens['access_token'])) is None
        # Replaying a code after a successful exchange kills the family from that code.
        registration2, code2 = _flow(client, CLAUDE_CALLBACK)
        tokens2 = _token(client, registration2, code2).json()
        assert _token(client, registration2, code2).json()['error'] == 'invalid_grant'
        assert asyncio.run(provider.load_access_token(tokens2['access_token'])) is None


def test_rate_limit_client_ip_callable():
    limiter = mcp_limit_new(rate=1.0, burst=1, store=mcp_limit_store_new_memory())
    provider = _provider()
    with TestClient(oauth_app_new(provider, valid_scopes=['read'], limiter=limiter,
                                  client_ip=lambda request: request.headers.get('x-client-ip', 'unknown')),
                    follow_redirects=False) as client:
        body = {'redirect_uris': [CLAUDE_CALLBACK], 'token_endpoint_auth_method': 'none'}
        assert client.post('/register', json=body, headers={'x-client-ip': '203.0.113.1'}).status_code == 201
        assert client.post('/register', json=body, headers={'x-client-ip': '203.0.113.2'}).status_code == 201
        assert client.post('/register', json=body, headers={'x-client-ip': '203.0.113.1'}).status_code == 429


def test_dcr_public_clients_only_drops_secret():
    provider = oauth_provider_new(ISSUER, oauth_store_new_memory(),
                                  login_user=lambda request: {'id': 'user-1'},
                                  allowed_scopes=['read'], public_clients_only=True)
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        response = client.post('/register', json={'redirect_uris': [CLAUDE_CALLBACK],
                                                  'token_endpoint_auth_method': 'client_secret_post',
                                                  'grant_types': ['authorization_code'],
                                                  'response_types': ['code'], 'scope': 'read'})
        assert response.status_code == 201, response.text
        # The SDK handler echoes the request; the stored record is public only.
        stored = asyncio.run(provider.store.get_client(response.json()['client_id']))
        assert stored['token_endpoint_auth_method'] == 'none' and not stored.get('client_secret')


def test_reused_code_single_use():
    with _client(oauth_app_new(_provider(), valid_scopes=['read'])) as client:
        registration, code = _flow(client, CLAUDE_CALLBACK)
        assert _token(client, registration, code).status_code == 200
        assert _token(client, registration, code).json()['error'] == 'invalid_grant'


def test_token_for_another_resource_refused():
    from clacoto_tools.mcp_.mcp_auth import mcp_auth_oauth_verifier_new
    provider = _provider()
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        registration, code = _flow(client, CLAUDE_CALLBACK)
        tokens = _token(client, registration, code).json()
    other = mcp_auth_oauth_verifier_new(provider, 'https://other.example.test/mcp')
    assert asyncio.run(other.verify_token(tokens['access_token'])) is None


class _SlowPutStore:
    """Memory store whose put_token yields, so concurrent exchanges overlap."""

    def __init__(self, delay: float):
        self._inner = oauth_store_new_memory()
        self._delay = delay

    async def put_token(self, record):
        await asyncio.sleep(self._delay)
        return await self._inner.put_token(record)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def test_concurrent_code_exchange_only_one_pair():
    provider = oauth_provider_new(ISSUER, _SlowPutStore(0.01),
                                  login_user=lambda request: {'id': 'user-1'},
                                  allowed_scopes=['read'])
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        registration, code = _flow(client, CLAUDE_CALLBACK)
        async def scenario():
            loaded = await provider.load_authorization_code(
                await provider.get_client(registration['client_id']), code)
            assert loaded is not None
            client_record = await provider.get_client(registration['client_id'])
            results = await asyncio.gather(
                provider.exchange_authorization_code(client_record, loaded),
                provider.exchange_authorization_code(client_record, loaded),
                return_exceptions=True)
            # At most one pair: the loser sees `used` and revokes the family the
            # winner is still minting, so both may end as invalid_grant.
            assert sum(1 for item in results if not isinstance(item, Exception)) <= 1, results
            for item in results:
                if not isinstance(item, Exception):
                    assert await provider.load_access_token(item.access_token) is not None
        asyncio.run(scenario())


def test_exchange_used_code_without_family_refused():
    provider = _provider()
    from clacoto_tools.oauth_.oauth_store import oauth_token_hash
    asyncio.run(provider.store.put_code({
        'code_hash': oauth_token_hash('used-code'), 'client_id': 'c1',
        'redirect_uri': CLAUDE_CALLBACK, 'redirect_uri_provided_explicitly': True,
        'code_challenge': _challenge(VERIFIER), 'scopes': ['read'], 'resource': RESOURCE,
        'subject': 'user-1', 'user': {'id': 'user-1'}, 'used': True, 'family_id': None,
        'expires_at': 9999999999, 'created_at': 1}))

    # No stored client for c1: exercise exchange directly with a duck-typed client.
    class _Dummy:
        client_id = 'c1'
    from mcp.server.auth.provider import AuthorizationCode
    from pydantic import AnyUrl
    loaded = AuthorizationCode(code='used-code', scopes=['read'], expires_at=9999999999.0,
                               client_id='c1', code_challenge=_challenge(VERIFIER),
                               redirect_uri=AnyUrl(CLAUDE_CALLBACK),
                               redirect_uri_provided_explicitly=True, resource=RESOURCE)
    with pytest.raises(Exception) as excinfo:
        asyncio.run(provider.exchange_authorization_code(_Dummy(), loaded))
    assert excinfo.value.error == 'invalid_grant'


def test_family_revocation_durable_with_slow_winner():
    provider = oauth_provider_new(ISSUER, _SlowPutStore(0.25),
                                  login_user=lambda request: {'id': 'user-1'},
                                  allowed_scopes=['read'])
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        registration, code = _flow(client, CLAUDE_CALLBACK)
        tokens = _token(client, registration, code).json()
        from mcp.server.auth.provider import RefreshToken
        async def scenario():
            refresh = RefreshToken(token=tokens['refresh_token'],
                                   client_id=registration['client_id'], scopes=['read'])
            client_record = await provider.get_client(registration['client_id'])
            results = await asyncio.gather(
                provider.exchange_refresh_token(client_record, refresh, ['read']),
                provider.exchange_refresh_token(client_record, refresh, ['read']),
                return_exceptions=True)
            # The winner was still minting when the loser revoked the family (>200 ms):
            # the durable marker kills its pair too — no live access token remains.
            assert all(isinstance(item, Exception) for item in results), results
            assert await provider.load_access_token(tokens['access_token']) is None
        asyncio.run(scenario())


def test_consent_referrer_policy_same_origin_and_origin_null_refused():
    with _client(oauth_app_new(_provider(), valid_scopes=['read'])) as client:
        registration = _register(client, [CLAUDE_CALLBACK])
        response = client.get(_authorize_url(registration['client_id'], CLAUDE_CALLBACK))
        pending = parse_qs(urlparse(response.headers['location']).query)['pending'][0]
        consent = client.get(f'/oauth/consent?pending={pending}')
        assert consent.headers['Referrer-Policy'] == 'same-origin'
        csrf = _consent_csrf(consent)
        posted = client.post(f'/oauth/consent?pending={pending}',
                             data={'pending': pending, 'csrf_token': csrf, 'decision': 'approve'},
                             headers={'Origin': 'null'})
        assert posted.status_code == 400, posted.text
        done = client.post(f'/oauth/consent?pending={pending}',
                           data={'pending': pending, 'csrf_token': csrf, 'decision': 'approve'},
                           headers={'Origin': ISSUER})
        assert done.status_code == 302, done.text


def test_public_clients_only_is_default_and_response_agrees():
    provider = _provider()  # default: public only
    assert provider.public_clients_only is True
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        for method in ('none', 'client_secret_post'):
            response = client.post('/register', json={'redirect_uris': [CLAUDE_CALLBACK],
                                                      'token_endpoint_auth_method': method,
                                                      'grant_types': ['authorization_code'],
                                                      'response_types': ['code'], 'scope': 'read'})
            assert response.status_code == 201, (method, response.text)
            body = response.json()
            assert body['token_endpoint_auth_method'] == 'none' and not body.get('client_secret'), body
            stored = asyncio.run(provider.store.get_client(body['client_id']))
            assert stored['token_endpoint_auth_method'] == 'none' and not stored.get('client_secret')
        response = client.get('/.well-known/oauth-authorization-server')
        assert response.json()['token_endpoint_auth_methods_supported'] == ['none']


@pytest.mark.clacoto_real_env  # needs the real Playwright browser cache
def test_consent_form_in_real_browser():
    """Full consent POST in Chromium: Origin handling end to end (skipped without playwright)."""
    pytest.importorskip('playwright')
    pytest.importorskip('uvicorn')
    import socket
    import threading
    import uvicorn
    from playwright.sync_api import sync_playwright
    sock = socket.socket(); sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]; sock.close()
    base = f'http://127.0.0.1:{port}'
    provider = oauth_provider_new(base, oauth_store_new_memory(),
                                  login_user=lambda request: {'id': 'user-1'},
                                  allowed_scopes=['read'])
    server = uvicorn.Server(uvicorn.Config(oauth_app_new(provider, valid_scopes=['read']),
                                           host='127.0.0.1', port=port, log_level='error'))
    thread = threading.Thread(target=server.run, daemon=True)
    try:
        thread.start()
        import time as _time
        for _ in range(100):
            if server.started: break
            _time.sleep(0.05)
        assert server.started
        # The tests sandbox points HOME at a fresh dir; the real browsers live in
        # the user's real cache.
        import os as _os
        from pathlib import Path as _Path
        import pwd as _pwd
        real_cache = _Path(_pwd.getpwuid(_os.getuid()).pw_dir) / '.cache' / 'ms-playwright'
        if real_cache.is_dir():
            _os.environ['PLAYWRIGHT_BROWSERS_PATH'] = str(real_cache)
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            # Register + authorize over HTTP, then open the consent page in the browser.
            import urllib.request as _urllib
            body = json.dumps({'redirect_uris': [f'{base}/'], 'token_endpoint_auth_method': 'none',
                               'grant_types': ['authorization_code'], 'response_types': ['code'],
                               'scope': 'read'}).encode()
            req = _urllib.Request(f'{base}/register', data=body,
                                  headers={'Content-Type': 'application/json'})
            registration = json.load(_urllib.urlopen(req))
            from urllib.parse import urlencode as _urlencode
            params = {'client_id': registration['client_id'], 'redirect_uri': f'{base}/',
                      'response_type': 'code', 'code_challenge': _challenge(VERIFIER),
                      'code_challenge_method': 'S256', 'state': 'state-1', 'scope': 'read',
                      'resource': base}
            page.goto(f'{base}/authorize?{_urlencode(params)}')
            assert '/oauth/consent' in page.url, page.url
            page.click('button[value="approve"]')
            page.wait_for_url(lambda url: 'code=' in url, timeout=10000)
            assert 'code=' in page.url and 'state=state-1' in page.url, page.url
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_old_sdk_is_refused_in_words():
    from clacoto_tools.oauth_.oauth_routes import _sdk_check
    _sdk_check('2.4.1')
    _sdk_check('3.0.0')
    with pytest.raises(RuntimeError, match='2.4.1 or newer'):
        _sdk_check('2.3.0')


def test_revoke_marks_token_dead():
    provider = _provider()
    with TestClient(oauth_app_new(provider, valid_scopes=['read']), follow_redirects=False) as client:
        registration, code = _flow(client, CLAUDE_CALLBACK)
        tokens = _token(client, registration, code).json()
        response = client.post('/revoke', data={'token': tokens['access_token'],
                                                'client_id': registration['client_id']})
        assert response.status_code == 200
        assert asyncio.run(provider.load_access_token(tokens['access_token'])) is None
