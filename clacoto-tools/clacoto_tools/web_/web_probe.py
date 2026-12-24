"""
A JSON probe into a page: geometry and state — in numbers, without a shot and without CDP.

Search: json probe into a page for geometry and state, numbers from the dom without a shot, click effect measured in the browser
Documentation: web_probe

`web_shot` answers "how does it look", `web_unit` — "how does an inline script live in DOM
stubs", and between them sits a hole: to check where the page actually placed its elements
(after its own scripts, with its own fonts and layout), without raising a CDP session and
without marking the frame pixel by pixel. The answer is `--dump-dom`: Chrome gives back the
serialized DOM after the virtual time, and the probe splices itself into the page with a
script that writes the `JSON.stringify` result into a hidden `<pre id="__probe__">`. The
function lifts the node out of the dump and returns a Python object.

The rakes that keep this from being a one-liner:
* the JSON from the dump — always after `html.unescape`: Chrome's serialization turns
  quotes and ampersands into entities, `json.loads` on the raw text falls;
* the probe runs at the end of `<body>`, that is, after all the page's scripts — the seed
  (`seed_js`) goes the other way, right after `<head>`: the page reads localStorage at the
  start, and a late-seeded value it will not see anymore (a late seed is patched by a
  rerender call from the probe, something like `DIA_RENDER`);
* what is measured is the moment of the probe's execution (t=0 of the layout), not the
  moment of the dump: an animated transform does not land in the values — for it the
  budget is no help;
* the probe's body runs inside an `async function` and awaits its result through `await` —
  the probe itself can `await` too (the page's timers compress under virtual time,
  `await new Promise(r => setTimeout(r, 50))` lives to the dump);
* SVG `className` is a string only through `getAttribute('class')` — in a probe, svg
  selectors are a trap for a JS hand.

`web_probe_rects` is the probe's most frequent shape: a list of CSS selectors → their
getBoundingClientRect. The coordinates are viewport-relative, elements that did not reach
past the fold are still visible as numbers (y beyond the viewport height is not an error
but a fact).
"""
import argparse
import html
import json
import re
import subprocess

from clacoto_tools.web_.web_headless import web_headless_run
from clacoto_tools.web_.web_shot import (WEB_SHOT_ERR_TAIL, WEB_SHOT_SIZE, WEB_SHOT_TIMEOUT,
                           web_shot_browser, _served_page, web_shot_argv)

# The virtual-time budget for the dump, ms: more than the shot's 1200 — "after the
# animations" is not enough for a probe, it needs loaded fonts (line metrics!) and the
# page's scripts to the end.
WEB_PROBE_BUDGET = 2000

# The probe's receiving node in the serialized DOM.
WEB_PROBE_NODE = '__probe__'

_PROBE_RE = re.compile(r'<pre[^>]*id="%s"[^>]*>(.*?)</pre>' % WEB_PROBE_NODE,
                       re.S)


def web_probe(src, probe_js, seed_js='', size=WEB_SHOT_SIZE,
              budget=WEB_PROBE_BUDGET, chrome='') -> object:
    """
    Execute JS on a page and return the result as a Python object.

    Search: run js in the page as a python object, measure the page state without screenshots, dom values via probe

    Args:
        src: a path to a local HTML (served from its own directory, as in `web_shot` —
            the root links live). ⚠ A network address does not suit a probe: there is
            nothing to substitute someone else's page with — see Raises.
        probe_js: the body of the probe function; it must `return` something (the value
            is what comes back). Runs after all the page's scripts; inside an async
            function — the body can `await`.
        seed_js: JS right after <head>, before the page's scripts — seeding localStorage
            and other state the page reads at the start.
        size: (width, height) of the viewport.
        budget: the virtual-time-budget in ms (fonts, scripts; see the module).
        chrome: the path to the browser binary; empty — the `web_shot` search.

    Returns:
        the probe's parsed JSON (usually a dict).

    Raises:
        FileNotFoundError: the local file was not found or there is no browser in PATH.
        RuntimeError: Chrome failed, the probe left no node (the page did not reach the
            script) or the probe itself fell — the error text is inside.
    """
    browser = chrome or web_shot_browser()
    if src.startswith(('http://', 'https://')):
        # The probe is inserted into the file's COPY (`_served_page`), and there is nothing
        # to substitute someone else's page under an address with: `--dump-dom` gives it
        # back as is, the probe's node is never in it. It used to arrive as "the page did
        # not write the probe" — that is, as a page defect that does not exist.
        raise ValueError(
            f'a probe is not placed at an address ({src}): a page on the network '
            'cannot be substituted. For a live address — `web_drive_eval` (CDP, the same '
            'JS and `--shot`); for a panel page behind a login — `uvicorn_mirror`')
    with _served_page(src, _probe_script(probe_js), seed_js) as url:
        dom = _dump_dom(browser, url, size, budget)
    match = _PROBE_RE.search(dom)
    if not match:
        raise RuntimeError('the page did not write the probe: the script did not reach '
                           'the end of <body> (it falls on its own or the page falls)')
    payload = json.loads(html.unescape(match.group(1)))
    if isinstance(payload, dict) and '__probe_error__' in payload:
        raise RuntimeError(f'the probe fell: {payload["__probe_error__"]}')
    return payload


