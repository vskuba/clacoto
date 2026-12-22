"""Network capture on a run: what the page talks to the server with.

Search: network capture on a run, what the page talks to the server with, record scenario network requests
Documentation: browser_scenario_net

⚠ **It exists so that a scenario can be replaced with an HTTP request.** A scenario can
click a button, but cannot answer "and where does it post" — and this is exactly what is needed
when a run wants to be retired: a chat page, sending a message, adding to
favorites come down to one request, if you know that request. A run costs tens of
seconds of a live browser and a tab in the common pool; a request — milliseconds. `browser_cookie_header`
will help attach your own login to such a request.

⚠ **The state lives per run, not per page.** A session is reused
(`keep_session`, a person's live window), and a listener left on the page would have
lived to the next run: that one would get foreign records, and the list would grow infinitely.
That is why the run starts the state and removes the listener in its own `finally`.

## ⚠⚠ Both requests AND ANSWERS get written

At first only requests were listened to, and to the parsing's main question — "and what did the server
say to this" — there was no answer: the record had `status: None`. Caught by a
live case: the "Place order" button was pressed, the request left, the form after ten
seconds returned to its initial look, and by the records one could not tell a refusal of
validation from a refusal of protection.

The answer is appended **to the same record**, not laid down as a second: they are parsed in pairs
("this request — this answer"), and stitching them later by address would mean making mistakes
on repeats.
"""

import asyncio

from clacoto_tools.logging_.logging_ import logger_info

from clacoto_tools.browser.scenario.browser_scenario import (BROWSER_SCENARIO_NET_BODY_LIMIT,
                                       BROWSER_SCENARIO_NET_BODY_TYPES,
                                       BROWSER_SCENARIO_NET_HEADERS,
                                       BROWSER_SCENARIO_NET_LIMIT)


def browser_scenario_net_new() -> dict:
    """An empty capture state — the run keeps it for itself.

    Search: empty capture state for the run, create a network capture state, fresh net capture
    """
    return {'rows': [], 'filter': '', 'handler': None, 'answer': None}


def browser_scenario_net_start(page, net: dict, url_filter: str = '') -> str:
    """
    Starts writing the page's requests. Returns a line for the step's trace.

    Search: start writing the page requests, begin network capture, record page requests

    ⚠ **A repeated call is "watch anew", not "watch twice"**: the previous listener
    is removed, the list is zeroed. Otherwise the first watching's records would have got into
    the second capture, and there would be nothing to tell which is which.
    """
    browser_scenario_net_stop(page, net)

    net['rows'] = []
    net['filter'] = str(url_filter or '').lower()

    def catch(request):
        """One record about a request. ⚠ We swallow the error: the listener lives inside
        Playwright, and an exception in it would drop not the step, but the whole run."""
        try:
            if len(net['rows']) >= BROWSER_SCENARIO_NET_LIMIT:
                return
            if net['filter'] and net['filter'] not in request.url.lower():
                return

            net['rows'].append(_row(request))
        except Exception as e:
            logger_info(f'[browser] the request was not recorded: {e}')

    def answer(response):
        """The answer's code and body — into the record of its request.

        ⚠ We look for the record FROM THE END: one address is poked many times (status
        polls, retries), and a search from the start would have appended the answer to the first of them.

        ⚠⚠ The body is read by a SEPARATE TASK: `response.text()` is a coroutine, and the
        listener is synchronous. Without a body `200` answers only "the server heard
        us"; an application's refusal lives inside (`{"error": …}`), and a live
        case was exactly such — button pressed, answer 200, no order.
        """
        try:
            url = str(response.url or '')
            for row in reversed(net['rows']):
                if row.get('url') == url[:1000] and row.get('status') is None:
                    row['status'] = int(response.status or 0)
                    _answer_body(response, row)
                    return
        except Exception as e:
            logger_info(f'[browser] the answer was not recorded: {e}')

    net['handler'] = catch
    net['answer'] = answer
    page.on('request', catch)
    page.on('response', answer)

    return f'watching "{url_filter}"' if url_filter else 'watching everything'


