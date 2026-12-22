"""Page snapshot: an element, the whole page, PDF.

Search: page snapshot element whole page pdf, capture the page in different forms, screenshot and pdf of a page
Documentation: browser_page

The pool's thumbnail (`browser_thumb`) answers "which tab is this" — the whole
window, small, from cache. The questions here are different and all three need their own frame:

  * **an element** — "what does this very card look like": a crop by selector, at
    natural size. That's how a step's result is checked and how a person is shown
    the place where the scenario stalled;
  * **the whole page** — with scrolling, not just the visible part: a long
    thread or a three-screen table would otherwise be cut at the window's bottom edge;
  * **PDF** — when the page must be kept as a document (an invoice, a contract,
    an export), not as a picture.

Everything is returned as a `data:` string, not a file: a snapshot usually travels
onward over HTTP in the very same answer (including through a proxy that carries JSON as is), and often
straight into a vision model, which only accepts `data:`-URIs anyway.

⚠ **A one-off page frame by address — not here, but in `web_shot`** (`clacoto-tools/docs/tool/web_shot.md`): it
raises headless Chrome itself, can serve a local directory, and needs neither a pool
nor a session. Here you shoot **the live page of an open session** — the one you already
logged into, where a scenario just stalled; `web_shot` can't, because
it has its own clean page per call. The second sign it's "here": a crop by
selector — `web_shot` cuts frames by pixel coordinates.
"""

import base64

from clacoto_tools.logging_.logging_ import logger_info

# JPEG and medium quality: a snapshot shows **what** is on the page, not how it is
# laid out to the pixel. A PNG of the same frame weighs five times more, and into a
# vision-model request it fits exactly five times worse.
BROWSER_CAPTURE_QUALITY = 70

# How long we wait for a frame. A page can be dead busy with its own JavaScript, and a snapshot
# will never come from it — and the caller needs a "no luck" answer in seconds, not
# in a minute.
BROWSER_CAPTURE_TIMEOUT_MS = 15000

# A cap on the height of a whole-page frame. An infinite feed with lazy loading grows
# while you scroll it: without a cap the frame would balloon to tens of megabytes nobody
# will look at anyway.
#
# ⚠⚠ The constant WAS DECLARED but never applied — there was no cap at all. A revision
# found it: a three-screen feed passed, a forty-screen one would have handed over a frame
# that opens neither in the carousel nor in an email.
BROWSER_CAPTURE_FULL_MAX_HEIGHT = 8000


# What to do with sticky and floating elements before a full-page frame.
#
# ⚠⚠ Without this the frame lies. Playwright shoots a long page by scrolling it
# and stitching pieces — and a `position: sticky` element lands in EVERY piece:
# a shop's header ends up drawn in the middle of a form, covering its fields.
# Caught live: on a checkout frame the header covered "Phone" and "City", and the
# floating buttons — "Postal code".
#
# ⚠ Sticky becomes ordinary (`static`), floating — hidden. The difference is no
# whim: a sticky header in flow settles where it belongs (at the page top),
# while a floating button, once in flow, would push the layout apart and shove everything under it.
#
# ⚠⚠ LARGE FLOATING WE DON'T TOUCH, and that is the main thing here. A modal is also
# `fixed`, and it hid together with the headers: an order frame saying "form filled, button
# not pressed" showed the product page WITHOUT THE FORM — only two modal buttons
# hanging on top (they carry their own `visibility`). The caption promised a form, the frame did
# not contain it. Caught by eye on a finished frame; the code doesn't show it.
#
# We tell them apart by size: a decoration (header, cookie banner, "up" button) is either
# thin or small; a modal is large in both dimensions. Plus explicit dialog signs —
# `role=dialog` and `aria-modal`: where the markup speaks outright,
# guessing by pixels is unnecessary.
BROWSER_CAPTURE_FLAT_JS = """
() => {
    const win = {w: window.innerWidth || 1, h: window.innerHeight || 1};

    # Content the frame is obliged to show: a large block or an explicit dialog.
    const worthy = (node, box) =>
        node.closest('[role=dialog], [aria-modal=true]') !== null
        || (box.height > win.h * 0.35 && box.width > win.w * 0.25);

    const touched = [];
    document.querySelectorAll('*').forEach(node => {
        const how = getComputedStyle(node).position;
        if (how !== 'sticky' && how !== 'fixed') return;

        if (how === 'fixed' && worthy(node, node.getBoundingClientRect())) return;

        touched.push([node, node.style.cssText]);
        if (how === 'sticky') {
            node.style.setProperty('position', 'static', 'important');
        } else {
            node.style.setProperty('visibility', 'hidden', 'important');
        }
    });
    window.__browserShotTouched = touched;

    return touched.length;
}
"""

# Give the page back its own styles.
#
# ⚠⚠ Mandatory and always: the page is LIVE, the scenario keeps working on it.
# Leaving the header switched off means breaking the next step that
# clicks on it — and breaking it silently, via a frame that never touched that step.
BROWSER_CAPTURE_UNFLAT_JS = """
() => {
    const touched = window.__browserShotTouched || [];
    touched.forEach(([node, css]) => { node.style.cssText = css; });
    window.__browserShotTouched = null;

    return touched.length;
}
"""


