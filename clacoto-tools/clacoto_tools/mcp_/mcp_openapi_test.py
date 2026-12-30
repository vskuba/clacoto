"""Load, overview and schema building for `mcp_openapi` — pure document work, no server needed.

The live calls live in `mcp_openapi_add_test`; here the documents are hand-written so the
shape rules are tested without FastAPI's own generation in between.
"""
import sys
from pathlib import Path

sys.path[:] = [item for item in sys.path if item not in ('', '.', str(Path(__file__).resolve().parent))]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import json

import pytest

from clacoto_tools.mcp_.mcp_openapi import (
    mcp_openapi_input_schema, mcp_openapi_load, mcp_openapi_operations,
)


def _spec(paths, **extra):
    base = {'openapi': '3.1.0', 'info': {'title': 'Test API', 'version': '1.0'},
            'paths': paths}
    base.update(extra)
    return base


def _has_ref(node) -> bool:
    if isinstance(node, dict):
        return '$ref' in node or any(_has_ref(v) for v in node.values())
    if isinstance(node, list):
        return any(_has_ref(v) for v in node)
    return False


def test_load_is_lazy_and_input_schema_resolves_refs_and_cycles():
    """Load checks `$ref`s without expanding them; one operation inlines its own, cycle cut, not looped."""
    spec = _spec({
        '/trees/{tree_id}': {'get': {'operationId': 'get_tree', 'summary': 'Get a tree',
            'parameters': [{'name': 'tree_id', 'in': 'path', 'required': True,
                            'schema': {'$ref': '#/components/schemas/Id'}}],
            'responses': {'200': {'description': 'ok', 'content': {'application/json': {
                'schema': {'$ref': '#/components/schemas/Node'}}}}}}},
        '/nodes': {'post': {'operationId': 'create_node', 'summary': 'Create a node',
            'requestBody': {'required': True, 'content': {'application/json': {'schema': {
                '$ref': '#/components/schemas/Node'}}}},
            'responses': {'201': {'description': 'created'}}}}},
        components={
            'schemas': {
                'Id': {'type': 'string'},
                'Node': {'type': 'object',
                         'properties': {'name': {'type': 'string'},
                                        'child': {'$ref': '#/components/schemas/Node'}}},
            }})

    loaded = mcp_openapi_load(spec)

    assert _has_ref(loaded)  # lazy: load does not expand a single ref
    plan = mcp_openapi_input_schema(loaded, 'POST', '/nodes')
    assert plan['issue'] is None
    assert plan['schema']['properties']['name']['type'] == 'string'
    child = plan['schema']['properties']['child']
    assert child.get('type') == 'object' and child.get('properties') == {}  # the cycle cut
    assert child.get('x-mcp-openapi-cycle') is True
    get_plan = mcp_openapi_input_schema(loaded, 'GET', '/trees/{tree_id}')
    assert get_plan['schema']['properties']['tree_id']['type'] == 'string'
    # The overview never touches response schemas: the recursive one is not expanded.
    assert all(entry['supported'] for entry in mcp_openapi_operations(loaded))


def _exponential_spec(depth: int):
    """A document whose naive `$ref` expansion is 2**depth — memoised, budget-cut, fast."""
    schemas = {'Leaf': {'type': 'object', 'properties': {'leaf': {'type': 'string'}}}}
    for level in range(depth):
        schemas[f'Level{level}'] = {
            'type': 'object',
            'properties': {'left': {'$ref': '#/components/schemas/Leaf' if level == 0
                                    else f'#/components/schemas/Level{level - 1}'},
                           'right': {'$ref': '#/components/schemas/Leaf' if level == 0
                                     else f'#/components/schemas/Level{level - 1}'}}}
    top = f'#/components/schemas/Level{depth - 1}' if depth else '#/components/schemas/Leaf'
    return _spec({
        '/boom': {'post': {'operationId': 'boom',
            'requestBody': {'required': True, 'content': {'application/json': {'schema': {'$ref': top}}}},
            'responses': {'200': {'description': 'ok'}}}}},
        components={'schemas': schemas})


def test_exponential_refs_load_list_and_plan_fast():
    """Naive expansion of Level 16 is 65536 leaves; lazy, memoised, budget-cut planning is not."""
    import time

    spec = _exponential_spec(16)
    start = time.thread_time()  # the work of this thread, not the wait for a busy machine
    loaded = mcp_openapi_load(spec)
    assert mcp_openapi_operations(loaded)[0]['supported'] is True
    plan = mcp_openapi_input_schema(loaded, 'POST', '/boom')
    assert time.thread_time() - start < 1.0
    assert plan['issue'] is None
    assert plan['note'] is not None  # a branch was cut, and the plan says so
    assert not _has_ref(plan['schema'])  # nothing dangles in what the agent sees


