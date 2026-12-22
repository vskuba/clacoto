"""One step's action upon the page.

Search: one step action upon the page, perform a single scenario step, apply a step action
Documentation: browser_scenario

The branch on `action` is spun out of the run separately, because it grows separately:
a new scenario skill is a new branch here and a line in `BROWSER_SCENARIO_ACTIONS`,
and the run's loop, the trace, and the session work stay unchanged by a single line.

**Everything goes through `page.locator`.** It is strict: two selector matches is an
error, not "we take the first one" — and it waits for the element to appear until the timeout
itself. A separate `wait_for` before a click is therefore unneeded and only lengthens the scenario.
Strictness is kept for actions upon one element: a click on two buttons at once
really is senseless. For actions upon a list (`wait_for`, `extract`) it gets in the way, and there
`.first` or all matches at once is taken. One exception — a click into a point (`value`
"x,y"): the element is found by the same strict locator, but what strikes is already `page.mouse` by
coordinates — only this way the event reaches a foreign cross-domain frame.

The run's state (`state`) is what lives longer than one step and must be
taken down together with the run: the network capture and the console journal. The run
holds it; here it is only read and added to.
"""

import asyncio
import time

from clacoto_tools.browser.browser_console import (browser_console_rows, browser_console_start,
                                      browser_console_stop)
from clacoto_tools.browser.browser_file import browser_file_download, browser_file_upload
from clacoto_tools.browser.browser_read import browser_read_page
from clacoto_tools.browser.scenario.browser_scenario import (BROWSER_SCENARIO_ATTR_MARK,
                                       BROWSER_SCENARIO_FIELDS_DEPTH,
                                       BrowserScenarioStep,
                                       browser_scenario_render)
from clacoto_tools.browser.scenario.browser_scenario_net import (browser_scenario_net_dump,
                                           browser_scenario_net_start)
from clacoto_tools.browser.scenario.browser_scenario_rows import browser_scenario_rows_collect
from clacoto_tools.browser.browser_wait import (BROWSER_WAIT_QUIET_MS, browser_wait_dom_stable,
                                   browser_wait_text)
from clacoto_tools.cloudflare_.cloudflare import cloudflare_token_read, cloudflare_widget_click

# Typing character by character: 20 ms between keys. Instant input goes unnoticed
# by fields with a handler on every keystroke — autocompletion, a phone mask.
BROWSER_SCENARIO_STEP_TYPE_DELAY_MS = 20

# How many characters of readable text `read_text` takes. Less than what
# `browser_read` hands out by default: this text leaves into the run's journal, and there a line
# of twenty thousand characters makes the journal unreadable for a person.
BROWSER_SCENARIO_STEP_READ_LIMIT = 8000

# Waiting for a human before the captcha (`wait_turnstile`).
#
# `grace` — how much we allow for a quiet pass: a managed Turnstile round most often
# issues the token by itself, without any human, in a couple of seconds. The term ended,
# the fields are empty — meaning it is a call with a checkbox, which only a human resolves.
#
# ⚠ Both limits live in the step's `value`, not in `timeout_ms`: the engine cuts
# `timeout_ms` down to 45–120 seconds, and a person needs more for typing — the budget
# is counted wall clock from the step's start and does not hit the `timeout`.
BROWSER_TURNSTILE_GRACE_MS = 15000
BROWSER_TURNSTILE_BUDGET_MS = 240000

# What we poll the field with in the grace phase (a second — more often senseless: the token is typed in by
# the engine, not the page) and how often in the human phase (rarer — the lag from
# the moment the human finished becomes more noticeable).
BROWSER_TURNSTILE_READ_MS = 1000
BROWSER_TURNSTILE_POLL_MS = 5000

# Once per how many polling cycles to keep the sticky egress warm. Rare HEAD requests
# do not let the NAT forget the proxy's route in the middle of a silent minute; more often — to make noise in
# someone else's network for no reason.
BROWSER_TURNSTILE_WARM_EVERY = 3

# The only expectation JS: a HEAD onto one's own address. An empty answer changes nothing on the
# page, and the connection to the egress stays alive.
BROWSER_TURNSTILE_WARM_JS = "fetch(location.href,{method:'HEAD'}).catch(()=>{})"


