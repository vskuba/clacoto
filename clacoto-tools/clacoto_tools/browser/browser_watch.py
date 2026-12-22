"""A DOM watcher: the page itself says what appeared on it.

Search: dom watcher the page says what appeared, watch page mutations, observe dom changes
Documentation: browser_page

⚠ **This is what the browser is spun out into a separate process for and lives weeks on.**
Everything else — snapshot, scenario, live window — works on request: we asked,
the page answered. The watcher works the other way: it keeps silent for hours, then
reports that a message arrived in the chat, a new row appeared in the list, and
a button's text changed. Polling the same with a scenario once a minute would mean
paying a full run for the answer "nothing changed".

A `MutationObserver` counts changes **inside the page**, and that is the only
way: from Python only the result is visible, not the fact of a change — to notice
a new row by polling, it would have to be compared with the previous snapshot, driving all
the markup across the bridge on every check.

Records pile up on the Python side, not in the page: a page lives until the first
navigation, and the watching must survive it — that is what it is started for.

⚠ **Changes come in batches, not one by one.** One click on a foreign site
gives birth to dozens of mutations (redraw, animation, wrapper insertion), and a live chat —
hundreds a minute. A batch per `BROWSER_WATCH_FLUSH_MS` instead of a message per each
mutation — the difference between a working watcher and a bridge jammed with service
traffic.
"""

import asyncio
import time

from clacoto_tools.logging_.logging_ import logger_info

from clacoto_tools.browser.browser_pool import browser_pool_pages
from clacoto_tools.browser.browser_selector import BROWSER_SELECTOR_ONE_JS

BROWSER_WATCH_BINDING = '__browserWatchEmit'

# The key in the page's `sessionStorage`: the watching setting lives in it. It is needed
# so that the watching survives a navigation by link — the new document's init script
# will read it and switch itself on, without waiting for a command from Python.
BROWSER_WATCH_KEY = '__browserWatch'

# How many records we keep. The watcher hangs for days, and without a cap it would eat
# the container's memory — and almost always only the last ones are needed: "what is new", not "what
# happened on Tuesday".
BROWSER_WATCH_LIMIT = 500

# How often the page hands over what it accumulated. A third of a second: a person will not notice
# the delay, and a batch instead of a hundred messages saves the bridge.
BROWSER_WATCH_FLUSH_MS = 300

# How many characters of text we take from a changed node. An arrived chat message
# fits into this with room to spare, and an inserted ad over half a page — does not, and
# should not.
BROWSER_WATCH_TEXT_LIMIT = 500

# How many changes we hand over in one batch. A full list redraw is a thousand
# mutations in a row, and they are all about one thing.
BROWSER_WATCH_BATCH_LIMIT = 50

