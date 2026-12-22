"""A session page's thumbnail: one frame to recognize a tab by face.

Search: session page thumbnail to recognize a tab by face, one frame preview of a session, tab thumbnail
Documentation: browser_view

The session list answers "how many are there and where do they look", but not
"what are they". The address `chrome-error://chromewebdata/` does not say what the
page was before it broke, and two dozen lines with the same name are
indistinguishable at all. The picture answers this in one glance.

## Why a frame, and not a screencast

The live window (`browser_view`) takes the picture from a CDP screencast: Chromium itself sends
JPEG when something on the page changed. For **one** page this is cheaper
than a loop with screenshots.

Here everything is the opposite: there are up to `BROWSER_POOL_SESSION_LIMIT` cards in a column, and holding
that many screencasts for still previews would mean running a frame stream from
two dozen pages nobody is looking at. So — one shot on
request.

⚠ **A shot costs a full page render.** That is why it is cached
(`BROWSER_THUMB_TTL_SEC`) and never taken on its own: only when
the card is being shown, and anew — only by the button. The session-list refresh cycle
does not touch thumbnails.

We hand it out as a `data:` string inside JSON, not as a picture: proxies
walk up to the container, and they carry JSON and the status code as is. A binary answer would need
a separate path through that proxy for the sake of twenty kilobytes.

A frame for its own task (a cutout by element, the whole page, PDF) is taken by
`browser_capture` — there is neither cache nor downscaling: those shots are looked at one by one.
"""

import asyncio
import time

from clacoto_tools.logging_.logging_ import logger_info

from clacoto_tools.browser.browser_pool import (BROWSER_POOL_VIEWPORT_HEIGHT,
                                   BROWSER_POOL_VIEWPORT_WIDTH,
                                   browser_pool_session_get)

# ⚠ **The frame is downscaled, not cropped.** A 520×325 region shot from a 1280×800 window
# would give the page's top left corner in close-up — a tab is unrecognizable by it,
# and it is exactly for recognition that the preview exists. So we take the whole window and compress
# it threefold: only CDP can `scale`, the Playwright wrapper has no such parameter.
BROWSER_THUMB_SCALE = 0.4

# JPEG and modest quality: the preview shows **what** page it is, not how it is
# laid out. A PNG of the same frame weighs five times more to no benefit.
BROWSER_THUMB_QUALITY = 45

# How long a taken frame counts as fit. Seconds, not minutes: the page is live, and
# showing yesterday's look of it is not on. But not zero either — the cards are redrawn
# in a cycle, and without a hold every cycle would cost a full render of all the pool's pages.
BROWSER_THUMB_TTL_SEC = 30

# ⚠ We wait for the frame briefly. A page in the pool can be dead-set busy with its own JavaScript —
# exactly such pages are interesting in the list — and a shot from it will never come. The list
# of cards must not hang because of one such page.
BROWSER_THUMB_TIMEOUT_MS = 5000

# Taken frames: `session_id` → `(moment, data: string)`. Monotonic clock: what is
# measured is "how much passed", not "what time is it".
_thumbs: dict[str, tuple[float, str]] = {}


async def browser_thumb_get(session_id: str, fresh: bool = False) -> dict:
    """The session page's frame as a `data:image/jpeg;base64,…` string.

    Search: session page frame as jpeg data string, get the session thumbnail, preview of the session page

    Args:
        session_id: a session from the pool.
        fresh: take anew without waiting out the hold. The card's button sets it.

    Returns:
        dict: `thumb` — the `data:` string (empty if the shot failed), `cached` —
        whether a previous frame was handed out, `error` — why it failed.

    Raises:
        KeyError: no such session.

    ⚠ **A failed shot is not a handler error.** The page could have closed or hung
    on its own JavaScript; the card then shows the address without a picture, and that is
    fairer than a 500 over the whole list.
    """
    entry = browser_pool_session_get(session_id)
    if entry is None:
        raise KeyError(session_id)

    hit = _thumbs.get(session_id)
    if hit and not fresh and time.monotonic() - hit[0] < BROWSER_THUMB_TTL_SEC:
        return {'thumb': hit[1], 'cached': True, 'error': ''}

    page = entry['page']
    if page.is_closed():
        return {'thumb': '', 'cached': False, 'error': 'page is closed'}

    try:
        data = await asyncio.wait_for(_capture(page), BROWSER_THUMB_TIMEOUT_MS / 1000)
    except Exception as e:
        # A previous frame is not thrown away on a failure: a page shot half a minute
        # ago is recognized just as well, and an empty space says nothing.
        logger_info(f'[browser] thumbnail {session_id} did not come off: {_short(e)}')

        return {'thumb': hit[1] if hit else '', 'cached': bool(hit), 'error': _short(e)}

    thumb = 'data:image/jpeg;base64,' + data
    _thumbs[session_id] = (time.monotonic(), thumb)

    return {'thumb': thumb, 'cached': False, 'error': ''}


def browser_thumb_forget(session_id: str) -> None:
    """Forget a killed session's frame — otherwise they pile up until a restart.

    Search: forget a killed session frame, drop the cached thumbnail, clear a dead session preview

    Session numbers do not repeat, so someone else's frame will not show by mistake; the trouble
    would only be memory, but over a day of work that is tens of megabytes wasted.
    """
    _thumbs.pop(session_id, None)


def _short(error: Exception) -> str:
    """The error's first line. Playwright's are multiline, with a "call log" of
    fifty lines — a card has no use for it."""
    text = str(error).strip().splitlines()

    return (text[0] if text else type(error).__name__)[:200]


async def _capture(page) -> str:
    """The whole window's frame, downscaled — already in base64: CDP hands it out that way.

    Over CDP, not `page.screenshot()`, for the `scale` in `clip`: the Playwright wrapper
    does not pass it through, and by it a frame can only be shrunk by cropping.

    The CDP session is started for one shot and closed: holding one on every
    pool page would be two dozen extra channels for a frame once per half minute.
    """
    cdp = await page.context.new_cdp_session(page)
    try:
        shot = await cdp.send('Page.captureScreenshot', {
            'format': 'jpeg',
            'quality': BROWSER_THUMB_QUALITY,
            'clip': {'x': 0, 'y': 0,
                     'width': BROWSER_POOL_VIEWPORT_WIDTH,
                     'height': BROWSER_POOL_VIEWPORT_HEIGHT,
                     'scale': BROWSER_THUMB_SCALE},
        })
    finally:
        await cdp.detach()

    return shot['data']
