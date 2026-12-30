"""End-to-end OAuth over real HTTP: SDK `OAuthClientProvider` against the kit server.

Localhost only, in-memory store, consent driven by hand (header login). Covers DCR
and CIMD clients, `mcp_auth_caller()` through the step B guards, refresh rotation,
reuse, revoke and a missing scope.
"""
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
import secrets
import socket
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
import httpx2
import pytest
import uvicorn
from fastapi import FastAPI

from clacoto_tools.mcp_.mcp_audit import mcp_audit_guard, mcp_audit_sink_capture
from clacoto_tools.mcp_.mcp_auth import mcp_auth_caller
from clacoto_tools.mcp_.mcp_error import McpToolError
from clacoto_tools.mcp_.mcp_limit import mcp_limit_guard, mcp_limit_new
from clacoto_tools.mcp_.mcp_meter import mcp_meter_guard, mcp_meter_new
from clacoto_tools.mcp_.mcp_server import mcp_server_mount, mcp_server_new
from clacoto_tools.mcp_.mcp_tool import mcp_tool_add
from clacoto_tools.oauth_.oauth_provider import oauth_provider_new
from clacoto_tools.oauth_.oauth_routes import oauth_routes_new
from clacoto_tools.oauth_.oauth_store import oauth_store_new_memory

NOTES = {'n-1': 'buy milk', 'n-2': 'call the bank'}
CIMD_URL = 'https://cimd.example.test/client.json'


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class _MemStorage:
    def __init__(self):
        self.tokens = None
        self.client_info = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client_info

    async def set_client_info(self, info):
        self.client_info = info


def test_oauth_e2e_dcr_and_cimd_over_real_http():
    asyncio.run(_scenario())


