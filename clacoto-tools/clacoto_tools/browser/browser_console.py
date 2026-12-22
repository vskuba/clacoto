"""The page's own journal: its console, its exceptions, its failed requests.

Search: page console exceptions and failed requests, journal the page console, capture console and errors
Documentation: browser_page

It answers the question a step trace cannot. A step failed on
"element not found" — that's true, but not the reason: the element is missing because the
page's own JavaScript did not fire. The trace shows the consequence, the
console shows the cause: an `Uncaught TypeError`, a 403 from the site's own API, a module
that never loaded. Without this journal fixing a scenario degenerates into selector brute force.

We write three different streams, and they must not be confused:

  * `console` — what the page printed itself (`console.log`, `warn`, `error`);
  * `pageerror` — an exception nobody caught. The most valuable: after it
    the page is usually half-drawn, and any step on it will fail;
  * `requestfailed` — a request that never happened. Separate from a status code: a 500 the
    page received and digested somehow, while a cut-off request it never received
    at all, and often that is exactly why the list is empty.

⚠ **Listeners are removed by whoever installed them.** Sessions get reused — a person's live
window, the next run — and a left-behind listener would accumulate records for
the page's whole life, handing them to someone who knows nothing about them.
"""

import time

from clacoto_tools.logging_.logging_ import logger_info

from clacoto_tools.browser.browser_pool import browser_pool_pages

# How many records we hold. A chatty page prints to the console every frame
# of an animation; the cap keeps a session's journal, one living for weeks, from eating the container's
# memory. The earliest records matter more than the latest (a failure's cause is usually at the start), but
# it's them we have to drop: otherwise new ones would never fit at all.
BROWSER_CONSOLE_LIMIT = 300

# How many characters of a message we take. A page prints whole objects to the console, and
# one `console.log(response)` can run to tens of kilobytes.
BROWSER_CONSOLE_TEXT_LIMIT = 1000

# Which console message types we deem worth the journal. `debug` and `trace`
# are dropped: they print in a loop and crowd out everything else.
BROWSER_CONSOLE_TYPES = ('log', 'info', 'warning', 'error', 'assert')


def browser_console_start(page, text_filter: str = '',
                          limit: int = BROWSER_CONSOLE_LIMIT) -> dict:
    """
    Starts journaling one page. Returns the state — that's what to store.

    Search: start journaling one page console, begin console capture for a page, turn on page console recording

    The state goes outward rather than into a module dict on purpose: a journal is needed
    **for a scenario run** (its own record, dies with the run) and **for a session** (lives
    while a person watches the window). One shared registry would make these two share the same
    records, and a run would carry off the window's journal.
    """
    state = {'rows': [], 'filter': str(text_filter or '').lower(),
             'limit': int(limit), 'handlers': [], 'started_at': time.time(),
             'dropped': 0}

    _watch(page, state)

    return state


def browser_console_session_start(entry: dict, text_filter: str = '',
                                  limit: int = BROWSER_CONSOLE_LIMIT) -> dict:
    """
    The same, but for the whole session: all its pages and ones that pop up later.

    Search: journal the whole session console, record console across all pages, session wide console capture

    A session has more than one page — the site opens child windows — and the error
    happens in exactly the one that popped up: a login form, a payment window, a chat in
    its own window. A journal of only the first page knows nothing about them.

    The state goes into the session record (`entry['console']`), because it must
    die together with the session: a second registry would have to be cleaned by hand.
    """
    browser_console_session_stop(entry)

    state = {'rows': [], 'filter': str(text_filter or '').lower(),
             'limit': int(limit), 'handlers': [], 'started_at': time.time(),
             'dropped': 0}

    for page in browser_pool_pages(entry):
        _watch(page, state)

    # A popped-up window is caught up with a subscription: there's nowhere to install listeners
    # in advance, and `add_init_script` won't help here — the journal is collected by Playwright from
    # outside the page, not by a script inside it.
    def on_page(page):
        _watch(page, state)

    context = entry['context']
    context.on('page', on_page)
    state['handlers'].append((context, 'page', on_page))

    entry['console'] = state
    logger_info(f"[browser] console journal on: {entry['session_id']}")

    return state


