"""OpenAPI documents in, kit tools out: load a foreign description, see its operations, build their schemas.

Search: load openapi document, resolve openapi refs, list openapi operations, openapi to mcp tools, swagger 2.0 document
Documentation: mcp_openapi

A freelancer gets a client's OpenAPI document and needs an MCP server over that API in a few
lines. This module is the reading end of the job — `mcp_openapi_add` (the neighbour) is the
registering end:

- `mcp_openapi_load` takes a URL, a file path or an already-parsed dict, reads JSON or YAML,
  accepts OpenAPI 3.0 and 3.1 (Swagger 2.0 gets a clear refusal), and checks every local
  `$ref` points somewhere — without expanding any of them. Expansion is lazy: an operation
  inlines only its own parameters and body, memoised, with a depth and size limit, so a
  document with an exponential `$ref` tree (Stripe, GitHub) still loads and lists fast;
- `mcp_openapi_operations` is the overview for a human choosing: operation id, method, path,
  summary, read/write, supported or the reason it is not — it resolves parameters only, never
  response schemas;
- `mcp_openapi_input_schema` flattens one operation into one readable input schema: path,
  query and header parameters plus a JSON or form-urlencoded body, with types, enums,
  formats, required, defaults and descriptions — no `$ref` left dangling, `readOnly`
  properties not asked.

Where the neighbours fit: `http_rest_schema` finds a document on a base URL when the source
is the API root rather than the document itself; `http_rest_call` does not — it guesses an
auth header and normalizes the answer, while a load needs the raw document and a hard error,
and an operation call needs full control of encoding, redirects and timeouts
(`mcp_openapi_add` uses `http_pool_client` there).
"""
from __future__ import annotations

import copy
import json
import keyword
import re
from pathlib import Path
from urllib.parse import urlsplit

# Method order in a document's `paths`: the order an overview is read in.
MCP_OPENAPI_METHODS = ('GET', 'PUT', 'POST', 'DELETE', 'OPTIONS', 'HEAD', 'PATCH', 'TRACE')
MCP_OPENAPI_WRITE_METHODS = frozenset(('POST', 'PUT', 'PATCH', 'DELETE'))
# A text from a document is untrusted: control characters out, length capped.
MCP_OPENAPI_TEXT_MAX = 500
MCP_OPENAPI_SUMMARY_MAX = 200
# Lazy `$ref` expansion: memoised per document, cut at this depth or size.
MCP_OPENAPI_RESOLVE_MAX_DEPTH = 30
MCP_OPENAPI_RESOLVE_MAX_NODES = 4000
_CUT_NOTE = 'a `$ref` branch was cut at the depth/size limit — the schema is honest about the cut'

# Header names the agent must never set: the host and the credentials live on the server.
_MCP_OPENAPI_RESERVED_HEADERS = frozenset((
    'host', 'authorization', 'cookie', 'set-cookie', 'x-api-key', 'x-auth-token',
    'api-key', 'apikey', 'proxy-authorization', 'content-type', 'content-length'))
_MCP_OPENAPI_DOCUMENT_SUFFIXES = ('.json', '.yaml', '.yml', '/openapi.json', '/swagger.json',
                                  '/docs-json', '/api/openapi.json')


