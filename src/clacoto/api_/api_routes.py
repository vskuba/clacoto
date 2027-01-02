"""The API's one route table: every row has method, path, right and function; no right, no start.

Search: API route table, route right check, add an API route, match API path with name.

Documentation: token_api

A row is a dict `{method, path, right, function}`. The path may carry one-segment captures as
`{name}`. `api_routes_validate` refuses a row without a declared right (or with any other
missing field) before the listener binds, so an unauthenticated route cannot appear by
accident. `GET /health` is the service record's unauthenticated answer and lives in the
server, not in this protected table.
"""
from urllib.parse import unquote

from clacoto.api_ import api_handlers
from clacoto.token_.token_right import token_right_check

API_METHODS = ('GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'HEAD', 'OPTIONS')


# The protected routes. A row without a right (or with an unknown right) stops the start.
API_ROUTES = (
    {'method': 'POST', 'path': '/api/events', 'right': 'events',
     'function': api_handlers.api_handlers_events_create},
    {'method': 'POST', 'path': '/api/jobs', 'right': 'jobs',
     'function': api_handlers.api_handlers_jobs_create},
    {'method': 'GET', 'path': '/api/jobs', 'right': 'jobs',
     'function': api_handlers.api_handlers_jobs_list},
    {'method': 'DELETE', 'path': '/api/jobs/{name}', 'right': 'jobs',
     'function': api_handlers.api_handlers_jobs_drop},
    {'method': 'POST', 'path': '/api/jobs/{name}/run', 'right': 'jobs',
     'function': api_handlers.api_handlers_jobs_run},
    {'method': 'POST', 'path': '/api/human-decisions', 'right': 'human',
     'function': api_handlers.api_handlers_human_create},
    {'method': 'GET', 'path': '/api/human-decisions', 'right': 'human',
     'function': api_handlers.api_handlers_human_list},
    {'method': 'POST', 'path': '/api/human-decisions/{id}/answer', 'right': 'human',
     'function': api_handlers.api_handlers_human_answer},
)


def api_routes_validate(routes=None) -> None:
    """Refuse a route table with a row missing a field, without a known right, or repeated.

    Search: validate API routes, every API route needs a right, route table check.

    Raises:
        ValueError: a row is not a dict, lacks method/path/right/function, names an unknown
            method or right, has a path not starting with `/`, or repeats a method+path.
    """
    table = API_ROUTES if routes is None else routes
    if not isinstance(table, (tuple, list)):
        raise _ApiRouteError('API routes must be a table of rows')
    seen = set()
    for index, row in enumerate(table):
        if not isinstance(row, dict):
            raise _ApiRouteError(f'API route {index}: must be a dict')
        method = str(row.get('method') or '').upper()
        path = str(row.get('path') or '')
        right = row.get('right')
        function = row.get('function')
        if method not in API_METHODS:
            raise _ApiRouteError(f'API route {index}: unknown method {method!r}')
        if not path.startswith('/'):
            raise _ApiRouteError(f'API route {index}: path must start with /')
        if not isinstance(right, str) or not right or not token_right_check(right):
            raise _ApiRouteError(
                f'API route {index} {method} {path}: right is missing or not declared')
        if not callable(function):
            raise _ApiRouteError(f'API route {index} {method} {path}: function is not callable')
        key = (method, path)
        if key in seen:
            raise _ApiRouteError(f'API route {method} {path} appears twice')
        seen.add(key)


def api_routes_resolve(method, path, routes=None) -> dict:
    """Find the route for a method and path; `{route, params, allowed}` with route None if none.

    Search: match API route, resolve API path params, allowed methods for API path.

    Args:
        method: the request method (case-insensitive).
        path: the URL path without the query string.
        routes: the table; empty — `API_ROUTES`.

    Returns:
        dict: `{route: row or None, params: {name: value}, allowed: [methods of matching paths]}`.
    """
    table = API_ROUTES if routes is None else routes
    wanted = str(method or '').upper()
    segments = _api_path_segments(path)
    allowed = []
    for row in table:
        params = _api_route_params(row.get('path') or '', segments)
        if params is None:
            continue
        row_method = str(row.get('method') or '').upper()
        if row_method not in allowed:
            allowed.append(row_method)
        if row_method == wanted:
            return {'route': row, 'params': params, 'allowed': allowed}
    return {'route': None, 'params': {}, 'allowed': allowed}


class _ApiRouteError(ValueError):
    """A private route-table error: start refuses a bad row with this reason."""


def _api_path_segments(path: str) -> list:
    """The path's non-empty segments, each percent-decoded; a query string is not expected here."""
    raw = str(path or '')
    if not raw.startswith('/'):
        return []
    return [unquote(part) for part in raw.split('/')[1:] if part != '']


def _api_route_params(pattern: str, segments: list):
    """The `{name}` captures when the pattern matches the segments; None otherwise."""
    parts = str(pattern or '').split('/')[1:]
    if len(parts) != len(segments):
        return None
    params = {}
    for part, segment in zip(parts, segments):
        if part.startswith('{') and part.endswith('}') and len(part) > 2:
            if not segment:
                return None
            params[part[1:-1]] = segment
        elif part != segment:
            return None
    return params
