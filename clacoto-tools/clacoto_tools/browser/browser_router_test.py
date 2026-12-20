"""Tests for the browser container's router assembly — offline: no server is raised.

What is checked is the only thing this module does — that all seven responsible
routers made it into the aggregate and that their paths don't intersect. Before the first live
request this is visible in the schema: `include_router` in the current FastAPI is lazy, so a
route comes as a `_IncludedRouter` wrapper without `route.path` — you must enumerate
via `effective_route_contexts()`, otherwise the test trips exactly there.
"""
import pytest

# Everything the container promises outward: 25 paths, 26 "method + path" pairs. The list
# is kept here in full and on purpose: a silently lost route is the only breakage
# this file collects, and it must be noticed by its missing line.
EXPECTED = [
    ('DELETE', '/browser/session/{session_id}'),
    ('GET', '/browser/cookie'),
    ('GET', '/browser/health'),
    ('GET', '/browser/session'),
    ('GET', '/browser/session/{session_id}/console'),
    ('GET', '/browser/session/{session_id}/cookie'),
    ('GET', '/browser/session/{session_id}/record'),
    ('GET', '/browser/session/{session_id}/storage_state'),
    ('GET', '/browser/session/{session_id}/thumb'),
    ('GET', '/browser/session/{session_id}/watch'),
    ('POST', '/browser/scenario/run'),
    ('POST', '/browser/session'),
    ('POST', '/browser/session/{session_id}/capture'),
    ('POST', '/browser/session/{session_id}/console/start'),
    ('POST', '/browser/session/{session_id}/console/stop'),
    ('POST', '/browser/session/{session_id}/cookie/save'),
    ('POST', '/browser/session/{session_id}/goto'),
    ('POST', '/browser/session/{session_id}/pdf'),
    ('POST', '/browser/session/{session_id}/read'),
    ('POST', '/browser/session/{session_id}/record/start'),
    ('POST', '/browser/session/{session_id}/record/stop'),
    ('POST', '/browser/session/{session_id}/watch/start'),
    ('POST', '/browser/session/{session_id}/watch/stop'),
    ('POST', '/browser/snapshot'),
    ('POST', '/browser/ws/capture'),
    ('WS', '/browser/view/{session_id}'),
]


# ————— composition —————

def test_router_listing_sees_routes_behind_the_lazy_include():
    """An empty route list would print green in every check below — hence first
    a check that the enumerator sees routes behind the lazy-include wrapper."""
    for name, part in PARTS.items():
        assert _pairs_of(part), f'router {name} showed not a single route'


def test_router_exposes_the_whole_browsing_api():
    """The container's whole outward contract: a lost route is visible as a missing line."""
    assert _pairs_of(browser_router.router) == sorted(EXPECTED)


def test_router_includes_every_responsible_module():
    """The entry point raises one router: a skill not included here won't appear in projects."""
    union = sorted({pair for one in PARTS.values() for pair in _pairs_of(one)})

    assert _pairs_of(browser_router.router) == union


def test_router_invents_no_routes_of_its_own():
    """The module itself declares nothing — it only stacks others': otherwise the list would lie."""
    declared = [route for route in browser_router.router.routes
                if isinstance(route, (APIRoute, APIWebSocketRoute))]

    assert declared == []


def test_router_holds_one_socket_only():
    """The live window is one: a second socket would mean streaming the picture into two places at once."""
    sockets = [path for method, path in _pairs_of(browser_router.router) if method == 'WS']

    assert sockets == ['/browser/view/{session_id}']


# ————— intersections —————

def test_router_paths_do_not_overlap_between_the_parts():
    """That "the include order doesn't matter" rests exactly on this: a shared path between two
    modules is a route that never reaches the second owner."""
    claimed: dict = {}
    overlapped = []
    for name, part in PARTS.items():
        for path in _paths(part):
            if path in claimed:
                overlapped.append((path, claimed[path], name))
            claimed[path] = name

    assert overlapped == []


def test_router_keeps_method_and_path_pair_unique():
    """A repeated pair is a silent substitution: FastAPI keeps the handler that got in first."""
    flat = _flatten(browser_router.router.routes)

    assert len(flat) == len(set(flat)) == len(EXPECTED)


def test_router_parts_share_no_endpoint():
    """The same handler in two routers is a sign that responsibilities drifted apart."""
    endpoints = [id(one) for part in PARTS.values() for one in _endpoints(part.routes)]

    assert len(endpoints) == len(set(endpoints))


