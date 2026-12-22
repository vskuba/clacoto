"""A live session window: page frames outward, input back in.

Search: live session window frames out input back in, stream the page and take input, live view websocket
Documentation: browser_view

The picture is given by a CDP screencast (`Page.startScreencast`): Chromium itself sends JPEG
when something on the page changed, and keeps silent while it is still. A loop with
screenshots would give the same picture, but would pay a full render per frame —
including those where nothing changed.

⚠ **A still page hands out exactly one frame and falls silent** — forever, while nothing
happens on it. A check like "wait for three frames" on a static
page will hang, and that is correct behavior, not a breakdown.

The window looks at one page at a time, but a session can hold several: the site
opens a child window, and it becomes the next tab. Frames come only from
the current tab — a screencast from all at once would triple the traffic for the sake of pictures
nobody looks at.

Input is parsed by `browser_view_input`, elements chosen by the inspector come from
`browser_inspect`, a navigation typed into the address bar is noted by `browser_record`.
"""

import asyncio
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from clacoto_tools.logging_.logging_ import logger_info

from clacoto_tools.browser.browser_api import BROWSER_API_TOKEN
from clacoto_tools.browser.browser_inspect import browser_inspect_queue, browser_inspect_set
from clacoto_tools.browser.browser_pool import (browser_pool_context_pages,
                                   browser_pool_session_get)
from clacoto_tools.browser.browser_record import browser_record_goto
from clacoto_tools.browser.browser_view_input import (BROWSER_VIEW_INPUT_PASTE_LIMIT,
                                         browser_view_input_apply,
                                         browser_view_input_url)

router = APIRouter()

BROWSER_VIEW_FORMAT = 'jpeg'
BROWSER_VIEW_QUALITY = 60
BROWSER_VIEW_MAX_WIDTH = 1280
BROWSER_VIEW_MAX_HEIGHT = 800

# The frame queue is short on purpose. A live window needs a fresh frame, not a full
# tape: a slow client should lose intermediate frames and see the current one,
# not fall further behind every second.
BROWSER_VIEW_QUEUE_SIZE = 2

# Close codes from the private 4000–4999 range: 4401 — wrong token,
# 4404 — no session. The client shows the reason, not a silent break.
BROWSER_VIEW_CLOSE_TOKEN = 4401
BROWSER_VIEW_CLOSE_NOT_FOUND = 4404

# The action's error text in the status line. Playwright's messages are multiline,
# with a "call log" of fifty lines — the caption under the screen has no use for it.
BROWSER_VIEW_ERROR_LIMIT = 200