def mcp_openapi_load(source) -> dict:
    """A foreign OpenAPI document, parsed and checked — `$ref`s stay lazy until an operation needs them.

    Search: load openapi json or yaml, read openapi document from url or file, resolve openapi refs

    Args:
        source: a parsed dict, a file path (JSON or YAML — sniffed by content), or an
            `http(s)` URL. A URL naming a document (ending in `.json`/`.yaml`/`.yml` or a
            known document path) is fetched as-is; a base URL is probed with
            `http_rest_schema` for one of the usual document paths. The document's own
            `servers` are never used — the caller fixes the host.

    Returns:
        dict: the document as parsed, with every local `$ref` checked (local only, target
        present) but not expanded. `mcp_openapi_operations` / `mcp_openapi_add` resolve
        only what they touch. The input dict is not mutated.

    Raises:
        ValueError: Swagger 2.0, an OpenAPI version other than 3.0/3.1, no `paths`, a
            remote `$ref`, a dangling `$ref`, or a document that is neither JSON nor YAML.
        OSError: a file that does not exist.
    """
    if isinstance(source, dict):
        raw = copy.deepcopy(source)
    elif isinstance(source, (str, Path)):
        raw = _load_url(source) if _is_url(source) else _load_path(Path(source))
    else:
        raise TypeError(f'mcp_openapi_load: source must be a dict, a path or a URL, got {type(source).__name__}')
    _check_version(raw)
    if not isinstance(raw.get('paths'), dict) or not raw['paths']:
        raise ValueError('mcp_openapi_load: the document has no `paths` — not an OpenAPI document?')
    _check_refs(raw)
    return raw


def mcp_openapi_operations(spec: dict) -> list[dict]:
    """Every operation of a document, for a human choosing which ones to expose.

    Search: list openapi operations, which endpoints an api has, openapi read write operations overview

    Returns:
        list[dict]: one per operation, in document order, with `operation_id` (None when
        the document names none), `method`, `path`, `summary`, `read_only` (GET/HEAD),
        `supported` and `reason` (empty when supported — a write counts as supported:
        whether it is registered is the `writes` decision of `mcp_openapi_add`, not a
        shape problem). Parameters are resolved lazily; response schemas are not touched.
    """
    overview = []
    for path, item in (spec.get('paths') or {}).items():
        if not isinstance(item, dict):
            continue
        for method in MCP_OPENAPI_METHODS:
            operation = item.get(method.lower())
            if not isinstance(operation, dict):
                continue
            plan = _operation_plan(spec, method, path, overview=True)
            overview.append({
                'operation_id': operation.get('operationId') or None,
                'method': method,
                'path': path,
                'summary': _summary_of(operation, method, path),
                'read_only': method in ('GET', 'HEAD'),
                'supported': plan['issue'] is None,
                'reason': plan['issue'] or '',
            })
    return overview


def mcp_openapi_input_schema(spec: dict, method: str, path: str) -> dict:
    """One operation flattened into one readable input schema, with its call bindings.

    Search: openapi operation input schema, flatten openapi parameters and body, mcp input schema from openapi

    Path, query and header parameters plus a JSON or form-urlencoded body become top-level
    properties of one object schema — types, enums, formats, required, defaults and
    descriptions carried over, `readOnly` properties dropped, no `$ref` left. Name clashes
    between places are resolved predictably: path beats query beats header beats body, and
    the later one takes a `<place>_<name>` prefix (`header_token`, `body_q`). Names that
    are not safe Python identifiers (`from`, `2fa`, `class`) take an `arg_` prefix. Array
    parameters keep their `style`/`explode` as a binding; `form` (default for query) and
    `simple` (default for path and header) are handled, `deepObject` expands a dict into
    bracketed keys, the rest are reported as unsupported. Defaults stay in the schema but
    are not sent — a document default tells what the server assumes, not what the agent
    wants; an explicit null is sent when the schema allows it.

    Returns:
        dict: `{'schema', 'bindings', 'issue', 'note', 'body_form'}`. `schema` is the
        input schema dict or None when `issue` says why the operation is not convertible.
        `note` is set when a `$ref` branch was cut at the depth/size limit. Each binding
        is `{'input', 'place', 'name', 'style', 'explode', 'required', 'has_default',
        'nullable'}` plus a `default` when there is one — `place` is `path`, `query`,
        `header`, `body` (a flattened body property), `body_whole` (the whole body value)
        or `body_extra` (a dict merged into the body for `additionalProperties`).
    """
    return _operation_plan(spec, method.upper(), path)