# ————— what the entry point sees —————

def test_router_describes_itself_to_the_openapi_schema():
    """Both people and client generators read the schema: it is built after the lazy includes."""
    app = FastAPI()
    app.include_router(browser_router.router)

    schema = get_openapi(title='browser', version='1', routes=app.routes)

    http = {path for path, item in schema['paths'].items()
            if any(method in item for method in ('get', 'post', 'delete'))}

    assert http == {path for method, path in EXPECTED if method != 'WS'}


def test_router_keeps_the_socket_out_of_the_http_schema():
    """The socket is not described in the schema — but must stay in the routes, otherwise the live window is empty."""
    app = FastAPI()
    app.include_router(browser_router.router)

    schema = get_openapi(title='browser', version='1', routes=app.routes)

    assert '/browser/view/{session_id}' not in schema['paths']
    assert ('WS', '/browser/view/{session_id}') in _pairs_of(browser_router.router)


def test_router_shares_one_path_between_two_methods():
    """`/browser/session` — both a list and a creation: substituting one for the other would go unnoticed."""
    app = FastAPI()
    app.include_router(browser_router.router)

    item = get_openapi(title='browser', version='1', routes=app.routes)['paths']['/browser/session']

    assert sorted(method for method in ('get', 'post', 'delete') if method in item) == ['get', 'post']


@pytest.fixture(autouse=True, scope='module')
def _fastapi_modules():
    """fastapi (~60 MB RSS, logfire and requests behind it) at run time, not at collection:
    every xdist worker collects every file, so a collection-time import lands in all workers
    at once. With `--dist loadfile` only the worker that owns this file pays. The router
    modules build their routes at import, so they come here too."""
    global FastAPI, get_openapi, APIRoute, APIWebSocketRoute
    global api, api_page, record, browser_router, snapshot, view, ws, scenario_run_router
    global PARTS
    from fastapi import FastAPI
    from fastapi.openapi.utils import get_openapi
    from fastapi.routing import APIRoute, APIWebSocketRoute
    import clacoto_tools.browser.browser_api as api
    import clacoto_tools.browser.browser_api_page as api_page
    import clacoto_tools.browser.browser_record as record
    import clacoto_tools.browser.browser_router as browser_router
    import clacoto_tools.browser.browser_snapshot as snapshot
    import clacoto_tools.browser.browser_view as view
    import clacoto_tools.browser.browser_ws as ws
    from clacoto_tools.browser.scenario.browser_scenario_run import router as scenario_run_router
    # The parts are router objects — they exist only once the modules above are imported.
    PARTS = {
        'sessions': api.router,
        'page': api_page.router,
        'view': view.router,
        'socket': ws.router,
        'scenario': scenario_run_router,
        'snapshot': snapshot.router,
        'record': record.router,
    }
    yield


def _methods_of(route) -> list:
    """A socket route has no `methods` at all — it itself is "the other protocol"."""
    return sorted(getattr(route, 'methods', None) or ['WS'])


def _flatten(routes: list) -> list:
    """Method + path pairs of a route list — accounting for the lazy `include_router`."""
    out = []
    for route in routes:
        if isinstance(route, (APIRoute, APIWebSocketRoute)):
            out += [(method, route.path) for method in _methods_of(route)]
            continue

        contexts = getattr(route, 'effective_route_contexts', None)
        if contexts is not None:
            out += [(method, (context.frontend_prefix or '') + context.original_route.path)
                    for context in contexts()
                    for method in _methods_of(context.original_route)]
            continue

        out += _flatten(getattr(route, 'routes', []))

    return out


def _walk(routes: list) -> list:
    """The route objects themselves: an include wrapper shows them only through contexts."""
    out = []
    for route in routes:
        contexts = getattr(route, 'effective_route_contexts', None)
        if contexts is not None:
            out += [context.original_route for context in contexts()]
            continue

        if isinstance(route, (APIRoute, APIWebSocketRoute)):
            out.append(route)
            continue

        out += _walk(getattr(route, 'routes', []))

    return out


def _pairs_of(router) -> list:
    return sorted(set(_flatten(router.routes)))


def _paths(router) -> list:
    return sorted({path for _, path in _pairs_of(router)})


def _endpoints(routes: list) -> list:
    """The handlers of a route list, with lazy includes taken apart."""
    return [route.endpoint for route in _walk(routes)
            if getattr(route, 'endpoint', None) is not None]
