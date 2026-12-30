"""Register a foreign OpenAPI document's operations as kit tools over that API.

Search: mcp tools from openapi, register openapi operations as tools, serve openapi api over mcp, openapi cli list serve
Documentation: mcp_openapi

`mcp_openapi` reads the document; this module puts its operations on a server. Selection is
explicit — there is no "everything" default: `include` names the operations, and a write
(POST/PUT/PATCH/DELETE) is registered only when it is also named in `writes`. Each tool goes
through `mcp_tool_add`, so the server's guards, the error wrap and the annotation card
(readOnlyHint for GET/HEAD, destructiveHint for DELETE, idempotentHint for PUT/DELETE, a
title always) are exactly the kit's — only the input schema comes from the document, patched
onto the registered tool after the signature-derived one.

The host is fixed by `base_url`, never by the document or the agent; path parameters are
percent-encoded and dot segments refused, so `../`, `/`, `?` and `%2e%2e` cannot leave the
operation's path; the agent's headers cannot touch Host, Authorization, Cookie or any
credential header; upstream credentials come only from `upstream_auth` (a static value or a
callable receiving `mcp_auth_caller()`, sync or async) and are scrubbed from every answer.
The caller's own MCP token is never forwarded upstream.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import copy
import inspect
import json
import os
import re
import sys
from typing import Any
from urllib.parse import quote, quote_plus, unquote, urljoin, urlsplit

import httpx

from clacoto_tools.http_.http_pool import http_pool_client
from clacoto_tools.logging_.logging_secret import logging_secret_clean
from clacoto_tools.mcp_.mcp_auth import mcp_auth_caller
from clacoto_tools.mcp_.mcp_error import McpToolError
from clacoto_tools.mcp_.mcp_openapi import (
    MCP_OPENAPI_METHODS, MCP_OPENAPI_TEXT_MAX, MCP_OPENAPI_WRITE_METHODS,
    _clean_text, mcp_openapi_input_schema, mcp_openapi_load, mcp_openapi_operations,
)
from clacoto_tools.mcp_.mcp_server import mcp_server_mount, mcp_server_new, mcp_server_stdio
from clacoto_tools.mcp_.mcp_tool import mcp_tool_add

# A JSON answer larger than this is capped by trimming whole items, not mid-structure.
MCP_OPENAPI_RESPONSE_LIMIT = 20000
# Bytes read from the upstream before parsing — the cap applies before the JSON parser sees it.
MCP_OPENAPI_MAX_BYTES = 5_000_000
MCP_OPENAPI_TIMEOUT = 10.0
MCP_OPENAPI_USER_AGENT = 'clacoto-mcp-openapi'
MCP_OPENAPI_REDIRECTS_MAX = 3
MCP_OPENAPI_TRUNC_NOTE = ('Response was truncated to fit the limit — narrow the request '
                          '(filters, limit, offset) to see the rest.')

_MISSING = object()
_SENTINEL = object()  # the default of an optional generated parameter — "not given" on the way in


def mcp_openapi_add(server, spec: dict, *, base_url: str, include, upstream_auth=None,
                    writes=(), rename=None, destructive=(), timeout: float = MCP_OPENAPI_TIMEOUT,
                    response_limit: int = MCP_OPENAPI_RESPONSE_LIMIT,
                    max_bytes: int = MCP_OPENAPI_MAX_BYTES,
                    user_agent: str = MCP_OPENAPI_USER_AGENT) -> dict:
    """Register the `include`d operations of `spec` as tools of `server`.

    Search: add openapi operations to an mcp server, openapi tools with kit guards, upstream auth for openapi tools

    Args:
        server: an `MCPServer` from `mcp_server_new`; its guards wrap every tool.
        spec: a document from `mcp_openapi_load` (a raw dict with `$ref`s is resolved too).
        base_url: the fixed upstream host, `http(s)://host[:port][/prefix]` — the document's
            `servers` are ignored, and the agent never moves the host.
        include: operation ids (or `"METHOD /path"` strings) to register — required, no
            default. An unknown entry raises `ValueError`.
        upstream_auth: the upstream credentials — a string (`Authorization: Bearer …`), a
            dict `{'header': h, 'value': v}` or `{'headers': {h: v, …}}`, or a callable
            receiving `mcp_auth_caller()` and returning any of those (sync or async).
            None — no extra headers. Applied last, so it always wins over an agent header.
        writes: operation ids (or `"METHOD /path"`) allowed to register; a write in
            `include` but not here is skipped with a reason.
        rename: `{operation_id: tool name}` overrides; names are still sanitized and made
            unique (letters, digits, `_` and `-`, at most 64 characters), from the
            operationId or from method + path when there is none.
        destructive: operation ids (or `"METHOD /path"`) to mark `destructiveHint` — PUT,
            PATCH and DELETE are destructive by default, POST is not unless named here.
        timeout: the total seconds bound for one upstream call, redirects included
            (bounded, no automatic retry of writes).
        response_limit: characters of JSON answer before whole items are trimmed.
        max_bytes: bytes read from the upstream before the answer is parsed.
        user_agent: the `User-Agent` sent upstream.

    Returns:
        dict: `{'registered': [...], 'skipped': [...]}` — each entry carries `name`,
        `operation_id`, `method`, `path`, and skipped ones also a `reason`.
    """
    base_url = _check_base_url(base_url)
    if not include:
        raise ValueError('mcp_openapi_add: `include` names the operations to register — '
                         'there is no "everything" default.')
    by_id, by_route = _operation_index(spec)
    selected = []
    seen = set()
    for entry in include:
        resolved = _resolve_one(by_id, by_route, entry, 'include')
        if (resolved[0], resolved[1]) not in seen:
            seen.add((resolved[0], resolved[1]))
            selected.append(resolved)
    write_routes = {_resolve_one(by_id, by_route, entry, 'writes')[:2] for entry in writes}
    destructive_routes = {_resolve_one(by_id, by_route, entry, 'destructive')[:2]
                          for entry in destructive}
    if upstream_auth is not None and not callable(upstream_auth):
        _auth_headers_from(upstream_auth)  # fail early on a bad static form
    taken = {tool.name for tool in server._tool_manager.list_tools()}
    registered, skipped = [], []
    for method, path, operation in selected:
        operation_id = operation.get('operationId') or None
        tool_name = _tool_name_for(operation_id, method, path, rename, taken)
        try:
            plan = mcp_openapi_input_schema(spec, method, path)
            if plan['issue']:
                skipped.append({'name': tool_name, 'operation_id': operation_id, 'method': method,
                                'path': path, 'reason': plan['issue']})
                continue
            if method in MCP_OPENAPI_WRITE_METHODS and (method, path) not in write_routes:
                skipped.append({'name': tool_name, 'operation_id': operation_id, 'method': method,
                                'path': path, 'reason': 'write operation — name it in `writes` to register it'})
                continue
            handler = _make_handler(method=method, path=path, bindings=plan['bindings'],
                                    schema=plan['schema'], base_url=base_url,
                                    upstream_auth=upstream_auth, timeout=timeout,
                                    response_limit=response_limit, max_bytes=max_bytes,
                                    body_form=plan['body_form'], user_agent=user_agent,
                                    description=_description_for(operation, method, path),
                                    tool_name=tool_name)
            mcp_tool_add(server, handler, title=_title_for(operation, method, path),
                         read_only=method in ('GET', 'HEAD'),
                         destructive=method in ('DELETE', 'PUT', 'PATCH')
                         or (method, path) in destructive_routes,
                         idempotent=method in ('PUT', 'DELETE'),
                         open_world=True, name=tool_name)
            _patch_input_schema(server, tool_name, plan['schema'])
        except Exception as exc:  # one bad operation never breaks the others
            skipped.append({'name': tool_name, 'operation_id': operation_id, 'method': method,
                            'path': path,
                            'reason': f'could not register: {type(exc).__name__} — {_clean_text(str(exc), 120)}'})
            continue
        registered.append({'name': tool_name, 'operation_id': operation_id,
                           'method': method, 'path': path})
    return {'registered': registered, 'skipped': skipped}


def mcp_openapi_main(argv: list[str] | None = None) -> int:
    """CLI: `list` a document's operations, or `serve` chosen ones over stdio / `--http`.

    Search: openapi cli list operations, serve openapi over mcp stdio, openapi demo server http

    `python -m clacoto_tools.mcp_.mcp_openapi_add list https://api.example.test/openapi.json`
    prints the overview; `serve` needs `--include` (and `--writes` for write operations) and
    `--base-url` (default: the document's first `servers` entry, with a note); `--http PORT`
    serves on 127.0.0.1 instead of stdio.
    """
    parser = argparse.ArgumentParser(prog='mcp_openapi_add')
    sub = parser.add_subparsers(dest='command', required=True)
    listing = sub.add_parser('list', help='list the operations of a document')
    listing.add_argument('source', help='OpenAPI document: URL, path or base URL')
    listing.add_argument('--json', action='store_true', help='print the overview as JSON')
    serve = sub.add_parser('serve', help='serve chosen operations as MCP tools')
    serve.add_argument('source', help='OpenAPI document: URL, path or base URL')
    serve.add_argument('--base-url', default='', help='upstream host (default: the document\'s first `servers` entry)')
    serve.add_argument('--include', required=True, help='comma-separated operation ids or "METHOD /path"')
    serve.add_argument('--writes', default='', help='comma-separated write operation ids to allow')
    serve.add_argument('--upstream-auth-env', default='', help='env var holding a static upstream key')
    serve.add_argument('--upstream-auth-header', default='', help='send the env key in this header instead of Bearer')
    serve.add_argument('--http', type=int, metavar='PORT', help='serve over Streamable HTTP on 127.0.0.1:PORT')
    serve.add_argument('--hosts', default='', help='comma-separated Host allow-list (HTTP)')
    serve.add_argument('--timeout', type=float, default=MCP_OPENAPI_TIMEOUT)
    serve.add_argument('--response-limit', type=int, default=MCP_OPENAPI_RESPONSE_LIMIT)
    serve.add_argument('--user-agent', default=MCP_OPENAPI_USER_AGENT)
    args = parser.parse_args(argv)
    try:
        spec = mcp_openapi_load(args.source)
    except (ValueError, OSError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1
    if args.command == 'list':
        return _cli_list(spec, args)
    return _cli_serve(spec, args)


# ── implementation details ──

def _check_base_url(base_url: str) -> str:
    parts = urlsplit(str(base_url))
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError(f'mcp_openapi_add: base_url {base_url!r} must be an http(s) URL with a host.')
    if parts.username or parts.password:
        raise ValueError(f'mcp_openapi_add: base_url {base_url!r} must not carry userinfo — credentials live in `upstream_auth`.')
    if parts.query or parts.fragment:
        raise ValueError(f'mcp_openapi_add: base_url {base_url!r} must not carry a query or fragment — they would leak into every call.')
    return str(base_url).rstrip('/')


def _operation_index(spec: dict):
    """(by operationId, by (method, path)) indexes of a document's operations."""
    by_id, by_route = {}, {}
    for path, item in (spec.get('paths') or {}).items():
        if not isinstance(item, dict):
            continue
        for method in MCP_OPENAPI_METHODS:
            operation = item.get(method.lower())
            if isinstance(operation, dict):
                by_route[(method, path)] = (method, path, operation)
                if operation.get('operationId'):
                    by_id.setdefault(operation['operationId'], (method, path, operation))
    return by_id, by_route


def _resolve_one(by_id: dict, by_route: dict, entry, label: str):
    if isinstance(entry, str) and entry in by_id:
        return by_id[entry]
    if isinstance(entry, str) and ' ' in entry:
        method, path = entry.split(' ', 1)
        if (method.upper(), path) in by_route:
            return by_route[(method.upper(), path)]
    known = ', '.join(sorted(by_id)) or '(none)'
    raise ValueError(f'mcp_openapi_add: {label} entry {entry!r} matches no operation — known ids: {known}')


def _tool_name_for(operation_id, method: str, path: str, rename, taken: set) -> str:
    """A stable, unique, MCP- and Claude-valid tool name for one operation."""
    raw = (rename or {}).get(operation_id) if operation_id else None
    name = _sanitize_name(raw) if raw else None
    if not name and operation_id:
        name = _sanitize_name(operation_id)
    if not name:
        name = _name_from_method_path(method, path)
    if name[0].isdigit():
        name = 'op_' + name
    candidate, suffix = name[:64], 2
    while candidate in taken:
        candidate = f'{name[:62]}_{suffix}'
        suffix += 1
    taken.add(candidate)
    return candidate


def _sanitize_name(raw) -> str | None:
    """Letters, digits, `_` and `-` only; anything else becomes `_`; empty — None."""
    cleaned = re.sub(r'[^A-Za-z0-9_-]+', '_', str(raw or '')).strip('_-')
    return cleaned or None


def _name_from_method_path(method: str, path: str) -> str:
    """`GET /widgets/{widget_id}` → `get_widgets_by_widget_id`."""
    parts = []
    for segment in path.split('/'):
        if not segment:
            continue
        if segment.startswith('{') and segment.endswith('}'):
            parts.append('by_' + (_sanitize_name(segment[1:-1]) or 'id'))
        else:
            parts.append(_sanitize_name(segment) or 'root')
    return f'{method.lower()}_{"_".join(parts)}' if parts else f'{method.lower()}_root'


def _title_for(operation: dict, method: str, path: str) -> str:
    summary = _clean_text(str(operation.get('summary') or ''), 200)
    return summary or f'{method} {path}'


def _description_for(operation: dict, method: str, path: str) -> str:
    summary = _clean_text(str(operation.get('summary') or ''), 200)
    detail = _clean_text(str(operation.get('description') or ''), 1000)
    if not summary and not detail:
        first = f'Call {method} {path} on the upstream API.'
    elif summary and detail and detail != summary:
        first = f'{summary} {detail}'[:2000]
    else:
        first = (summary or detail)[:2000]
    note = (f'Calls the upstream API ({method} {path}) through this server; the host and the '
            'credentials are fixed by the server, not by the agent.')
    return f'{first}\n\n{note}'


def _patch_input_schema(server, name: str, schema: dict) -> None:
    """Replace the signature-derived input schema with the document's — the tool keeps the kit's guards."""
    tools = getattr(server._tool_manager, '_tools', None)
    if tools and name in tools:
        tools[name].parameters = schema


def _make_handler(*, method: str, path: str, bindings: list, schema: dict, base_url: str,
                  upstream_auth, timeout: float, response_limit: int, max_bytes: int,
                  body_form: bool, user_agent: str, description: str, tool_name: str):
    """The async tool function for one operation: build, call, shape — everything in a closure.

    The body takes `**kwargs`, but the SDK builds its argument model from the function's
    signature — so a real `__signature__` is attached, one named parameter per binding,
    typed from the schema. Optional parameters default to a sentinel the body treats as
    "not given" — a document default stays in the schema but is never sent.
    """

    async def handler(**kwargs: Any) -> dict[str, Any]:
        kwargs = {key: value for key, value in kwargs.items() if value is not _SENTINEL}
        url_path, params, headers, json_body, form_data = _build_request(
            bindings, kwargs, method, path, body_form=body_form)
        auth_headers, secrets = await _aresolve_upstream_auth(upstream_auth, mcp_auth_caller())
        for key in [key for key in headers if key.lower() in {k.lower() for k in auth_headers}]:
            del headers[key]
        headers.update(auth_headers)
        headers.setdefault('Accept', 'application/json')
        if json_body is not _MISSING:
            headers.setdefault('Content-Type', 'application/json')
        headers.setdefault('User-Agent', user_agent)
        try:
            async with http_pool_client(timeout=timeout, follow_redirects=False) as client:
                response = await asyncio.wait_for(
                    _call_upstream(client, method, base_url + url_path, params, headers,
                                   json_body, form_data, max_bytes), timeout=timeout)
        except (asyncio.TimeoutError, httpx.TimeoutException):
            raise McpToolError(f'Upstream timed out after {timeout:g}s — try again, or narrow the request.')
        except httpx.ConnectError:
            raise McpToolError(f'Could not reach the upstream host {_host_of(base_url)} — check base_url.')
        except httpx.HTTPError as exc:
            # Not str(exc): httpx quotes the offending header whole, credential included.
            raise McpToolError(f'Upstream request failed ({type(exc).__name__}) — check the argument values.')
        return _shape_response(response, secrets, response_limit)

    handler.__name__ = tool_name
    handler.__doc__ = description
    handler.__signature__ = _handler_signature(bindings, schema)
    return handler


def _handler_signature(bindings: list, schema: dict) -> inspect.Signature:
    """Named, typed parameters for one binding each — the SDK's argument model reads this."""
    parameters = []
    for binding in bindings:
        prop = schema.get('properties', {}).get(binding['input'], {}) if isinstance(schema, dict) else {}
        parameters.append(inspect.Parameter(
            binding['input'],
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            annotation=_python_type_of(prop),
            default=inspect.Parameter.empty if binding['required'] else _SENTINEL))
    return inspect.Signature(parameters=parameters, return_annotation=dict[str, Any])


def _python_type_of(prop: dict):
    """The Python annotation for a JSON-schema property — validation only, the schema itself is patched.

    3.1 type lists (`["string", "null"]`) take their first non-null member; a nullable
    property gets `| None`, so an explicit null validates instead of dying in pydantic.
    """
    if not isinstance(prop, dict):
        return Any
    type_name = prop.get('type')
    if isinstance(type_name, list):
        base = next((name for name in type_name if name != 'null'), None)
    else:
        base = type_name
    annotation = {'string': str, 'integer': int, 'number': float, 'boolean': bool}.get(base, Any)
    if base == 'array':
        annotation = list[Any]
    elif base == 'object':
        annotation = dict[str, Any]
    nullable = prop.get('nullable') is True or (isinstance(type_name, list) and 'null' in type_name)
    if nullable and annotation is not Any:
        annotation = annotation | None
    return annotation


def _build_request(bindings: list, kwargs: dict, method: str, path: str, body_form: bool = False):
    """(url path, query params, headers, JSON body, form data) from the agent's arguments.

    Only what the agent actually gave is sent — a document `default` stays in the schema
    for the agent to see, never in the call, so a PATCH never silently overwrites data.
    An explicit null is sent in a JSON body when the schema allows it, so a field can be
    cleared. Absent bodies come back as the `_MISSING` sentinel.
    """
    path_values, params, headers, body_props, form_data = {}, {}, {}, {}, {}
    body_whole, body_extra, body_extra_skip, has_body = _MISSING, None, frozenset(), False
    for binding in bindings:
        value = kwargs.get(binding['input'], _MISSING)
        if value is _MISSING:
            if binding['required']:
                raise McpToolError(f"Missing required argument {binding['input']!r} for {method} {path}.")
            continue
        if value is None and not (binding.get('nullable')
                                  and binding['place'] in ('body', 'body_whole', 'body_extra')):
            if binding['required']:
                raise McpToolError(f"Argument {binding['input']!r} must not be empty for {method} {path}.")
            continue
        place = binding['place']
        if place == 'path':
            path_values[binding['name']] = _encode_path_value(value)
        elif place == 'query':
            _add_query(params, binding, value)
        elif place == 'header':
            _add_header(headers, binding, value)
        elif place == 'body':
            if body_form:
                _add_form(form_data, binding, value)
            else:
                body_props[binding['name']] = value
            has_body = True
        elif place == 'body_whole':
            body_whole = value
            has_body = True
        elif place == 'body_extra':
            if not isinstance(value, dict):
                raise McpToolError(f'Argument {binding["input"]!r} must be an object of extra body fields.')
            body_extra = value
            body_extra_skip = frozenset(binding.get('skip') or ())
            has_body = True
    url_path = path
    for placeholder in re.findall(r'\{([^{}]+)\}', path):
        if placeholder not in path_values:
            raise McpToolError(f'Path parameter {placeholder!r} was not provided for {method} {path}.')
        url_path = url_path.replace('{' + placeholder + '}', path_values[placeholder])
    if '{' in url_path:
        raise McpToolError(f'Path parameter left unfilled for {method} {path}.')
    json_body, form_out = _MISSING, _MISSING
    if has_body:
        if body_form:
            if body_whole is not _MISSING:
                if not isinstance(body_whole, dict):
                    raise McpToolError(f'Argument {method} {path} form body must be an object of fields.')
                form_out = dict(body_whole)
            else:
                form_out = dict(form_data)
            if body_extra:
                for key, item in body_extra.items():
                    if key not in body_extra_skip and key not in form_out:
                        form_out[key] = item
        elif body_whole is not _MISSING:
            json_body = body_whole
        else:
            json_body = dict(body_props)
            if body_extra:
                for key, item in body_extra.items():
                    if key not in body_extra_skip and key not in json_body:
                        json_body[key] = item
    return url_path, params, headers, json_body, form_out


def _encode_path_value(value) -> str:
    """Percent-encode a whole path segment — and refuse a dot segment outright.

    Servers and proxies decode `%2e` (RFC 3986 unreserved) and normalise `..` away, so
    `%2e%2e` is not an escape at all: a value whose decoded form is `.` or `..`, or that
    contains such a segment, is refused instead of encoded.
    """
    text = str(value)
    decoded = unquote(text)
    if not decoded:
        raise McpToolError('Path value must not be empty.')
    if any(segment in ('.', '..') for segment in decoded.split('/')):
        raise McpToolError(f'Path value {text!r} is a dot segment — refused (servers normalize %2e).')
    return quote(text, safe='')


def _add_query(params: dict, binding: dict, value) -> None:
    name = binding['name']
    if binding.get('style') == 'deepObject' and isinstance(value, dict):
        for key, item in value.items():
            params[f'{name}[{key}]'] = _query_value(item)
        return
    if isinstance(value, dict):
        if binding.get('explode'):
            for key, item in value.items():
                params[key] = _query_value(item)
        else:
            params[name] = ','.join(f'{key},{_query_value(item)}' for key, item in value.items())
    elif isinstance(value, (list, tuple)):
        if binding.get('explode'):
            params[name] = [_query_value(item) for item in value]
        else:
            params[name] = ','.join(str(_query_value(item)) for item in value)
    else:
        params[name] = _query_value(value)


def _add_form(form_data: dict, binding: dict, value) -> None:
    """One form field: a nested dict becomes bracketed keys, an array repeats the field."""
    name = binding['name']
    if binding.get('style') == 'deepObject' and isinstance(value, dict):
        for key, item in value.items():
            form_data[f'{name}[{key}]'] = _query_value(item)
    elif isinstance(value, (list, tuple)):
        form_data[name] = [_query_value(item) for item in value]
    else:
        form_data[name] = _query_value(value)


def _add_header(headers: dict, binding: dict, value) -> None:
    if isinstance(value, (list, tuple)):
        headers[binding['name']] = ','.join(str(_query_value(item)) for item in value)
    else:
        headers[binding['name']] = str(_query_value(value))


def _query_value(value):
    return 'true' if value is True else 'false' if value is False else value


class _UpstreamResponse:
    """A streamed answer, capped at `max_bytes` before it is parsed — the JSON/text shim for `_shape_response`."""

    def __init__(self, status_code: int, headers, content: bytes, request, byte_capped: bool):
        self.status_code = status_code
        self.headers = headers
        self.content = content
        self.request = request
        self.byte_capped = byte_capped

    @property
    def text(self) -> str:
        return self.content.decode('utf-8', 'replace')

    def json(self):
        return json.loads(self.content)


async def _fetch_one(client, method: str, url: str, params: dict, headers: dict,
                     json_body, form_data, max_bytes: int) -> _UpstreamResponse:
    kwargs: dict = {'params': params or None, 'headers': headers}
    if json_body is not _MISSING:
        kwargs['json'] = json_body
    if form_data is not _MISSING:
        kwargs['data'] = form_data
    async with client.stream(method, url, **kwargs) as resp:
        chunks, total, capped = [], 0, False
        async for chunk in resp.aiter_bytes():
            if total + len(chunk) > max_bytes:
                take = max(0, max_bytes - total)
                chunks.append(chunk[:take])
                capped = True
                break
            chunks.append(chunk)
            total += len(chunk)
        return _UpstreamResponse(resp.status_code, resp.headers, b''.join(chunks),
                                 resp.request, capped)


async def _call_upstream(client, method: str, url: str, params: dict, headers: dict,
                         json_body, form_data, max_bytes: int):
    """One request, following same-origin redirects only (at most a few, `GET` after 301/302/303)."""
    response = await _fetch_one(client, method, url, params, headers, json_body, form_data, max_bytes)
    redirects = 0
    while (response.status_code in (301, 302, 303, 307, 308)
           and response.headers.get('location') and redirects < MCP_OPENAPI_REDIRECTS_MAX):
        nxt = urljoin(str(response.request.url), response.headers['location'])
        if _origin(nxt) != _origin(str(response.request.url)):
            raise McpToolError(f'Upstream redirected to another origin ({_host_of(nxt)}) — '
                               'not followed; narrow the request or check the upstream.')
        if response.status_code in (301, 302, 303):
            method = 'GET'
            json_body = form_data = _MISSING
            headers = {k: v for k, v in headers.items()
                       if k.lower() not in ('content-type', 'content-length')}
        response = await _fetch_one(client, method, nxt, None, headers, json_body, form_data, max_bytes)
        redirects += 1
    return response


async def _aresolve_upstream_auth(upstream_auth, caller):
    """(headers, secret values) for one call — a callable receives the caller, sync or async.

    The callable's answer and its exceptions are named by type only — the value itself
    never reaches the error text, where an agent would read it.
    """
    if upstream_auth is None:
        return {}, []
    try:
        value = upstream_auth(caller) if callable(upstream_auth) else upstream_auth
        if inspect.isawaitable(value):
            value = await value
    except Exception as exc:
        raise McpToolError(f'upstream_auth raised {type(exc).__name__} — the credential stayed on the server.')
    try:
        return _auth_headers_from(value)
    except ValueError as exc:
        raise McpToolError(f'upstream_auth answered {type(value).__name__} — expected a string or a dict '
                           f'with header/value or headers ({exc}).')


def _auth_headers_from(value):
    """A static upstream_auth form to (headers, secret parts for scrubbing)."""
    if value is None:
        return {}, []
    if isinstance(value, str):
        headers = {'Authorization': f'Bearer {_usable_credential(value)}'}
    elif isinstance(value, dict) and isinstance(value.get('headers'), dict):
        headers = {str(k): _usable_credential(v) for k, v in value['headers'].items()}
    elif isinstance(value, dict) and 'header' in value and 'value' in value:
        headers = {str(value['header']): _usable_credential(value['value'])}
    else:
        raise ValueError('a string, a dict with header/value, or a dict with headers')
    return headers, _secret_parts(headers)


def _usable_credential(value) -> str:
    """The credential without the newline a file leaves behind; an unusable one is refused, never quoted."""
    text = str(value).strip()
    if not text or not all(' ' <= char <= '~' for char in text):
        raise ValueError('the credential is empty or holds characters an HTTP header cannot carry')
    return text


def _secret_parts(headers: dict) -> list:
    """Every form a credential value can wear in an echo: whole, token, Basic parts, encoded.

    `Bearer TOPSECRET123` echoes as just `TOPSECRET123`; a `Basic` value echoes as the
    decoded user and password; a value inside a URL or a JSON string wears its encoded
    form. Longest first, so a longer part is replaced before a shorter one hides it.
    """
    parts = set()
    for value in headers.values():
        text = str(value)
        if len(text) >= 2:
            parts.add(text)
        token = text.split(' ', 1)[-1] if ' ' in text else ''
        if len(token) >= 2:
            parts.add(token)
        if text.lower().startswith('basic ') and len(token) > 4:
            try:
                decoded = base64.b64decode(token).decode('utf-8', 'replace')
            except ValueError:
                decoded = ''
            for part in decoded.split(':'):
                if len(part) >= 2:
                    parts.add(part)
        for form in (quote_plus(text), quote(text), json.dumps(text)[1:-1]):
            if len(form) >= 2:
                parts.add(form)
    return sorted(parts, key=len, reverse=True)


def _shape_response(response, secrets: list, response_limit: int) -> dict:
    """A 2xx answer as structured content (JSON) or text; an error status as one sentence."""
    status = response.status_code
    content_type = response.headers.get('content-type', '')
    if 200 <= status < 300:
        if _is_json_content_type(content_type):
            try:
                parsed = response.json()
            except ValueError:
                parsed = _MISSING
            if parsed is not _MISSING:
                result = _json_result(parsed, secrets, response_limit)
                if getattr(response, 'byte_capped', False):
                    result['_truncated'] = True
                    result['_note'] = MCP_OPENAPI_TRUNC_NOTE
                return result
            if getattr(response, 'byte_capped', False):
                raise McpToolError(f'The upstream answer is larger than {len(response.content)} bytes — '
                                   'narrow the request (filters, limit, offset).')
        text = response.text
        if _is_text_content_type(content_type) or not content_type:
            return _text_result(text, content_type, secrets, response_limit)
        return {'content_type': content_type, 'bytes': len(response.content)}
    if status in (301, 302, 303, 307, 308):
        raise McpToolError(f'Upstream {status}: redirect not followed — too many redirects, or no Location.')
    raise _upstream_error(status, content_type, response, secrets)


def _json_result(parsed, secrets: list, response_limit: int) -> dict:
    value = _scrub_value(parsed, secrets)
    if isinstance(value, dict):
        value, truncated = _truncate_dict(value, response_limit)
        if truncated:
            value['_truncated'] = True
            value['_note'] = MCP_OPENAPI_TRUNC_NOTE
        return value
    if isinstance(value, list):
        trimmed, truncated = _trim_list(value, response_limit)
        result = {'result': trimmed}
        if truncated:
            result['_truncated'] = True
            result['_note'] = MCP_OPENAPI_TRUNC_NOTE
        return result
    return {'result': value}


def _text_result(text: str, content_type: str, secrets: list, response_limit: int) -> dict:
    cleaned = _scrub_text(text, secrets)
    result = {'text': cleaned, 'content_type': content_type or 'text/plain'}
    if len(cleaned) > response_limit:
        keep = max(16, response_limit - 60)
        result = {'text': cleaned[:keep] + '\n… (truncated)',
                  'content_type': content_type or 'text/plain',
                  '_truncated': True, '_note': MCP_OPENAPI_TRUNC_NOTE}
    return result


def _upstream_error(status: int, content_type: str, response, secrets: list) -> McpToolError:
    message = _scrub_text(_extract_message(content_type, response), secrets)
    if status in (401, 403):
        text = f'Upstream {status} — the server credentials failed (the agent key was fine)'
        if message:
            text += f': {message}'
        return McpToolError(text[:MCP_OPENAPI_TEXT_MAX])
    return McpToolError(f'Upstream {status}: {message or "no message from the upstream"}'[:MCP_OPENAPI_TEXT_MAX])


def _extract_message(content_type: str, response) -> str:
    """The upstream's own words: a `message`/`detail`/`error` field, else the first text line."""
    if _is_json_content_type(content_type):
        try:
            parsed = response.json()
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            for key in ('message', 'detail', 'error', 'title', 'msg'):
                if isinstance(parsed.get(key), str) and parsed[key].strip():
                    return _clean_text(parsed[key], 200)
    for line in response.text.splitlines():
        if line.strip():
            return _clean_text(line, 200)
    return ''


def _truncate_dict(value: dict, response_limit: int):
    """(value, truncated) — fit by trimming lists by binary search and dicts recursively.

    Near-linear: each list is binary-searched once, each dict property fitted against a
    running remaining budget — no pop-one-reserialize loop, so 100k items stay fast.
    """
    if len(_json_text(value)) <= response_limit:
        return value, False
    budget = max(256, response_limit - len(MCP_OPENAPI_TRUNC_NOTE) - 60)
    return _fit_dict(copy.deepcopy(value), budget), True


def _fit_dict(value: dict, budget: int) -> dict:
    """The dict fitted into `budget` characters of JSON — whole items only, never mid-structure.

    Every entry is fitted against the running remaining budget (key, colon, comma
    included), so a later entry never pushes the dict over; the final loop is a safety net.
    """
    out = {}
    remaining = budget - 2  # the dict's own braces
    for key, item in value.items():
        key_cost = len(json.dumps(key)) + 3
        if remaining - key_cost <= 0:
            continue
        if isinstance(item, list):
            fitted = _trim_prefix(item, remaining - key_cost)
            out[key] = fitted
            remaining -= len(_json_text(fitted)) + key_cost
        elif isinstance(item, dict):
            fitted = _fit_dict(item, remaining - key_cost)
            out[key] = fitted
            remaining -= len(_json_text(fitted)) + key_cost
        elif isinstance(item, str) and len(item) > remaining - key_cost:
            keep = max(0, remaining - key_cost - 1)
            out[key] = item[:keep] + ('…' if keep < len(item) else '')
            remaining -= len(out[key]) + key_cost
        elif len(_json_text(item)) + key_cost <= remaining:
            out[key] = item
            remaining -= len(_json_text(item)) + key_cost
    while len(_json_text(out)) > budget and len(out) > 1:  # measurement slop: drop the largest
        del out[max(out, key=lambda key: len(_json_text(out[key])))]
    return out


def _trim_prefix(value: list, budget: int) -> list:
    """The longest prefix of items whose JSON fits `budget` — by binary search."""
    if len(_json_text(value)) <= budget:
        return value
    lo, hi = 0, len(value)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if len(_json_text(value[:mid])) <= budget:
            lo = mid
        else:
            hi = mid - 1
    return value[:lo]


def _trim_list(value: list, response_limit: int):
    """(prefix, truncated) — the longest prefix of items that fits, by binary search."""
    if len(_json_text({'result': value})) <= response_limit:
        return value, False
    lo, hi = 0, len(value)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if len(_json_text({'result': value[:mid], '_truncated': True,
                           '_note': MCP_OPENAPI_TRUNC_NOTE})) <= response_limit:
            lo = mid
        else:
            hi = mid - 1
    return value[:lo], True


def _scrub_text(text: str, secrets: list) -> str:
    """The actual credential values out, then the generic secret-key scrubber."""
    if not isinstance(text, str):
        return text
    for secret in sorted((str(s) for s in secrets if len(str(s)) >= 2), key=len, reverse=True):
        text = text.replace(secret, '•••')
    return logging_secret_clean(text)


def _scrub_value(value, secrets: list):
    if isinstance(value, dict):
        return {(_scrub_text(key, secrets) if isinstance(key, str) else key):
                _scrub_value(item, secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub_value(item, secrets) for item in value]
    if isinstance(value, str):
        return _scrub_text(value, secrets)
    return value


def _json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _is_json_content_type(content_type: str) -> bool:
    return 'json' in content_type.lower()


def _is_text_content_type(content_type: str) -> bool:
    low = content_type.lower()
    return low.startswith('text/') or 'xml' in low or 'javascript' in low


def _origin(url: str):
    parts = urlsplit(url)
    return (parts.scheme.lower(), (parts.hostname or '').lower(),
            parts.port or (443 if parts.scheme == 'https' else 80))


def _host_of(url: str) -> str:
    parts = urlsplit(url)
    return parts.hostname or url


def _cli_list(spec: dict, args) -> int:
    overview = mcp_openapi_operations(spec)
    if args.json:
        print(json.dumps(overview, indent=1, ensure_ascii=False))
        return 0
    for entry in overview:
        state = 'OK' if entry['supported'] else f"skip: {entry['reason']}"
        print(f"{entry['method']} {entry['path']}  {entry['operation_id'] or '-'}  "
              f"{'read' if entry['read_only'] else 'write'}  {state}")
    return 0


def _cli_serve(spec: dict, args) -> int:
    include = [entry.strip() for entry in args.include.split(',') if entry.strip()]
    writes = [entry.strip() for entry in args.writes.split(',') if entry.strip()]
    base_url = args.base_url or _first_server_url(spec)
    if not base_url:
        print('error: --base-url is required (the document has no `servers` entry)', file=sys.stderr)
        return 1
    if not args.base_url:
        print(f'note: base_url from the document\'s first `servers` entry: {base_url}', file=sys.stderr)
    upstream_auth = None
    if args.upstream_auth_env:
        value = os.environ.get(args.upstream_auth_env, '')
        if not value:
            print(f'error: {args.upstream_auth_env} is not set', file=sys.stderr)
            return 1
        upstream_auth = {'header': args.upstream_auth_header, 'value': value} \
            if args.upstream_auth_header else value
    info = spec.get('info') or {}
    server = mcp_server_new(_sanitize_name(str(info.get('title') or 'openapi')) or 'openapi',
                            str(info.get('version') or '1.0'),
                            hosts=[h.strip() for h in args.hosts.split(',') if h.strip()]
                            or (['127.0.0.1'] if args.http else None))
    try:
        result = mcp_openapi_add(server, spec, base_url=base_url, include=include, writes=writes,
                                 upstream_auth=upstream_auth, timeout=args.timeout,
                                 response_limit=args.response_limit, user_agent=args.user_agent)
    except ValueError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1
    for entry in result['registered']:
        print(f"registered {entry['name']}  {entry['method']} {entry['path']}", file=sys.stderr)
    for entry in result['skipped']:
        print(f"skipped    {entry['name'] or '-'}  {entry['method']} {entry['path']} — {entry['reason']}", file=sys.stderr)
    if args.http:
        from fastapi import FastAPI
        import uvicorn
        app = FastAPI()
        mcp_server_mount(app, server)
        print(f'http://127.0.0.1:{args.http}/mcp', file=sys.stderr)
        uvicorn.run(app, host='127.0.0.1', port=args.http, log_level='warning')
    else:
        mcp_server_stdio(server)
    return 0


def _first_server_url(spec: dict) -> str:
    servers = spec.get('servers')
    if isinstance(servers, list) and servers and isinstance(servers[0], dict):
        url = servers[0].get('url')
        if isinstance(url, str) and url.startswith(('http://', 'https://')):
            return url
    return ''


if __name__ == '__main__':
    raise SystemExit(mcp_openapi_main())