# ── implementation details ──

def _is_url(source) -> bool:
    return isinstance(source, str) and urlsplit(source).scheme in ('http', 'https')


def _load_path(path: Path) -> dict:
    return _parse_text(path.read_bytes().decode('utf-8'), str(path))


def _load_url(url: str) -> dict:
    """Fetch a document by URL; a base URL is probed for one of the usual document paths."""
    if not any(url.lower().endswith(suffix) for suffix in _MCP_OPENAPI_DOCUMENT_SUFFIXES):
        from clacoto_tools.http_.http_rest import http_rest_schema
        found = http_rest_schema(url.rstrip('/'))['found']
        if not found:
            raise ValueError(f'mcp_openapi_load: no OpenAPI document found under {url!r} — '
                             'pass the document URL itself (…/openapi.json).')
        url = found
    import httpx
    response = httpx.get(url, timeout=15, follow_redirects=True,
                         headers={'Accept': 'application/json, application/yaml, text/yaml, */*',
                                  'User-Agent': 'clacoto-mcp-openapi'})
    response.raise_for_status()
    return _parse_text(response.text, url)


def _parse_text(text: str, origin: str) -> dict:
    """JSON first, YAML second — a YAML document is also valid JSON when it is JSON-shaped."""
    try:
        parsed = json.loads(text)
    except ValueError:
        try:
            import yaml
        except ImportError as exc:  # pragma: no cover — PyYAML is a layer dependency
            raise ValueError(f'{origin}: not JSON and PyYAML is not installed for the YAML form') from exc
        parsed = yaml.safe_load(text)
    if not isinstance(parsed, dict):
        raise ValueError(f'{origin}: the document parsed to a {type(parsed).__name__}, not a mapping')
    return parsed


def _check_version(spec: dict) -> None:
    if 'swagger' in spec:
        version = str(spec.get('swagger'))
        if version.startswith('2.'):
            raise ValueError('Swagger 2.0 documents are not supported — convert to OpenAPI 3 '
                             '(e.g. redocly `swagger2-openapi`) and pass the 3.x document.')
        raise ValueError(f'Unknown swagger version {version!r} — expected OpenAPI 3.0 or 3.1.')
    version = str(spec.get('openapi') or '')
    if version.startswith(('3.0', '3.1')):
        return
    if version.startswith('3.'):
        raise ValueError(f'OpenAPI {version} is not supported yet — 3.0 and 3.1 are.')
    raise ValueError('Neither `openapi` nor `swagger` in the document — not an OpenAPI document?')


def _check_refs(node, root: dict | None = None) -> None:
    """Every `$ref` is local and resolves — checked by walking, never by expanding."""
    if root is None:
        root = node
    if isinstance(node, dict):
        ref = node.get('$ref')
        if isinstance(ref, str):
            if not (ref == '#' or ref.startswith('#/')):
                raise ValueError(f'mcp_openapi_load: remote $ref {ref!r} — the document must be self-contained')
            _pointer(root, ref)
        for value in node.values():
            _check_refs(value, root)
    elif isinstance(node, list):
        for item in node:
            _check_refs(item, root)


def _pointer(root: dict, ref: str):
    """Walk a `#/a/b/~1c` JSON Pointer; a missing step names the ref in the error."""
    node = root
    for part in ref.lstrip('#/').split('/') if ref != '#' else []:
        part = part.replace('~1', '/').replace('~0', '~')
        try:
            node = node[int(part)] if isinstance(node, list) else node[part]
        except (KeyError, IndexError, TypeError, ValueError):
            raise ValueError(f'mcp_openapi_load: $ref {ref!r} does not resolve in the document')
    return node


def _new_resolver_state() -> dict:
    return {'nodes': 0, 'max': MCP_OPENAPI_RESOLVE_MAX_NODES,
            'depth_max': MCP_OPENAPI_RESOLVE_MAX_DEPTH, 'cut': False}


