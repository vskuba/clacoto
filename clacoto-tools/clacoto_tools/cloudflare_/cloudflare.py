"""Cloudflare Turnstile: the widget on a live page — find, click, wait for the token.

Search: cloudflare turnstile challenge, turnstile widget in iframe and shadow root, click turnstile checkbox get token, why turnstile token never arrived
Documentation: cloudflare

The challenge lives in a foreign iframe and often also in a shadow root: an
ordinary selector does not see it, and `querySelectorAll('iframe')` over the
document answers empty even when a person sees a checkbox right in front of
them. The module closes three pitfalls: find through the shadow, click with the
mouse at the center (a trusted event), and explain via the network why the token
never arrived.

## ⚠ Token ≠ success

The response field appears on the page before the challenge passes — empty or
from yesterday. Only a non-empty one **after the click** counts; that is what
`cloudflare_token_wait` watches.

## ⚠ Silence is louder than an error

A failed challenge gives neither an exception nor a code on the page: the
spinner turns back into the original checkbox, the console says nothing. The
reason is visible only in the network — `cloudflare_watch` collects it,
`cloudflare_challenge_diagnose` parses it.

The module starts no page and no proxy: it is handed a ready `page` from
`clacoto_tools.browser` or from its own CLI.
"""
import asyncio

# The challenge host and the field where the engine writes the answer.
CLOUDFLARE_WIDGET_HOST = 'challenges.cloudflare.com'
CLOUDFLARE_TOKEN_INPUT = 'input[name*="cf-turnstile-response"]'

# A short string is never a token: under this count — the field is empty.
CLOUDFLARE_TOKEN_MIN_LEN = 60

# A sane completion ceiling: the spinner spins for seconds, minutes mean the
# round went in circles.
CLOUDFLARE_TOKEN_TIMEOUT_MS = 60000
CLOUDFLARE_TOKEN_POLL_MS = 1000

# State marks inside the iframe. The engine does not translate its captions — we
# look at its English words; empty text (a spinner, a picture checkmark) does not
# classify, for it there remain the token and the network.
CLOUDFLARE_STATE_MARKS = (
    ('error', ('error', 'failed')),
    ('ok', ('success', 'verified')),
    ('checkbox', ('verify you are human',)),
)

# A document walk with shadow roots open: the first challenge iframe and its
# rect in viewport coordinates — the same language the mouse speaks.
CLOUDFLARE_WIDGET_JS = """
(host) => {
  const find = (root) => {
    for (const el of root.querySelectorAll('iframe'))
      if ((el.src || '').includes(host)) return el;
    for (const el of root.querySelectorAll('*')) {
      if (!el.shadowRoot) continue;
      const inner = find(el.shadowRoot);
      if (inner) return inner;
    }
    return null;
  };
  const f = find(document);
  if (!f) return null;
  f.scrollIntoView({block: 'center'});
  const r = f.getBoundingClientRect();
  return {x: r.x, y: r.y, w: r.width, h: r.height, src: f.src};
}
"""


async def cloudflare_widget_box(page) -> dict | None:
    """Find the challenge iframe on the page through the shadow; no widget — None.

    Search: find the turnstile widget on the page, challenge iframe coordinates, locate cloudflare checkbox through shadow dom

    Args:
        page: a Playwright page (async API).

    Returns `{'x', 'y', 'w', 'h', 'src'}` — viewport coordinates, and
    `cloudflare_widget_click` hits their center.
    """
    return await page.evaluate(CLOUDFLARE_WIDGET_JS, CLOUDFLARE_WIDGET_HOST)


async def cloudflare_widget_click(page) -> bool:
    """Click the challenge checkbox center with the mouse; False — no widget.

    Search: click the turnstile checkbox, trusted mouse click on challenge, click turnstile center of the box

    Exactly `mouse.click`: the trusted event the protection wants. An element
    `.click()` stays synthetic and on a managed round ends in a spinner with no
    token.
    """
    box = await cloudflare_widget_box(page)
    if not box or box['w'] < 2:
        return False
    await page.mouse.click(box['x'] + box['w'] / 2, box['y'] + box['h'] / 2)
    return True


async def cloudflare_widget_state(page) -> str:
    """The visible widget's state in words: 'checkbox' | 'ok' | 'error' | 'pending'.

    Search: what state is the turnstile widget, is the challenge passed or pending, turnstile says error

    Reads the challenge iframe's text straight through `page.frames`: for JS a
    cross-origin is a wall here, but Playwright sits above that policy.
    'pending' — the iframe exists but its text does not classify (a spinner, a
    picture checkmark); an empty string — no iframe found. The final answer
    still belongs to the token and the network.
    """
    seen = False
    for frame in page.frames:
        if CLOUDFLARE_WIDGET_HOST not in frame.url:
            continue
        seen = True
        try:
            text = (await frame.text_content('body') or '').lower()[:200]
        except Exception:
            continue
        for state, marks in CLOUDFLARE_STATE_MARKS:
            if any(m in text for m in marks):
                return state
    return 'pending' if seen else ''


