"""End-to-end for the mcp kit: the demo server, three transports, and the production guards.

The stdio check launches the real `python -m clacoto_tools.mcp_.mcp_demo` — the same
one-liner the docs promise — while the in-memory and HTTP checks drive the same kit code
in-process. Synthetic data only; no sockets: HTTP goes through the ASGI transport, stdio
through the SDK client over the child's pipes.
"""
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import asyncio
import json
import subprocess
import time
from typing import Any

from fastapi import FastAPI, Request
from starlette.testclient import TestClient

from clacoto_tools.auth_.auth_signed import auth_signed_guard, auth_signed_sign
from clacoto_tools.mcp_.mcp_audit import mcp_audit_guard, mcp_audit_sink_capture
from clacoto_tools.mcp_.mcp_auth import mcp_auth_verifier_new
from clacoto_tools.mcp_.mcp_error import McpToolError
from clacoto_tools.mcp_.mcp_limit import mcp_limit_guard, mcp_limit_new
from clacoto_tools.mcp_.mcp_server import mcp_server_mount, mcp_server_new
from clacoto_tools.mcp_.mcp_task import mcp_task_add, mcp_task_backend_memory
from clacoto_tools.mcp_.mcp_testing import mcp_testing_call, mcp_testing_tools
from clacoto_tools.mcp_.mcp_tool import mcp_tool_add, mcp_tool_lint

_ROOT = str(Path(__file__).resolve().parents[3])

# Two keys, one identity each; only `note_delete` is destructive.
_DEMO_KEYS = {'k-read': {'id': 'viewer'}, 'k-all': {'id': 'owner'}}


# ————— (a) in-memory transport —————

def test_memory_round_trip_and_clean_lint():
    """Both tools answer over the memory transport; the kit-registered server passes lint."""
    server = _demo_server()

    tools = mcp_testing_tools(server)
    ok = mcp_testing_call(server, 'note_get', {'note_id': 'n-1'})
    refused = mcp_testing_call(server, 'note_get', {'note_id': 'n-404'})
    destructive = mcp_testing_call(server, 'note_delete', {'note_id': 'n-1'})

    assert [t['name'] for t in tools] == ['note_get', 'note_delete']
    assert (tools[0]['annotations']['readOnlyHint'],
            tools[1]['annotations']['destructiveHint']) == (True, True)
    assert ok['structured'] == {'id': 'n-1', 'body': 'buy milk', 'read_by': 'anonymous'}
    assert refused == {'is_error': True, 'text': "No note 'n-404'. Available ids: n-1.",
                       'structured': None}
    assert destructive['is_error'] is False
    assert mcp_tool_lint(server) == []


def test_memory_long_task_pair_progresses_and_finishes():
    """The fallback shape in memory: submit answers a receipt at once, the companion walks to `done`."""
    server = _demo_server()
    mcp_task_add(server, _render_job, title='Render a note', name='note_render',
                 backend=mcp_task_backend_memory(ttl_seconds=60))

    receipt = mcp_testing_call(server, 'note_render', {'note_id': 'n-1'})['structured']
    assert receipt['status'] == 'queued'
    states = []
    for _ in range(300):
        state = mcp_testing_call(server, 'note_render_status',
                                 {'job_id': receipt['job_id']})['structured']
        states.append(state['status'])
        if state['status'] in ('done', 'error'):
            break
        time.sleep(0.02)

    assert 'running' in states
    assert state['status'] == 'done' and state['result'] == {'note': 'n-1', 'pages': 3}
    assert state['progress']['percent'] == 90.0


# ————— (b) stdio: the runnable demo as a real subprocess —————

