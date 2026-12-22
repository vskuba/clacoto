"""Page snapshot for an LLM: the accessibility tree plus stable selectors.

Search: page snapshot for an llm, accessibility tree plus stable selectors, snapshot the page for automation
Documentation: browser_page

A screenshot is no good for a model — by a picture one cannot write a scenario step, it has
neither roles, nor names, nor selectors. HTML is even less good: an admin page is
hundreds of kilobytes of markup of which a dozen and a half lines matter. Playwright
can hand out the accessibility tree in `ai` mode — the same thing a screen reader sees:
roles, labels, states, one line per element.

Playwright attaches a link `[ref=e12]` to every tree element. The link lives
until the next navigation and is fit to **look around and poke** here and now;
into a saved scenario it must not go — tomorrow the same element will be `e17`.
That is why the snapshot is complemented by a second field: `sel="#password"` — a selector computed
on the page itself and checked for uniqueness (`browser_selector`). That is what
the scenario author records.

The snapshot answers "what can be clicked here". The question "what is written
here" is answered by `browser_read`: a letter's or an announcement's text cannot be
assembled from the accessibility tree, it has labels there, not content.
"""

import asyncio
import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from clacoto_tools.logging_.logging_ import logger_info

from clacoto_tools.browser.browser_api import browser_api_auth
from clacoto_tools.browser.browser_pool import (
    browser_pool_session_close,
    browser_pool_session_get,
    browser_pool_session_open,
)
from clacoto_tools.browser.browser_selector import BROWSER_SELECTOR_ALL_JS

router = APIRouter()

# Roles one can do something with at all. The selector is computed only for them:
# a task-list page has fifty interactive elements and a thousand `generic`s,
# and computing a selector for every empty `div` is seconds per snapshot wasted.
BROWSER_SNAPSHOT_ROLES_INTERACTIVE = {
    'button', 'link', 'textbox', 'searchbox', 'combobox', 'listbox', 'option',
    'checkbox', 'radio', 'switch', 'slider', 'spinbutton', 'menuitem',
    'menuitemcheckbox', 'menuitemradio', 'tab', 'treeitem',
}

# A cap on the number of elements with a selector: each is a trip to the page for
# a descriptor. Fifty is enough for any form, and on a list of a thousand rows the snapshot
# stays fast — the model needs the first ones anyway, not the thousandth.
BROWSER_SNAPSHOT_ELEMENT_LIMIT = 60

# A cap on the snapshot text. The tree of a large page does not fit a reasonable model request,
# and one cut top to bottom — fits and stays meaningful: markup goes
# in document order, and the page's beginning is almost always more important than its footer.
BROWSER_SNAPSHOT_TEXT_LIMIT = 20000

# The descriptor is taken with a short wait: a link either resolves at once,
# or it is stale (the page left), and waiting ten seconds for it is pointless.
BROWSER_SNAPSHOT_HANDLE_TIMEOUT_MS = 1000

# `- textbox "Username" [ref=e9]:` — the role, the label, and the link.
BROWSER_SNAPSHOT_LINE_RE = re.compile(r'^\s*-\s+(?P<role>[a-zA-Z]+)(?:\s+"(?P<name>.*?)")?\s+\[ref=(?P<ref>e\d+)\]')


class BrowserSnapshotRequest(BaseModel):
    """What to snapshot and where."""

    session_id: str = Field('', description='Empty — start a temporary session for the snapshot')
    url: str = Field('', max_length=1000, description='Navigate before the snapshot; required for a temporary session')
    selector: str = Field('body', max_length=500, description='Subtree root — snapshot only the form, not the whole page')
    interactive_only: bool = Field(True, description='Selectors only for clickables; rarely any reason to turn off')
    depth: int = Field(0, ge=0, le=20, description='0 — the whole tree')
    keep_session: bool = Field(False, description='Do not close the temporary session — look at it in a live window')
    proxy: str = Field('', max_length=500,
                       description='The exit for the temporary session: a site serves different markup to different countries')

    @field_validator('url')
    @classmethod
    def _url_check(cls, value: str) -> str:
        value = (value or '').strip()
        if value and not value.startswith(('http://', 'https://')):
            raise ValueError('url must start with http:// or https://')
        return value


