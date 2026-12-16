"""One way into the browser container for everyone calling it from the project side.

Search: one way into the browser container from the project, relay requests to the container, upstream client to the browser

The address, the token, and the response-code relay are needed by both sessions and
scenarios. Keeping it in one module place, not a copy in every project: drifted copies
give the nastiest sort of bug — half the requests go with a token, half
without, and it only shows on prod, where the token is set.

The container itself stores nothing (see `browser_scenario_run`): storage and journal are
here, at the caller, which has a database.
"""

import httpx
from fastapi import HTTPException

from clacoto.config_.config_ import config_get

# The service name from compose, not `localhost`: the container's loopback port is visible
# from the host only, a neighbouring container has no way in there. So it comes
# from each project's `.env` (`BROWSER_URL`), not hardcoded here.
BROWSER_UPSTREAM_URL = config_get('BROWSER_URL', 'http://browser:8000')
BROWSER_UPSTREAM_TOKEN = config_get('BROWSER_API_TOKEN', '')

# A navigation by URL inside the container waits tens of seconds (its own timeout per step),
# headroom on top — so that the timeout fires where it is meaningful and returns a 502
# with a reason, instead of breaking here namelessly.
BROWSER_UPSTREAM_TIMEOUT = 60.0

# A scenario is up to a hundred steps of 10 s each, and it must be waited out longer than
# one navigation. The cap here doesn't spare the container (it has its own step timeouts), it stops
# the request from hanging forever if the container falls silent mid-run.
BROWSER_UPSTREAM_SCENARIO_TIMEOUT = 600.0


def browser_upstream_headers() -> dict:
    """The token header, if the token is set. Unset — the container checks nothing.

    Search: token header if the token is set, upstream auth headers, container request headers
    """
    return {'X-Browser-Token': BROWSER_UPSTREAM_TOKEN} if BROWSER_UPSTREAM_TOKEN else {}


def browser_upstream_ws_url(path: str) -> str:
    """`http://browser:8000` → `ws://browser:8000` — a websocket has its own scheme.

    Search: http container url to websocket scheme, ws url of the container, websocket address of the browser
    """
    base = BROWSER_UPSTREAM_URL

    if base.startswith('https://'):
        return 'wss://' + base[len('https://'):] + path
    if base.startswith('http://'):
        return 'ws://' + base[len('http://'):] + path

    return base + path


async def browser_upstream_request(method: str, path: str, payload: dict | None = None,
                                   timeout: float = BROWSER_UPSTREAM_TIMEOUT,
                                   base: str = '') -> dict:
    """A request to the container with a transparent relay of its response code.

    Search: request to the container relaying its code, call the container transparently, upstream request with status relay

    The container's code goes outward as is: "no such session" must stay a 404,
    not turn into a 502 "browser unavailable" — those are different reasons to call.

    `base` — the container's absolute address **for this one request**: by default
    empty, and then the module-level `BROWSER_UPSTREAM_URL` rules, as all requests lived
    before this variable. Needed when a second container runs alongside — a live
    browser with a window (`BROWSER_POOL_HEADLESS=0`) whose manual runs must not
    go into the shared service.

    ⚠ The address moves, not the contract: the token and the code relay are shared. A different
    `base` is another container with the same expectations, not another protocol.
    """
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.request(method, (base or BROWSER_UPSTREAM_URL) + path,
                                            json=payload, headers=browser_upstream_headers())
    except httpx.HTTPError as e:
        raise HTTPException(status_code=502, detail=f'browser container unavailable: {e}')

    body = response.json() if response.content else {}

    if response.status_code >= 400:
        detail = body.get('detail') if isinstance(body, dict) else None
        raise HTTPException(status_code=response.status_code, detail=detail or 'browser container error')

    return body
