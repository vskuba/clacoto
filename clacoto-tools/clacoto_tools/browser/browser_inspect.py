"""Inspector of live-window elements: highlighting under the cursor and picking by click.

Search: inspector of live window elements, highlight under cursor and pick by click, element inspector overlay
Documentation: browser_view

The window shows a picture, not the DOM, so "hover and see what it is" is
impossible on the admin side — there are only pixels there. Only the page
itself knows the markup, so both the highlight and the picking live in it: the outline is drawn by its own
element over the content, the click is intercepted, and a pair
"selector + markup" goes up.

The mechanics are the same as recording's (`browser_record`): `add_init_script` reaches
every new document, and already-open pages are armed with a separate
`evaluate` — the mode is turned on for what is in front of your eyes, not from the next
navigation on. Playwright cannot remove an init script, so it is installed once
per session.

**A session has more than one page.** The site opens child windows, the live window itself
navigates to a popup, and the person is already looking at it — so the mode is turned on
in all pages of the context, and the `page` subscription catches up with those that popped up later.
`sessionStorage` keeps the mode on inside a page (the mode survives a link
navigation), but relying on it alone is impossible: a foreign-origin window has its own storage.

**There are several selector variants, because the "right" one depends on what
survives a markup edit — and a person decides that.** The stable one (by the element's
marker) is computed by the same code as the snapshot and recording have (`browser_selector`):
show a person one selector and write another into the scenario is a sure way
to fix a scenario blind. The other variants — text, list edge, path through
ancestors — the page computes nearby.

What is picked goes into the session's recording queue, not straight into the socket: the window may be
closed or reopened, and the inspector has no reason to know about it.
"""

import asyncio

from clacoto_tools.logging_.logging_ import logger_info

from clacoto_tools.browser.browser_pool import browser_pool_pages
from clacoto_tools.browser.browser_selector import BROWSER_SELECTOR_ONE_JS

BROWSER_INSPECT_BINDING = '__browserInspectPick'

# We show the markup compactly: a popup in the window corner, not an editor. Handing over the whole
# page is pointless anyway — the tag's beginning tells everything already.
BROWSER_INSPECT_HTML_LIMIT = 2000
BROWSER_INSPECT_SELECTOR_LIMIT = 500

# How many selector variants we show. Six is already the full set of tricks
# (marker, text, list edge, path); more would mean offering a choice of
# variants differing by nothing.
BROWSER_INSPECT_SELECTOR_VARIANTS = 6