async def browser_scenario_step_apply(page, step: BrowserScenarioStep, values: dict,
                                      state: dict | None = None) -> str | list:
    """Performs the step's action. Returns what is worth showing in the trace.

    Search: perform the step action return trace worthy, apply a scenario step, do one step on the page

    A list in the answer means records: the run will put them into `extract` and mask the
    secrets in them. A string — an ordinary step value.
    """
    action = step.action
    timeout = step.timeout_ms
    selector = browser_scenario_render(step.selector, values)
    value = browser_scenario_render(step.value, values)
    state = state if state is not None else {}

    if action == 'goto':
        await page.goto(browser_scenario_render(step.url, values),
                        wait_until='domcontentloaded', timeout=timeout)
        return page.url

    if action == 'click':
        point = _step_point(value)
        if point is None:
            await page.locator(selector).click(timeout=timeout)
            return ''

        # A click into a point of the element, not into its center. That is how they reach what has
        # no available selectors: a foreign cross-domain iframe (a captcha widget),
        # a canvas, a slider. The event goes through `page.mouse` — the same as from a person's
        # mouse — and by hit test lands inside a foreign frame, where a locator
        # does not reach: past the frame's border and into a closed shadow shell it does not
        # go. The strictness is the same as in an ordinary click: two matches — an error,
        # not a click on the first thing met.
        locator = page.locator(selector)
        viewport = page.viewport_size or {}
        x = y = 0.0
        for attempt in (0, 1):
            box = await locator.bounding_box(timeout=timeout)
            if box is not None:
                x, y = box['x'] + point[0], box['y'] + point[1]
                # The check is by the very point, not by the element's top edge: caught
                # on a live widget — the element touched the viewport by an edge, the center
                # of the check missed it, and the event left past the window's bottom edge
                # into nowhere, without a single error.
                if (x >= 0 and y >= 0 and x < viewport.get('width', 10 ** 9)
                        and y < viewport.get('height', 10 ** 9)):
                    await page.mouse.click(x, y)
                    return f'{round(x)},{round(y)}'
            # A point past the edge (the element under the fold or hidden) — we bring it into the
            # field of view and measure anew. The second attempt: here already without concessions.
            await locator.scroll_into_view_if_needed(timeout=timeout)
        if box is None:
            raise ValueError('click: the element has no coordinates — is it hidden?')
        raise ValueError(f'click: the point {point[0]},{point[1]} does not land in the viewport '
                         'even after scrolling')

    if action == 'hover':
        # Hovering, not a click: submenus and hints open by `mouseover`, and
        # without this step a click on an item falls before the item appears.
        await page.locator(selector).hover(timeout=timeout)
        return ''

    if action == 'fill':
        await page.locator(selector).fill(value, timeout=timeout)
        return ''

    if action == 'type':
        locator = page.locator(selector)
        await locator.click(timeout=timeout)
        await locator.press_sequentially(value, delay=BROWSER_SCENARIO_STEP_TYPE_DELAY_MS,
                                         timeout=timeout)
        return ''

    if action == 'press':
        key = browser_scenario_render(step.key, values)
        if selector:
            await page.locator(selector).press(key, timeout=timeout)
        else:
            await page.keyboard.press(key)
        return ''

    if action == 'select':
        chosen = await page.locator(selector).select_option(value, timeout=timeout)
        return ', '.join(chosen)

    if action == 'wait_for':
        # `.first` for the same reason as in extract: they usually wait for a list to appear,
        # and the list's selector matches all of its rows at once. Playwright's strict mode
        # would count that an error — "resolved to 70 elements" instead of waiting.
        await page.locator(selector).first.wait_for(state='visible', timeout=timeout)
        return ''

    if action == 'wait_url':
        # A glob-style pattern: `**/admin` will match any host and port.
        await page.wait_for_url(browser_scenario_render(step.url, values), timeout=timeout)
        return page.url

    if action == 'wait_ms':
        await page.wait_for_timeout(min(int(value), timeout))
        return ''

    if action == 'wait_stable':
        # ⚠ Not waiting out the rest is not a step breakdown. A page with an animation or running
        # clocks will never calm down, and falling on it would mean banning
        # scenarios on half of the sites. What the waiting ended with stays in the trace.
        quiet = int(value) if value.strip().isdigit() else BROWSER_WAIT_QUIET_MS
        result = await browser_wait_dom_stable(page, quiet_ms=quiet, timeout_ms=timeout)
        if result['calm']:
            return f'calm after {result["waited_ms"]} ms, mutations {result["mutations"]}'
        return f'did not calm in {result["waited_ms"]} ms, mutations {result["mutations"]}'

    if action == 'wait_text':
        await browser_wait_text(page, value, selector=selector, timeout_ms=timeout)
        return value

    if action == 'wait_turnstile':
        return await _step_wait_turnstile(page, selector, value)

    if action == 'scroll':
        await page.mouse.wheel(0, int(value))
        return ''

    if action == 'upload':
        result = await browser_file_upload(page, selector, value, timeout_ms=timeout)
        return ', '.join(result['files'])

    if action == 'download':
        # A path, not a name: the file lies in the browser's container, and the next step (or the
        # caller) needs exactly the path to take it away.
        result = await browser_file_download(page, selector, timeout_ms=timeout)
        return f'{result["path"]} ({result["size"]} bytes)'

    if action == 'read_text':
        result = await browser_read_page(page, selector or 'body',
                                         limit=BROWSER_SCENARIO_STEP_READ_LIMIT)
        if result['error']:
            raise RuntimeError(f'the page text did not read: {result["error"]}')
        return result['text']

    if action == 'extract':
        # All matches, not the first: what they collect is usually a list — table rows,
        # menu items, cards. There are several rows per one selector, and `inner_text`
        # on them falls by Playwright's strict mode instead of handing out a list.
        # Waiting must happen separately: `all_inner_texts` waits for nothing and on a not-yet
        # drawn list would have silently returned empty.
        await page.locator(selector).first.wait_for(timeout=timeout)

        # `@src` in the value — take an attribute, not text. Without this a picture's
        # address cannot be reached: `<img>` has no text, and extract would return emptiness.
        #
        # `@value` — a special case: we read a property, not an attribute. Of a field filled by
        # a script there is no attribute in the markup at all, and `getAttribute` returns empty,
        # although the value is seen on screen (`browser_scenario_rows`, the same fork).
        if value.startswith(BROWSER_SCENARIO_ATTR_MARK):
            name = value[len(BROWSER_SCENARIO_ATTR_MARK):].strip()
            found = await page.locator(selector).evaluate_all(
                '(els, name) => els.map(e => (name === "value" ? (e.value ?? "")'
                '                                              : (e.getAttribute(name) || "")))',
                name)

            return '\n'.join(item.strip() for item in found if item and item.strip())

        texts = [text.strip() for text in await page.locator(selector).all_inner_texts()]

        return '\n'.join(text for text in texts if text)

    if action == 'extract_rows':
        return await browser_scenario_rows_collect(
            page.locator(selector), _fields_rendered(step.fields, values),
            timeout, BROWSER_SCENARIO_FIELDS_DEPTH)

    if action == 'net_watch':
        if state.get('net') is None:
            return 'capture unavailable'
        return browser_scenario_net_start(page, state['net'], value)

    if action == 'net_dump':
        # A list — meaning records: the run will put them into `extract` and **mask the
        # secrets**. This is not a side benefit but a condition: in the login request's body
        # lies a password, and in our database it has no place in plain text.
        return browser_scenario_net_dump(state.get('net'), value)

    if action == 'console_watch':
        # ⚠ We remove the previous journal: the second `console_watch` is "listen anew".
        # Otherwise two sets of listeners would hang on the page, and every message
        # would be recorded twice.
        browser_console_stop(state.get('console'))
        state['console'] = browser_console_start(page, text_filter=value)
        return f'listening to console "{value}"' if value else 'listening to console'

    if action == 'console_dump':
        return browser_console_rows(state.get('console'), text_filter=value)

    if action == 'assert_text':
        text = (await page.locator(selector).inner_text(timeout=timeout)).strip()
        if value not in text:
            raise AssertionError(f'expected "{value}", the page has "{text[:200]}"')
        return text

    raise ValueError(f'unknown action: {action}')


