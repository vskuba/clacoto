"""HTTP-API of the browser container: open a session, point it at a URL, kill it.

Search: http api of the browser container, open a session point it at a url kill it, browser container rest api
Documentation: browser_control

Commands come over HTTP, not through a queue: they have an answer the caller waits
for ("session open, here is its id"). Events the other way — DOM changes
(`browser_watch`), the console journal — accumulate in the session and are taken by polling:
there's no one to wait for them, and holding a socket for this costs more than asking.

There are no rights here in the sense a web app has them: the service is not for
a person, it speaks only with the backend over the internal network. Outward the port is published
on the loopback address and only for debugging. `BROWSER_API_TOKEN` turns on the header
check in case the service ever becomes reachable wider.

Handles over the open page — text, snapshot, watcher, console, login —
live in `browser_api_page`: this file is about the sessions themselves.
"""

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, field_validator

from clacoto_tools.config_.config_ import config_get

from clacoto_tools.browser.browser_memory import browser_memory_stat
from clacoto_tools.browser.browser_pool import (
    browser_pool_session_close,
    browser_pool_session_goto,
    browser_pool_session_list,
    browser_pool_session_open,
    browser_pool_stat,
    browser_pool_storage_state,
)
from clacoto_tools.browser.browser_thumb import browser_thumb_forget, browser_thumb_get

router = APIRouter()

BROWSER_API_TOKEN = config_get('BROWSER_API_TOKEN', '')
BROWSER_API_WAIT_UNTIL = ('commit', 'domcontentloaded', 'load', 'networkidle')


class BrowserSessionCreate(BaseModel):
    name: str = Field('', max_length=100, description='Human-readable session name for the list')
    site_id: int = Field(0, ge=0, description='Caller label: whose session this is')
    url: str = Field('', description='Where to go right away; empty — stay on about:blank')
    storage_state: dict | None = Field(None, description='Cookies and localStorage of a past session')
    state_name: str = Field('', max_length=60,
                            description='Take the login from a saved file (browser_cookie)')
    viewport: dict | None = Field(None, description='{"width": …, "height": …}')
    locale: str = Field('', max_length=20, description='Site UI language, e.g. ru-RU')
    timezone_id: str = Field('', max_length=60, description='Page timezone, e.g. Europe/Kyiv')
    # The exit address in full, with login and password: `socks5://user:pass@host:1080`.
    #
    # ⚠ As a string, not a number in someone else's registry: the browser container knows nothing
    # about the database and shouldn't — it has none at all. Who stores exits and where is
    # the caller's decision; a ready address arrives here.
    proxy: str = Field('', max_length=500,
                       description='Outward exit: socks5://user:pass@host:1080')
    # Who the session pretends to be. ⚠⚠ Take the string and the headers **together**: one
    # `User-Agent` without matching `Sec-CH-UA` and `Accept-Language` looks
    # worse than an honest default — the site watches the set (`useragent_.py`).
    user_agent: str = Field('', max_length=400,
                            description='Who the browser claims to be')
    extra_headers: dict | None = Field(
        None, description='Headers consistent with user_agent')

    @field_validator('url')
    @classmethod
    def _url_check(cls, value: str) -> str:
        return _url_normalize(value, required=False)


class BrowserSessionGoto(BaseModel):
    url: str
    wait_until: str = 'domcontentloaded'
    timeout_ms: int = Field(30000, ge=1000, le=180000)

    @field_validator('url')
    @classmethod
    def _url_check(cls, value: str) -> str:
        return _url_normalize(value, required=True)

    @field_validator('wait_until')
    @classmethod
    def _wait_until_check(cls, value: str) -> str:
        if value not in BROWSER_API_WAIT_UNTIL:
            raise ValueError(f'wait_until: expected one of {", ".join(BROWSER_API_WAIT_UNTIL)}')
        return value


async def browser_api_token_check(x_browser_token: str = Header('')):
    """The header check, if the token is set in the environment. Unset — no check.

    Search: check the api token header, is the request token valid, container token guard
    """
    if BROWSER_API_TOKEN and x_browser_token != BROWSER_API_TOKEN:
        raise HTTPException(status_code=401, detail='invalid token')


# The token is checked on everything but `/browser/health`: the container's healthcheck
# looks at health, and there is nowhere to slip it a header.
browser_api_auth = [Depends(browser_api_token_check)]


@router.get('/browser/health')
async def browser_api_health():
    """Service liveness. No token — the container's healthcheck looks at this route.

    Search: browser service liveness route, container healthcheck endpoint, is the browser service up
    """
    return {'status': 'ok', 'pool': browser_pool_stat()}