def test_load_does_not_mutate_the_input_dict():
    spec = _spec({'/x': {'get': {'operationId': 'x', 'parameters': [
        {'name': 'q', 'in': 'query', 'schema': {'$ref': '#/components/schemas/Q'}}],
        'responses': {'200': {'description': 'ok'}}}}},
        components={'schemas': {'Q': {'type': 'string'}}})

    mcp_openapi_load(spec)

    assert spec['paths']['/x']['get']['parameters'][0]['schema'] == {'$ref': '#/components/schemas/Q'}


def test_load_swagger_2_gets_a_clear_refusal():
    spec = {'swagger': '2.0', 'info': {'title': 'Old', 'version': '1'}, 'paths': {}}
    with pytest.raises(ValueError, match='Swagger 2.0'):
        mcp_openapi_load(spec)


def test_load_accepts_openapi_30_and_refuses_other_versions():
    spec_30 = _spec({'/x': {'get': {'responses': {'200': {'description': 'ok'}}}}})
    spec_30['openapi'] = '3.0.3'
    mcp_openapi_load(spec_30)
    spec_32 = _spec({'/x': {'get': {'responses': {'200': {'description': 'ok'}}}}})
    spec_32['openapi'] = '3.2.0'
    with pytest.raises(ValueError, match='not supported yet'):
        mcp_openapi_load(spec_32)
    with pytest.raises(ValueError, match='Neither'):
        mcp_openapi_load({'info': {'title': 'x', 'version': '1'}, 'paths': {'/x': {}}})


def test_load_remote_and_dangling_refs_are_named():
    remote = _spec({'/x': {'get': {'operationId': 'x', 'parameters': [
        {'name': 'q', 'in': 'query', 'schema': {'$ref': 'other.yaml#/Q'}}],
        'responses': {'200': {'description': 'ok'}}}}})
    with pytest.raises(ValueError, match=r'remote \$ref.*self-contained'):
        mcp_openapi_load(remote)
    dangling = _spec({'/x': {'get': {'operationId': 'x', 'parameters': [
        {'name': 'q', 'in': 'query', 'schema': {'$ref': '#/components/schemas/Nope'}}],
        'responses': {'200': {'description': 'ok'}}}}})
    with pytest.raises(ValueError, match='does not resolve'):
        mcp_openapi_load(dangling)


def test_load_json_and_yaml_files(tmp_path):
    document = _spec({'/x': {'get': {'operationId': 'x',
                                     'responses': {'200': {'description': 'ok'}}}}})
    json_file = tmp_path / 'doc.json'
    json_file.write_text(json.dumps(document), encoding='utf-8')
    assert mcp_openapi_load(str(json_file))['openapi'] == '3.1.0'

    yaml_file = tmp_path / 'doc.yaml'
    yaml_file.write_text('openapi: 3.1.0\ninfo:\n  title: Y\n  version: "1"\n'
                         'paths:\n  /x:\n    get:\n      responses:\n        "200":\n'
                         '          description: ok\n', encoding='utf-8')
    assert mcp_openapi_load(str(yaml_file))['info']['title'] == 'Y'