def _fields_rendered(fields, values: dict) -> list:
    """The fields' tree with selectors substituted: the run's values reach nested rows too.

    The scenario itself stays before substitution — copies are made, the originals are not
    rewritten, so the journal keeps `{{...}}` and a second run sees the same step.
    """
    return [field.model_copy(update={
        'selector': browser_scenario_render(field.selector, values),
        'fields': _fields_rendered(field.fields, values)}) for field in fields]


def _step_point(value: str):
    """A "x,y" point inside an element for a click; empty — None, a click at the center.

    Pixels from the element's top left corner. The sign may be any: in a captcha widget the checkbox
    stands left of the center, in a slider the knob walks across the width — banning negative
    would mean banning them, and only a miss of the viewport must be banned,
    which is checked already by the fact of the coordinates.
    """
    value = value.strip()
    if not value:
        return None
    try:
        x, _, y = value.partition(',')
        return int(x), int(y)
    except ValueError:
        raise ValueError(f'click: expected a "x,y" point in pixels, got "{value}"') from None


async def _step_wait_turnstile(page, selector: str, value: str) -> str:
    """Wait for the captcha token: first for a quiet pass, if that failed — for a human.

    Two phases, counted wall clock from the step's start; `timeout_ms` is deliberately out
    of it — the engine cuts it to 45–120 s, and the step's life budget lies in `value`:

    * **grace** — the token field is polled second after second: a managed round
      often passes by itself;
    * **the human phase** — grace ended with the field empty: in the step's trace — "a human
      is needed", a mouse beats on the widget (maybe it is a checkbox and was waiting for a click), further
      the field is measured once per 5 s until the budget's end. Once in the third cycle the
      page touches its own address with a HEAD request: on a long silence the sticky egress
      cools down, and a token issued by the human would have arrived from another address —
      exactly that refusal, because of which the captcha flared up.

    The budget ended, the fields are empty — `TimeoutError('captcha: the human did not make it')`:
    the run will stop on this step with this line in the trace, and by it it will be seen
    that the scenario is not broken, but waited and did not wait it out.

    ⚠ The sign is a **non-empty** field. `cloudflare_` counts a token longer than
    60 characters fit; here we do not judge the round, but state that someone typed into the field
    — and an old typed-in field is also a sign: the step stood after it, there is
    nothing more to wait for.
    """
    grace_ms, budget_ms = _turnstile_limits(value)
    started = time.monotonic()

    token = await _turnstile_token(page, selector)
    while not token and time.monotonic() - started < grace_ms / 1000:
        await asyncio.sleep(BROWSER_TURNSTILE_READ_MS / 1000)
        token = await _turnstile_token(page, selector)

    note = ''
    if not token:
        note = 'human needed'
        try:
            # One honest mouse click: a trusted event the widget wants
            # (`cloudflare_widget_click`); no widget — False, and that is no trouble.
            await cloudflare_widget_click(page)
        except Exception:
            pass

        cycle = 0
        while not token and time.monotonic() - started < budget_ms / 1000:
            await asyncio.sleep(BROWSER_TURNSTILE_POLL_MS / 1000)
            cycle += 1
            if cycle % BROWSER_TURNSTILE_WARM_EVERY == 0:
                try:
                    await page.evaluate(BROWSER_TURNSTILE_WARM_JS)
                except Exception:
                    pass
            token = await _turnstile_token(page, selector)

    if not token:
        raise TimeoutError('captcha: the human did not make it')

    waited = round(time.monotonic() - started)
    return f'token after {waited} s' if not note else f'{note}, token after {waited} s'