async def _scenario():
    port, callback_port = _free_port(), _free_port()
    issuer = f'http://127.0.0.1:{port}'
    resource = f'{issuer}/mcp'
    callback = f'http://127.0.0.1:{callback_port}/callback'

    def login_user(request):
        return ({'id': 'demo-user-1', 'email': 'demo@example.test'}
                if request.headers.get('x-demo-session') == 'demo-session-1' else None)

    def cimd_http_get(url):
        assert url == CIMD_URL, url
        return json.dumps({'client_name': 'CIMD Test', 'redirect_uris': [callback],
                           'token_endpoint_auth_method': 'none', 'scope': 'read'}).encode()

    provider = oauth_provider_new(
        issuer, oauth_store_new_memory(), login_user=login_user,
        allowed_scopes=['read', 'write'], resource_urls=[resource],
        http_get=cimd_http_get, resolver=lambda host: ['93.184.216.34'])
    audit_records, audit_sink = mcp_audit_sink_capture()

    def demo_note_list() -> dict[str, Any]:
        """List the demo notes. Read-only; nothing changes."""
        return {'notes': NOTES, 'caller': (mcp_auth_caller() or {}).get('id')}

    def demo_note_delete(note_id: str) -> dict[str, Any]:
        """Delete one demo note for good."""
        if note_id not in NOTES:
            raise McpToolError(f"No note '{note_id}'. Call demo_note_list to see what exists.")
        return {'deleted': NOTES.pop(note_id)}

    server = mcp_server_new(
        'mcp-demo-oauth', '0.1', instructions='Synthetic notes.', hosts=['127.0.0.1'],
        oauth_provider=provider, issuer_url=issuer, resource_url=resource, scopes=['read'],
        guards=[mcp_audit_guard(sink=audit_sink),
                mcp_limit_guard(mcp_limit_new(rate=100, burst=100)),
                mcp_meter_guard(mcp_meter_new(), kind='calls')])
    mcp_tool_add(server, demo_note_list, title='List demo notes', read_only=True)
    mcp_tool_add(server, demo_note_delete, title='Delete a demo note', read_only=False,
                 destructive=True)
    app = FastAPI()
    app.routes.extend(oauth_routes_new(provider, valid_scopes=['read', 'write']))
    mcp_server_mount(app, server)
    uvicorn_server = uvicorn.Server(
        uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning'))
    task = asyncio.create_task(uvicorn_server.serve())
    try:
        for _ in range(50):
            try:
                async with httpx.AsyncClient() as probe:
                    response = await probe.get(
                        f'{issuer}/.well-known/oauth-authorization-server', timeout=2)
                if response.status_code == 200:
                    break
            except Exception:
                await asyncio.sleep(0.2)
        else:
            pytest.fail('server did not come up')
        await _checks(issuer, resource, callback, provider, audit_records)
    finally:
        uvicorn_server.should_exit = True
        await task


async def _checks(issuer, resource, callback, provider, audit_records):
    from mcp.client.auth import AuthorizationCodeResult, OAuthClientProvider
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared.auth import OAuthClientMetadata

    async with httpx.AsyncClient(follow_redirects=False, timeout=10) as http:
        response = await http.get(f'{issuer}/mcp')
        assert response.status_code == 401
        match = re.search(r'resource_metadata="([^"]+)"', response.headers['www-authenticate'])
        assert match
        prm = await http.get(match.group(1))
        assert prm.status_code == 200 and prm.json()['resource'] == resource
        assert issuer in [str(item).rstrip('/') for item in prm.json()['authorization_servers']]
        assert (await http.get(f'{issuer}/.well-known/oauth-authorization-server')
                ).status_code == 200

        async def consent_dance(authorize_url):
            response = await http.get(authorize_url, headers={'x-demo-session': 'demo-session-1'})
            assert response.status_code == 302, (response.status_code, response.text[:200])
            consent_url = response.headers['location']
            assert '/oauth/consent?pending=' in consent_url
            consent = await http.get(consent_url, headers={'x-demo-session': 'demo-session-1'})
            assert consent.status_code == 200
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', consent.text).group(1)
            pending = parse_qs(urlparse(consent_url).query)['pending'][0]
            done = await http.post(consent_url,
                                   data={'pending': pending, 'csrf_token': csrf,
                                         'decision': 'approve'},
                                   headers={'x-demo-session': 'demo-session-1', 'Origin': issuer})
            assert done.status_code == 302, (done.status_code, done.text[:200])
            query = parse_qs(urlparse(done.headers['location']).query)
            assert query.get('iss') == [issuer + '/']  # canonical, trailing slash
            return AuthorizationCodeResult(code=query['code'][0],
                                           state=query.get('state', [None])[0],
                                           iss=query.get('iss', [None])[0])

        holder = {}

        async def redirect_handler(url):
            holder['result'] = await consent_dance(url)

        async def callback_handler():
            return holder['result']

        async def sdk_flow(label, **provider_kwargs):
            storage = _MemStorage()
            metadata = OAuthClientMetadata(
                redirect_uris=[callback], scope='read', token_endpoint_auth_method='none',
                grant_types=['authorization_code', 'refresh_token'], response_types=['code'],
                client_name=f'E2E {label}')
            sdk_provider = OAuthClientProvider(resource, metadata, storage,
                                               redirect_handler=redirect_handler,
                                               callback_handler=callback_handler, **provider_kwargs)
            async with httpx2.AsyncClient(auth=sdk_provider) as http_client:
                async with streamable_http_client(resource, http_client=http_client) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        tools = await session.list_tools()
                        assert [tool.name for tool in tools.tools] == [
                            'demo_note_list', 'demo_note_delete']
                        called = await session.call_tool('demo_note_list', {})
                        assert called.structured_content['caller'] == 'demo-user-1'
                        assert 'n-1' in called.structured_content['notes']
            tokens = await storage.get_tokens()
            info = await storage.get_client_info()
            return storage, tokens, info

        _storage, tokens, info = await sdk_flow('DCR')
        response = await http.post(f'{issuer}/token',
                                   data={'grant_type': 'refresh_token',
                                         'refresh_token': tokens.refresh_token,
                                         'client_id': info.client_id})
        assert response.status_code == 200
        refreshed = response.json()
        assert refreshed['access_token'] != tokens.access_token
        response = await http.post(f'{issuer}/token',
                                   data={'grant_type': 'refresh_token',
                                         'refresh_token': tokens.refresh_token,
                                         'client_id': info.client_id})
        assert response.status_code == 400 and response.json()['error'] == 'invalid_grant'
        response = await http.post(f'{issuer}/revoke',
                                   data={'token': refreshed['refresh_token'],
                                         'client_id': info.client_id})
        assert response.status_code == 200
        response = await http.get(f'{issuer}/mcp',
                                  headers={'Authorization': f'Bearer {refreshed["access_token"]}'})
        assert response.status_code == 401

        _storage, _tokens, cimd_info = await sdk_flow('CIMD', client_metadata_url=CIMD_URL)
        assert cimd_info.client_id == CIMD_URL

        # A token with only 'write' is refused at the resource server: 403.
        registration = await http.post(f'{issuer}/register',
                                       json={'redirect_uris': [callback],
                                             'token_endpoint_auth_method': 'none',
                                             'grant_types': ['authorization_code', 'refresh_token'],
                                             'response_types': ['code'], 'scope': 'write'})
        assert registration.status_code == 201
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        result = await consent_dance(f'{issuer}/authorize?' + urlencode({
            'response_type': 'code', 'client_id': registration.json()['client_id'],
            'redirect_uri': callback, 'code_challenge': challenge,
            'code_challenge_method': 'S256', 'state': 's403', 'scope': 'write',
            'resource': resource}))
        token_response = await http.post(f'{issuer}/token',
                                         data={'grant_type': 'authorization_code',
                                               'code': result.code, 'redirect_uri': callback,
                                               'client_id': registration.json()['client_id'],
                                               'code_verifier': verifier})
        assert token_response.status_code == 200
        response = await http.get(f'{issuer}/mcp',
                                  headers={'Authorization': f"Bearer {token_response.json()['access_token']}"})
        assert response.status_code == 403

    assert [record['caller'] for record in audit_records] == ['demo-user-1', 'demo-user-1']
    assert all(record['status'] == 'ok' for record in audit_records)