def _resolve(node, root: dict, cache: dict, state: dict, stack: tuple = ()):
    """Inline local `$ref`s against `root`, memoised by pointer, cut at depth/size or a cycle.

    A cached target is counted by its stored node size, so an exponential `$ref` tree
    (A2 refs A1 twice, A3 refs A2 twice…) stops at the budget instead of exploding. A
    repeat on the current path is a cycle cut; a depth/size cut keeps the target's shape
    but no `properties`, and sets `state['cut']` so the caller can note it.
    """
    if isinstance(node, dict):
        ref = node.get('$ref')
        if isinstance(ref, str) and (ref == '#' or ref.startswith('#/')):
            state['nodes'] += 1
            if len(stack) > state['depth_max'] or state['nodes'] > state['max']:
                state['cut'] = True
                return _cut_shape(root, ref)
            if ref in cache:
                resolved, size = cache[ref]
                state['nodes'] += size
                if state['nodes'] > state['max']:
                    state['cut'] = True
                    return _cut_shape(root, ref)
                return copy.deepcopy(resolved)
            if ref in stack:
                return _cut_shape(root, ref, cycle=True)
            resolved = _resolve(copy.deepcopy(_pointer(root, ref)), root, cache, state,
                                stack + (ref,))
            cache[ref] = (resolved, _count_nodes(resolved))
            if len(node) == 1:
                return copy.deepcopy(resolved)
            merged = dict(resolved) if isinstance(resolved, dict) else {}
            for key, value in node.items():
                if key != '$ref':
                    merged[key] = _resolve(value, root, cache, state, stack + (ref,))
            return merged
        return {key: _resolve(value, root, cache, state, stack)
                for key, value in node.items()}
    if isinstance(node, list):
        return [_resolve(value, root, cache, state, stack) for value in node]
    return node


def _count_nodes(node) -> int:
    if isinstance(node, dict):
        return 1 + sum(_count_nodes(value) for value in node.values())
    if isinstance(node, list):
        return 1 + sum(_count_nodes(item) for item in node)
    return 0


def _cut_shape(root: dict, ref: str, cycle: bool = False) -> dict:
    """The target's shape without its `properties` — an honest empty object, never a loop."""
    target = _pointer(root, ref)
    if not isinstance(target, dict):
        return copy.deepcopy(target)
    cut = {key: copy.deepcopy(value) for key, value in target.items() if key != 'properties'}
    cut['properties'] = {}
    cut['x-mcp-openapi-cycle' if cycle else 'x-mcp-openapi-cut'] = True
    return cut


def _resolve_list(value, root: dict, cache: dict, state: dict):
    if not isinstance(value, list):
        return None
    return [_resolve(item, root, cache, state) if isinstance(item, dict) else item
            for item in value]


def _resolve_shallow(node, root: dict):
    """One `$ref` level only — enough to see a requestBody's content keys, nothing more."""
    if isinstance(node, dict) and isinstance(node.get('$ref'), str):
        try:
            return _pointer(root, node['$ref'])
        except ValueError:
            return node
    return node


def _summary_of(operation: dict, method: str, path: str) -> str:
    summary = _clean_text(str(operation.get('summary') or ''), MCP_OPENAPI_SUMMARY_MAX)
    return summary or f'{method} {path}'


def _clean_text(text: str, max_chars: int = MCP_OPENAPI_TEXT_MAX) -> str:
    """Untrusted document text: control characters out, whitespace collapsed, length capped."""
    if not isinstance(text, str):
        return ''
    cleaned = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]+', '', text)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars - 1].rstrip() + '…'
    return cleaned