@router.post('/browser/snapshot', dependencies=browser_api_auth)
async def browser_snapshot_post(data: BrowserSnapshotRequest):
    """Snapshots the page tree. The codes are about the request: 404 session, 422 no url, 502 page.

    Search: snapshot the page tree over the api, request a page snapshot, snapshot endpoint codes
    """
    try:
        return await browser_snapshot_take(
            session_id=data.session_id,
            url=data.url,
            selector=data.selector,
            interactive_only=data.interactive_only,
            depth=data.depth,
            keep_session=data.keep_session,
            proxy=data.proxy,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail='session not found')
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ConnectionError as e:
        # The page's own failure — an unavailable host, a timeout, a break. Not our error
        # and not 500: the caller must see the reason and decide whether to retry.
        raise HTTPException(status_code=502, detail=str(e))


async def browser_snapshot_take(session_id: str = '', url: str = '', selector: str = 'body',
                                interactive_only: bool = True, depth: int = 0,
                                keep_session: bool = False, proxy: str = '') -> dict:
    """The accessibility tree with `ref` links and computed selectors.

    Search: accessibility tree with refs and selectors, take the page snapshot, accessibility tree with locators

    A temporary session is closed after the snapshot, someone else's — never: a snapshot is often
    taken of a page a person is viewing right now in a live window.

    `proxy` — the outward exit for the **temporary** tab, as in a scenario run:
    a site serves different markup to different countries, and a snapshot without a proxy would show
    someone else's. Into someone else's session it does not reach — that one is already opened from wherever.
    """
    if not session_id and not url:
        raise ValueError('session_id or url is required')

    entry, own_session = await _session_take(session_id, url, proxy)
    page = entry['page']

    try:
        if url and not own_session:
            try:
                await page.goto(url, wait_until='domcontentloaded')
            except Exception as e:
                raise ConnectionError(f'page did not open: {e}')

        try:
            text = await page.locator(selector or 'body').aria_snapshot(mode='ai', depth=depth or None)
        except Exception as e:
            # Most often this is strict mode: the root selector matched several
            # elements. This is a request error, not a breakdown — 422, not 500.
            raise ValueError(f'selector "{selector}" did not fit: {str(e).splitlines()[0]}')

        elements = _lines_parse(text, interactive_only)
        selectors = await _selectors_compute(page, [item['ref'] for item in elements])

        for item in elements:
            item['selector'] = selectors.get(item['ref']) or _role_selector(item['role'], item['name'])
        await _role_selectors_verify(page, elements)

        result = {
            'session_id': entry['session_id'],
            'session_kept': not own_session or keep_session,
            'url': page.url,
            'title': await page.title(),
            'snapshot': _annotate(text, {item['ref']: item['selector'] for item in elements}),
            'elements': elements,
        }
    finally:
        if own_session and not keep_session:
            await browser_pool_session_close(entry['session_id'])

    result['truncated'] = len(result['snapshot']) > BROWSER_SNAPSHOT_TEXT_LIMIT
    result['snapshot'] = result['snapshot'][:BROWSER_SNAPSHOT_TEXT_LIMIT]

    logger_info(f'[browser] snapshot {result["url"]}: elements {len(elements)}, '
                f'{len(result["snapshot"])} characters')

    return result


async def _session_take(session_id: str, url: str, proxy: str = '') -> tuple[dict, bool]:
    """The snapshot's session and the sign "we started it ourselves"."""
    if session_id:
        entry = browser_pool_session_get(session_id)
        if entry is None:
            raise KeyError(session_id)
        if entry['page'].is_closed():
            raise RuntimeError('the session page is closed')
        return entry, False

    session = await browser_pool_session_open(name='snapshot', proxy=proxy)
    entry = browser_pool_session_get(session['session_id'])

    if url:
        try:
            await entry['page'].goto(url, wait_until='domcontentloaded')
        except Exception as e:
            # We clean the session up ourselves: upstairs it is not yet there, and `finally`
            # will not reach it — the opened page would stay hanging until a restart.
            await browser_pool_session_close(session['session_id'])
            raise ConnectionError(f'page did not open: {e}')

    return entry, True


