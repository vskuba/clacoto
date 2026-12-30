"""`mcp_openapi_add` over a small local FastAPI app — its own `/openapi.json` is the document.

The upstream runs on a real port (uvicorn in a thread), so path encoding, redirects and
headers are asserted on the wire, not on a mock. The fetched document is patched in a few
places a generated one cannot express: a malicious `servers` entry, credential header
parameters, a `readOnly` request property, a fake cookie operation, and `/ping` without an
operationId.
"""
import sys
from pathlib import Path

sys.path[:] = [item for item in sys.path if item not in ('', '.', str(Path(__file__).resolve().parent))]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import asyncio
import json
import threading
import time
from typing import Any, Literal

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel
from starlette.testclient import TestClient

from clacoto_tools.mcp_.mcp_audit import mcp_audit_guard, mcp_audit_sink_capture
from clacoto_tools.mcp_.mcp_auth import mcp_auth_verifier_new
from clacoto_tools.mcp_.mcp_error import McpToolError
from clacoto_tools.mcp_.mcp_openapi import mcp_openapi_input_schema, mcp_openapi_load
from clacoto_tools.mcp_.mcp_openapi_add import (_auth_headers_from, _build_request, _encode_path_value,
                                                _secret_parts, _scrub_value, _truncate_dict,
                                                mcp_openapi_add, mcp_openapi_main)
from clacoto_tools.mcp_.mcp_server import mcp_server_mount, mcp_server_new
from clacoto_tools.mcp_.mcp_testing import mcp_testing_call, mcp_testing_tools


class WidgetCreate(BaseModel):
    name: str
    kind: Literal['a', 'b'] = 'a'
    description: str | None = None


def _upstream_app(state: dict, label: str) -> FastAPI:
    app = FastAPI(title='Widgets API', version='1.0')

    @app.middleware('http')
    async def _record(request: Request, call_next):
        # Every request is seen, matched route or not — the path-encoding test needs the
        # raw wire path even when Starlette decodes %2F away from the route match.
        state['calls'].append({'label': label, 'method': request.method,
                               'raw_path': request.scope['raw_path'].decode(),
                               'query': request.query_params.multi_items(),
                               'headers': {k.lower(): v for k, v in request.headers.items()},
                               'body': None})
        return await call_next(request)

    def record(request: Request, body: Any = None):
        if body is not None and state['calls']:
            state['calls'][-1]['body'] = body

    @app.get('/ping')
    def ping():
        return {'ok': True}

    @app.get('/widgets/slow', operation_id='slow_widgets')
    def slow(request: Request):
        record(request)
        time.sleep(0.6)
        return {'ok': True}

    @app.get('/widgets', operation_id='list_widgets')
    def list_widgets(request: Request, q: str | None = None,
                     tags: list[str] | None = Query(default=None),
                     x_request_id: str | None = Header(default=None)):
        record(request)
        widgets = [{'id': f'w-{i}', 'name': f'widget-{i}'} for i in range(1, 4)]
        if q:
            widgets = [w for w in widgets if q in w['name']]
        return widgets

    @app.post('/widgets', status_code=201, operation_id='create_widget')
    async def create_widget(request: Request, payload: WidgetCreate):
        record(request, await request.json())  # the wire body, before FastAPI fills defaults
        return {'id': 'w-new', 'name': payload.name, 'kind': payload.kind}

    @app.get('/widgets/{widget_id}', operation_id='get_widget')
    def get_widget(widget_id: str, request: Request):
        record(request)
        if widget_id in ('w-1', 'w-2'):
            return {'id': widget_id, 'name': f'widget {widget_id}'}
        return JSONResponse({'detail': 'no such widget'}, status_code=404)

    @app.put('/widgets/{widget_id}', operation_id='replace_widget')
    def replace_widget(widget_id: str, request: Request, payload: WidgetCreate):
        record(request, payload.model_dump())
        return {'id': widget_id, 'name': payload.name, 'kind': payload.kind}

    @app.delete('/widgets/{widget_id}', operation_id='delete_widget')
    def delete_widget(widget_id: str, request: Request):
        record(request)
        return {'deleted': widget_id}

    @app.get('/redirect', operation_id='redirect_same_origin')
    def redirect_same_origin(request: Request):
        record(request)
        return RedirectResponse('/widgets', status_code=302)

    @app.get('/redirect-out', operation_id='redirect_other_origin')
    def redirect_other_origin(request: Request):
        record(request)
        return RedirectResponse(state['other_base'] + '/ping', status_code=302)

    @app.get('/fail', operation_id='fail')
    def fail(request: Request):
        record(request)
        return JSONResponse({'detail': f"key {request.headers.get('authorization', '')} rejected"},
                            status_code=401)

    @app.get('/keyword', operation_id='keyword_search')
    def keyword_search(request: Request):
        record(request)
        return {'ok': True}

    @app.get('/nullable', operation_id='nullable_search')
    def nullable_search(request: Request):
        record(request)
        return {'ok': True}

    @app.get('/filter', operation_id='filter_items')
    def filter_items(request: Request):
        record(request)
        return {'ok': True}

    @app.post('/form', operation_id='submit_form')
    async def submit_form(request: Request):
        record(request, list((await request.form()).multi_items()))  # (name, value) pairs, repeats kept
        return {'ok': True}

    @app.get('/big', operation_id='big')
    def big(request: Request):
        record(request)
        return [{'id': i, 'name': f'widget-{i}'} for i in range(1000)]

    @app.get('/text', operation_id='text')
    def text(request: Request):
        record(request)
        return PlainTextResponse('hello plain text ' * 50)

    @app.get('/echo-headers', operation_id='echo_headers')
    def echo_headers(request: Request):
        record(request)
        return {k.lower(): v for k, v in request.headers.items()}

    return app