# Installed into every document of the session — including navigations and child windows.
BROWSER_INSPECT_JS = """
(() => {
  // The flag lives on the document, not on the window: a popped-up window's `window` survives
  // navigation, a `document` does not, and the listeners would have stayed on the previous
  // document. We keep the API itself on `window` — it is called from outside, from Python.
  if (document.__browserInspectOn) return;
  document.__browserInspectOn = true;

  const selectorOf = __SELECTOR_ONE__;
  const KEY = '__browserInspect';

  // Our own `esc` and `quote`: the same-named ones live inside `selectorOf` and are not visible outside —
  // without these lines variant building would die with ReferenceError, and `onClick` would swallow
  // the error and stay silent.
  const esc = (v) => (window.CSS && CSS.escape) ? CSS.escape(v) : String(v).replace(/(["\\\\])/g, '\\\\$1');
  const quote = (v) => '"' + String(v).replace(/(["\\\\])/g, '\\\\$1') + '"';

  // The outline is its own element over the page, not an `outline` on the element itself:
  // someone else's `outline` changes the markup, and on an element with `overflow: hidden` it
  // is simply not visible.
  const box = document.createElement('div');
  box.style.cssText = 'position:fixed;z-index:2147483647;pointer-events:none;display:none;'
    + 'border:2px solid #6366f1;background:rgba(99,102,241,.14);box-sizing:border-box';

  let current = null;

  const paint = (el) => {
    if (!el || !el.getBoundingClientRect) return;
    const r = el.getBoundingClientRect();
    box.style.display = '';
    box.style.left = r.left + 'px';
    box.style.top = r.top + 'px';
    box.style.width = r.width + 'px';
    box.style.height = r.height + 'px';
  };

  const onMove = (event) => {
    current = event.target;
    paint(current);
  };

  // How many page elements the selector matches. -1 — CSS couldn't parse it
  // (e.g. it has a Playwright pseudoclass the browser does not know).
  const countOf = (css) => {
    try { return document.querySelectorAll(css).length; } catch (e) { return -1; }
  };

  // A short element description for the path: the tag and a couple of "meaningful" classes.
  // State classes and ones with digits are dropped for the same reason as in the main
  // selector: `active` flies off on toggle, `col-3` — on a grid edit.
  const STATE = ['active', 'selected', 'current', 'open', 'show', 'hidden', 'disabled', 'checked', 'error'];
  const simpleSel = (el) => {
    const tag = el.tagName.toLowerCase();
    if (/^[A-Za-z][\\w-]*$/.test(el.id || '')) return '#' + esc(el.id);
    const cls = (el.getAttribute('class') || '').split(/\\s+/)
      .filter((c) => c && !/\\d/.test(c) && STATE.indexOf(c.toLowerCase()) < 0)
      .slice(0, 2);
    return cls.length ? tag + '.' + cls.map(esc).join('.') : tag;
  };

  // The element's own text: it is both visible to a person and survives a markup edit
  // better than any path. We take only a short one — nobody writes a selector from a paragraph.
  //
  // And only for an element with no markup of its own inside: a `div` wrapper's text is
  // the text of all its descendants at once, and a `:has-text` on it would match half
  // the page. One or two nested are allowed: `<li><span>Logout</span></li>` is
  // ordinary markup, and the text there is still about the element itself.
  const ownText = (el) => {
    if (el.children && el.children.length > 2) return '';
    const text = (el.textContent || '').replace(/\\s+/g, ' ').trim();
    return text && text.length <= 40 ? text : '';
  };

  const selectorsOf = (el) => {
    const out = [];
    const add = (label, value, count) => {
      if (!value) return;
      if (out.some((row) => row.value === value)) return;
      out.push({label: label, value: value, count: count === undefined ? countOf(value) : count});
    };

    const tag = el.tagName.toLowerCase();
    const parent = el.parentElement;

    add('stable', selectorOf(el));

    // By text: Playwright understands `:has-text`, the browser does not, so we count
    // the matches ourselves, iterating elements of the same tag.
    const text = ownText(el);
    if (text) {
      const same = Array.prototype.filter.call(
        document.getElementsByTagName(tag), (node) => (node.textContent || '').indexOf(text) >= 0);
      add('by text', tag + ':has-text(' + quote(text) + ')', same.length);
    }

    if (parent) {
      const box = simpleSel(parent);
      const kin = Array.prototype.filter.call(parent.children, (node) => node.tagName === el.tagName);
      const index = kin.indexOf(el);

      // Position among siblings — edges only: "third" breaks from any insertion
      // above, while "first" and "last" survive adding to the middle of a list.
      if (kin.length > 1 && index === 0) add('first in parent', box + ' > ' + tag + ':first-child');
      if (kin.length > 1 && index === kin.length - 1) {
        add('last in parent', box + ' > ' + tag + ':last-child');
        // `nth=-1` counts from all matches, not from one parent: for a list
        // split into several `ul` it is the only way to take the last one.
        add('last of all', box + ' ' + tag + ' >> nth=-1', 1);
      }

      // A path through two ancestors: when the element itself carries no marker, you can tell it
      // apart only by where it lies.
      const grand = parent.parentElement;
      if (grand && grand !== document.documentElement) {
        add('via two ancestors', simpleSel(grand) + ' > ' + box + ' > ' + tag);
      }
      add('in parent', box + ' ' + tag);
    }

    return out.slice(0, __LIMIT__);
  };

  // A click in inspector mode looks, it does not press: otherwise picking a link would carry
  // the page away before the person read its selector.
  const onClick = (event) => {
    event.preventDefault();
    event.stopPropagation();
    const el = event.target;
    try {
      window.__browserInspectPick({
        selector: selectorOf(el) || '',
        selectors: selectorsOf(el),
        html: (el.outerHTML || '').slice(0, __HTML_LIMIT__),
        tag: (el.tagName || '').toLowerCase(),
      });
    } catch (e) {}
  };

  const on = () => {
    (document.documentElement || document.body).appendChild(box);
    document.addEventListener('mousemove', onMove, true);
    document.addEventListener('click', onClick, true);
    try { sessionStorage.setItem(KEY, '1'); } catch (e) {}
  };

  const off = () => {
    box.remove();
    box.style.display = 'none';
    document.removeEventListener('mousemove', onMove, true);
    document.removeEventListener('click', onClick, true);
    try { sessionStorage.removeItem(KEY); } catch (e) {}
  };

  window.__browserInspect = {on, off};

  // The mode is turned on to walk pages and look: navigating does not kill it.
  try { if (sessionStorage.getItem(KEY) === '1') on(); } catch (e) {}
})();
""".replace('__SELECTOR_ONE__', BROWSER_SELECTOR_ONE_JS
            ).replace('__HTML_LIMIT__', str(BROWSER_INSPECT_HTML_LIMIT)
            ).replace('__LIMIT__', str(BROWSER_INSPECT_SELECTOR_VARIANTS))