async def _turnstile_token(page, selector: str) -> str:
    """The token field on the page: first by the step's `selector`, then the stock field.

    The answer field is almost always `input[name*="cf-turnstile-response"]`, and
    `cloudflare_token_read` knows it; the step's `selector` is needed for sites that
    renamed the field or keep two duplicates — there it is measured first.
    Both readings — into silence: the step survives a page without any captcha, where neither
    a locator nor the stock field is there.
    """
    if selector:
        try:
            token = (await page.locator(selector).first.input_value(timeout=2000) or '').strip()
            if token:
                return token
        except Exception:
            pass

    try:
        return (await cloudflare_token_read(page) or '').strip()
    except Exception:
        return ''


def _turnstile_limits(value: str) -> tuple[int, int]:
    """The step's `value` "grace_ms,budget_ms" into a pair of numbers; empty and junk — the defaults.

    The parsing deliberately is not fussy: a step may arrive from the editor with a trailing
    comma, with spaces, and with one number instead of two. A number without a pair is always
    grace, the budget then stays the old one. The budget is never shorter than
    grace: otherwise the human phase would never come, and the step would silently
    turn into an ordinary field wait.
    """
    parts = [part.strip() for part in str(value or '').split(',')]
    grace = _turnstile_ms(parts[0], BROWSER_TURNSTILE_GRACE_MS)
    budget = (_turnstile_ms(parts[1], BROWSER_TURNSTILE_BUDGET_MS) if len(parts) > 1
              else BROWSER_TURNSTILE_BUDGET_MS)

    return grace, max(budget, grace)


def _turnstile_ms(text: str, default: int) -> int:
    """One number of milliseconds from a string; not a number — silently one's own default."""
    return int(text) if text.isdigit() else default
