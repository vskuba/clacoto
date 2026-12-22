"""HTTP-API over the open page: text, snapshot, watcher, console, login.

Search: http api over the open page, text snapshot watcher console login, page operations over rest
Documentation: browser_control

Everything you can ask an **already living** session without touching its address or its
state. Separate from `browser_api` because the question there is different: that file is about
sessions as such (open, point, kill), this one — about page contents.

The handles are gathered in one place, not spread over their own modules, on purpose: the
modules themselves (`browser_read`, `browser_capture`, `browser_watch`, `browser_console`,
`browser_cookie`) get by without FastAPI, and you can call them from a script, from a
scenario, from someone else's process — anywhere there is no HTTP at all.

Response codes are about the request, not the contents: no session — 404, page
closed — 409. A failed read or snapshot comes with code **200** and text in
`error`: you usually ask exactly when something is wrong with the page,
and a 500 would take away the only way to look at it.
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from clacoto_tools.browser.browser_api import browser_api_auth
from clacoto_tools.browser.browser_capture import (BROWSER_CAPTURE_QUALITY, browser_capture_pdf,
                                      browser_capture_shot)
from clacoto_tools.browser.browser_console import (browser_console_info, browser_console_rows,
                                      browser_console_session_start,
                                      browser_console_session_stop)
from clacoto_tools.browser.browser_cookie import (browser_cookie_expiry, browser_cookie_header,
                                     browser_cookie_netscape, browser_cookie_state_list,
                                     browser_cookie_state_save)
from clacoto_tools.browser.browser_pool import (browser_pool_session_get, browser_pool_storage_state)
from clacoto_tools.browser.browser_read import BROWSER_READ_TEXT_LIMIT, browser_read_page
from clacoto_tools.browser.browser_watch import (browser_watch_info, browser_watch_start,
                                    browser_watch_stop, browser_watch_take)

router = APIRouter()


class BrowserPageRead(BaseModel):
    selector: str = Field('body', max_length=500, description='Reading root — narrowing is cheaper than trimming')
    links: bool = Field(False, description='Collect the page links along the way')
    limit: int = Field(BROWSER_READ_TEXT_LIMIT, ge=100, le=200000)


class BrowserPageCapture(BaseModel):
    selector: str = Field('', max_length=500, description='Crop by element; empty — the window')
    full_page: bool = Field(False, description='Whole page, with scrolling')
    quality: int = Field(BROWSER_CAPTURE_QUALITY, ge=10, le=100)


class BrowserPageWatch(BaseModel):
    selector: str = Field('body', max_length=500, description='Which subtree to watch')
    attributes: bool = Field(False, description='Count attribute edits too — usually that is noise')
    limit: int = Field(0, ge=0, le=5000, description='0 — the default cap')


class BrowserPageConsole(BaseModel):
    filter: str = Field('', max_length=200, description='Record only messages containing this text')
    limit: int = Field(0, ge=0, le=5000, description='0 — the default cap')


class BrowserPageStateSave(BaseModel):
    name: str = Field(..., min_length=1, max_length=60, description='Name to save the login under')


@router.post('/browser/session/{session_id}/read', dependencies=browser_api_auth)
async def browser_api_page_read(session_id: str, data: BrowserPageRead):
    """Readable page text — what a person sees, without markup.

    Search: readable page text without markup, what a person sees on the page, read the page as text
    """
    entry = _entry(session_id)

    return await browser_read_page(entry['page'], selector=data.selector,
                                   links=data.links, limit=data.limit)


@router.post('/browser/session/{session_id}/capture', dependencies=browser_api_auth)
async def browser_api_page_capture(session_id: str, data: BrowserPageCapture):
    """A frame of the page or of an element as a `data:` string.

    Search: frame of the page or element as data string, screenshot over the api, capture the page as base64
    """
    entry = _entry(session_id)

    return await browser_capture_shot(entry['page'], selector=data.selector,
                                      full_page=data.full_page, quality=data.quality)


@router.post('/browser/session/{session_id}/pdf', dependencies=browser_api_auth)
async def browser_api_page_pdf(session_id: str, landscape: bool = False):
    """The page as PDF: text stays text, pagination is up to the browser.

    Search: page as pdf with text staying text, export the page to pdf, print the page to pdf
    """
    entry = _entry(session_id)

    return await browser_capture_pdf(entry['page'], landscape=landscape)


@router.post('/browser/session/{session_id}/watch/start', dependencies=browser_api_auth)
async def browser_api_page_watch_start(session_id: str, data: BrowserPageWatch):
    """Turns on DOM watching. A repeat call starts the watch over.

    Search: turn on dom watching, start watching page changes, begin the dom watch
    """
    entry = _entry(session_id)

    options = {'selector': data.selector, 'attributes': data.attributes}
    if data.limit:
        options['limit'] = data.limit

    return {'watch': await browser_watch_start(entry, **options)}


@router.post('/browser/session/{session_id}/watch/stop', dependencies=browser_api_auth)
async def browser_api_page_watch_stop(session_id: str):
    """Stops the watch and returns the last batch — the one you usually stop for.

    Search: stop the watch and return the last batch, end dom watching, stop and collect changes
    """
    entry = _entry(session_id)
    rows = await browser_watch_stop(entry)

    return {'rows': rows, 'total': len(rows)}


@router.get('/browser/session/{session_id}/watch', dependencies=browser_api_auth)
async def browser_api_page_watch_get(session_id: str, clear: bool = True):
    """What changed since the last poll. `clear=false` — don't take it away, just look.

    Search: what changed since the last poll, read dom watch changes, peek at page changes
    """
    entry = _entry(session_id)
    rows = browser_watch_take(entry, clear=clear)

    return {'rows': rows, 'total': len(rows), 'watch': browser_watch_info(entry.get('watch'))}


@router.post('/browser/session/{session_id}/console/start', dependencies=browser_api_auth)
async def browser_api_page_console_start(session_id: str, data: BrowserPageConsole):
    """Turns on the console journal for the whole session — with all its windows.

    Search: turn on the console journal for the session, start recording console, begin console capture
    """
    entry = _entry(session_id)

    options = {'text_filter': data.filter}
    if data.limit:
        options['limit'] = data.limit
    state = browser_console_session_start(entry, **options)

    return {'console': browser_console_info(state)}


@router.post('/browser/session/{session_id}/console/stop', dependencies=browser_api_auth)
async def browser_api_page_console_stop(session_id: str):
    """Stops the journal and returns what accumulated.

    Search: stop the console journal and return it, end console recording, stop and collect console
    """
    entry = _entry(session_id)
    rows = browser_console_session_stop(entry)

    return {'rows': rows, 'total': len(rows)}


@router.get('/browser/session/{session_id}/console', dependencies=browser_api_auth)
async def browser_api_page_console_get(session_id: str, filter: str = '', kinds: str = ''):
    """The page journal: `kinds=error,pageerror` — only what makes steps fail.

    Search: page console journal filtered by kind, read console errors, get the page console rows
    """
    entry = _entry(session_id)
    state = entry.get('console')
    rows = browser_console_rows(state, text_filter=filter, kinds=kinds)

    return {'rows': rows, 'total': len(rows), 'console': browser_console_info(state)}


@router.get('/browser/session/{session_id}/cookie', dependencies=browser_api_auth)
async def browser_api_page_cookie(session_id: str, url: str = ''):
    """
    The session login in a form usable by an ordinary HTTP client.

    Search: session login for an ordinary http client, cookies usable by curl, export session cookies

    ⚠ **This hands out the session itself, not information about it.** The `Cookie` header
    equals the password: you can log in with it without a password and without a second factor.
    The handle lives behind the token and is meant for our own code — the code
    that replaces an expensive scenario run with one request (`net_watch` shows which exactly).
    """
    _entry(session_id)

    try:
        state = await browser_pool_storage_state(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail='session not found')

    return {
        'header': browser_cookie_header(state, url) if url else '',
        'netscape': browser_cookie_netscape(state),
        'expiry': browser_cookie_expiry(state),
    }


@router.post('/browser/session/{session_id}/cookie/save', dependencies=browser_api_auth)
async def browser_api_page_cookie_save(session_id: str, data: BrowserPageStateSave):
    """
    Puts the session login into a file — so it survives a container restart.

    Search: save the session login to a file, persist cookies across restart, store the login state

    The reverse trip is `state_name` when opening a session (`POST /browser/session`):
    it will open already logged in, without walking the form.
    """
    _entry(session_id)

    try:
        state = await browser_pool_storage_state(session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail='session not found')

    try:
        path = browser_cookie_state_save(state, data.name)
    except (ValueError, OSError) as e:
        raise HTTPException(status_code=422, detail=str(e))

    return {'name': data.name, 'path': path, 'expiry': browser_cookie_expiry(state)}


@router.get('/browser/cookie', dependencies=browser_api_auth)
async def browser_api_page_cookie_list():
    """Which logins lie on the disk: name, size, when saved.

    Search: which logins lie on disk, list saved cookie states, saved login files
    """
    states = browser_cookie_state_list()

    return {'states': states, 'total': len(states)}


def _entry(session_id: str) -> dict:
    """The session record or a refusal. A closed page — 409: the session exists, but
    there is nothing to work with it by, and 404 would lie."""
    entry = browser_pool_session_get(session_id)
    if entry is None:
        raise HTTPException(status_code=404, detail='session not found')
    if entry['page'].is_closed():
        raise HTTPException(status_code=409, detail='session page is closed')

    return entry
