"""Waits by a sign, not by the clock.

Search: waits by a sign not by the clock, wait for dom network or text, condition based browser waits
Documentation: browser_wait

A pause in milliseconds is the dearest kind of wait in a scenario, because it
is always wrong: on a fast page it wastes time, on a slow one it
does not wait through. And the second is worse — the scenario falls a day after it was
written and checked, on someone else's loaded network.

Here are three waits, each with its own end sign:

  * `browser_wait_dom_stable` — **the DOM stopped changing.** It answers the question "did it
    finish drawing?". Exactly this is asked of single-page applications: their
    load event passed long ago, and the list is still empty, because the data will come
    with the third request and draw with the fourth.
  * `browser_wait_network_idle` — **the page stopped asking the server.** The same
    question from the network side; it fits where drawing runs continuously (an animation,
    a running timer) and the DOM will never be at rest.
  * `browser_wait_text` — **text appeared on the page.** The most precise sign of
    the three, when you know what you wait for: "Saved", the logged-in name, the order number.

The approach is the same as in measuring a phone screen's rest (`adb_step`): we wait not for an event, but for
a **window of silence** — so many milliseconds in which nothing happened. The
"load finished" event lies, a window of silence does not.
"""

import asyncio
import time

# How many milliseconds without a single change count as rest. Half a second: less
# catches a pause between two frames of drawing the very same list, more
# adds half a second to every scenario step.
BROWSER_WAIT_QUIET_MS = 500

# The overall wait cap. Waiting longer is pointless: a page that has not calmed down in
# ten seconds will not calm down in a minute either — it either spins an animation, or
# polls the server roundly.
BROWSER_WAIT_TIMEOUT_MS = 10000

# How often we check whether silence came. 50 ms is an order finer than the
# shortest reasonable rest window, and it does not burn the processor.
BROWSER_WAIT_POLL_MS = 50

# The rest observer lives inside the page: counting mutations from Python would mean
# driving every DOM change across the bridge — on a live page that is thousands of messages
# per second, and the measurement itself would become the main load.
BROWSER_WAIT_STABLE_JS = """
([quiet, timeout, poll]) => new Promise((resolve) => {
  const started = performance.now();
  let last = started;
  let count = 0;

  const observer = new MutationObserver((records) => {
    count += records.length;
    last = performance.now();
  });
  observer.observe(document, {subtree: true, childList: true,
                              characterData: true, attributes: true});

  const tick = setInterval(() => {
    const now = performance.now();
    const calm = now - last >= quiet;
    if (!calm && now - started < timeout) return;

    clearInterval(tick);
    observer.disconnect();
    resolve({waited_ms: Math.round(now - started), mutations: count, calm: calm});
  }, poll);
})
"""


async def browser_wait_dom_stable(page, quiet_ms: int = BROWSER_WAIT_QUIET_MS,
                                  timeout_ms: int = BROWSER_WAIT_TIMEOUT_MS) -> dict:
    """
    Waits until the DOM stops changing for `quiet_ms`.

    Search: wait until the dom stops changing, wait for dom quiet, wait for the page to settle

    Returns:
        dict: `waited_ms` — how long we waited, `mutations` — how many changes
        we counted, `calm` — we waited out the silence (`False` — the overall cap expired).

    ⚠ **Not waiting out is not an error.** A page with an animation or running clocks
    will never calm down, and falling on it would mean banning scenarios on half of
    modern sites. The caller looks at `calm` and decides itself.

    One's own cap over the page's (`asyncio.wait_for`) — not over-caution: the promise
    inside the page resolves on the page's own execution thread, and a page dead-set stuck on
    its own JavaScript will never finish counting.
    """
    started = time.monotonic()
    try:
        result = await asyncio.wait_for(
            page.evaluate(BROWSER_WAIT_STABLE_JS,
                          [quiet_ms, timeout_ms, BROWSER_WAIT_POLL_MS]),
            timeout=(timeout_ms + BROWSER_WAIT_QUIET_MS) / 1000)
    except Exception:
        return {'waited_ms': round((time.monotonic() - started) * 1000),
                'mutations': 0, 'calm': False}

    return {'waited_ms': int(result.get('waited_ms') or 0),
            'mutations': int(result.get('mutations') or 0),
            'calm': bool(result.get('calm'))}


