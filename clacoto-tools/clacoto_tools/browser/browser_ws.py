"""Websocket address capture: open a page, catch the connection, close.

Search: websocket address capture open page catch connection close, find websockets a page opens, capture ws urls
Documentation: browser_ws

A site's live chat travels by websocket, and its address is assembled by the page's JS — it is not
in the markup, and cannot be reached over HTTP (checked: the chat page serves 8 KB without a single
mention of a socket). But the address itself lives long and contains session tokens, so
a browser is needed once: opened, peeked at, closed.

Further on an ordinary Python client holds the socket. The difference in price is decisive: a Chromium tab
with a chat page costs ~143 MB, and a websocket client — tens of kilobytes.
Two hundred accounts in the first form are 29 GB, in the second — a few megabytes.

The page here is **temporary**: its own session, its own tab, killed in `finally`.
There is no point holding it open — the whole meaning is not to hold it.
"""

import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from clacoto_tools.logging_.logging_ import logger_info

from clacoto_tools.browser.browser_api import browser_api_auth
from clacoto_tools.browser.browser_pool import (browser_pool_session_close, browser_pool_session_get,
                                   browser_pool_session_open)

router = APIRouter()

# The socket comes up not at once: the chat page loads its module, then connects.
# Thirty seconds sufficed in all measurements, waiting further makes no sense.
BROWSER_WS_WAIT_SEC = 30

# There can be several addresses (analytics, live chat) — we hand over all, the caller chooses.
BROWSER_WS_LIMIT = 10

# A pause after the warmup: the application needs to come up, otherwise the navigation to the chat
# happens "too early" again.
BROWSER_WS_WARMUP_SEC = 8


class BrowserWsCapture(BaseModel):
    """What to open and how long to wait for a connection."""

    url: str = Field(..., description='The page where the socket comes up')
    warmup_url: str = Field('', description='Open before it: on some sites the chat '
                                            'does not come up from a direct navigation')
    click_selector: str = Field('', max_length=500,
                                description='Click instead of navigating: on some sites the chat '
                                            'opens only by a button')
    session_id: str = Field('', description='A ready session; empty — a temporary one is started')
    storage_state: dict | None = Field(None, description='Login for the temporary session')
    wait_sec: int = Field(BROWSER_WS_WAIT_SEC, ge=1, le=120)


@router.post('/browser/ws/capture', dependencies=browser_api_auth)
async def browser_ws_capture_post(data: BrowserWsCapture):
    """Opens a page and returns the websocket addresses it brought up.

    Search: open a page and return its websocket addresses, capture websocket urls, which ws does the page open

    Its own session is always killed, someone else's — never: a person could have opened it, and closing
    it here would mean taking the page away from them.
    """
    own = not data.session_id
    if own:
        try:
            session = await browser_pool_session_open(name='ws-capture',
                                                      storage_state=data.storage_state)
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e))
        session_id = session['session_id']
    else:
        session_id = data.session_id

    entry = browser_pool_session_get(session_id)
    if entry is None:
        raise HTTPException(status_code=404, detail='no such session')

    page = entry['page']
    found: list[str] = []
    page.on('websocket', lambda ws: found.append(ws.url) if len(found) < BROWSER_WS_LIMIT else None)

    try:
        # We leave the page only if we already stand on the target one: the same address (and with a
        # hash — all the more) the browser does not reload, and an already raised socket does not
        # announce itself a second time — the capture was returning empty exactly where the socket
        # certainly was. If the page is another one, leaving is pointless: an ordinary navigation gives an event.
        #
        # ⚠ A spare departure is not harmless. A single-page application keeps login in
        # the page's memory: entering the main page (and `about:blank` all the more)
        # remounts it, and the chat after that does not open at all. It is exactly on this
        # that the capture used to stumble.
        if _same_page(page.url, data.url):
            away = data.warmup_url or 'about:blank'
            try:
                await page.goto(away, wait_until='domcontentloaded', timeout=60000)
                await asyncio.sleep(BROWSER_WS_WARMUP_SEC)
            except Exception as e:
                logger_info(f'[browser] departure to {away[:60]} failed: {e}')

        # A button instead of a navigation. It happens the chat opens only this way: by a
        # direct address the page brings up neither the chat nor the socket — checked both by
        # navigation, and reload, and entering via the main page.
        if data.click_selector:
            try:
                await page.click(data.click_selector, timeout=20000)
            except Exception as e:
                logger_info(f'[browser] chat button {data.click_selector[:40]}: {e}')
        else:
            await page.goto(data.url, wait_until='domcontentloaded', timeout=60000)

        # We wait for the connection, not a fixed pause: usually the socket comes up in
        # 10-20 seconds, and extra waiting is a held tab of 143 MB.
        for _ in range(int(data.wait_sec) * 2):
            if found:
                await asyncio.sleep(2)   # let neighboring sockets come up
                break
            await asyncio.sleep(0.5)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f'the page did not open: {e}')
    finally:
        if own:
            await browser_pool_session_close(session_id)

    logger_info(f'[browser] socket capture on {data.url[:60]}: found {len(found)}')

    return {'sockets': found, 'session_id': '' if own else session_id}


def _same_page(current: str, target: str) -> bool:
    """The same page? We do not count the hash: it does not cause a reload."""
    return str(current or '').split('#')[0].rstrip('/') == str(target or '').split('#')[0].rstrip('/')