@router.get('/browser/session', dependencies=browser_api_auth)
async def browser_api_session_list():
    """The session list together with memory — the very reason the list gets looked at.

    Search: session list with memory, which browser sessions are open, list sessions and their memory
    """
    sessions = browser_pool_session_list()
    return {
        'sessions': sessions,
        'total': len(sessions),
        'pool': browser_pool_stat(),
        'memory': browser_memory_stat(),
    }


@router.post('/browser/session', status_code=201, dependencies=browser_api_auth)
async def browser_api_session_create(data: BrowserSessionCreate):
    """Opens a session: an isolated context with one page in it.

    Search: open a browser session, create an isolated context with a page, start a new session

    The login can be passed in the body (`storage_state`) or named
    (`state_name`) — then it is read from a file saved earlier. The second
    exists so the caller never has to haul someone else's cookies
    through itself: it knows the name, and the login itself never leaves the container.
    """
    storage_state = data.storage_state
    if storage_state is None and data.state_name:
        # Read lazily: the files may not exist at all, and there is no reason
        # to drag the module working with them into every session-list request.
        from clacoto_tools.browser.browser_cookie import browser_cookie_state_load

        try:
            storage_state = browser_cookie_state_load(data.state_name) or None
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        if storage_state is None:
            raise HTTPException(status_code=404,
                                detail=f'no saved login "{data.state_name}"')

    try:
        session = await browser_pool_session_open(
            name=data.name,
            url=data.url,
            storage_state=storage_state,
            viewport=data.viewport,
            site_id=data.site_id,
            locale=data.locale,
            timezone_id=data.timezone_id,
            proxy=data.proxy,
            user_agent=data.user_agent,
            extra_headers=data.extra_headers,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ConnectionError as e:
        # The session did not open on the navigation — the pool already killed it, and the
        # caller needs the reason: 502, as on a standalone `/goto`. Before this there was a 500
        # here and an unclosed tab.
        raise HTTPException(status_code=502, detail=str(e))

    return {'session': session}


@router.delete('/browser/session/{session_id}', dependencies=browser_api_auth)
async def browser_api_session_delete(session_id: str):
    """Kills a session. A repeat call is not an error: the result is the same — no session.

    Search: kill a browser session, delete a session idempotently, close a session by id
    """
    closed = await browser_pool_session_close(session_id)
    browser_thumb_forget(session_id)
    return {'session_id': session_id, 'closed': closed}


@router.get('/browser/session/{session_id}/thumb', dependencies=browser_api_auth)
async def browser_api_session_thumb(session_id: str, fresh: bool = False):
    """The session's page thumbnail — to recognize a tab by sight.

    Search: session page thumbnail, recognize a tab by sight, small preview of a session page

    The frame is taken on demand and cached: it costs a full page render, and
    a column holds up to two dozen cards.

    A failed snapshot comes with code 200 and text in `error`: the page could
    hang on its own JavaScript — such are exactly what's interesting in the list — and there is
    no reason to drop the whole list over it.
    """
    try:
        return await browser_thumb_get(session_id, fresh=fresh)
    except KeyError:
        raise HTTPException(status_code=404, detail='session not found')


@router.post('/browser/session/{session_id}/goto', dependencies=browser_api_auth)
async def browser_api_session_goto(session_id: str, data: BrowserSessionGoto):
    """Moves the session's page to a URL.

    Search: move a session page to a url, navigate the session, open a url in the session
    """
    try:
        session = await browser_pool_session_goto(
            session_id, data.url, wait_until=data.wait_until, timeout_ms=data.timeout_ms)
    except KeyError:
        raise HTTPException(status_code=404, detail='session not found')
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        # Page failures themselves land here: timeout, unavailable host, break-off.
        # That is not our fault and not a 500 — the caller should see the reason.
        raise HTTPException(status_code=502, detail=f'page did not open: {e}')

    return {'session': session}


@router.get('/browser/session/{session_id}/storage_state', dependencies=browser_api_auth)
async def browser_api_session_storage_state(session_id: str):
    """Cookies and localStorage of the session — so the next one opens already authorized.

    Search: cookies and localstorage of a session, export the session login, save session auth state
    """
    try:
        state = await browser_pool_storage_state(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail='session not found')

    return {'storage_state': state}


def _url_normalize(value: str, required: bool) -> str:
    value = (value or '').strip()
    if not value:
        if required:
            raise ValueError('url is required')
        return ''
    if not value.startswith(('http://', 'https://')):
        raise ValueError('url must start with http:// or https://')
    return value