async def cloudflare_token_read(page) -> str:
    """Read the challenge's response field on the page; empty — no field or it is empty.

    Search: read the turnstile response field, current cf token on the page, check if token appeared
    """
    return await page.evaluate(
        "(s) => { const i = document.querySelector(s);"
        " return i ? (i.value || '') : ''; }", CLOUDFLARE_TOKEN_INPUT)


async def cloudflare_token_wait(page, timeout_ms: int = CLOUDFLARE_TOKEN_TIMEOUT_MS,
                                poll_ms: int = CLOUDFLARE_TOKEN_POLL_MS) -> str:
    """Wait for a non-empty token after the click; gave up — an empty string.

    Search: wait for the turnstile token after the click, poll the challenge response field, token never came timeout

    Polls the field, not an event: the challenge has no success event, only the
    moment the engine writes the answer into the form.
    """
    left = timeout_ms / 1000
    while left > 0:
        token = await cloudflare_token_read(page)
        if len(token) >= CLOUDFLARE_TOKEN_MIN_LEN:
            return token
        await asyncio.sleep(poll_ms / 1000)
        left -= poll_ms / 1000
    return ''


def cloudflare_watch(page) -> dict:
    """Start collecting the page's challenge responses; return the state with the listener.

    Search: collect the challenge network responses, watch cloudflare protocol calls of the page, see challenge requests and statuses

    `state['events']` holds `{'url', 'status'}` rows without request tokens and
    bodies: enough for parsing, and the challenge protocol is not worth storing.
    Detach — `state['stop']()`; without it the listener outlives the session.
    """
    state: dict = {'events': []}

    def on_response(response):
        url = response.url.split('?', 1)[0]
        if CLOUDFLARE_WIDGET_HOST in url or '/cdn-cgi/challenge-platform/' in url:
            state['events'].append({'url': url[-120:], 'status': response.status})

    page.on('response', on_response)

    def stop():
        page.remove_listener('response', on_response)

    state['stop'] = stop
    return state


def cloudflare_challenge_diagnose(events: list, token: str = '') -> dict:
    """Explain, from the collected responses, why the challenge gave no token.

    Search: why turnstile gave no token, challenge failed with 401 on pat, diagnose turnstile from network events

    Args:
        events: rows from `cloudflare_watch(page)['events']`.
        token: the token from the page; non-empty overrides everything — the
            challenge passed.

    The rules grew out of live runs. A 401 on `/pat/` with no following token
    issuance — the browser has nothing to pay the Private State Token with: the
    API is absent from Chromium without private state APIs, and no fingerprint
    masks help here. `/fo/` answers with 4xx — the challenge page was rejected on
    score, the question is the exit address's reputation, not the browser's.
    A 204 on `/i/` is normal, telemetry arrived; not a rule of its own.
    """
    if len(token) >= CLOUDFLARE_TOKEN_MIN_LEN:
        return {'verdict': 'passed', 'why': 'token on the page'}
    if not events:
        return {'verdict': 'silent', 'why': 'not a single challenge response'}
    if any(e['status'] == 401 and '/pat/' in e['url'] for e in events):
        return {'verdict': 'pat-missing',
                'why': '401 on the redemption call: the browser cannot pay a '
                       'Private State Token — needs a browser with this API'}
    if any('/fo/' in e['url'] and e['status'] >= 400 for e in events):
        return {'verdict': 'scored',
                'why': 'challenge page rejected: exit address reputation'}
    return {'verdict': 'unknown',
            'why': f'{len(events)} responses with no known sign'}


def _cli() -> None:
    """A one-off widget measurement: open the address, find, click, wait, explain."""
    import argparse
    import json

    parser = argparse.ArgumentParser(prog='clacoto_tools.cloudflare_.cloudflare')
    parser.add_argument('url')
    parser.add_argument('--proxy', default='')
    parser.add_argument('--timeout', type=int, default=60,
                        help='seconds to wait for the token after the click')
    args = parser.parse_args()

    async def run():
        from playwright.async_api import async_playwright
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                proxy={'server': args.proxy} if args.proxy else None)
            page = await browser.new_page()
            watch = cloudflare_watch(page)
            await page.goto(args.url, wait_until='domcontentloaded')
            await asyncio.sleep(3)
            clicked = await cloudflare_widget_click(page)
            token = await cloudflare_token_wait(page, args.timeout * 1000)
            state = await cloudflare_widget_state(page)
            watch['stop']()
            print(json.dumps({'clicked': clicked, 'state': state,
                              'token': bool(token),
                              'diagnose': cloudflare_challenge_diagnose(
                                  watch['events'], token)},
                             ensure_ascii=False))
            await browser.close()

    asyncio.run(run())


if __name__ == '__main__':
    _cli()