# It is put on every session document — including navigations and child windows.
BROWSER_WATCH_JS = """
(() => {
  // The flag is on the document, not on the window: a popped-up window's `window` survives
  // navigation, its `document` does not, and the watcher would stay on the past document.
  if (document.__browserWatchOn) return;
  document.__browserWatchOn = true;

  const selectorOf = __SELECTOR_ONE__;
  const KEY = '__KEY__';
  const FLUSH = __FLUSH__;
  const TEXT_LIMIT = __TEXT_LIMIT__;
  const BATCH_LIMIT = __BATCH_LIMIT__;

  let observer = null;
  let batch = [];
  let timer = null;
  let dropped = 0;

  const textOf = (node) => {
    const raw = node.nodeType === 3 ? (node.textContent || '')
                                    : (node.innerText || node.textContent || '');
    return raw.replace(/\\s+/g, ' ').trim().slice(0, TEXT_LIMIT);
  };

  const flush = () => {
    timer = null;
    if (!batch.length) return;
    const rows = batch;
    batch = [];
    try { window.__browserWatchEmit({rows: rows, dropped: dropped}); } catch (e) {}
    dropped = 0;
  };

  const add = (row) => {
    if (batch.length >= BATCH_LIMIT) { dropped += 1; return; }
    batch.push(row);
    if (timer === null) timer = setTimeout(flush, FLUSH);
  };

  // The element it makes sense to compute a selector for. A text node has no
  // selector of its own — we take the parent: it is exactly the "place where it changed".
  const holder = (node) => (node.nodeType === 1 ? node : (node.parentElement || null));

  // ⚠ An arrived chat message usually has **no stable selector**, and that is
  // the norm, not a breakdown: there are a dozen rows with class `msg` on the page, and not one
  // of them is addressable uniquely. The watcher does not need uniqueness — the question here
  // is "where changed", not "what to click on" — so an empty selector is replaced
  // with a place mark: a tag with a class pair. An empty string in the record would
  // say nothing at all.
  const describe = (el) => {
    if (!el || !el.tagName) return '';
    const exact = selectorOf(el);
    if (exact) return exact;
    const cls = (el.getAttribute('class') || '').split(/\\s+/).filter(Boolean).slice(0, 2);
    return el.tagName.toLowerCase() + (cls.length ? '.' + cls.join('.') : '');
  };

  const onRecords = (records) => {
    for (const record of records) {
      if (record.type === 'childList') {
        for (const node of record.addedNodes) {
          const text = textOf(node);
          // An empty insertion is a service wrapper, a spacer, a comment: there is nothing
          // to report about it. One watches the content, not the tree as such.
          if (!text) continue;
          add({kind: 'added', selector: describe(holder(node)), text: text});
        }
        for (const node of record.removedNodes) {
          const text = textOf(node);
          if (!text) continue;
          add({kind: 'removed', selector: describe(holder(record.target)), text: text});
        }
      } else if (record.type === 'characterData') {
        const text = textOf(record.target);
        if (text) add({kind: 'text', selector: describe(holder(record.target)), text: text});
      } else if (record.type === 'attributes') {
        const el = record.target;
        add({kind: 'attr', selector: describe(el),
             text: record.attributeName + '=' + ((el.getAttribute(record.attributeName) || '')
                                                 .slice(0, TEXT_LIMIT))});
      }
    }
  };

  const start = (opts) => {
    stop();
    const options = opts || {};
    const root = document.querySelector(options.selector || 'body') || document.body;
    if (!root) return false;

    observer = new MutationObserver(onRecords);
    observer.observe(root, {
      subtree: true,
      childList: true,
      characterData: true,
      attributes: !!options.attributes,
    });
    try { sessionStorage.setItem(KEY, JSON.stringify(options)); } catch (e) {}
    return true;
  };

  const stop = () => {
    if (observer) { observer.disconnect(); observer = null; }
    if (timer !== null) { clearTimeout(timer); timer = null; }
    batch = [];
    try { sessionStorage.removeItem(KEY); } catch (e) {}
  };

  window.__browserWatch = {start, stop, live: () => !!observer};

  // A navigation by link does not kill the watching: the setting lies in `sessionStorage`, and
  // the new document switches it on itself. That is exactly why the watcher is started — to watch
  // a page someone walks around.
  //
  // ⚠ **Only after the markup is parsed.** The init script reaches the document earlier
  // than its own tags: at this moment there is neither `#chat` nor even `body` yet, and
  // there was nobody to `observe` — the watching silently did not survive a reload (caught
  // live: after `reload` records stopped coming at all). Hence the waiting for
  // `DOMContentLoaded`; the price — changes that happened before the markup finished parsing
  // will not get into the record, but nobody was watching for them anyway.
  const autostart = () => {
    try {
      const saved = sessionStorage.getItem(KEY);
      if (saved) start(JSON.parse(saved));
    } catch (e) {}
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', autostart, {once: true});
  } else {
    autostart();
  }
})();
""".replace('__SELECTOR_ONE__', BROWSER_SELECTOR_ONE_JS
            ).replace('__KEY__', BROWSER_WATCH_KEY
            ).replace('__FLUSH__', str(BROWSER_WATCH_FLUSH_MS)
            ).replace('__TEXT_LIMIT__', str(BROWSER_WATCH_TEXT_LIMIT)
            ).replace('__BATCH_LIMIT__', str(BROWSER_WATCH_BATCH_LIMIT))


async def browser_watch_start(entry: dict, selector: str = 'body', attributes: bool = False,
                              limit: int = BROWSER_WATCH_LIMIT) -> dict:
    """
    Starts watching a page's subtree across the whole session.

    Search: start watching a page subtree across the session, begin dom watching, watch the page for changes

    Args:
        entry: a session entry from the pool.
        selector: the watching root. `body` — the whole page; narrowing is the main way
            to get rid of noise: watching a message list (`.chat-list`) is
            meaningful, watching the whole page together with its animation — almost not.
        attributes: also count attribute edits. By default no: attributes change
            on every mouse movement (`class="hover"`), and the useful is lost in that stream.
            lost in that stream.
        limit: how many records to keep.

    Returns:
        dict: the watching state (`browser_watch_info` from it itself).

    ⚠ **A repeated call is "watch anew", not "watch twice"**: the previous
    watcher is removed, the accumulated is zeroed. Otherwise the records of the past
    watching would mix with the new ones, and there would be nothing to tell
    which is which — the same reason as a second `net_watch` in a scenario.
    """
    await _install(entry)

    entry['watch'] = {'rows': [], 'selector': selector or 'body',
                      'attributes': bool(attributes), 'limit': int(limit),
                      'started_at': time.time(), 'dropped': 0, 'live': True}

    options = {'selector': selector or 'body', 'attributes': bool(attributes)}
    for page in browser_pool_pages(entry):
        await _page_start(page, options)

    logger_info(f"[browser] DOM watcher on: {entry['session_id']}, root \"{selector}\"")

    return browser_watch_info(entry.get('watch'))