@pytest.fixture(scope='module')
def upstream():
    """Two uvicorn servers: the upstream and a second origin for the cross-origin redirect."""
    state = {'calls': [], 'other_base': ''}
    servers = []
    for label in ('first', 'second'):
        app_factory = _upstream_app(state, label)
        server = uvicorn.Server(uvicorn.Config(app_factory, host='127.0.0.1', port=0,
                                               log_level='warning'))
        threading.Thread(target=server.run, daemon=True).start()
        servers.append(server)
    try:
        bases = []
        for server in servers:
            while not server.started:
                time.sleep(0.05)
            port = server.servers[0].sockets[0].getsockname()[1]
            bases.append(f'http://127.0.0.1:{port}')
            deadline = time.time() + 15
            while True:
                try:
                    if httpx.get(bases[-1] + '/ping', timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    if time.time() > deadline:
                        raise
                    time.sleep(0.05)
        state['other_base'] = bases[1]
        spec = _patched_spec(bases[0], state)
        yield {'base_url': bases[0], 'other_base': bases[1], 'state': state,
               'spec': spec, 'loaded': mcp_openapi_load(spec)}
    finally:
        for server in servers:
            server.should_exit = True


def _patched_spec(base_url: str, state: dict) -> dict:
    raw = httpx.get(base_url + '/openapi.json', timeout=10).json()
    raw['servers'] = [{'url': 'http://evil.example.test'}]
    get_widgets = raw['paths']['/widgets']['get']
    get_widgets.setdefault('parameters', []).extend([
        {'name': 'Authorization', 'in': 'header', 'schema': {'type': 'string'}},
        {'name': 'X-API-Key', 'in': 'header', 'schema': {'type': 'string'}}])
    # The requestBody schema is a $ref to the component; patch it there, before resolving.
    raw['components']['schemas']['WidgetCreate']['properties']['id'] = {
        'type': 'string', 'readOnly': True}
    raw['paths']['/ping']['get'].pop('operationId', None)
    raw['paths']['/cookie-echo'] = {'get': {'operationId': 'cookie_echo', 'summary': 'Echo a cookie',
        'parameters': [{'name': 'session', 'in': 'cookie', 'schema': {'type': 'string'}}],
        'responses': {'200': {'description': 'ok'}}}}
    raw['paths']['/keyword']['get'].setdefault('parameters', []).extend([
        {'name': 'from', 'in': 'query', 'schema': {'type': 'string'}},
        {'name': '2fa', 'in': 'query', 'schema': {'type': 'boolean'}}])
    raw['paths']['/nullable']['get'].setdefault('parameters', []).extend([
        {'name': 'note', 'in': 'query', 'schema': {'type': ['string', 'null']}}])
    raw['paths']['/filter']['get'].setdefault('parameters', []).extend([
        {'name': 'filter', 'in': 'query', 'style': 'deepObject',
         'schema': {'type': 'object', 'properties': {'status': {'type': 'string'},
                                                      'min': {'type': 'integer'}}}}])
    raw['paths']['/form']['post']['requestBody'] = {
        'required': True,
        'content': {'application/x-www-form-urlencoded': {'schema': {
            'type': 'object', 'required': ['name'],
            'properties': {
                'name': {'type': 'string'},
                'filters': {'type': 'object', 'properties': {
                    'amount_gt': {'type': 'integer'}, 'status': {'type': 'string'}}},
                'tags': {'type': 'array', 'items': {'type': 'string'}}}}}}}
    return raw


@pytest.fixture(autouse=True)
def _clear_calls(upstream):
    upstream['state']['calls'] = []


def _server(upstream, include, **kwargs):
    server = mcp_server_new('widgets-mcp', '0.1')
    result = mcp_openapi_add(server, upstream['loaded'], base_url=upstream['base_url'],
                             include=include, **kwargs)
    return server, result


# ── selection, annotations, naming ──

def test_add_registers_reads_and_gates_writes(upstream):
    """A write in `include` but not in `writes` is skipped with a reason; `writes` admits it."""
    server, result = _server(upstream, ['get_widget', 'create_widget'])
    assert [entry['name'] for entry in result['registered']] == ['get_widget']
    assert result['skipped'][0]['name'] == 'create_widget'
    assert 'writes' in result['skipped'][0]['reason']

    _server(upstream, ['create_widget'], writes=['create_widget'])
    assert [tool['name'] for tool in mcp_testing_tools(server)] == ['get_widget']


def test_add_include_is_required_and_unknown_entries_named(upstream):
    server = mcp_server_new('widgets-mcp', '0.1')
    with pytest.raises(ValueError, match='no "everything" default'):
        mcp_openapi_add(server, upstream['loaded'], base_url=upstream['base_url'], include=[])
    with pytest.raises(ValueError, match='no_such_op'):
        mcp_openapi_add(server, upstream['loaded'], base_url=upstream['base_url'],
                        include=['no_such_op'])
    # The "METHOD /path" form works too.
    result = mcp_openapi_add(server, upstream['loaded'], base_url=upstream['base_url'],
                             include=['GET /widgets/{widget_id}'])
    assert [entry['name'] for entry in result['registered']] == ['get_widget']


def test_add_annotations_titles_and_input_schema(upstream):
    """GET is readOnly, DELETE destructive+idempotent, PUT idempotent; every tool titled."""
    server, _result = _server(upstream, ['get_widget', 'create_widget', 'replace_widget',
                                         'delete_widget'], writes=['create_widget',
                                                                    'replace_widget',
                                                                    'delete_widget'])
    tools = {tool['name']: tool for tool in mcp_testing_tools(server)}
    assert tools['get_widget']['annotations']['readOnlyHint'] is True
    assert tools['delete_widget']['annotations']['destructiveHint'] is True
    assert tools['delete_widget']['annotations']['idempotentHint'] is True
    assert tools['replace_widget']['annotations']['destructiveHint'] is True  # PUT overwrites data
    assert tools['replace_widget']['annotations']['idempotentHint'] is True
    assert tools['create_widget']['annotations']['readOnlyHint'] is False
    assert tools['create_widget']['annotations']['destructiveHint'] is False  # POST unless told
    assert all(tool.get('title') for tool in tools.values())
    assert tools['get_widget']['title'] == upstream['loaded']['paths']['/widgets/{widget_id}']['get']['summary']
    schema = tools['get_widget']['inputSchema']
    assert set(schema['properties']) == {'widget_id'}  # credential headers dropped
    assert schema['required'] == ['widget_id']
    assert 'id' not in tools['create_widget']['inputSchema']['properties']  # readOnly


def test_add_name_from_method_path_and_rename(upstream):
    """No operationId → method + path; `rename` overrides, still sanitized and unique."""
    server, result = _server(upstream, ['GET /ping'], rename={'get_widget': 'lookup_widget'})
    assert [entry['name'] for entry in result['registered']] == ['get_ping']

    server2, result2 = _server(upstream, ['get_widget'], rename={'get_widget': 'Weird Name!'})
    assert [entry['name'] for entry in result2['registered']] == ['Weird_Name']

    server3, result3 = _server(upstream, ['get_widget', 'GET /widgets/{widget_id}'])
    names = [entry['name'] for entry in result3['registered']]
    assert names == ['get_widget']  # the same operation twice registers once


def test_add_guards_wrap_every_tool(upstream):
    """A server guard sees the OpenAPI tools exactly like handwritten ones."""
    records, sink = mcp_audit_sink_capture()
    server = mcp_server_new('widgets-mcp', '0.1', guards=[mcp_audit_guard(sink=sink)])
    mcp_openapi_add(server, upstream['loaded'], base_url=upstream['base_url'],
                    include=['get_widget'])
    mcp_testing_call(server, 'get_widget', {'widget_id': 'w-1'})
    assert [(record['tool'], record['status']) for record in records] == [('get_widget', 'ok')]


# ── calls ──

def test_call_get_structured_and_upstream_saw_it(upstream):
    server, _result = _server(upstream, ['get_widget'])
    answer = mcp_testing_call(server, 'get_widget', {'widget_id': 'w-1'})
    assert answer['structured'] == {'id': 'w-1', 'name': 'widget w-1'}
    assert upstream['state']['calls'][-1]['raw_path'] == '/widgets/w-1'


def test_path_param_is_percent_encoded(upstream):
    """`../`, `/`, `?` and `#` cannot leave the operation's path; a dot segment is refused, not encoded."""
    server, _result = _server(upstream, ['get_widget'])
    for value in ('a/b?c#d', 'x%2Fy'):
        answer = mcp_testing_call(server, 'get_widget', {'widget_id': value})
        assert answer['is_error'] is True  # the upstream answers 404 for each
        raw_path = upstream['state']['calls'][-1]['raw_path']
        assert raw_path.startswith('/widgets/')
        segment = raw_path[len('/widgets/'):]
        assert '/' not in segment and '?' not in segment and '#' not in segment
        assert urllib_parse_unquote(segment) == value  # one decode round-trip gives the input back
    assert upstream['state']['calls'][-1]['raw_path'] == '/widgets/x%252Fy'
    assert upstream['state']['calls'][-2]['raw_path'] == '/widgets/a%2Fb%3Fc%23d'
    before = len(upstream['state']['calls'])
    for value in ('..', '.', '%2e%2e', 'a/../b'):
        answer = mcp_testing_call(server, 'get_widget', {'widget_id': value})
        assert answer['is_error'] is True and 'dot segment' in answer['text']
    answer = mcp_testing_call(server, 'get_widget', {'widget_id': ''})
    assert answer['is_error'] is True and 'empty' in answer['text']
    assert len(upstream['state']['calls']) == before  # refused before the wire, no escape possible
    for value in ('.', '..', '%2e%2e', 'a/../b'):
        with pytest.raises(McpToolError):
            _encode_path_value(value)


def test_base_url_rejects_userinfo_query_and_fragment(upstream):
    """The host is fixed, plain — no userinfo, query or fragment riding along into every call."""
    for bad in ('http://user:pw@127.0.0.1:9', 'http://127.0.0.1:9?x=1', 'http://127.0.0.1:9#frag'):
        with pytest.raises(ValueError, match='base_url'):
            mcp_openapi_add(mcp_server_new('x', '0.1'), upstream['loaded'],
                            base_url=bad, include=['get_widget'])


def test_header_param_forwarded_and_credentials_not_exposed(upstream):
    server, _result = _server(upstream, ['list_widgets'],
                              upstream_auth={'header': 'X-Upstream', 'value': 'up-1'})
    answer = mcp_testing_call(server, 'list_widgets',
                              {'x_request_id': 'req-7', 'Authorization': 'Bearer agent-key'})
    assert answer['is_error'] is False
    seen = upstream['state']['calls'][-1]
    assert seen['headers']['x-request-id'] == 'req-7'
    assert seen['headers']['x-upstream'] == 'up-1'
    assert 'authorization' not in seen['headers']  # the agent's own header never left


def test_upstream_auth_static_callable_and_async(upstream):
    server, _result = _server(upstream, ['echo_headers'], upstream_auth='plain-token')
    mcp_testing_call(server, 'echo_headers', {})
    assert upstream['state']['calls'][-1]['headers']['authorization'] == 'Bearer plain-token'

    async def async_auth(caller):
        return {'header': 'X-Upstream', 'value': f'for-{caller["id"] if caller else "anon"}'}
    server2, _result2 = _server(upstream, ['echo_headers'], upstream_auth=async_auth)
    mcp_testing_call(server2, 'echo_headers', {})
    assert upstream['state']['calls'][-1]['headers']['x-upstream'] == 'for-anon'


def test_post_body_default_not_sent_and_null_clears(upstream):
    """A document default is for the agent's eyes only; an explicit null clears a field."""
    server, _result = _server(upstream, ['create_widget'], writes=['create_widget'])
    answer = mcp_testing_call(server, 'create_widget', {'name': 'gizmo'})
    assert answer['structured'] == {'id': 'w-new', 'name': 'gizmo', 'kind': 'a'}  # server-side default
    calls = [call for call in upstream['state']['calls'] if call['method'] == 'POST']
    assert len(calls) == 1 and calls[0]['body'] == {'name': 'gizmo'}  # no `kind`, no `description`
    cleared = mcp_testing_call(server, 'create_widget', {'name': 'gizmo', 'description': None})
    assert cleared['is_error'] is False
    assert upstream['state']['calls'][-1]['body'] == {'name': 'gizmo', 'description': None}
    missing = mcp_testing_call(server, 'create_widget', {})
    assert missing['is_error'] is True and 'name' in missing['text']


def test_upstream_auth_answer_and_exceptions_name_only_the_type(upstream):
    """A callable returning 42 or raising with the secret inside never leaks the value."""
    server, _result = _server(upstream, ['echo_headers'], upstream_auth=lambda caller: 42)
    answer = mcp_testing_call(server, 'echo_headers', {})
    assert answer['is_error'] is True and 'int' in answer['text'] and '42' not in answer['text']

    def leaky(caller):
        raise ValueError('TOPSECRET inside')

    server2, _result2 = _server(upstream, ['echo_headers'], upstream_auth=leaky)
    answer = mcp_testing_call(server2, 'echo_headers', {})
    assert answer['is_error'] is True and 'ValueError' in answer['text'] and 'TOPSECRET' not in answer['text']


def test_key_with_a_trailing_newline_works_and_never_leaks(upstream):
    """A key read from a file ends with a newline: httpx refuses such a header and quotes it whole."""
    server, _result = _server(upstream, ['echo_headers'], upstream_auth='TOPSECRET123\n')
    answer = mcp_testing_call(server, 'echo_headers', {})
    assert answer['is_error'] is False and 'TOPSECRET123' not in json.dumps(answer)


@pytest.mark.parametrize('bad', ['TOP\nSECRET123', 'TOPSECRET123\u00e9', '', '  \n'])
def test_unusable_key_is_refused_without_quoting_it(upstream, bad):
    """A static one stops the registration, one from a callable stops the call; neither is quoted."""
    with pytest.raises(ValueError) as static:
        _server(upstream, ['echo_headers'], upstream_auth=bad)
    server, _result = _server(upstream, ['echo_headers'], upstream_auth=lambda caller: bad)
    answer = mcp_testing_call(server, 'echo_headers', {})
    assert answer['is_error'] is True and 'credential' in answer['text']
    for text in (str(static.value), answer['text']):
        assert 'SECRET' not in text


def test_scrub_parts_and_keys(upstream):
    """`Bearer TOPSECRET123` echoes as just `TOPSECRET123`; Basic decodes; keys scrub too."""
    headers, parts = _auth_headers_from({'header': 'Authorization', 'value': 'Bearer TOPSECRET123'})
    assert 'TOPSECRET123' in parts and 'Bearer TOPSECRET123' in parts
    headers, parts = _auth_headers_from({'header': 'Authorization', 'value': 'Basic dXNlcjpwYXNz'})
    assert {'user', 'pass', 'dXNlcjpwYXNz'} <= set(parts)
    scrubbed = _scrub_value({'TOPSECRET123': 'x', 'echo': ['Bearer TOPSECRET123', 'a b']},
                            _auth_headers_from({'header': 'Authorization',
                                                'value': 'Bearer TOPSECRET123'})[1])
    assert 'TOPSECRET123' not in json.dumps(scrubbed)
    server, _result = _server(upstream, ['fail'],
                              upstream_auth={'header': 'Authorization', 'value': 'Bearer TOPSECRET123'})
    failed = mcp_testing_call(server, 'fail', {})
    assert failed['is_error'] is True and 'TOPSECRET123' not in failed['text']
    assert 'Bearer' not in failed['text']


def test_truncation_is_linear_and_fits_nested_lists(monkeypatch):
    """100k nested items are serialized a few times over, not once per item.

    The work is counted, not timed: a wall clock fails on a busy machine and passes on a fast one.
    """
    import clacoto_tools.mcp_.mcp_openapi_add as module
    written = []
    plain = module._json_text

    def counted(item):
        text = plain(item)
        written.append(len(text))
        return text

    monkeypatch.setattr(module, '_json_text', counted)
    value = {'data': {'items': [{'id': i, 'name': f'widget-{i}'} for i in range(100_000)]},
             'meta': {'count': 100_000}}
    fitted, truncated = _truncate_dict(value, 2000)
    assert sum(written) < 5 * len(plain(value))
    assert truncated is True
    assert len(json.dumps(fitted)) < 2000
    assert isinstance(fitted['data']['items'], list) and len(fitted['data']['items']) < 100_000


def test_byte_cap_and_total_timeout_bound(upstream):
    """A 200-byte cap stops the read before parsing; the timeout bounds the whole call."""
    server, _result = _server(upstream, ['big'], max_bytes=200)
    answer = mcp_testing_call(server, 'big', {})
    # Half a JSON document is not an answer: the agent is told to narrow the request instead.
    assert answer['is_error'] is True and '200 bytes' in answer['text'] and 'narrow' in answer['text']
    server2, _result2 = _server(upstream, ['slow_widgets'], timeout=0.1)
    timed_out = mcp_testing_call(server2, 'slow_widgets', {})
    assert timed_out['is_error'] is True and 'timed out' in timed_out['text']


def test_type_list_nullable_end_to_end(upstream):
    """`["string", "null"]` registers and accepts an explicit null through the SDK model."""
    server, result = _server(upstream, ['nullable_search'])
    assert [entry['name'] for entry in result['registered']] == ['nullable_search']
    assert mcp_testing_call(server, 'nullable_search', {'note': None})['is_error'] is False
    assert mcp_testing_call(server, 'nullable_search', {'note': 'hi'})['is_error'] is False


def test_keyword_and_digit_parameter_names_end_to_end(upstream):
    """`from` and `2fa` register as `arg_from`/`arg_2fa` and reach the wire under their own names."""
    server, result = _server(upstream, ['keyword_search'])
    assert [entry['name'] for entry in result['registered']] == ['keyword_search']
    assert mcp_testing_call(server, 'keyword_search',
                            {'arg_from': '2024-01-01', 'arg_2fa': True})['is_error'] is False
    query = dict(upstream['state']['calls'][-1]['query'])
    assert query['from'] == '2024-01-01' and query['2fa'] == 'true'


def test_one_bad_operation_never_breaks_the_others(upstream):
    """An unsupported operation is a `skipped` entry, and its neighbours still register."""
    server, result = _server(upstream, ['cookie_echo', 'get_widget'])
    assert [entry['name'] for entry in result['registered']] == ['get_widget']
    assert result['skipped'][0]['name'] == 'cookie_echo' and 'cookie' in result['skipped'][0]['reason']


def test_destructive_override_marks_post(upstream):
    """POST is not destructive by default; naming it in `destructive` marks it."""
    _server(upstream, ['create_widget'], writes=['create_widget'])
    server2, _result2 = _server(upstream, ['create_widget'], writes=['create_widget'],
                                destructive=['create_widget'])
    tools = {tool['name']: tool for tool in mcp_testing_tools(server2)}
    assert tools['create_widget']['annotations']['destructiveHint'] is True


def test_form_urlencoded_and_deep_object_on_the_wire(upstream):
    """Form bodies bracket nested objects; a deepObject query expands into `filter[...]`."""
    server, result = _server(upstream, ['submit_form'], writes=['submit_form'])
    assert [entry['name'] for entry in result['registered']] == ['submit_form']
    answer = mcp_testing_call(server, 'submit_form',
                              {'name': 'gizmo', 'filters': {'amount_gt': 5, 'status': 'ok'},
                               'tags': ['red', 'blue']})
    assert answer['is_error'] is False
    sent = upstream['state']['calls'][-1]['body']
    assert ('filters[amount_gt]', '5') in sent and ('filters[status]', 'ok') in sent
    assert ('tags', 'red') in sent and ('tags', 'blue') in sent and ('name', 'gizmo') in sent

    server2, _result2 = _server(upstream, ['filter_items'])
    assert mcp_testing_call(server2, 'filter_items',
                            {'filter': {'status': 'ok', 'min': 3}})['is_error'] is False
    assert dict(upstream['state']['calls'][-1]['query']) == {'filter[status]': 'ok', 'filter[min]': '3'}


def test_body_extra_does_not_override_named_or_readonly(upstream):
    """`body_extra` merges only new keys — a named property wins, a readOnly one stays out."""
    body_schema = {
        'type': 'object',
        'properties': {'name': {'type': 'string'}, 'id': {'type': 'string', 'readOnly': True}},
        'additionalProperties': {'type': 'string'}}
    spec = {
        'openapi': '3.1.0', 'info': {'title': 'T', 'version': '1'},
        'paths': {'/things': {'post': {'operationId': 'make_thing',
            'requestBody': {'required': True,
                            'content': {'application/json': {'schema': body_schema}}},
            'responses': {'200': {'description': 'ok'}}}}}}
    plan = mcp_openapi_input_schema(spec, 'POST', '/things')
    assert plan['issue'] is None
    _url, _params, _headers, json_body, _form = _build_request(
        plan['bindings'], {'name': 'x', 'body_extra': {'name': 'y', 'id': 'z', 'other': '1'}},
        'POST', '/things')
    assert json_body == {'name': 'x', 'other': '1'}


def test_query_arrays_explode_and_comma(upstream):
    """explode=true repeats the parameter; explode=false joins with commas — both on the wire."""
    server, _result = _server(upstream, ['list_widgets'])
    mcp_testing_call(server, 'list_widgets', {'tags': ['red', 'blue']})
    assert upstream['state']['calls'][-1]['query'] == [('tags', 'red'), ('tags', 'blue')]

    spec = json.loads(json.dumps(upstream['loaded']))
    for param in spec['paths']['/widgets']['get']['parameters']:
        if param.get('name') == 'tags':
            param['explode'] = False
    server2 = mcp_server_new('widgets-mcp', '0.1')
    mcp_openapi_add(server2, spec, base_url=upstream['base_url'], include=['list_widgets'])
    mcp_testing_call(server2, 'list_widgets', {'tags': ['red', 'blue']})
    assert upstream['state']['calls'][-1]['query'] == [('tags', 'red,blue')]


def test_malicious_servers_entry_is_ignored(upstream):
    """The document's `servers` point at evil.example.test; the host stays base_url."""
    assert upstream['loaded']['servers'][0]['url'] == 'http://evil.example.test'
    server, _result = _server(upstream, ['get_widget'])
    assert mcp_testing_call(server, 'get_widget', {'widget_id': 'w-1'})['is_error'] is False
    assert upstream['state']['calls'][-1]['raw_path'] == '/widgets/w-1'


def test_redirects_same_origin_followed_other_origin_stopped(upstream):
    server, _result = _server(upstream, ['redirect_same_origin', 'redirect_other_origin'])
    followed = mcp_testing_call(server, 'redirect_same_origin', {})
    assert followed['is_error'] is False and followed['structured'] is not None
    assert any(call['label'] == 'first' and call['raw_path'] == '/widgets'
               for call in upstream['state']['calls'])  # the redirect target was hit
    other = mcp_testing_call(server, 'redirect_other_origin', {})
    assert other['is_error'] is True and 'another origin' in other['text']
    assert [call for call in upstream['state']['calls'] if call['label'] == 'second'] == []


def test_upstream_errors_are_short_sentences(upstream):
    server, _result = _server(upstream, ['get_widget', 'fail'],
                              upstream_auth={'header': 'X-API-Key', 'value': 'UP-SECRET-1'})
    missing = mcp_testing_call(server, 'get_widget', {'widget_id': 'nope'})
    assert missing['is_error'] is True and '404' in missing['text']
    failed = mcp_testing_call(server, 'fail', {})
    assert failed['is_error'] is True
    assert '401' in failed['text'] and 'server credentials' in failed['text']
    assert 'UP-SECRET-1' not in failed['text']  # the credential is scrubbed


def test_big_response_capped_with_a_note(upstream):
    server, _result = _server(upstream, ['big'], response_limit=400)
    answer = mcp_testing_call(server, 'big', {})
    assert answer['is_error'] is False
    assert answer['structured']['_truncated'] is True and '_note' in answer['structured']
    assert len(answer['structured']['result']) < 100
    assert len(json.dumps(answer['structured'])) < 700


def test_non_json_text_and_timeout(upstream):
    server, _result = _server(upstream, ['text'], response_limit=100)
    answer = mcp_testing_call(server, 'text', {})
    assert answer['structured']['text'].startswith('hello plain')
    assert answer['structured']['_truncated'] is True

    server2, _result2 = _server(upstream, ['slow_widgets'], timeout=0.1)
    timed_out = mcp_testing_call(server2, 'slow_widgets', {})
    assert timed_out['is_error'] is True and 'timed out' in timed_out['text']


def test_http_end_to_end_with_api_key_and_guards(upstream):
    """Guards + API key + a tool call over HTTP, upstream_auth receiving the caller."""
    records, sink = mcp_audit_sink_capture()
    server = mcp_server_new('widgets-mcp', '0.1', hosts=['mcp.test'],
                            guards=[mcp_audit_guard(sink=sink)],
                            verifier=mcp_auth_verifier_new(
                                lambda key: {'id': 'owner'} if key == 'k-all' else None))
    mcp_openapi_add(server, upstream['loaded'], base_url=upstream['base_url'],
                    include=['echo_headers'],
                    upstream_auth=lambda caller: {'header': 'X-Upstream',
                                                  'value': f'for-{caller["id"] if caller else "anon"}'})
    app = FastAPI()
    mcp_server_mount(app, server)
    headers = {'content-type': 'application/json',
               'accept': 'application/json, text/event-stream', 'x-api-key': 'k-all'}
    with TestClient(app, base_url='http://mcp.test') as client:
        anonymous = _rpc(client, {}, 'initialize', {'protocolVersion': '2025-11-25',
                        'clientInfo': {'name': 'probe', 'version': '1'}, 'capabilities': {}}, auth=False)
        assert anonymous.status_code == 401
        started = _rpc(client, headers, 'initialize', {'protocolVersion': '2025-11-25',
                        'clientInfo': {'name': 'probe', 'version': '1'}, 'capabilities': {}})
        sid = started.headers.get('mcp-session-id')
        client.post('/mcp', json={'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                    headers={**headers, 'mcp-session-id': sid})
        listed = _rpc(client, headers, 'tools/list', {}, sid=sid)
        assert [tool['name'] for tool in _payload(listed)['result']['tools']] == ['echo_headers']
        called = _rpc(client, headers, 'tools/call',
                      {'name': 'echo_headers', 'arguments': {}}, sid=sid)
    seen = upstream['state']['calls'][-1]['headers']
    assert seen['x-upstream'] == 'for-owner'
    assert 'authorization' not in seen  # the caller's MCP key is never forwarded upstream
    assert records[0]['tool'] == 'echo_headers' and records[0]['caller'] == 'owner'


def test_cli_list_prints_operations(upstream, capsys):
    code = mcp_openapi_main(['list', upstream['base_url'] + '/openapi.json'])
    out = capsys.readouterr().out
    assert code == 0
    assert 'GET /widgets/{widget_id}' in out and 'get_widget' in out
    assert 'POST /widgets' in out and 'write' in out  # the raw document, unpatched here

    code = mcp_openapi_main(['list', upstream['base_url'] + '/openapi.json', '--json'])
    overview = json.loads(capsys.readouterr().out)
    assert code == 0 and any(entry['operation_id'] == 'get_widget' for entry in overview)


# ── implementation details ──

def urllib_parse_unquote(text: str) -> str:
    from urllib.parse import unquote
    return unquote(text)


def _rpc(client, headers, method, params, sid=None, auth=True):
    h = dict(headers) if auth else {'content-type': 'application/json',
                                    'accept': 'application/json, text/event-stream'}
    if sid:
        h['mcp-session-id'] = sid
    return client.post('/mcp', json={'jsonrpc': '2.0', 'id': 2, 'method': method, 'params': params},
                       headers=h)


def _payload(response) -> dict:
    for line in response.text.splitlines():
        if line.startswith('data:'):
            return json.loads(line[5:].strip())
    return response.json()