def test_load_url_fetches_the_document():
    """A document URL loads over HTTP; a base URL is probed for the usual document path."""
    import threading
    import time

    import httpx
    import uvicorn
    from fastapi import FastAPI

    document = _spec({'/x': {'get': {'operationId': 'x',
                                     'responses': {'200': {'description': 'ok'}}}}})

    app = FastAPI(openapi_url=None)  # the built-in /openapi.json would shadow the test route

    @app.get('/openapi.json')
    def serve_document():
        return document

    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=0, log_level='warning'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        while not server.started:
            time.sleep(0.05)
        port = server.servers[0].sockets[0].getsockname()[1]
        deadline = time.time() + 10
        while True:
            try:
                if httpx.get(f'http://127.0.0.1:{port}/openapi.json', timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                if time.time() > deadline:
                    raise
                time.sleep(0.05)
        assert mcp_openapi_load(f'http://127.0.0.1:{port}/openapi.json')['info']['title'] == 'Test API'
        assert mcp_openapi_load(f'http://127.0.0.1:{port}')['info']['title'] == 'Test API'
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_operations_overview_read_write_and_reasons():
    spec = _spec({
        '/widgets/{widget_id}': {'get': {'operationId': 'get_widget', 'summary': 'Get a widget',
            'parameters': [{'name': 'widget_id', 'in': 'path', 'required': True,
                            'schema': {'type': 'string'}}],
            'responses': {'200': {'description': 'ok'}}}},
        '/widgets': {'post': {'operationId': 'create_widget', 'summary': 'Create a widget',
            'requestBody': {'content': {'application/json': {'schema': {'type': 'object'}}}}, 'responses': {}}},
        '/cookie': {'get': {'operationId': 'cookie_echo', 'summary': 'Echo a cookie',
            'parameters': [{'name': 'session', 'in': 'cookie', 'schema': {'type': 'string'}}],
            'responses': {}}},
        '/deep': {'get': {'operationId': 'deep_query', 'summary': 'Deep query',
            'parameters': [{'name': 'filter', 'in': 'query', 'style': 'deepObject',
                            'schema': {'type': 'object'}}], 'responses': {}}},
        '/text-note': {'post': {'operationId': 'create_text_note', 'summary': 'Text note',
            'requestBody': {'content': {'text/plain': {'schema': {'type': 'string'}}}}, 'responses': {}}},
    })

    overview = mcp_openapi_operations(spec)
    by_id = {entry['operation_id']: entry for entry in overview}

    assert by_id['get_widget']['read_only'] is True and by_id['get_widget']['supported'] is True
    assert by_id['create_widget']['read_only'] is False and by_id['create_widget']['supported'] is True
    assert 'cookie' in by_id['cookie_echo']['reason']
    assert by_id['deep_query']['supported'] is True  # deepObject expands into bracketed keys
    assert 'JSON' in by_id['create_text_note']['reason']


def test_input_schema_flattens_parameters_and_body():
    """Path, query, header and JSON body in one schema: types, enum, format, required, defaults."""
    body_schema = {
        'type': 'object', 'required': ['name'],
        'properties': {
            'name': {'type': 'string', 'description': 'A new name.'},
            'id': {'type': 'string', 'readOnly': True},
            'kind': {'type': 'string', 'enum': ['a', 'b'], 'default': 'a'},
            'secret': {'type': 'string', 'writeOnly': True},
            'nested': {'type': 'object', 'properties': {
                'keep': {'type': 'string'}, 'drop': {'type': 'string', 'readOnly': True}}}}}
    spec = _spec({
        '/widgets/{widget_id}': {'patch': {
            'operationId': 'update_widget', 'summary': 'Update a widget',
            'parameters': [
                {'name': 'widget_id', 'in': 'path', 'required': True,
                 'description': 'The widget to update.', 'schema': {'type': 'string'}},
                {'name': 'notify', 'in': 'query', 'schema': {'type': 'boolean', 'default': False}},
                {'name': 'X-Request-Id', 'in': 'header',
                 'schema': {'type': 'string', 'format': 'uuid'}}],
            'requestBody': {'required': True,
                            'content': {'application/json': {'schema': body_schema}}},
            'responses': {'200': {'description': 'ok'}}}}})

    plan = mcp_openapi_input_schema(spec, 'PATCH', '/widgets/{widget_id}')

    assert plan['issue'] is None
    schema = plan['schema']
    assert set(schema['required']) == {'widget_id', 'name'}
    assert 'id' not in schema['properties']
    assert schema['properties']['kind'] == {'type': 'string', 'enum': ['a', 'b'], 'default': 'a'}
    assert schema['properties']['X_Request_Id']['format'] == 'uuid'  # dashes sanitize to underscores
    assert schema['properties']['nested']['properties'] == {'keep': {'type': 'string'}}
    assert 'description' in schema['properties']['name']
    assert schema['additionalProperties'] is False
    assert not _has_ref(schema)
    by_input = {binding['input']: binding for binding in plan['bindings']}
    assert by_input['notify']['has_default'] is True and by_input['notify']['default'] is False
    assert by_input['X_Request_Id']['place'] == 'header'
    assert by_input['X_Request_Id']['name'] == 'X-Request-Id'  # the wire name survives in the binding


def test_input_schema_name_clashes_resolve_predictably():
    """Path beats query beats header beats body; the later one takes a `<place>_` prefix.

    Four spellings of one name — `my-token`, `my_token`, `my.token`, `my token` — all
    sanitize to `my_token`, so the clash resolution is what separates them.
    """
    spec = _spec({
        '/things/{my-token}': {'post': {'operationId': 'do_thing',
            'parameters': [
                {'name': 'my-token', 'in': 'path', 'required': True, 'schema': {'type': 'string'}},
                {'name': 'my_token', 'in': 'query', 'schema': {'type': 'string'}},
                {'name': 'my.token', 'in': 'header', 'schema': {'type': 'string'}}],
            'requestBody': {'required': True, 'content': {'application/json': {'schema': {
                'type': 'object',
                'properties': {'my token': {'type': 'string'}, 'other': {'type': 'string'}}}}}},
            'responses': {'200': {'description': 'ok'}}}}})

    plan = mcp_openapi_input_schema(spec, 'POST', '/things/{my-token}')

    assert plan['issue'] is None
    assert sorted(plan['schema']['properties']) == [
        'body_my_token', 'header_my_token', 'my_token', 'other', 'query_my_token']
    by_input = {binding['input']: binding for binding in plan['bindings']}
    assert by_input['my_token']['place'] == 'path' and by_input['my_token']['name'] == 'my-token'
    assert by_input['query_my_token']['place'] == 'query'
    assert by_input['header_my_token']['place'] == 'header' and by_input['header_my_token']['name'] == 'my.token'
    assert by_input['body_my_token']['place'] == 'body' and by_input['body_my_token']['name'] == 'my token'


def test_input_schema_styles_and_explode_bindings():
    """`form`/`simple` styles and explode flags become bindings; the exotic styles are issues."""
    spec = _spec({
        '/search': {'get': {'operationId': 'search', 'parameters': [
            {'name': 'tags', 'in': 'query', 'style': 'form', 'explode': False,
             'schema': {'type': 'array', 'items': {'type': 'string'}}},
            {'name': 'ids', 'in': 'query', 'style': 'form', 'explode': True,
             'schema': {'type': 'array', 'items': {'type': 'integer'}}},
            {'name': 'X-Tags', 'in': 'header',
             'schema': {'type': 'array', 'items': {'type': 'string'}}}],
            'responses': {'200': {'description': 'ok'}}}},
        '/label': {'get': {'operationId': 'label', 'parameters': [
            {'name': 'id', 'in': 'path', 'required': True, 'style': 'label',
             'schema': {'type': 'string'}}], 'responses': {'200': {'description': 'ok'}}}}})

    plan = mcp_openapi_input_schema(spec, 'GET', '/search')
    assert plan['issue'] is None
    by_input = {binding['input']: binding for binding in plan['bindings']}
    assert (by_input['tags']['style'], by_input['tags']['explode']) == ('form', False)
    assert (by_input['ids']['style'], by_input['ids']['explode']) == ('form', True)
    assert (by_input['X_Tags']['style'], by_input['X_Tags']['explode']) == ('simple', False)

    label = mcp_openapi_input_schema(spec, 'GET', '/label')
    assert label['issue'] is not None and 'label' in label['issue']


def test_input_schema_allof_body_merges_object_parts():
    spec = _spec({
        '/orders': {'post': {'operationId': 'create_order',
            'requestBody': {'required': True, 'content': {'application/json': {'schema': {
                'allOf': [
                    {'type': 'object', 'required': ['customer'],
                     'properties': {'customer': {'type': 'string'}}},
                    {'type': 'object', 'properties': {'note': {'type': 'string'}}},
                ]}}}},
            'responses': {'201': {'description': 'created'}}}}})

    plan = mcp_openapi_input_schema(spec, 'POST', '/orders')

    assert plan['issue'] is None
    assert set(plan['schema']['properties']) == {'customer', 'note'}
    assert plan['schema']['required'] == ['customer']


def test_input_schema_credential_headers_and_optional_body():
    """Credential header parameters are dropped, not exposed; a non-required body stays optional."""
    spec = _spec({
        '/me': {'get': {'operationId': 'get_me', 'parameters': [
            {'name': 'Authorization', 'in': 'header', 'required': True, 'schema': {'type': 'string'}},
            {'name': 'X-API-Key', 'in': 'header', 'schema': {'type': 'string'}}],
            'responses': {'200': {'description': 'ok'}}}},
        '/drafts': {'post': {'operationId': 'save_draft',
            'requestBody': {'content': {'application/json': {'schema': {
                'type': 'object', 'required': ['title'],
                'properties': {'title': {'type': 'string'}}}}}},
            'responses': {'200': {'description': 'ok'}}}}})

    get_me = mcp_openapi_input_schema(spec, 'GET', '/me')
    assert get_me['issue'] is None
    assert get_me['schema']['properties'] == {} and get_me['schema']['required'] == []

    draft = mcp_openapi_input_schema(spec, 'POST', '/drafts')
    assert draft['issue'] is None
    assert draft['schema']['required'] == []  # the body itself is optional


def test_input_schema_type_lists_and_nullable():
    """3.1 `type: ["string", "null"]` and 3.0 `nullable: true` plan instead of crashing."""
    spec = _spec({
        '/things': {'post': {'operationId': 'make_thing',
            'parameters': [{'name': 'note', 'in': 'query', 'schema': {'type': ['string', 'null']}}],
            'requestBody': {'content': {'application/json': {'schema': {
                'type': 'object',
                'properties': {'count': {'type': ['integer', 'null']},
                               'legacy': {'type': 'string', 'nullable': True},
                               'plain': {'type': 'string'}}}}}},
            'responses': {'200': {'description': 'ok'}}}}})
    plan = mcp_openapi_input_schema(spec, 'POST', '/things')
    assert plan['issue'] is None
    by_input = {binding['input']: binding for binding in plan['bindings']}
    assert by_input['note']['nullable'] is True
    assert by_input['count']['nullable'] is True
    assert by_input['legacy']['nullable'] is True
    assert by_input['plain']['nullable'] is False


def test_input_schema_keyword_and_digit_names_are_mangled():
    """`from`, `2fa`, `class`, `self` become safe parameter names, not a crash."""
    spec = _spec({
        '/search': {'get': {'operationId': 'search', 'parameters': [
            {'name': 'from', 'in': 'query', 'schema': {'type': 'string'}},
            {'name': '2fa', 'in': 'query', 'schema': {'type': 'boolean'}},
            {'name': 'class', 'in': 'header', 'schema': {'type': 'string'}},
            {'name': 'self', 'in': 'query', 'schema': {'type': 'string'}}],
            'responses': {'200': {'description': 'ok'}}}}})
    plan = mcp_openapi_input_schema(spec, 'GET', '/search')
    assert plan['issue'] is None
    assert sorted(plan['schema']['properties']) == ['arg_2fa', 'arg_class', 'arg_from', 'arg_self']
    by_input = {binding['input']: binding for binding in plan['bindings']}
    assert by_input['arg_from']['name'] == 'from'  # the wire name survives in the binding


def test_input_schema_form_body_and_deep_object():
    """`application/x-www-form-urlencoded` flattens like JSON, nested objects as brackets."""
    spec = _spec({
        '/submit': {'post': {'operationId': 'submit_form',
            'requestBody': {'required': True, 'content': {'application/x-www-form-urlencoded': {
                'schema': {'type': 'object', 'required': ['name'],
                           'properties': {
                               'name': {'type': 'string'},
                               'filters': {'type': 'object', 'properties': {
                                   'amount_gt': {'type': 'integer'},
                                   'status': {'type': 'string'}}},
                               'tags': {'type': 'array', 'items': {'type': 'string'}}}}}}},
            'responses': {'200': {'description': 'ok'}}}}})
    plan = mcp_openapi_input_schema(spec, 'POST', '/submit')
    assert plan['issue'] is None and plan['body_form'] is True
    by_input = {binding['input']: binding for binding in plan['bindings']}
    assert by_input['filters']['style'] == 'deepObject' and by_input['filters']['explode'] is True
    assert by_input['tags']['style'] == 'form' and by_input['tags']['explode'] is True
    assert by_input['name']['required'] is True


def test_input_schema_body_extra_never_overrides_named_or_readonly():
    """`additionalProperties` ride in `body_extra`, with the named/readOnly names skipped."""
    body_schema = {
        'type': 'object',
        'properties': {'name': {'type': 'string'}, 'id': {'type': 'string', 'readOnly': True}},
        'additionalProperties': {'type': 'string'}}
    spec = _spec({
        '/things': {'post': {'operationId': 'make_thing',
            'requestBody': {'required': True,
                            'content': {'application/json': {'schema': body_schema}}},
            'responses': {'200': {'description': 'ok'}}}}})
    plan = mcp_openapi_input_schema(spec, 'POST', '/things')
    assert plan['issue'] is None
    by_input = {binding['input']: binding for binding in plan['bindings']}
    assert sorted(by_input['body_extra']['skip']) == ['id', 'name']