def web_probe_rects(src, selectors, **kw) -> dict:
    """A list of CSS selectors → their getBoundingClientRect (or null).

    Search: rects of css selectors from the page, bounding boxes of elements, where and how big are these elements

    The named arguments of `web_probe`. A selector the page did not find — null, not an
    exception: a missing element is also an answer about it.
    """
    js = ('var out = {}; var S = %s; S.forEach(function (s) {'
          'var e = document.querySelector(s);'
          'if (!e) { out[s] = null; return; }'
          'var r = e.getBoundingClientRect();'
          'out[s] = {x: +r.x.toFixed(1), y: +r.y.toFixed(1),'
          ' width: +r.width.toFixed(1), height: +r.height.toFixed(1)}; });'
          'return out;') % json.dumps(list(selectors), ensure_ascii=False)
    return web_probe(src, js, **kw)


def _probe_script(probe_js) -> str:
    """The probe's wrapper: an async-IIFE — the body can `await` (the virtual time spins
    the page's timers, microtasks live to the dump), try/catch, the result — into a hidden
    <pre> of the document."""
    return ("(async function () { var out;"
            "try { out = JSON.stringify(await (async function () { %s })()); }"
            "catch (e) { out = JSON.stringify({__probe_error__: String(e)}); }"
            "var pre = document.createElement('pre');"
            "pre.id = '%s'; pre.style.display = 'none';"
            "pre.textContent = out;"
            "document.documentElement.appendChild(pre); })();" % (
                probe_js, WEB_PROBE_NODE))


def _dump_dom(browser, url, size, budget) -> str:
    """One Chrome --dump-dom launch; the stdout — the serialized DOM."""
    args = web_shot_argv(browser, size)
    if budget:
        args.append(f'--virtual-time-budget={int(budget)}')
    args += ['--dump-dom', url]
    try:
        # ⚠ the encoding is set explicitly: `text=True` decodes by the process locale, and
        # the probe's values (card texts, captions) would depend on the machine.
        # ⚠⚠ The "Ð½ÐµÑ‚" mess in the answer is NOT cured by this: Chrome itself makes it on
        # a page without a `<meta charset>` — the DOM breaks, not the decoding.
        done = web_headless_run(args, text=True, encoding='utf-8',
                                errors='replace', timeout=WEB_SHOT_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'Chrome did not finish within {WEB_SHOT_TIMEOUT:g} s: '
                           f'{url}')
    if done.returncode != 0:
        raise RuntimeError(f'Chrome exited with code {done.returncode}: '
                           f'{done.stderr.strip()[-WEB_SHOT_ERR_TAIL:]}')
    return done.stdout


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='A JSON probe into headless Chrome: a page JS → JSON '
                    '(the body of a function; --rect instead of the body to measure selectors).')
    ap.add_argument('src', help='a URL or a path to HTML')
    ap.add_argument('--probe-js', default='',
                    help='the probe function\'s body (with a return), runs after '
                         'the page\'s scripts')
    ap.add_argument('--rect', action='append', default=[],
                    metavar='CSS', help='a selector for getBoundingClientRect, '
                                        'repeatable; without --probe-js')
    ap.add_argument('--seed-js', default='',
                    help='JS right after <head> (seeding localStorage)')
    ap.add_argument('--size', default='1080,2400', help='the viewport width,height')
    ap.add_argument('--budget', type=int, default=WEB_PROBE_BUDGET,
                    help='the virtual-time-budget in ms')
    ap.add_argument('--chrome', default='', help='the path to the browser binary')
    ns = ap.parse_args()
    try:
        w, h = (int(v) for v in ns.size.split(',', 1))
        if not ns.probe_js and not ns.rect:
            raise SystemExit('need --probe-js or at least one --rect')
        if ns.rect:
            res = web_probe_rects(ns.src, ns.rect, seed_js=ns.seed_js,
                                  size=(w, h), budget=ns.budget,
                                  chrome=ns.chrome)
        else:
            res = web_probe(ns.src, ns.probe_js, seed_js=ns.seed_js,
                            size=(w, h), budget=ns.budget, chrome=ns.chrome)
        print(json.dumps(res, ensure_ascii=False))
    except (RuntimeError, FileNotFoundError, ValueError) as err:
        raise SystemExit(f'error: {err}')