async def browser_capture_shot(page, selector: str = '', full_page: bool = False,
                               quality: int = BROWSER_CAPTURE_QUALITY,
                               timeout_ms: int = BROWSER_CAPTURE_TIMEOUT_MS) -> dict:
    """
    The page or element frame as a `data:image/jpeg;base64,…` string.

    Search: page screenshot; full-page screenshot; take a web page screenshot.

    Args:
        page: the Playwright page.
        selector: a crop by element. Empty — the window (or the whole page, see below).
        full_page: shoot the whole page, with scrolling. Doesn't combine with `selector`
            — an element has enough of its own bounds, and Playwright won't take that pair.
        quality: JPEG quality.
        timeout_ms: how long to wait for the element and the frame itself.

    Returns:
        dict: `image` — the `data:` string, `bytes` — the frame's weight, `error` — why it's empty.

    ⚠ **A failed snapshot comes with an empty picture and text in `error`, not an
    exception.** A snapshot is almost always taken to **figure out what is wrong**:
    a step fell, the page hung, an element wasn't found. Falling on such a page means
    losing the only way to look at it.
    """
    flat = full_page and not selector
    try:
        if flat:
            await _capture_flat(page, True)

        if selector:
            locator = page.locator(selector).first
            await locator.wait_for(state='visible', timeout=timeout_ms)
            raw = await locator.screenshot(type='jpeg', quality=quality, timeout=timeout_ms)
        elif full_page:
            raw = await _capture_long(page, quality, timeout_ms)
        else:
            raw = await page.screenshot(type='jpeg', quality=quality,
                                        timeout=timeout_ms)
    except Exception as e:
        text = str(e).splitlines()[0][:200] if str(e) else type(e).__name__
        logger_info(f'[browser] snapshot failed: {text}')
        return {'image': '', 'bytes': 0, 'error': text}
    finally:
        # ⚠⚠ Restoring styles goes in `finally`: the shot might fail, and the page
        # stays live, and the scenario will keep going on it. A switched-off header
        # would break the next step that clicks on it.
        if flat:
            await _capture_flat(page, False)

    return {'image': 'data:image/jpeg;base64,' + base64.b64encode(raw).decode(),
            'bytes': len(raw), 'error': ''}


async def browser_capture_pdf(page, landscape: bool = False) -> dict:
    """
    The page as PDF — as a `data:application/pdf;base64,…` string.

    Search: page as pdf base64 data string, capture the page to pdf, pdf of the page as data

    Printing gives what a picture doesn't: text stays text (you can search
    and copy it), and the pagination is done by the browser, not by us cropping
    by height.

    ⚠ **Works only in headless Chromium** — that's how the CDP call itself is built.
    In an ordinary window the browser refuses, and the refusal arrives in `error`: the container
    starts headless, but the library gets called from a developer's machine too.

    `print_background=True` is no decoration: without backgrounds, table fills and
    colored banners disappear — exactly what tells rows apart in an export.
    """
    try:
        raw = await page.pdf(print_background=True, landscape=landscape)
    except Exception as e:
        text = str(e).splitlines()[0][:200] if str(e) else type(e).__name__
        logger_info(f'[browser] could not build PDF: {text}')
        return {'pdf': '', 'bytes': 0, 'error': text}

    return {'pdf': 'data:application/pdf;base64,' + base64.b64encode(raw).decode(),
            'bytes': len(raw), 'error': ''}


# ── implementation details ──────────────────────────────────────────────────

async def _capture_long(page, quality: int, timeout_ms: int) -> bytes:
    """A long page's frame, trimmed to `BROWSER_CAPTURE_FULL_MAX_HEIGHT`.

    ⚠⚠ The TOP part is kept, the bottom is cut: in a feed with lazy loading the meaning
    is at the top, and at the bottom — whatever loaded while we were shooting. The cut itself
    Playwright does through `clip`, in one shot: to gather everything and then cut means
    first paying for the very tens of megabytes we're avoiding.

    ⚠ A short page is shot as is — without `clip`, so as not to depend on a height
    measurement that isn't even needed on it.
    """
    try:
        tall = int(await page.evaluate(
            '() => Math.max(document.body.scrollHeight,'
            ' document.documentElement.scrollHeight)') or 0)
        wide = int(await page.evaluate(
            '() => Math.max(document.body.scrollWidth,'
            ' document.documentElement.scrollWidth)') or 0)
    except Exception:  # noqa: BLE001 — couldn't measure, we shoot as is
        tall = wide = 0

    if tall and wide and tall > BROWSER_CAPTURE_FULL_MAX_HEIGHT:
        logger_info(f'[browser] page {tall}px trimmed to '
                    f'{BROWSER_CAPTURE_FULL_MAX_HEIGHT}px')

        return await page.screenshot(
            type='jpeg', quality=quality, timeout=timeout_ms,
            clip={'x': 0, 'y': 0, 'width': wide,
                  'height': BROWSER_CAPTURE_FULL_MAX_HEIGHT})

    return await page.screenshot(type='jpeg', quality=quality, full_page=True,
                                 timeout=timeout_ms)


async def _capture_flat(page, on: bool) -> None:
    """Tame sticky and floating elements before the frame — and give them back.

    Args:
        page: the Playwright page.
        on: `True` — tame, `False` — give back as it was.

    ⚠⚠ The refusal is swallowed silently, and that is deliberate: the page could have
    moved to another address between the shot and the return, and a snapshot is not the
    job worth dropping a run over. The worst a swallowed refusal gives is
    a frame with a doubled header; the worst an exception would give is a lost order.
    """
    try:
        await page.evaluate(BROWSER_CAPTURE_FLAT_JS if on
                            else BROWSER_CAPTURE_UNFLAT_JS)
    except Exception as e:  # noqa: BLE001 — a snapshot is not worth a run
        logger_info(f'[browser] sticky elements not {"tamed" if on else "restored"}: '
                    f'{str(e).splitlines()[0][:120]}')