def _clean_schema(schema):
    """A schema ready for the agent: descriptions cleaned, `readOnly` properties dropped.

    Recurses through `properties`, `items`, `additionalProperties`, `allOf`/`oneOf`/`anyOf`
    and `not`; a `required` list loses the names of dropped properties. Everything else
    (type, enum, format, default, the `x-mcp-openapi-*` markers) passes through as written.
    """
    if isinstance(schema, list):
        return [_clean_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    out = {}
    kept_properties = None
    for key, value in schema.items():
        if key == 'description':
            description = _clean_text(str(value))
            if description:
                out[key] = description
        elif key.startswith('x-') and key not in ('x-mcp-openapi-cycle', 'x-mcp-openapi-cut'):
            continue
        elif key == 'properties' and isinstance(value, dict):
            kept_properties = {}
            for name, subschema in value.items():
                if isinstance(subschema, dict) and subschema.get('readOnly') is True:
                    continue
                kept_properties[name] = _clean_schema(subschema)
            out[key] = kept_properties
        elif key in ('items', 'not', 'additionalProperties'):
            out[key] = _clean_schema(value) if isinstance(value, (dict, list)) else value
        elif key in ('allOf', 'oneOf', 'anyOf'):
            out[key] = [_clean_schema(item) for item in value] if isinstance(value, list) else value
        elif key == 'required' and isinstance(value, list):
            # A required name may precede `properties` in the document; filter at the end.
            out[key] = list(value)
        else:
            out[key] = copy.deepcopy(value)
    if kept_properties is not None and isinstance(out.get('required'), list):
        out['required'] = [name for name in out['required'] if name in kept_properties]
    return out


def _operation_plan(spec: dict, method: str, path: str, overview: bool = False) -> dict:
    """{'schema', 'bindings', 'issue', 'note', 'body_form'} for one operation.

    Resolves only this operation's parameters (and its requestBody, unless `overview` —
    the overview looks at content keys only and never touches response schemas).
    """
    path_item = spec.get('paths', {}).get(path) or {}
    operation = path_item.get(method.lower()) or {}
    if not isinstance(operation, dict):
        return {'schema': None, 'bindings': [], 'issue': f'no {method} operation at {path}',
                'note': None, 'body_form': False}
    state = _new_resolver_state()
    cache: dict = {}
    item_params = _resolve_list(path_item.get('parameters'), spec, cache, state)
    op_params = _resolve_list(operation.get('parameters'), spec, cache, state)
    properties: dict = {}
    required: list[str] = []
    bindings: list[dict] = []
    taken: set[str] = set()

    collected = _collect_parameters({'parameters': item_params}, {'parameters': op_params})
    for place in sorted(set(collected) - {'path', 'query', 'header'}):
        if place == 'cookie':
            return {'schema': None, 'bindings': [], 'issue': (
                f'cookie parameter {collected[place][0].get("name")!r} is not exposed — '
                'the agent cannot set a Cookie header'),
                'note': _CUT_NOTE if state['cut'] else None, 'body_form': False}
        return {'schema': None, 'bindings': [], 'issue': (
            f'parameter location {place!r} is not supported (path, query, header)'),
            'note': _CUT_NOTE if state['cut'] else None, 'body_form': False}
    for place in ('path', 'query', 'header'):
        for param in collected.get(place, []):
            issue, _binding = _add_parameter(properties, required, bindings, taken, place, param)
            if issue:
                return {'schema': None, 'bindings': [], 'issue': issue,
                        'note': _CUT_NOTE if state['cut'] else None, 'body_form': False}
    if overview:
        return {'schema': None, 'bindings': [],
                'issue': _body_issue_only(_resolve_shallow(operation.get('requestBody'), spec)),
                'note': _CUT_NOTE if state['cut'] else None, 'body_form': False}
    body_form = False
    if method in MCP_OPENAPI_WRITE_METHODS or 'requestBody' in operation:
        body_op = dict(operation)
        if isinstance(operation.get('requestBody'), dict):
            body_op['requestBody'] = _resolve(operation['requestBody'], spec, cache, state)
        issue, body_form = _add_body(body_op, properties, required, bindings, taken)
        if issue:
            return {'schema': None, 'bindings': [], 'issue': issue,
                    'note': _CUT_NOTE if state['cut'] else None, 'body_form': body_form}
    schema = {'type': 'object', 'properties': properties,
              'required': required, 'additionalProperties': False}
    return {'schema': schema, 'bindings': bindings, 'issue': None,
            'note': _CUT_NOTE if state['cut'] else None, 'body_form': body_form}


def _body_issue_only(body) -> str | None:
    """The overview's body verdict from content keys alone — no schema resolution."""
    if not isinstance(body, dict):
        return None
    content = body.get('content')
    if not isinstance(content, dict) or not content:
        return 'requestBody has no content'
    if _body_media(content)[0] is None:
        return f'requestBody has no JSON or form media type (found: {", ".join(sorted(content))})'
    return None


def _collect_parameters(path_item: dict, operation: dict) -> dict:
    """Parameters by place, operation-level winning over path-level on (name, in)."""
    merged: dict[tuple, dict] = {}
    for source in (path_item.get('parameters'), operation.get('parameters')):
        if isinstance(source, list):
            for param in source:
                if isinstance(param, dict) and param.get('name') and param.get('in'):
                    merged[(param['name'], param['in'])] = param
    by_place: dict[str, list] = {}
    for (name, place), param in merged.items():
        by_place.setdefault(place, []).append(param)
    return by_place


def _add_parameter(properties: dict, required: list, bindings: list, taken: set,
                   place: str, param: dict):
    """One parameter into the flat schema; returns (issue or None, binding or None)."""
    name = str(param.get('name'))
    if place == 'cookie':
        return f'cookie parameter {name!r} is not exposed — the agent cannot set a Cookie header', None
    if 'content' in param:
        return f'parameter {name!r} uses `content` — a schema is expected instead', None
    if place == 'header' and _is_reserved_header(name):
        return None, None  # the credential headers live on the server, not in the schema
    schema = _clean_schema(_parameter_schema(param))
    style, explode, issue = _parameter_style(place, param)
    if issue:
        return issue, None
    input_name = _input_name(taken, name, place)
    properties[input_name] = schema
    if param.get('description') and 'description' not in schema:
        description = _clean_text(str(param['description']))
        if description:
            schema['description'] = description
    is_required = place == 'path' or bool(param.get('required'))
    if is_required:
        required.append(input_name)
    binding = {'input': input_name, 'place': place, 'name': name, 'style': style,
               'explode': explode, 'required': is_required, 'nullable': _nullable_of(schema),
               'has_default': 'default' in schema}
    if binding['has_default']:
        binding['default'] = schema['default']
    bindings.append(binding)
    return None, binding


def _parameter_schema(param: dict) -> dict:
    """The parameter's schema — or the OpenAPI 3.0 legacy `type`/`items` form on the parameter."""
    if isinstance(param.get('schema'), dict):
        return param['schema']
    legacy = {key: param[key] for key in ('type', 'items', 'enum', 'format', 'default',
                                          'nullable', 'collectionFormat') if key in param}
    if legacy:
        return legacy
    return {'type': 'string'}


def _parameter_style(place: str, param: dict) -> tuple:
    """(style, explode, issue) — `form` for query and `simple` elsewhere are handled, plus `deepObject`."""
    style = param.get('style')
    if style is None:
        style = 'form' if place == 'query' else 'simple'
        if 'collectionFormat' in param:
            style = {'csv': 'form', 'multi': 'form'}.get(param['collectionFormat'])
            if style is None:
                return None, False, (f"parameter {param.get('name')!r}: collectionFormat "
                                     f"{param['collectionFormat']!r} is not handled")
    if style in ('matrix', 'label', 'spaceDelimited', 'pipeDelimited'):
        return None, False, f"parameter {param.get('name')!r}: {style} style is not handled"
    if style == 'deepObject':
        return 'deepObject', True, None
    if style not in ('simple', 'form'):
        return None, False, f"parameter {param.get('name')!r}: unknown style {style!r}"
    explode = param.get('explode')
    if explode is None:
        # OpenAPI defaults: explode is true for `form`, false for every other style.
        explode = param['collectionFormat'] == 'multi' if 'collectionFormat' in param \
            else style == 'form'
    return style, bool(explode), None


def _add_body(operation: dict, properties: dict, required: list, bindings: list, taken: set):
    """The request body into the flat schema — (issue, is_form) for a JSON or form body."""
    body = operation.get('requestBody')
    if not isinstance(body, dict):
        return None, False
    content = body.get('content')
    if not isinstance(content, dict) or not content:
        return 'requestBody has no content', False
    media_type, media, is_form = _body_media(content)
    if media_type is None:
        return f'requestBody has no JSON or form media type (found: {", ".join(sorted(content))})', False
    schema = media.get('schema')
    if not isinstance(schema, dict):
        return _add_binding(properties, required, bindings, taken, 'body_whole', {},
                            bool(body.get('required'))), is_form
    merged = _merge_allof(schema) if 'allOf' in schema else None
    if merged is not None or schema.get('type') == 'object' or 'properties' in schema:
        return _flatten_object_body(schema, body, merged, properties, required, bindings,
                                    taken, is_form), is_form
    return _add_binding(properties, required, bindings, taken, 'body_whole',
                        _clean_schema(schema), bool(body.get('required'))), is_form


def _flatten_object_body(schema: dict, body: dict, merged, properties: dict, required: list,
                         bindings: list, taken: set, is_form: bool = False):
    """Object body properties become top-level properties; extras ride in a `body` dict.

    In a form body a nested object becomes a bracket (`deepObject`) binding and an array
    a repeated-field binding; in a JSON body nested values pass through as nested dicts.
    The `body_extra` dict never overrides a named property or a dropped `readOnly` one.
    """
    props, required_props = merged if merged is not None else (
        {name: _clean_schema(sub) for name, sub in (schema.get('properties') or {}).items()
         if not (isinstance(sub, dict) and sub.get('readOnly') is True)},
        [name for name in (schema.get('required') or [])
         if name in (schema.get('properties') or {})])
    if merged is not None and 'properties' in schema:
        for name, sub in (schema.get('properties') or {}).items():
            if not (isinstance(sub, dict) and sub.get('readOnly') is True) and name not in props:
                props[name] = _clean_schema(sub)
                if name in (schema.get('required') or []):
                    required_props.append(name)
    body_required = bool(body.get('required'))
    for name, subschema in props.items():
        input_name = _input_name(taken, name, 'body')
        properties[input_name] = subschema
        binding = {'input': input_name, 'place': 'body', 'name': name, 'style': None,
                   'explode': None, 'required': body_required and name in required_props,
                   'nullable': _nullable_of(subschema), 'has_default': 'default' in subschema}
        if is_form and isinstance(subschema, dict):
            if subschema.get('type') == 'object' and 'properties' in subschema:
                binding['style'], binding['explode'] = 'deepObject', True
            elif subschema.get('type') == 'array':
                binding['style'], binding['explode'] = 'form', True
        if binding['has_default']:
            binding['default'] = subschema['default']
        bindings.append(binding)
        if binding['required']:
            required.append(input_name)
    extra = schema.get('additionalProperties')
    if isinstance(extra, dict):
        input_name = _input_name(taken, 'body_extra', 'body_extra')
        properties[input_name] = {'type': 'object', 'additionalProperties': _clean_schema(extra)}
        bindings.append({'input': input_name, 'place': 'body_extra', 'name': 'body',
                         'style': None, 'explode': None, 'required': False, 'nullable': False,
                         'has_default': False,
                         'skip': sorted(set(props) | _read_only_names(schema))})
    return None


def _read_only_names(schema: dict) -> set:
    """Wire names of `readOnly` properties, through `allOf` parts too."""
    names = set()
    for name, sub in (schema.get('properties') or {}).items():
        if isinstance(sub, dict) and sub.get('readOnly') is True:
            names.add(name)
    for part in schema.get('allOf') or []:
        if isinstance(part, dict):
            names.update(_read_only_names(part))
    return names


def _add_binding(properties: dict, required: list, bindings: list, taken: set,
                 kind: str, schema: dict, is_required: bool):
    input_name = _input_name(taken, kind, kind)
    properties[input_name] = {'description': 'the whole request body', **_clean_schema(schema)}
    bindings.append({'input': input_name, 'place': kind, 'name': 'body', 'style': None,
                     'explode': None, 'required': is_required, 'nullable': _nullable_of(schema),
                     'has_default': 'default' in schema})
    if is_required:
        required.append(input_name)
    if 'default' in schema:
        bindings[-1]['default'] = schema['default']
    return None


def _merge_allof(schema: dict):
    """Merge object `allOf` parts into (properties, required); None when a part is not an object."""
    parts = schema.get('allOf')
    if not isinstance(parts, list) or not parts:
        return None
    props: dict = {}
    required: list[str] = []
    for part in parts:
        if not isinstance(part, dict):
            return None
        if 'allOf' in part:
            sub = _merge_allof(part)
            if sub is None:
                return None
            props.update(sub[0])
            required.extend(sub[1])
        elif part.get('type') == 'object' or 'properties' in part:
            for name, subschema in (part.get('properties') or {}).items():
                if not (isinstance(subschema, dict) and subschema.get('readOnly') is True):
                    props[name] = _clean_schema(subschema)
            for name in part.get('required') or []:
                if name in props and name not in required:
                    required.append(name)
        else:
            return None
    return props, required


def _body_media(content: dict):
    """(media type, media, is_form): JSON first, then any `+json`, then form-urlencoded."""
    if 'application/json' in content:
        return 'application/json', content['application/json'], False
    for media_type, media in content.items():
        if media_type.endswith('+json') or media_type.endswith('/json'):
            return media_type, media, False
    if 'application/x-www-form-urlencoded' in content:
        return 'application/x-www-form-urlencoded', content['application/x-www-form-urlencoded'], True
    return None, None, False


def _nullable_of(schema) -> bool:
    """Can a null be sent? 3.1 type lists, 3.0 `nullable`, or no type at all."""
    if not isinstance(schema, dict):
        return False
    if schema.get('nullable') is True:
        return True
    type_name = schema.get('type')
    if isinstance(type_name, list):
        return 'null' in type_name
    return type_name is None


def _input_name(taken: set, name: str, place: str) -> str:
    """A flat, Python-safe input name for `name`, clash-resolved predictably: `<place>_<name>` next.

    A name that is not a usable parameter name (`from`, `2fa`, `class`, `self`, `kwargs`)
    takes an `arg_` prefix, so one bad operation never breaks the others.
    """
    base = re.sub(r'[^A-Za-z0-9]+', '_', str(name)).strip('_') or 'value'
    if base[0].isdigit() or keyword.iskeyword(base) or base in ('self', 'kwargs'):
        base = 'arg_' + base
    candidate = base if base not in taken else f'{place}_{base}'
    suffix = 2
    while candidate in taken:
        candidate = f'{place}_{base}_{suffix}'
        suffix += 1
    taken.add(candidate)
    return candidate


def _is_reserved_header(name: str) -> bool:
    low = str(name).lower()
    return (low in _MCP_OPENAPI_RESERVED_HEADERS or low in ('token', 'api_token')
            or low.endswith(('-token', '_token', '-key', '_key', 'apikey'))
            or 'auth' in low or 'secret' in low or 'cookie' in low)