def test_stdio_subprocess_serves_the_same_tools(tmp_path):
    """`python -m clacoto_tools.mcp_.mcp_demo` over child pipes: listing, a call, the env caller."""
    async def scenario():
        from mcp import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client
        params = StdioServerParameters(
            command=sys.executable, args=['-m', 'clacoto_tools.mcp_.mcp_demo'],
            env={'DEMO_MCP_KEY': 'k-all', 'PYTHONPATH': _root_paths(), 'PATH': _path_env(), 'HOME': str(tmp_path)})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                got = await session.call_tool('demo_note_list', {})
                return [t.name for t in tools.tools], got.structured_content

    names, structured = asyncio.run(scenario())

    assert names == ['demo_note_list', 'demo_note_delete']
    assert structured['caller'] == 'demo' and 'n-1' in structured['notes']


def test_stdio_child_refuses_unknown_key(tmp_path):
    """A launcher that forgot the key: the child dies before serving, stderr names the variable."""
    script = _write_demo(tmp_path)

    done = subprocess.run([sys.executable, str(script)],
                          env={'PYTHONPATH': _root_paths(), 'PATH': _path_env(), 'HOME': str(tmp_path)},
                          capture_output=True, text=True, timeout=60)

    assert done.returncode != 0
    assert 'DEMO_MCP_KEY' in done.stderr


# ————— (c) HTTP: mounted into FastAPI, driven through ASGI —————

def test_http_round_rejects_and_admits_by_key():
    """`tools/list` and `tools/call` through the mount: 401 without the key, data with it."""
    app = FastAPI()

    @app.get('/ping')
    def ping():
        return {'ok': True}

    mcp_server_mount(app, _demo_server())
    headers = {'content-type': 'application/json',
               'accept': 'application/json, text/event-stream', 'x-api-key': 'k-all'}

    with TestClient(app, base_url='http://mcp.demo.test') as client:
        assert client.get('/ping').json() == {'ok': True}
        anonymous = _rpc(client, {}, 'initialize', {'protocolVersion': '2025-11-25',
                        'clientInfo': {'name': 'probe', 'version': '1'}, 'capabilities': {}},
                        auth=False)
        assert anonymous.status_code == 401

        started = _rpc(client, headers, 'initialize', {'protocolVersion': '2025-11-25',
                        'clientInfo': {'name': 'probe', 'version': '1'}, 'capabilities': {}})
        sid = started.headers.get('mcp-session-id')
        client.post('/mcp', json={'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                    headers={**headers, 'mcp-session-id': sid})
        listed = _rpc(client, headers, 'tools/list', {}, sid=sid)
        called = _rpc(client, headers, 'tools/call',
                      {'name': 'note_get', 'arguments': {'note_id': 'n-1'}}, sid=sid)

    assert [t['name'] for t in _payload(listed)['result']['tools']] == ['note_get', 'note_delete']
    content = _payload(called)['result']['structuredContent']
    assert content == {'id': 'n-1', 'body': 'buy milk', 'read_by': 'owner'}


def test_http_host_allow_list_rejects_a_foreign_host():
    """The server was published for `mcp.demo.test`: another Host header gets 421, not silence."""
    app = FastAPI()
    mcp_server_mount(app, _demo_server())
    body = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
        'protocolVersion': '2025-11-25', 'clientInfo': {'name': 'p', 'version': '1'},
        'capabilities': {}}}

    with TestClient(app, base_url='http://evil.example.org') as client:
        gone = client.post('/mcp', json=body, headers={'x-api-key': 'k-all',
                       'accept': 'application/json, text/event-stream'})

    assert gone.status_code == 421