async def browser_watch_stop(entry: dict) -> list:
    """
    Kills the watching and hands over what accumulated.

    Search: kill the watching and hand over accumulated, stop dom watching, end the watch and collect

    The records are returned, not thrown away: the watching is usually killed precisely because
    you waited out what you waited for — and the last batch is needed exactly at that moment.
    """
    state = entry.pop('watch', None)

    for page in browser_pool_pages(entry):
        await _page_stop(page)

    if state is None:
        return []

    state['live'] = False
    logger_info(f"[browser] DOM watcher off: {entry['session_id']}, "
                f"records {len(state['rows'])}")

    return state['rows']


def browser_watch_take(entry: dict, clear: bool = True) -> list:
    """
    Takes what accumulated without killing the watching.

    Search: take accumulated without killing the watch, read dom changes, peek at the watch batch

    `clear` defaults to **true**, and that is deliberate: they ask "what is new", not
    "what was there in total". Leaving taken things would mean handing out the same
    chat message on every poll, and telling it apart from a real repeat is
    nothing the caller has.
    """
    state = entry.get('watch')
    if not state:
        return []

    rows = state['rows']
    if clear:
        state['rows'] = []
        state['dropped'] = 0

    return rows


def browser_watch_info(state: dict | None) -> dict:
    """The summary: whether watching runs, over what, how many records and how many lost.

    Search: watch summary running records and lost, dom watch status, is the watch running
    """
    if not state:
        return {'live': False, 'rows': 0, 'dropped': 0, 'selector': '', 'uptime_sec': 0}

    return {
        'live': bool(state.get('live')),
        'selector': state.get('selector', ''),
        'attributes': bool(state.get('attributes')),
        'rows': len(state.get('rows') or []),
        'dropped': int(state.get('dropped') or 0),
        'uptime_sec': round(time.time() - float(state.get('started_at') or time.time())),
    }


async def _install(entry: dict) -> None:
    """The binding, the init script, and the subscription to new windows — once per session.

    Playwright can remove neither the binding nor the init script, so they are put
    once, and "watch or not" is decided by the state: the script keeps silent until asked.
    The setup is the same as in action recording and the inspector.
    """
    if entry.get('watch_installed'):
        return

    context = entry['context']

    def emit(source, payload):
        _batch_put(entry, payload)

    await context.expose_binding(BROWSER_WATCH_BINDING, emit)
    await context.add_init_script(BROWSER_WATCH_JS)

    # A popped-up window gets the init script itself, but not the watching setting: a
    # window of foreign origin has its own `sessionStorage`, and inherits nothing
    # from the parent. The subscription catches up with such a window and switches watching on explicitly.
    def on_page(page):
        state = entry.get('watch')
        if state and state.get('live'):
            asyncio.create_task(_page_arm(page, state))

    context.on('page', on_page)
    entry['watch_installed'] = True


async def _page_arm(page, state: dict) -> None:
    """Catches up with a popped-up window: waits for the document and switches watching on in it."""
    try:
        await page.wait_for_load_state('domcontentloaded')
    except Exception:
        pass

    await _page_start(page, {'selector': state.get('selector', 'body'),
                             'attributes': bool(state.get('attributes'))})


async def _page_start(page, options: dict) -> None:
    """Switches watching on one page. Already-open ones did not get the init
    script — it is put on them by the same `evaluate` as the start command."""
    try:
        if page.is_closed():
            return
        await page.evaluate(BROWSER_WATCH_JS)
        await page.evaluate(
            '(opts) => { const w = window.__browserWatch; return w ? w.start(opts) : false; }',
            options)
    except Exception as e:
        logger_info(f'[browser] watcher: the page did not switch on: {e}')


async def _page_stop(page) -> None:
    """Kills watching on one page. If it closed on the way — not our concern."""
    try:
        if not page.is_closed():
            await page.evaluate('() => { const w = window.__browserWatch; if (w) w.stop(); }')
    except Exception as e:
        logger_info(f'[browser] watcher: the page did not switch off: {e}')


def _batch_put(entry: dict, payload) -> None:
    """A batch of changes from the page to the session's records.

    It comes from the binding, that is from the Playwright thread: an exception here
    would drop a call inside the page, not our walk, so the parsing is protected
    whole. The session may already be gone by this moment — the page lives its own
    life and sends the last batch after the watching was killed.
    """
    state = entry.get('watch')
    if not state:
        return

    try:
        data = payload if isinstance(payload, dict) else {}
        rows = data.get('rows') or []
        state['dropped'] += int(data.get('dropped') or 0)

        at = time.strftime('%H:%M:%S')
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            if len(state['rows']) >= state['limit']:
                state['rows'].pop(0)
                state['dropped'] += 1
            state['rows'].append({
                'kind': str(row.get('kind') or '')[:20],
                'selector': str(row.get('selector') or '')[:500],
                'text': str(row.get('text') or '')[:BROWSER_WATCH_TEXT_LIMIT],
                'at': at,
            })
    except Exception as e:
        logger_info(f'[browser] watcher: the batch did not parse: {e}')