def browser_scenario_net_stop(page, net: dict | None) -> None:
    """Removes the listener if it stood. Silently: the listener is a run's trace, and
    a failure to remove it must not drop the answer that is already collected.

    Search: remove the request listener silently, stop network capture, end request recording

    """
    if not net or not net.get('handler'):
        return

    try:
        page.remove_listener('request', net['handler'])
        if net.get('answer'):
            page.remove_listener('response', net['answer'])
    except Exception as e:
        logger_info(f'[browser] the request listener did not come off: {e}')

    net['handler'] = None
    net['answer'] = None


def browser_scenario_net_dump(net: dict | None, url_filter: str = '') -> list:
    """
    What was recorded — as a list. `url_filter` selects on top of the taken.

    Search: what was recorded as a list filtered, dump captured requests, read the network capture

    On top, and not instead: one can watch wide and parse narrow — so one run
    answers both "what leaves at all" and "but where does this go".
    """
    rows = list((net or {}).get('rows') or [])
    if not url_filter:
        return rows

    needle = str(url_filter).lower()

    return [row for row in rows if needle in str(row.get('url', '')).lower()]


def _answer_body(response, row: dict) -> None:
    """To finish reading the answer's body into the record — by a task, without waiting here.

    ⚠⚠ Only for the types whose body is parsed: JSON and text. Downloading
    pictures and scripts would mean holding megabytes in memory for a journal record
    nobody will read.

    ⚠ The task lives on its own: the listener is synchronous and cannot wait for it. By the moment of
    `net_dump` it has usually finished — a waiting step stands
    between the answer and the taking. Did not make it — the record keeps an empty body, and that is fairer
    than delaying the whole run for the journal's sake.
    """
    try:
        kind = str(response.headers.get('content-type') or '').lower()
    except Exception:
        return

    if not any(one in kind for one in BROWSER_SCENARIO_NET_BODY_TYPES):
        return

    async def read():
        try:
            row['answer'] = (await response.text())[:BROWSER_SCENARIO_NET_BODY_LIMIT]
        except Exception as e:  # noqa: BLE001 — the body is not worth the run
            logger_info(f'[browser] the answer body did not read: {e}')

    try:
        asyncio.get_running_loop().create_task(read())
    except RuntimeError:
        pass


def _row(request) -> dict:
    """A request in a form fit for repeating it by your own means.

    ⚠ **Synchronous properties only.** The `page.on('request')` listener is called
    synchronously, and `await request.all_headers()` is unavailable here — what is left
    is `headers`, `post_data`, `method`, `url`. It suffices: to repeat a request you need
    the address, the method, the body type, and the body itself.

    ⚠ **The headers go by a closed list** (`BROWSER_SCENARIO_NET_HEADERS`): `cookie` and `authorization`
    live in them, that is the session itself. If it left into `extract`,
    someone else's session would be in our database in plain text.
    """
    headers = {}
    try:
        raw = request.headers or {}
        headers = {key: str(raw[key])[:200] for key in BROWSER_SCENARIO_NET_HEADERS
                   if key in raw}
    except Exception:
        pass

    # ⚠ The body can be unavailable (GET, a file upload) — that is not an error but the absence
    # of a body. An empty string is fairer than an exception in the middle of the listener.
    body = ''
    try:
        body = str(request.post_data or '')[:BROWSER_SCENARIO_NET_BODY_LIMIT]
    except Exception:
        body = ''

    kind = ''
    try:
        kind = str(request.resource_type or '')
    except Exception:
        kind = ''

    # ⚠ `status: None` — "there was no answer yet", not "the answer is empty". It is
    # appended by the answers' listener; `None` in a finished record means the request
    # stayed without an answer — cut off, canceled, or gone past the watching's bound.
    return {'method': str(request.method or ''), 'url': str(request.url or '')[:1000],
            'kind': kind, 'headers': headers, 'body': body, 'status': None,
            'answer': ''}