@router.websocket('/browser/view/{session_id}')
async def browser_view_socket(websocket: WebSocket, session_id: str, token: str = ''):
    """The session's frame stream and the intake of input events.

    Search: session frame stream and input intake, live view socket, stream frames and receive input

    The token is accepted both by the `X-Browser-Token` header and the `?token=` parameter:
    the header is set by a server-side client (the application's proxy), and a browser's
    `new WebSocket()` cannot set headers at all — it is left with the parameter.
    """
    await websocket.accept()

    header_token = websocket.headers.get('x-browser-token', '')
    if BROWSER_API_TOKEN and BROWSER_API_TOKEN not in (token, header_token):
        await websocket.close(code=BROWSER_VIEW_CLOSE_TOKEN, reason='wrong token')
        return

    entry = browser_pool_session_get(session_id)
    if entry is None or entry['page'].is_closed():
        await websocket.close(code=BROWSER_VIEW_CLOSE_NOT_FOUND, reason='no such session')
        return

    context = entry['context']
    frames: asyncio.Queue = asyncio.Queue(maxsize=BROWSER_VIEW_QUEUE_SIZE)
    state = {'metadata': {}, 'page': entry['page'], 'cdp': None}
    tasks: set = set()
    send_lock = asyncio.Lock()
    switch_lock = asyncio.Lock()

    async def emit(message: dict):
        # One socket — one send at a time: frames come from their own task, the tab
        # list — from the context's event handler. Without a lock two `send_json`s
        # manage to shuffle the bytes of one frame. A closed window is not an error:
        # the tab handler learns of a socket break last.
        async with send_lock:
            try:
                await websocket.send_json(message)
            except Exception:
                pass

    def spawn(coro):
        """A background task with a reference in `tasks`: without one the garbage collector cuts it off."""
        task = asyncio.create_task(coro)
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    async def view_switch(page):
        """Switches the window to a tab: we kill the old screencast, start a new one."""
        async with switch_lock:
            if state['cdp'] is not None:
                await _cast_stop(state['cdp'])

            state['page'] = page
            state['metadata'] = {}
            while not frames.empty():
                frames.get_nowait()

            state['cdp'] = await _cast_start(page, frames, state, tasks)

        await emit(_tabs_payload(context, page))

    async def tabs_refresh():
        """The tab list to the client. The current one closed — the window returns to the first."""
        pages = browser_pool_context_pages(context)
        if not pages:
            return
        if state['page'].is_closed():
            await view_switch(pages[0])
            return
        await emit(_tabs_payload(context, state['page']))

    def on_close(_page):
        spawn(tabs_refresh())

    def watch(page):
        """A subscription to tab closing. We keep the pairs to remove them at the end."""
        page.on('close', on_close)
        watched.append(page)

    def on_page(page):
        # A child window pops over the parent — the admin window follows,
        # as a real browser does: otherwise a popped-up login form
        # would stay invisible, and the page under it — frozen.
        watch(page)
        spawn(view_switch(page))

    watched: list = []
    context.on('page', on_page)
    for page in browser_pool_context_pages(context):
        watch(page)

    await view_switch(entry['page'])
    logger_info(f'[browser] window open: {session_id}')

    sender = asyncio.create_task(_frames_send(emit, frames, state))
    # The element chosen by the inspector comes from the page through a binding, not
    # as an answer to a message: a poke is done by a person, and there is nothing to wait for in a loop.
    picker = asyncio.create_task(_inspect_send(emit, entry))
    try:
        while True:
            message = await websocket.receive_json()
            entry['used_at'] = time.time()

            try:
                await _message_apply(message, context, state, view_switch, emit, session_id, entry)
            except Exception as e:
                # A failed action — a line to the client, not the window's end. A typo in
                # an address and a page that did not load in time happen constantly, and
                # killing a live session because of them means losing the person's login.
                await emit({'type': 'error', 'text': _error_text(e)})
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger_info(f'[browser] window {session_id} broke off: {e}')
    finally:
        sender.cancel()
        picker.cancel()
        # We remove the subscriptions for sure: the context lives longer than the window, and a left
        # handler would pile up tasks for a long-closed socket on every popup.
        context.remove_listener('page', on_page)
        for page in watched:
            page.remove_listener('close', on_close)
        await _cast_stop(state['cdp'])
        logger_info(f'[browser] window closed: {session_id}')


async def _inspect_send(emit, entry: dict):
    """Streams the inspector-chosen elements to the client while the window is open."""
    queue = browser_inspect_queue(entry)
    while True:
        await emit(await queue.get())