def browser_console_session_stop(entry: dict) -> list:
    """Kills the session journal and returns what accumulated. Never started — an empty list.

    Search: stop the session journal and return it, end session console recording, collect session console
    """
    state = entry.pop('console', None)
    if state is None:
        return []

    browser_console_stop(state)

    return state['rows']


def browser_console_stop(state: dict | None) -> None:
    """Removes all the state's listeners. Records stay — nobody has taken them yet.

    Search: remove console listeners keeping records, stop console capture, detach console listeners
    """
    if not state:
        return

    for target, event, handler in state.get('handlers') or []:
        try:
            target.remove_listener(event, handler)
        except Exception as e:
            logger_info(f'[browser] console journal: listener did not detach: {e}')

    state['handlers'] = []


def browser_console_rows(state: dict | None, text_filter: str = '',
                         kinds: str = '') -> list:
    """
    The accumulated records. `text_filter` and `kinds` — a pick over the taken batch.

    Search: accumulated console records filtered, read console rows by kind and text, the collected console batch

    The pick is exactly over the batch: write wide, read narrow — one run then
    answers both "what did the page print at all" and "were there errors?". The kinds list
    arrives as a comma-separated string (`error,pageerror`) because it travels
    as a scenario-step field, where everything is a string.
    """
    rows = list((state or {}).get('rows') or [])

    needle = str(text_filter or '').lower()
    if needle:
        rows = [row for row in rows if needle in str(row.get('text', '')).lower()]

    wanted = {item.strip() for item in str(kinds or '').split(',') if item.strip()}
    if wanted:
        rows = [row for row in rows if row.get('kind') in wanted]

    return rows


def browser_console_info(state: dict | None) -> dict:
    """A summary for the session list: is it recording, how many rows, how many lost.

    Search: console summary for the session list, is it recording and how many rows, console capture status
    """
    if not state:
        return {'live': False, 'rows': 0, 'dropped': 0, 'uptime_sec': 0}

    return {
        'live': bool(state.get('handlers')),
        'rows': len(state.get('rows') or []),
        'dropped': int(state.get('dropped') or 0),
        'uptime_sec': round(time.time() - float(state.get('started_at') or time.time())),
        'errors': len([row for row in state.get('rows') or []
                       if row.get('kind') in ('error', 'pageerror', 'requestfailed')]),
    }


def _watch(page, state: dict) -> None:
    """Installs three listeners on the page and remembers them for removal."""
    def on_console(message):
        try:
            if message.type not in BROWSER_CONSOLE_TYPES:
                return
            _row_add(state, message.type, message.text, _location(message))
        except Exception as e:
            # ⚠ An exception here would drop not the journal but the Playwright call the
            # listener works inside: the page would take a failure from the fact
            # that we couldn't record its own message.
            logger_info(f'[browser] console message did not record: {e}')

    def on_pageerror(error):
        try:
            _row_add(state, 'pageerror', str(error), '')
        except Exception as e:
            logger_info(f'[browser] page exception did not record: {e}')

    def on_requestfailed(request):
        try:
            reason = ''
            failure = request.failure
            if failure:
                reason = str(failure)
            _row_add(state, 'requestfailed', f'{request.method} {reason}'.strip(),
                     str(request.url or ''))
        except Exception as e:
            logger_info(f'[browser] failed request did not record: {e}')

    for event, handler in (('console', on_console), ('pageerror', on_pageerror),
                           ('requestfailed', on_requestfailed)):
        page.on(event, handler)
        state['handlers'].append((page, event, handler))


def _row_add(state: dict, kind: str, text: str, where: str) -> None:
    """One journal record. Overflow is not an error but the loss of the oldest row."""
    text = str(text or '')[:BROWSER_CONSOLE_TEXT_LIMIT]
    if state['filter'] and state['filter'] not in text.lower():
        return

    rows = state['rows']
    if len(rows) >= state['limit']:
        rows.pop(0)
        state['dropped'] += 1

    rows.append({'kind': kind, 'text': text, 'where': str(where or '')[:500],
                 'at': time.strftime('%H:%M:%S')})


def _location(message) -> str:
    """The console message's `file:line`. None — an empty string, and that is normal: a
    message from an init script has no place in a file."""
    try:
        location = message.location or {}
        url = str(location.get('url') or '')
        line = location.get('lineNumber')

        return f'{url}:{line}' if url and line is not None else url
    except Exception:
        return ''