def _lines_parse(text: str, interactive_only: bool) -> list[dict]:
    """Snapshot lines to elements. Document order is kept — it is the reading order."""
    elements: list[dict] = []

    for line in text.splitlines():
        match = BROWSER_SNAPSHOT_LINE_RE.match(line)
        if not match:
            continue

        role = match.group('role')
        if interactive_only and role not in BROWSER_SNAPSHOT_ROLES_INTERACTIVE:
            continue

        elements.append({'ref': match.group('ref'), 'role': role,
                         'name': match.group('name') or '', 'selector': ''})
        if len(elements) >= BROWSER_SNAPSHOT_ELEMENT_LIMIT:
            break

    return elements


async def _selectors_compute(page, refs: list[str]) -> dict[str, str]:
    """Selectors for the links in one trip into the page.

    Descriptors are gathered in parallel and computed all at once: a hundred separate
    `evaluate`s per element would cost a hundred trips to the browser instead of one.
    """
    if not refs:
        return {}

    handles = await asyncio.gather(*[_handle_get(page, ref) for ref in refs])
    pairs = [(ref, handle) for ref, handle in zip(refs, handles) if handle is not None]
    if not pairs:
        return {}

    try:
        values = await page.evaluate(BROWSER_SELECTOR_ALL_JS, [handle for _, handle in pairs])
    except Exception as e:
        # A snapshot without selectors is still useful: the roles and labels are in
# place, and the selector will substitute from the role. Dropping the whole answer
        logger_info(f'[browser] selectors did not compute: {e}')
        values = []
    finally:
        await asyncio.gather(*[handle.dispose() for _, handle in pairs], return_exceptions=True)

    return {ref: value for (ref, _), value in zip(pairs, values) if value}


async def _handle_get(page, ref: str):
    """The descriptor by the snapshot link or None if the link is stale."""
    try:
        return await page.locator(f'aria-ref={ref}').element_handle(
            timeout=BROWSER_SNAPSHOT_HANDLE_TIMEOUT_MS)
    except Exception:
        return None


def _role_selector(role: str, name: str) -> str:
    """The fallback selector by role and label — when the element has not a single attribute.

    It is readable and survives a markup change, but breaks from an interface translation,
    which is why it stands last. Without a label it is not issued at all: `role=generic`
    matches half of the page, and the good of such a hint is negative —
    the scenario author would take it for a selector.
    """
    return f'role={role}[name="{name.replace(chr(34), chr(92) + chr(34))}"]' if name else ''


async def _role_selectors_verify(page, elements: list[dict]):
    """Checks the fallback selectors for uniqueness; ambiguous ones — erased.

    The CSS candidates are checked on the page itself, the role with a label is not: there can
    be three "Save" buttons on a page. An empty selector is fairer: the scenario
    author will see the element is not addressable and will take the parent.
    """
    checked = [item for item in elements if item['selector'].startswith('role=')]
    if not checked:
        return

    counts = await asyncio.gather(*[_selector_count(page, item['selector']) for item in checked])

    for item, count in zip(checked, counts):
        if count != 1:
            item['selector'] = ''


async def _selector_count(page, selector: str) -> int:
    """How many elements matched. A selector error is zero, not an exception."""
    try:
        return await page.locator(selector).count()
    except Exception:
        return 0


def _annotate(text: str, selectors: dict[str, str]) -> str:
    """Appends the selector next to the link: `[ref=e9]` → `[ref=e9 sel="#username"]`.

    Both fields on one line, because the model will have to read exactly that line: a separate
    "link to selector" list it maps onto the tree with errors.
    """
    if not selectors:
        return text

    def replace(match):
        ref = match.group(1)
        selector = selectors.get(ref)

        return f'[ref={ref} sel="{selector}"]' if selector else match.group(0)

    return re.sub(r'\[ref=(e\d+)\]', replace, text)
