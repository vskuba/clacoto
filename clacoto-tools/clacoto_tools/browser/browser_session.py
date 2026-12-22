"""A live browser session from the client side: grab a frame, close it.

Search: live browser session from the client side, grab a frame and close it, client handle to a session
Documentation: browser_control

A scenario can walk a page but cannot show what came out on it.
Between "the run ended" and "a person saw it" lies a frame, and the container grabs it
by session id — the very session the run left open
(`keep_session=True`).

## ⚠⚠ An open session is a Chromium tab, and it must be closed

An abandoned one lives until the container restarts. Two dozen of such eat its
memory, and it looks like "the browser suddenly got slow", not like a forgotten
`close`. So every `keep_session=True` must have a partner.

## ⚠ The frame arrives base64, and this is deliberate

The container returns the picture as a string in JSON, not as a response body: errors
and the empty-page flag come in the very same call. Parsing two kinds of response to
save a third of the volume costs more than paying that third.
"""


from clacoto_tools.image_.image_uri import image_uri_bytes
from clacoto_tools.browser.browser_upstream import browser_upstream_request

# How long we wait for a frame. A snapshot of a big page takes seconds, not milliseconds:
# the container waits for rendering, otherwise the frame comes out with unloaded images.
BROWSER_SESSION_SHOT_TIMEOUT = 60.0


async def browser_session_shot(session_id: str, selector: str = '',
                               full_page: bool = False, base: str = '') -> bytes:
    """A frame of the open session — as PNG bytes; empty if grabbing failed.

    Search: frame of the open session as png bytes, screenshot a live session, grab the session frame

    Args:
        session_id: the session id the run left behind.
        selector: capture only this element; empty — the visible part of the page.
        full_page: capture the whole page, including what is below the fold.
        base: the container address for this trip (see `browser_upstream_request`);
            empty — the shared `BROWSER_UPSTREAM_URL`.

    ⚠ Empty bytes, not an exception: a frame is an exhibit, and its
    absence is no reason to kill the job it was grabbed for. The caller
    decides itself whether it's trouble.
    """
    if not str(session_id or '').strip():
        return b''

    try:
        answer = await browser_upstream_request(
            'POST', f'/browser/session/{session_id}/capture',
            {'selector': selector, 'full_page': bool(full_page)},
            timeout=BROWSER_SESSION_SHOT_TIMEOUT, base=base)
    except Exception:
        return b''

    image = str(answer.get('image') or '')
    if not image:
        return b''

    try:
        # The string comes both as `data:image/png;base64,…` and as bare base64 —
        # it depends on the container version. We take the tail after the comma in both
        # cases: a bare string has no comma, and `split` returns it whole.
        return image_uri_bytes(image)
    except (ValueError, TypeError):
        return b''


async def browser_session_close(session_id: str, base: str = '') -> None:
    """Close the session; a refusal is swallowed.

    Search: close the session swallowing a refusal, close a live session, end the client session

    `base` — the container address for this trip (see `browser_upstream_request`);
    empty — the shared `BROWSER_UPSTREAM_URL`.

    ⚠ Silently: the session could have timed out in the container on its own, and
    complaining about it means making journal noise about what is already fine. But **not**
    calling this function is the real trouble (see the header).
    """
    if not str(session_id or '').strip():
        return

    try:
        await browser_upstream_request(
            'DELETE', f'/browser/session/{session_id}', timeout=30, base=base)
    except Exception:
        pass