def test_http_long_task_audit_and_signed_file(tmp_path):
    """Step B over one mounted server: guarded calls, a polled job, an audit trail, a signed download."""
    records, sink = mcp_audit_sink_capture()
    bucket = mcp_limit_new(rate=1000, burst=10)  # generous here; the refusal is its own test
    server = _demo_server(guards=[mcp_audit_guard(sink=sink), mcp_limit_guard(bucket)])
    mcp_task_add(server, _render_job, title='Render a note', name='note_render',
                 backend=mcp_task_backend_memory(ttl_seconds=60))

    def note_link(note_id: str) -> dict[str, Any]:
        """Sign a download link for one note's file."""
        return {'url': auth_signed_sign(f'http://mcp.demo.test/files/{note_id}.txt',
                                        'topsecret', ttl_seconds=30)}

    mcp_tool_add(server, note_link, title='Link a note file', read_only=True)
    # The signed URL path doubles as the storage-relative location under `root`.
    (tmp_path / 'files').mkdir()
    (tmp_path / 'files' / 'n-1.txt').write_text('buy milk', encoding='utf-8')

    app = FastAPI()

    @app.get('/files/{name}')
    def serve(name: str, request: Request):
        from fastapi.responses import FileResponse
        return FileResponse(auth_signed_guard(request, 'topsecret', root=tmp_path))

    mcp_server_mount(app, server)  # last: the mount swallows any path the app has not claimed

    headers = {'content-type': 'application/json',
               'accept': 'application/json, text/event-stream', 'x-api-key': 'k-all'}
    with TestClient(app, base_url='http://mcp.demo.test') as client:
        started = _rpc(client, headers, 'initialize', {'protocolVersion': '2025-11-25',
                        'clientInfo': {'name': 'probe', 'version': '1'}, 'capabilities': {}})
        sid = started.headers.get('mcp-session-id')
        client.post('/mcp', json={'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                    headers={**headers, 'mcp-session-id': sid})

        receipt = _payload(_rpc(client, headers, 'tools/call',
                                {'name': 'note_render', 'arguments': {'note_id': 'n-1'}},
                                sid=sid))['result']['structuredContent']
        final = receipt
        for _ in range(200):
            final = _payload(_rpc(client, headers, 'tools/call',
                                  {'name': 'note_render_status',
                                   'arguments': {'job_id': receipt['job_id']}},
                                  sid=sid))['result']['structuredContent']
            if final['status'] in ('done', 'error'):
                break
            time.sleep(0.03)
        assert final['status'] == 'done' and final['result'] == {'note': 'n-1', 'pages': 3}

        link = _payload(_rpc(client, headers, 'tools/call',
                             {'name': 'note_link', 'arguments': {'note_id': 'n-1'}},
                             sid=sid))['result']['structuredContent']['url']
        ok = client.get(link)
        assert ok.status_code == 200 and ok.text == 'buy milk'
        tampered = link[:-1] + ('0' if link[-1] != '0' else '1')
        assert client.get(tampered).status_code == 403

    tools_called = [r['tool'] for r in records]
    assert 'note_render' in tools_called and 'note_link' in tools_called
    assert all(r['status'] == 'ok' for r in records)
    assert 'buy milk' not in json.dumps(records)  # sizes are audited, contents never


def test_http_rate_limit_refuses_the_third_call_and_audit_sees_limited():
    """Two tokens, three calls: the third answers an actionable refusal and audits as `limited`."""
    records, sink = mcp_audit_sink_capture()
    bucket = mcp_limit_new(rate=0.001, burst=2)
    server = _demo_server(guards=[mcp_audit_guard(sink=sink), mcp_limit_guard(bucket)])
    app = FastAPI()
    mcp_server_mount(app, server)
    headers = {'content-type': 'application/json',
               'accept': 'application/json, text/event-stream', 'x-api-key': 'k-all'}

    with TestClient(app, base_url='http://mcp.demo.test') as client:
        started = _rpc(client, headers, 'initialize', {'protocolVersion': '2025-11-25',
                        'clientInfo': {'name': 'probe', 'version': '1'}, 'capabilities': {}})
        sid = started.headers.get('mcp-session-id')
        client.post('/mcp', json={'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                    headers={**headers, 'mcp-session-id': sid})
        answers = []
        for _ in range(3):
            answers.append(_payload(_rpc(client, headers, 'tools/call',
                                         {'name': 'note_get', 'arguments': {'note_id': 'n-1'}},
                                         sid=sid))['result'])

    assert answers[0].get('isError') is not True and answers[1].get('isError') is not True
    assert answers[2]['isError'] is True and 'Rate limit' in answers[2]['content'][0]['text']
    assert [r['status'] for r in records] == ['ok', 'ok', 'limited']
    assert all(r['caller'] == 'owner' for r in records)


def _demo_server(guards=None):
    """The tiny demo server, built through the kit only: one read-only tool, one destructive."""
    notes = {'n-1': 'buy milk'}  # per instance: one test's delete must not empty another's shelf

    def note_get(note_id: str) -> dict[str, Any]:
        """Read one note by its id."""
        if note_id not in notes:
            raise McpToolError(f"No note '{note_id}'. Available ids: n-1.")
        caller = _caller_of()
        return {'id': note_id, 'body': notes[note_id], 'read_by': caller}

    def note_delete(note_id: str) -> dict[str, Any]:
        """Delete one note for good."""
        return {'deleted': notes.pop(note_id, None) is not None}

    def _caller_of() -> str:
        from clacoto_tools.mcp_.mcp_auth import mcp_auth_caller
        caller = mcp_auth_caller()
        return (caller or {}).get('id', 'anonymous')

    server = mcp_server_new('demo-kit', '0.1', instructions='Demo notes.',
                            hosts=['mcp.demo.test'], guards=guards,
                            verifier=mcp_auth_verifier_new(_DEMO_KEYS.get, env_name='DEMO_MCP_KEY'))
    mcp_tool_add(server, note_get, title='Get a note', read_only=True)
    mcp_tool_add(server, note_delete, title='Delete a note', read_only=False, destructive=True)
    return server


def _render_job(progress, note_id: str) -> dict[str, Any]:
    """Render one note into demo pages, reporting as it goes.

    Long enough for a poller to catch `running` between the two reported steps.
    """
    progress(20, 'layout')
    time.sleep(0.2)
    progress(90, 'typeset')
    return {'note': note_id, 'pages': 3}


# ── implementation details ──

def _write_demo(tmp_path) -> Path:
    """Lay out the refusing-stdio script: the real demo module with a key required in env."""
    script = tmp_path / 'demo_server.py'
    script.write_text(f'''
"""Synthetic demo launcher for the refusal check: the kit's own demo with a demanded key."""
import sys
sys.path.insert(0, {_packages_root()!r})
sys.path.insert(0, {_core_root()!r})
import clacoto_tools.path  # noqa: F401
from clacoto_tools.mcp_.mcp_demo import mcp_demo_server_new
from clacoto_tools.mcp_.mcp_server import mcp_server_stdio
mcp_server_stdio(mcp_demo_server_new(hosts=['127.0.0.1'], key='k-top'))
''', encoding='utf-8')
    return script


def _packages_root() -> str:
    return str(Path(_ROOT) / 'clacoto-tools')


def _core_root() -> str:
    return str(Path(_ROOT) / 'src')


def _root_paths() -> str:
    import os
    return os.pathsep.join((_packages_root(), _core_root()))


def _path_env() -> str:
    import os
    return os.environ.get('PATH', '/usr/bin:/bin')


def _rpc(client, headers, method, params, sid=None, auth=True):
    """One JSON-RPC POST to the mounted endpoint, with the session header once it exists."""
    h = dict(headers) if auth else {'content-type': 'application/json',
                                    'accept': 'application/json, text/event-stream'}
    if sid:
        h['mcp-session-id'] = sid
    return client.post('/mcp', json={'jsonrpc': '2.0', 'id': 2, 'method': method, 'params': params},
                       headers=h)


def _payload(response) -> dict:
    """First `data:` frame of an SSE body, or the bare JSON answer."""
    for line in response.text.splitlines():
        if line.startswith('data:'):
            return json.loads(line[5:].strip())
    return response.json()