async def _message_apply(message: dict, context, state: dict, view_switch, emit,
                         session_id: str = '', entry: dict | None = None):
    """A client message: tabs and the clipboard are here, everything else — upon the current page."""
    kind = message.get('type', '')

    if kind == 'inspect':
        # The inspector is a session property, not the window's: switched and left to another
        # admin tab, came back — the mode is where it was left.
        if entry is not None:
            await browser_inspect_set(entry, bool(message.get('on')))
        return

    if kind == 'copy':
        # The reverse side of a paste: something was selected in someone else's Chromium, and the system
        # clipboard on the person's machine does not know about it. We hand the selection over as text; putting it
        # into the clipboard is the client's business, the server has no access to it.
        text = await state['page'].evaluate('() => (window.getSelection() || "").toString()')
        await emit({'type': 'clipboard', 'text': (text or '')[:BROWSER_VIEW_INPUT_PASTE_LIMIT]})
        return

    if kind == 'tab':
        pages = browser_pool_context_pages(context)
        index = int(message.get('index', 0))
        if not 0 <= index < len(pages):
            raise RuntimeError('no such tab')
        await view_switch(pages[index])
        return

    if kind == 'tab_close':
        pages = browser_pool_context_pages(context)
        index = int(message.get('index', 0))
        if index == 0:
            raise RuntimeError('the first tab cannot be closed — it is the session itself')
        if not 0 <= index < len(pages):
            raise RuntimeError('no such tab')

        # On the current tab's closing the window returns to the first one by itself: the page
        # will send `close`, and `tabs_refresh` will switch to it.
        await pages[index].close()
        return

    await browser_view_input_apply(state['page'], message, state['metadata'])

    # The address bar is the only navigation the live screen
    # records itself: a navigation by link is already described by a click, and a second `goto` step
    # next to it would take the page away before the click got to fire. We record what was typed,
    # not the final `page.url`: the person showed exactly this address, and where
    # it will throw on a run is the site's business.
    if kind == 'goto' and session_id:
        url = browser_view_input_url(message.get('url', ''))
        if url:
            browser_record_goto(session_id, url)


async def _cast_start(page, frames: asyncio.Queue, state: dict, tasks: set):
    """Starts the page's screencast. Returns the CDP session — that is what to kill later."""
    cdp = await page.context.new_cdp_session(page)

    def on_frame(params: dict):
        # Every frame must be acknowledged, including a dropped one: Chromium holds
        # exactly one frame "in flight" and without `screencastFrameAck` falls silent forever.
        ack = asyncio.create_task(_frame_ack(cdp, params.get('sessionId')))
        tasks.add(ack)
        ack.add_done_callback(tasks.discard)

        state['metadata'] = params.get('metadata') or {}

        if frames.full():
            frames.get_nowait()
        frames.put_nowait(params.get('data', ''))

    cdp.on('Page.screencastFrame', on_frame)
    await cdp.send('Page.startScreencast', {
        'format': BROWSER_VIEW_FORMAT,
        'quality': BROWSER_VIEW_QUALITY,
        'maxWidth': BROWSER_VIEW_MAX_WIDTH,
        'maxHeight': BROWSER_VIEW_MAX_HEIGHT,
        'everyNthFrame': 1,
    })
    return cdp


async def _frame_ack(cdp, frame_session_id):
    """The frame acknowledgment. We swallow the error: the window could close between the frame and the answer."""
    try:
        await cdp.send('Page.screencastFrameAck', {'sessionId': frame_session_id})
    except Exception:
        pass


async def _frames_send(emit, frames: asyncio.Queue, state: dict):
    """Hands frames to the client. The address goes with the frame — it is a property, not a query into the browser."""
    while True:
        data = await frames.get()
        await emit({'type': 'frame', 'data': data, 'url': state['page'].url})


def _tabs_payload(context, current) -> dict:
    """The tab list for the client.

    The page's title is deliberately absent here: `page.title()` is a call into
    the page, and a site busy with its own JavaScript would make the window wait for its
    answer. The address is an object property and is taken instantly.
    """
    pages = browser_pool_context_pages(context)

    return {
        'type': 'tabs',
        'tabs': [{'index': i, 'url': page.url} for i, page in enumerate(pages)],
        'active': pages.index(current) if current in pages else 0,
    }


def _error_text(error: Exception) -> str:
    """The error's first line for the caption under the screen.

    Some Playwright exceptions have an empty text — a timeout, say — and the client
    would get an empty caption instead of a reason. Then we show the class name.
    """
    text = str(error).strip().splitlines()
    return (text[0] if text else type(error).__name__)[:BROWSER_VIEW_ERROR_LIMIT]


async def _cast_stop(cdp):
    """Kills the screencast and detaches CDP. The session itself goes on living."""
    if cdp is None:
        return
    try:
        await cdp.send('Page.stopScreencast')
    except Exception:
        pass
    try:
        await cdp.detach()
    except Exception:
        pass
