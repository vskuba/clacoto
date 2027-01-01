"""Browser flow: open a page, click buttons by text, record redirects and network.

Reconnaissance of "where the provider leads and back": a payment provider's hosted page
lives for minutes, and the question is one — through which chain of redirects it returns
us to ourselves and what goes out to the network meanwhile. By hand that is three tabs: DevTools,
the Network tab, and screenshots after every click. Here it is one run: steps
are given right in the command (`--click`, `--wait-url`, `--wait-ms`), and after it
the output directory holds `network.jsonl` (every request with its answer),
`redirects.json` (the chain of main-frame visits) and a frame after each step.

⚠ **Secrets don't get written out.** Every line passes through
`logging_secret_clean` (passwords in JSON pairs and `user:pass@` in addresses), and
`Authorization`/`Cookie`/`Set-Cookie` headers are replaced with a mark through
`http_shot_mask` — otherwise a film of a live provider login leaves for the ticket
as a ready session key.

⚠ **A click goes by visible text, not by selector.** Hosted pages are built by
someone else's scripts, classes promise nothing there; a text regex
(`--click "Cancel"`) also hits a button inside an iframe, which the
selector-based prototype never saw.

Search: click a button in the browser; redirect chain; page network
Documentation: browser_flow
log; where a provider redirects; hosted page; record browser redirects and
requests; a browser scenario with a network log; playwright scenario click a button;
record navigation network log; playwright scenario click redirect network log.
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

from clacoto_tools.logging_.logging_secret import LOGGING_SECRET_MARK, logging_secret_clean
from clacoto_tools.http_.http_shot import HTTP_SHOT_MASK, http_shot_mask
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

# A request body longer than this never reaches the journal: a form with a base64 picture
# makes the film unreadable, and for redirect analysis the first kilobytes matter.
BROWSER_FLOW_BODY_LIMIT = 4000

# The navigation and click timeouts, the "let the page finish" pause after each step, and
# the ceiling for waiting on an address — milliseconds. A hosted page with a JS redirect
# finishes drawing in seconds; less — the flow stalls on a live but slow
# page, more — the recon hangs on a dead one.
BROWSER_FLOW_TIMEOUT_MS = 60000
BROWSER_FLOW_SETTLE_MS = 1500
BROWSER_FLOW_WAIT_TIMEOUT_MS = 30000
BROWSER_FLOW_POLL_MS = 250

# Click tag candidates: link, button, role button, and input buttons.
BROWSER_FLOW_CLICK_TAGS = 'a, button, [role=button], input[type=submit], input[type=button]'

# Headers whose value is the session itself: the journal gets a mark, not the value.
# On top of the shared `HTTP_SHOT_MASK` list — transport names it lacks.
BROWSER_FLOW_MASK_KEYS = HTTP_SHOT_MASK | {'cookie', 'set-cookie',
                                          'proxy-authorization', 'www-authenticate'}

# An empty frame before the first navigation; it doesn't go into the redirect chain.
BROWSER_FLOW_BLANK = ('', 'about:blank')


def browser_flow_steps(specs) -> list:
    """`(flag, value)` pairs from the command line → ordered steps; a bad step is ValueError.

    Search: command line flags into ordered steps, parse flow steps from argv, build the flow step list

    Flags: `click` (a case-insensitive regex on text), `wait_url`
    (a substring of the address), `wait_ms` (a pause). The order is the order of
    the command's arguments, not groups by type: `--click A --wait-url B --click C` goes
    exactly like that, otherwise mixed scenarios can't be expressed at all.
    """
    kinds = {'click': 'click', 'wait_url': 'wait_url', 'wait-url': 'wait_url',
             'wait_ms': 'wait_ms', 'wait-ms': 'wait_ms'}
    steps = []
    for flag, value in specs:
        kind = kinds.get(str(flag).lstrip('-').lower())
        if kind is None:
            raise ValueError(f'unknown step {flag!r}: expected click, wait-url or wait-ms')
        if kind == 'click':
            try:
                re.compile(str(value), re.IGNORECASE)
            except re.error as err:
                raise ValueError(f'--click {value!r}: {err}') from err
        elif kind == 'wait_ms':
            try:
                value = int(str(value))
            except ValueError:
                raise ValueError(f'--wait-ms {value!r}: expected a whole number of milliseconds') from None
            if value < 0:
                raise ValueError(f'--wait-ms {value}: the pause cannot be negative')
        elif not str(value):
            raise ValueError('--wait-url: empty url substring')
        steps.append({'kind': kind, 'value': value})
    return steps


def browser_flow_url_matches(url: str, substring: str) -> bool:
    """Whether an address has ripened: a substring in it (an empty substring means "already").

    Search: has the address ripened by substring, does the url contain the substring, url match check
    """
    return not substring or substring in (url or '')


def browser_flow_clean(data):
    """Everything the flow lets out: marks instead of secrets, `•••` instead of passwords.

    Search: flow output with marks instead of secrets, scrub the flow output, mask secrets in the flow

    Key names (`cookie`, `authorization`, `password`, …) are masked by
    `http_shot_mask`, text — by `logging_secret_clean`: the second copy of the rules
    drifts from the first silently, so both are shared.
    """
    return _clean_text(http_shot_mask(data, keys=BROWSER_FLOW_MASK_KEYS))


def browser_flow_redirect_chain(events: list) -> list:
    """The chain of main-frame visits from the recorded events: `[{url, status, method}]`.

    Search: chain of main frame visits from events, the redirect chain of a flow, url status method chain

    A visit comes from a navigational request (its `status`/`method` answer to the
    address itself) or, if there was no request for the address, from a `framenavigated` event —
    then the status is empty: that is how JS navigation and browser-collapsed
    redirect hops look. A `3xx` with `Location` promises the next visit; when it
    happens the promise is confirmed, otherwise the row stays with an empty status.
    `about:blank` is not a visit but the empty frame before a navigation.
    """
    chain = []
    for e in events:
        ev = e.get('ev')
        if ev == 'request' and e.get('nav'):
            url = e.get('url') or ''
            if url in BROWSER_FLOW_BLANK:
                continue
            if chain and chain[-1].get('pending') and chain[-1]['url'] == url:
                chain[-1] = {'url': url, 'status': e.get('status'), 'method': e.get('method')}
            else:
                chain.append({'url': url, 'status': e.get('status'), 'method': e.get('method')})
            status, location = e.get('status'), e.get('location')
            if location and isinstance(status, int) and 300 <= status < 400:
                nxt = urljoin(url, location)
                if nxt not in BROWSER_FLOW_BLANK and nxt != url:
                    chain.append({'url': nxt, 'status': None, 'method': None, 'pending': True})
        elif ev == 'nav':
            url = e.get('url') or ''
            if url in BROWSER_FLOW_BLANK:
                continue
            if not any(row['url'] == url for row in chain):
                chain.append({'url': url, 'status': None, 'method': None})
    return [{'url': row['url'], 'status': row.get('status'), 'method': row.get('method')}
            for row in chain]


def browser_flow_chain_table(chain: list) -> str:
    """The chain as a compact table — the one people look at while shrugging.

    Search: redirect chain as a compact table, render the redirect chain, chain table for reading
    """
    if not chain:
        return 'main frame went nowhere'
    lines = [f'  {i:>3}  {str(row.get("status") or "?"):<4} {str(row.get("method") or "?"):<6}{row["url"]}'
             for i, row in enumerate(chain, 1)]
    return '\n'.join(lines)


def browser_flow_click_text(page, pattern: str, timeout_ms: int = BROWSER_FLOW_TIMEOUT_MS) -> dict:
    """A click on the first visible element whose text matches the regex (case-insensitive).

    Search: click the first visible element matching text, click by text regex, click an element by its label

    Frames are walked from the outermost inward: on hosted pages the
    "Cancel" button lives in an iframe, and a selector on the main document never sees it.
    A role-based accessible name also covers `input[type=submit]` (its caption is the value).
    """
    rx = re.compile(pattern, re.IGNORECASE)
    errors = []
    for frame in page.frames:
        try:
            (frame.get_by_role('button', name=rx)
                   .or_(frame.get_by_role('link', name=rx))
                   .or_(frame.locator(BROWSER_FLOW_CLICK_TAGS).filter(has_text=rx))
                   .filter(visible=True).first.click(timeout=timeout_ms))
            return {'frame': getattr(frame, 'url', ''), 'matched': pattern}
        except Exception as exc:
            errors.append(str(exc)[:200])
    raise LookupError(f'click "{pattern}": no visible element found'
                      + (f' ({errors[-1]})' if errors else ''))


def browser_flow_wait_url(page, substring: str, timeout_ms: int = BROWSER_FLOW_WAIT_TIMEOUT_MS,
                          poll_ms: int = BROWSER_FLOW_POLL_MS) -> None:
    """Wait for a substring in the tab's address; past the ceiling — TimeoutError.

    Search: wait for a substring in the tab address, wait until the url matches, block for the url
    """
    deadline = time.monotonic() + timeout_ms / 1000
    while not browser_flow_url_matches(page.url, substring):
        if time.monotonic() > deadline:
            raise TimeoutError(f'url still does not contain "{substring}" (now "{page.url}")')
        page.wait_for_timeout(poll_ms)


def browser_flow_run(url: str, steps, out_dir: str, headed: bool = False, *,
                     timeout_ms: int = BROWSER_FLOW_TIMEOUT_MS,
                     settle_ms: int = BROWSER_FLOW_SETTLE_MS,
                     wait_timeout_ms: int = BROWSER_FLOW_WAIT_TIMEOUT_MS) -> dict:
    """Run the flow and collect the breakdown: network, redirect chain, and frames.

    Search: open a page and record redirects; where a provider redirects after
    a cancel; hosted page with a network log; a browser flow from the CLI;
    playwright scenario click a button; record navigation network log;
    playwright scenario click redirect network log, trace page requests and responses with timestamps, log browser network requests with timings during a page test, record request and response times in a browser run, capture network traffic timings while testing a page, capture requests and responses with timestamps in a browser run

    Steps are `(flag, value)` pairs or ready-made dicts from `browser_flow_steps`;
    they go in order. After the navigation and after each step — an `NN-*.png` frame
    (`00-open.png` is the page's first state); a step that stalled is
    not a stop: the rest still run, and the error goes into the report.

    Args:
        url: the starting address.
        steps: command-line steps (see `browser_flow_steps`).
        out_dir: the breakdown directory; created, holds `network.jsonl`/`redirects.json`/frames.
        headed: False — headless; True — a window on screen.
        timeout_ms: the ceiling for the navigation and each click.
        settle_ms: the "finish thinking" pause after the navigation and each step.
        wait_timeout_ms: the `--wait-url` ceiling.

    Returns:
        dict: `{final, chain, ok, errors, files}` — the final address, the chain of
        visits, whether steps failed, the error texts, the files written.
    """
    from playwright.sync_api import sync_playwright

    steps = browser_flow_steps(steps) if steps and not isinstance(steps[0], dict) else list(steps or [])
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    state = {'rows': [], 'by_req': {}}
    errors = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not headed)
        page = browser.new_context().new_page()
        _attach(page, state)
        try:
            page.goto(url, wait_until='domcontentloaded', timeout=timeout_ms)
        except Exception as exc:
            errors.append(f'goto: {str(exc)[:300]}')
        page.wait_for_timeout(settle_ms)
        _shot(page, out / '00-open.png')

        for index, step in enumerate(steps, 1):
            entry = {'ev': 'step', 'step': index, 'kind': step['kind'],
                     'value': browser_flow_clean(step['value']) if step['kind'] != 'wait_ms' else step['value'],
                     'ts': _now_ms()}
            try:
                if step['kind'] == 'click':
                    entry.update(browser_flow_click_text(page, step['value'], timeout_ms))
                elif step['kind'] == 'wait_url':
                    browser_flow_wait_url(page, step['value'], wait_timeout_ms)
                else:
                    page.wait_for_timeout(step['value'])
                entry['ok'] = True
            except Exception as exc:
                entry['ok'] = False
                errors.append(f'step {index} {step["kind"]} {step["value"]!r}: {str(exc)[:300]}')
            entry['url'] = browser_flow_clean(page.url)
            state['rows'].append(entry)
            _shot(page, out / f'{index:02d}-{step["kind"]}.png')

        final = browser_flow_clean(page.url)
        browser.close()

    chain = browser_flow_redirect_chain(state['rows'])
    rows = [browser_flow_clean(row) for row in state['rows']]
    files = [str(out / 'network.jsonl'), str(out / 'redirects.json')]
    with open(out / 'network.jsonl', 'w', encoding='utf-8') as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + '\n')
    with open(out / 'redirects.json', 'w', encoding='utf-8') as fh:
        json.dump({'start': browser_flow_clean(url), 'final': final, 'chain': chain},
                  fh, ensure_ascii=False, indent=1)
    files += sorted(str(p) for p in out.glob('*.png'))
    return {'final': final, 'chain': chain, 'ok': not errors, 'errors': errors, 'files': files}


# ————— implementation details —————

class _StepAction(argparse.Action):
    """Collects steps into one list in argument order, not grouped by type."""

    def __call__(self, parser, namespace, value, option_string=None):
        getattr(namespace, self.dest).append((option_string.lstrip('-'), str(value)))


def _now_ms() -> int:
    return int(time.time() * 1000)


def _clean_text(data):
    """Run the tree's strings recursively through `logging_secret_clean`."""
    if isinstance(data, str):
        return logging_secret_clean(data)
    if isinstance(data, list):
        return [_clean_text(item) for item in data]
    if isinstance(data, dict):
        return {key: _clean_text(value) for key, value in data.items()}
    return data


def _attach(page, state: dict) -> None:
    """Seat listeners on the page; the state belongs to the run, not the page."""

    def on_request(request):
        try:
            post = request.post_data or ''
        except Exception:
            post = ''
        try:
            headers = request.headers
        except Exception:
            headers = {}
        try:
            nav = bool(request.is_navigation_request() and request.frame == page.main_frame)
        except Exception:
            nav = False
        row = {'ev': 'request', 'ts': _now_ms(), 'method': request.method,
               'url': browser_flow_clean(request.url),
               'type': request.resource_type,
               'nav': nav,
               'referer': headers.get('referer', ''),
               'post': browser_flow_clean(post)[:BROWSER_FLOW_BODY_LIMIT],
               'status': None, 'location': None}
        state['rows'].append(row)
        state['by_req'][id(request)] = row

    def on_response(response):
        try:
            headers = response.headers
        except Exception:
            headers = {}
        row = state['by_req'].get(id(response.request))
        if row is None:  # an answer without a request: a scrap that gets shown anyway
            row = {'ev': 'request', 'ts': _now_ms(), 'method': response.request.method,
                   'url': browser_flow_clean(response.request.url), 'type': '', 'nav': False,
                   'referer': '', 'post': '', 'status': None, 'location': None}
            state['rows'].append(row)
        row['status'] = response.status
        row['ts_resp'] = _now_ms()
        row['location'] = browser_flow_clean(headers.get('location') or '') or None
        row['content_type'] = headers.get('content-type', '')
        if headers.get('set-cookie'):
            row['set_cookie'] = LOGGING_SECRET_MARK

    def on_nav(frame):
        try:
            if frame != page.main_frame:
                return
            url = browser_flow_clean(frame.url)
        except Exception:
            return
        state['rows'].append({'ev': 'nav', 'ts': _now_ms(), 'url': url})

    page.on('request', on_request)
    page.on('response', on_response)
    page.on('framenavigated', on_nav)


def _shot(page, path) -> None:
    """A full-page frame; a torn frame has no right to drop the flow."""
    try:
        page.screenshot(path=str(path), full_page=True)
    except Exception:
        pass


def _cli(argv=None):
    ap = ToolArgumentParser(description='Open a page, click through steps, record redirects and network.')
    ap.add_argument('url', help='starting address')
    ap.add_argument('-o', '--out', required=True, metavar='DIR',
                    help='breakdown directory: network.jsonl, redirects.json, frames')
    steps = []
    ap.add_argument('--click', dest='flow_steps', action=_StepAction, default=steps, metavar='REGEX',
                    help='click the first visible element with such text, case-insensitive; repeatable')
    ap.add_argument('--wait-url', dest='flow_steps', action=_StepAction, default=steps, metavar='SUBSTRING',
                    help='wait for a substring in the address; repeatable')
    ap.add_argument('--wait-ms', dest='flow_steps', action=_StepAction, default=steps, metavar='N',
                    help='a pause in milliseconds; repeatable')
    ap.add_argument('--headed', action='store_true', help='show the browser window')
    ap.add_argument('--timeout', type=int, default=BROWSER_FLOW_TIMEOUT_MS, metavar='MS',
                    help='ceiling for the navigation and a click')
    ap.add_argument('--settle', type=int, default=BROWSER_FLOW_SETTLE_MS, metavar='MS',
                    help='the "finish thinking" pause after the navigation and each step')
    a = ap.parse_args(argv)
    try:
        report = browser_flow_run(a.url, a.flow_steps, a.out, a.headed,
                                  timeout_ms=a.timeout, settle_ms=a.settle)
    except ValueError as err:
        sys.exit(f'browser_flow: {err}')
    print(browser_flow_chain_table(report['chain']))
    print(f'result: {report["final"]}')
    for path in report['files']:
        print(path)
    for err in report['errors']:
        print(f'browser_flow: {err}', file=sys.stderr)
    sys.exit(0 if report['ok'] else 1)


if __name__ == '__main__':
    _cli()