async def browser_inspect_set(entry: dict, on: bool) -> None:
    """Turns the inspector on or off in all session pages.

    Search: turn the inspector on or off in all pages, enable element inspection, toggle the inspector

    In all of them, not just the first one: the site opens child windows, the live window
    navigates to a popup itself (`browser_view`), and the person is already looking at it.
    An inspector turned on in one session page did not fire in such a window.

    Python keeps the flag (`entry['inspect']`), not only the page's `sessionStorage`:
    a foreign-origin window has its own storage, and it cannot inherit the parent's.
    That is why the subscription inside `_install` turns new pages on.
    """
    await _install(entry)

    entry['inspect'] = bool(on)
    for page in browser_pool_pages(entry):
        await _page_switch(page, bool(on))

    logger_info(f"[browser] inspector {'on' if on else 'off'}: {entry['session_id']}")


def browser_inspect_queue(entry: dict) -> asyncio.Queue:
    """The session's queue of picked elements — the live window reads from it.

    Search: queue of picked elements for the live window, read picked elements, the inspector pick queue
    """
    queue = entry.get('inspect_queue')
    if queue is None:
        queue = asyncio.Queue(maxsize=8)
        entry['inspect_queue'] = queue

    return queue


async def _page_switch(page, on: bool) -> None:
    """Toggles the mode on one page. Closed on the way — not our business."""
    try:
        await page.evaluate(
            '(on) => { const i = window.__browserInspect; if (!i) return; on ? i.on() : i.off(); }',
            on)
    except Exception as e:
        logger_info(f'[browser] inspector: page did not toggle: {e}')


async def _install(entry: dict) -> None:
    """The binding, the init script, and the subscription to new windows — once per session."""
    if entry.get('inspect_installed'):
        return

    context = entry['context']

    def pick(source, payload):
        _pick_put(entry, payload)

    await context.expose_binding(BROWSER_INSPECT_BINDING, pick)
    await context.add_init_script(BROWSER_INSPECT_JS)

    # A popped-up window gets the init script itself, but not the turned-on mode: the mode lives
    # as a flag in Python. The subscription catches up with the new page and turns the inspector on in it
    # if it is on right now; there is no way to remove it, so it is installed once per session.
    def on_page(page):
        if entry.get('inspect'):
            asyncio.create_task(_page_arm(page, entry))

    context.on('page', on_page)

    # Already-open pages never got the init script: we arm each one separately,
    # otherwise the inspector would have started working only from the next navigation.
    for page in browser_pool_pages(entry):
        await _page_evaluate(page, BROWSER_INSPECT_JS)

    entry['inspect_installed'] = True


async def _page_arm(page, entry: dict) -> None:
    """Catches up with a popped-up window: waits for load and turns the mode on in it."""
    try:
        await page.wait_for_load_state('domcontentloaded')
    except Exception:
        pass

    await _page_evaluate(page, BROWSER_INSPECT_JS)
    await _page_switch(page, bool(entry.get('inspect')))


async def _page_evaluate(page, script: str) -> None:
    """Runs a script on the page without dropping the caller."""
    try:
        if not page.is_closed():
            await page.evaluate(script)
    except Exception as e:
        logger_info(f'[browser] inspector: script did not install on page: {e}')


def _variants(raw) -> list:
    """Selector variants from the page: we trim and normalize them.

    `count` — how many elements matched: 1 is fit for a click, more — the step will fall
    on a strict `page.locator`, and -1 means "the browser cannot parse this selector"
    (Playwright pseudoclasses it is not supposed to understand either).
    """
    out = []
    for item in (raw if isinstance(raw, list) else [])[:BROWSER_INSPECT_SELECTOR_VARIANTS]:
        if not isinstance(item, dict):
            continue
        value = str(item.get('value') or '').strip()[:BROWSER_INSPECT_SELECTOR_LIMIT]
        if not value:
            continue
        # ⚠ `0` is a legitimate "found nothing" answer, and it used to get lost in `str(0 or '')`:
        # an empty string is not a digit, and the variant left as -1, "the browser cannot
        # parse it", where it was proper to say "empty".
        count = str(item.get('count') if item.get('count') is not None else '')
        out.append({'label': str(item.get('label') or '')[:40],
                    'value': value,
                    'count': int(count) if count.lstrip('-').isdigit() else -1})

    return out


def _pick_put(entry: dict, payload) -> None:
    """Puts what was picked into the queue. Queue full — we throw the old out.

    People look at the last poked element, not the whole poke history: the popup shows
    one, and held-back frames of picking would only lag behind the cursor.
    """
    queue = browser_inspect_queue(entry)
    data = payload if isinstance(payload, dict) else {}
    message = {
        'type': 'inspect',
        'selector': str(data.get('selector') or '')[:BROWSER_INSPECT_SELECTOR_LIMIT],
        'selectors': _variants(data.get('selectors')),
        'html': str(data.get('html') or '')[:BROWSER_INSPECT_HTML_LIMIT],
        'tag': str(data.get('tag') or '')[:50],
    }

    while queue.full():
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            break

    queue.put_nowait(message)