async def browser_wait_network_idle(page, quiet_ms: int = BROWSER_WAIT_QUIET_MS,
                                    timeout_ms: int = BROWSER_WAIT_TIMEOUT_MS) -> dict:
    """
    Waits until the page stops asking the server for `quiet_ms`.

    Search: wait until the page stops asking the server, wait for network idle, wait for requests to quiet

    We count ourselves, not `wait_for_load_state('networkidle')`, for two reasons. That one
    waits for "zero requests for 500 ms" and lets you neither tune the window nor learn
    whether it waited it out or gave up; and it is tied to navigation — after a click on a button
    that does not take the page away, its call returns at once.

    We count **requests in flight**, not all at once: a page that polls the server once
    a second will never give "not one request for half a second", but between
    polls it is at rest, and it is exactly this rest that is needed.

    Returns:
        dict: `waited_ms`, `requests` — how many requests left during the wait,
        `idle` — we waited out the rest.
    """
    state = {'flight': 0, 'total': 0, 'last': time.monotonic()}

    def on_request(_request):
        state['flight'] += 1
        state['total'] += 1
        state['last'] = time.monotonic()

    def on_done(_request):
        # We do not go below zero: a request started before our subscription arrives here
        # without a pair, and a negative counter would hold the wait until the very cap.
        state['flight'] = max(0, state['flight'] - 1)
        state['last'] = time.monotonic()

    page.on('request', on_request)
    page.on('requestfinished', on_done)
    page.on('requestfailed', on_done)

    started = time.monotonic()
    idle = False
    try:
        while (time.monotonic() - started) * 1000 < timeout_ms:
            quiet = (time.monotonic() - state['last']) * 1000
            if state['flight'] == 0 and quiet >= quiet_ms:
                idle = True
                break
            await asyncio.sleep(BROWSER_WAIT_POLL_MS / 1000)
    finally:
        # We remove the listeners for sure: sessions are reused, and a left
        # trio would keep counting foreign requests for the whole life of the page.
        for event, handler in (('request', on_request), ('requestfinished', on_done),
                               ('requestfailed', on_done)):
            try:
                page.remove_listener(event, handler)
            except Exception:
                pass

    return {'waited_ms': round((time.monotonic() - started) * 1000),
            'requests': state['total'], 'idle': idle}


async def browser_wait_text(page, text: str, selector: str = '',
                            timeout_ms: int = BROWSER_WAIT_TIMEOUT_MS) -> bool:
    """
    Waits for text to appear on the page (or inside `selector`).

    Search: wait for text to appear on the page, wait for content, block until text shows

    The text leaves as an **argument**, not a substitution into code: a quote, a backslash
    or a bracket in the awaited string would otherwise break the selector itself — and one usually waits for
    exactly what the site wrote, with all its punctuation. For the same reason this is not
    `:has-text()`: its string would also have to be escaped.

    The comparison goes by `innerText`, that is by the visible text: a hidden template in
    the markup (`display: none`) does not count as a match, otherwise the wait
    would end on a message draft the page has not shown yet.

    Raises:
        TimeoutError: the text did not appear within the allotted time.
    """
    if not str(text or '').strip():
        raise ValueError('wait_text: nothing to wait for — the text is empty')

    try:
        await page.wait_for_function(
            '([sel, needle]) => {'
            '  const root = sel ? document.querySelector(sel) : document.body;'
            '  return !!root && ((root.innerText || "").indexOf(needle) >= 0);'
            '}',
            arg=[selector, str(text)], timeout=timeout_ms)
    except Exception as e:
        raise TimeoutError(f'text "{str(text)[:80]}" did not appear within {timeout_ms} ms: '
                           f'{str(e).splitlines()[0] if str(e) else type(e).__name__}')

    return True
