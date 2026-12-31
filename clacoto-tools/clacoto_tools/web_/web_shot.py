"""
A web page into PNG: a headless Chrome render with directory serving and state shooting.

Search: web page to png with headless chrome, screenshot a page or a served directory, render the page for the frame check
Documentation: web_shot

Why a wrapper when `google-chrome --screenshot` exists: three rakes eat the manual launch
whole. The first — the page's relative and root (`/public/...`) links: they do not live on
`file://` (a Cordova page's assets go from the WebView root), so the directory must be
served over HTTP — `web_shot_serve` raises an `http.server` in a background thread with an
ephemeral port and puts it out itself; a manual `python -m http.server &` from a script is
a lottery with orphaned processes on a port. The second — CSS transitions: a shot without
`--virtual-time-budget` catches the middle of an animation, and a semitransparent layer at
that moment (a sheet at 90 out of 100%) breaks every pixel-threshold measurement nearby.
The third — state: a popup or a modal cannot be opened by a tap from the command line, so
`inject_js` stirs a script into the page's copy — in a directory of symlinks, so that the
same root links keep pointing at the real assets.

A fourth showed up on the server: **under root Chrome refuses to start without
`--no-sandbox`, and refuses in silence.** Exit code 0, `--dump-dom` gives an empty stdout,
`--screenshot` writes no file, and the reason — one line in a stderr nobody reads. In the
application's container the process always runs as root, so the flag is set by
`web_shot_argv` via `geteuid`, not by a setting: under a regular user it is not needed and
would strip protection for nothing.

A fifth belongs to the test sandbox (`tests_/tests_sandbox.py`): inside bubblewrap the
setuid helper is not root-owned and no nested user namespace answers, so Chrome dies on
`setuid_sandbox_host.cc` with code -6 even under a plain user. `web_shot_argv` reads the
`CLACOTO_TESTS_SANDBOX` marker (the name comes from the env registry): the bwrap value
turns the flag on, anything outside the sandbox keeps the decision of the fourth rake.

`--hide-scrollbars` is always on: without it Chrome draws the scrollbar over the layout's
last column, and the viewport width stops equaling the shot's width (checked: a 15 px
layout shift when measuring "1080").
"""
import argparse
import contextlib
import glob
import http.server
import os
import re
import shutil
import socketserver
import subprocess
import tempfile
import threading
import urllib.parse

from clacoto_tools.config_.config_env import (TESTS_SANDBOX_MARKER_BWRAP,
                                        TESTS_SANDBOX_MARKER_ENV)
from clacoto_tools.web_.web_headless import web_headless_run

# The ceiling of one render, seconds: a page with images loads for seconds, and a hung
# Chrome (nobody to close it, headless) would otherwise hang the caller.
WEB_SHOT_TIMEOUT = 90.0

# The default resolution — a phone's mobile frame; for a desktop page pass your own `size`.
WEB_SHOT_SIZE = (1080, 2400)

# The tail of Chrome's stderr in the error text: its exit codes are uninformative, and the
# real reasons (sandbox, out of memory) are only visible in the journal.
WEB_SHOT_ERR_TAIL = 400

# The head's common flags: the same for a shot, a probe and a live run — the head is one,
# and they have no reason to diverge. `--force-device-scale-factor=1` is mandatory:
# without it the frame drives off into the machine's DPI, and pixel measurements lie from
# machine to machine.
# ⚠⚠ `--disable-dev-shm-usage` is mandatory in a container, and its trouble is quiet.
# Chrome keeps render frames in shared memory, and Docker gives `/dev/shm` a mere
# **64 MB**. A heavy page has too little, and it falls not on opening but on the SHOT:
# `Page.captureScreenshot: Unable to capture screenshot`. It reads as a browser failure,
# though the matter is the volume's size — caught in production, where the same page shot
# fine on a developer's machine.
#
# The flag moves the render into temporary files: a little slower, but independent of
# whichever `shm_size` someone remembered to write into the compose.
WEB_SHOT_FLAGS = ('--headless=new', '--disable-gpu', '--hide-scrollbars',
                  '--no-first-run', '--no-default-browser-check',
                  '--disable-dev-shm-usage',
                  '--force-device-scale-factor=1')


def web_shot_argv(browser: str, size=None) -> list:
    """
    The headless Chrome launch command without an address: common flags, window, sandbox.

    Search: chrome headless command for a screenshot, common flags window sandbox line, assemble the chrome call

    Args:
        browser: the path to the binary (`web_shot_browser` if not set by the caller).
        size: (width, height) of the window; None — the window flag is not set.

    Returns:
        list: argv up to the page's URL — append your own flags and the URL.
    """
    args = [browser, *WEB_SHOT_FLAGS]
    # Root (the container without user namespaces) and a sandboxed test run (bwrap, where the
    # setuid helper cannot be configured) both need the flag; outside them Chrome's own
    # sandbox stays on.
    if os.geteuid() == 0 or os.environ.get(TESTS_SANDBOX_MARKER_ENV) == TESTS_SANDBOX_MARKER_BWRAP:
        args.append('--no-sandbox')
    if size:
        args.append(f'--window-size={int(size[0])},{int(size[1])}')
    return args


def web_shot_capture(src, out, size=WEB_SHOT_SIZE, virtual_time_ms=1200,
                     inject_js='', chrome='', crop=None) -> dict:
    """
    Render a page into PNG with headless Chrome; return the path and the frame.

    Search: screenshot a page into png, headless chrome render with size, take the picture of the page,
    take a screenshot of a local html page or file, screenshot at a given viewport size and width

    Args:
        src: an http(s) URL or a path to a local HTML file. A local file is served
            from its own directory by a temporary server — relative and root
            (`/public/...`) links work as in the application's WebView.
        out: where to put the PNG.
        size: (width, height) of the viewport — the shot is exactly this size
            (the scale-factor is pinned at 1, pixel for pixel).
        virtual_time_ms: Chrome's virtual-time budget: transition/animation are
            counted up to this mark, the frame is taken "after". 0 — shoot at once
            (catches the middle of an animation).
        inject_js: JS stirred before the page copy's `</body>` — open a popup, set a
            state class, stop a timer. The original on disk is not edited. ⚠⚠ **Local
            file only**: there is nothing to make a copy from when someone else's server
            serves the page — with a URL this is a `ValueError`, not a silent skip
            (see Raises).
        chrome: the path to the browser binary; empty — a search by common names
            (google-chrome, chromium, ...).
        crop: (x0, y0, x1, y1) — the frame's field after the render. For sheets taller
            than the viewport: shoot long (`--size 1080,<scrollHeight>`) and cut;
            scrolling through inject-js is impossible — vertical scroll in headless
            does not make it to the frame, the shot comes out empty.

    Returns:
        {'file', 'url', 'width', 'height'} — width/height of the PNG actually written
        (Chrome may give a frame one pixel larger with unrounded window-size values).

    Raises:
        FileNotFoundError: the local file was not found, there is no browser in PATH,
            or Chrome did not write the file.
        ValueError: `inject_js` together with a URL — nowhere to stir into.
        RuntimeError: Chrome finished with an error or did not fit into the timeout.
    """
    browser = chrome or web_shot_browser()
    is_url = src.startswith(('http://', 'https://'))
    if not is_url and not os.path.isfile(src):
        raise FileNotFoundError(f'the page was not found: {src}')

    # ⚠⚠ A refusal, not a silent skip. The stirring lives in `_served_page`, that is, only
    # on the local-file branch; with a URL the argument used to simply not arrive — the
    # frame came out "as is", and it looked like "the state did not set".
    # Half an hour of searching in the wrong place went to it: they shot a panel tab with
    # a toggle injection, got the first tab, and looked for the bug in the page.
    if is_url and inject_js:
        raise ValueError(
            'inject_js works only with a local HTML: there is nothing to make a copy '
            'of a page from someone else\'s server out of. A page\'s state under an '
            'address is set by a run (`web_drive`, the `shot` argument), not by a frame.')

    if is_url:
        _render(browser, src, out, size, virtual_time_ms)
    else:
        with _served_page(src, inject_js) as url:
            _render(browser, url, out, size, virtual_time_ms)

    from PIL import Image
    if crop:
        # PNG is lossless, and re-saving into the same path breeds no artifacts
        with Image.open(out) as img:
            img.crop(tuple(int(v) for v in crop)).save(out)
    with Image.open(out) as img:
        w, h = img.size
    return {'file': out, 'url': src, 'width': w, 'height': h}


@contextlib.contextmanager
def web_shot_serve(directory, port=0):
    """
    Serve a directory over HTTP for the block's duration; return the base URL as a string.

    Search: serve a directory for the screenshot block, temporary http server for chrome, base url of the served folder

    Port 0 — ephemeral (the kernel hands out a free one; competitors do not fight over one
    port), the server — a daemon thread, `shutdown`+`server_close` on leaving the block.
    The request logs are muted: they are noise in the project's journal.

    Args:
        directory: what to serve.
        port: a fixed port or 0 — a free one.

    Yields:
        str: "http://127.0.0.1:port" without a trailing slash.
    """
    class _Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    handler = lambda *a, **kw: _Quiet(*a, directory=str(directory), **kw)  # noqa: E731
    with socketserver.ThreadingTCPServer(('127.0.0.1', port), handler) as srv:
        srv.daemon_threads = True
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{srv.server_address[1]}'
        finally:
            srv.shutdown()


def web_shot_browser() -> str:
    """
    The path to the headless-Chrome binary: what renders a page in this system.

    Search: path to the headless chrome binary, which chrome renders on this machine, find the browser for screenshots

    Searches PATH by common names, then — the playwright cache: in the application's
    container the browser is installed with `playwright install chromium-headless-shell`,
    and it never lands in PATH — it sits in `~/.cache/ms-playwright/` under a version name.

    ⚠⚠ The search's second half is not convenience but working on a server: without it
    everything that prints and shoots (`web_shot`, `web_drive`, `web_probe`,
    `pdf_print_html`) answers "no browser" on an install with a playwright browser while
    the browser IS installed. They had each stepped on these rakes separately: `web_`
    learned to look into the cache, `pdf_chrome` did not, and PDF printing from the
    application was unreachable. That is why the search is one and lives here.

    Raises:
        FileNotFoundError: no browser either in PATH or in the playwright cache.
    """
    for name in ('google-chrome', 'google-chrome-stable', 'chromium',
                 'chromium-browser', 'microsoft-edge'):
        found = shutil.which(name)
        if found:
            return found
    found = _find_playwright_browser()
    if found:
        return found
    raise FileNotFoundError('Chrome/Chromium not found in PATH '
                            '(google-chrome, chromium, microsoft-edge) '
                            'or in the playwright cache')


@contextlib.contextmanager
def _served_page(path, inject_js='', head_js=''):
    """A local page's URL: the directory is served; with inject_js/head_js — a variant
    under the same name in a directory of symlinks (the assets keep resolving). head_js
    is a script right after <head>; it will run before the page's scripts."""
    path = os.path.realpath(path)
    base, name = os.path.split(path)
    if not inject_js and not head_js:
        with web_shot_serve(base) as root:
            yield f'{root}/{urllib.parse.quote(name)}'
        return
    tmp = tempfile.mkdtemp(prefix='web_shot_')
    try:
        for entry in os.listdir(base):
            if entry != name:
                os.symlink(os.path.join(base, entry), os.path.join(tmp, entry))
        _write_variant(path, os.path.join(tmp, name), inject_js, head_js)
        with web_shot_serve(tmp) as root:
            yield f'{root}/{urllib.parse.quote(name)}'
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _render(browser, url, out, size, virtual_time_ms):
    """One Chrome launch; errors become an exception at once, the file is checked in place."""
    args = web_shot_argv(browser, size) + [
        f'--screenshot={os.path.abspath(out)}']
    if virtual_time_ms:
        args.append(f'--virtual-time-budget={int(virtual_time_ms)}')
    args.append(url)
    try:
        done = web_headless_run(args, timeout=WEB_SHOT_TIMEOUT, text=True)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'Chrome did not finish within {WEB_SHOT_TIMEOUT:g} s: {url}')
    if done.returncode != 0:
        raise RuntimeError(f'Chrome exited with code {done.returncode}: '
                           f'{done.stderr.strip()[-WEB_SHOT_ERR_TAIL:]}')
    if not os.path.isfile(out) or os.path.getsize(out) == 0:
        raise FileNotFoundError(f'Chrome did not write the shot {out}: '
                                f'{done.stderr.strip()[-WEB_SHOT_ERR_TAIL:]}')


def _write_variant(src, dst, inject_js, head_js=''):
    """A copy of the HTML: head_js — a script right after the opening <head> (seeding
    localStorage before the page's scripts), inject_js — before the last `</body>` (opening
    popups, stopping timers; without a `</body>` — at the end)."""
    with open(src, encoding='utf-8', errors='replace') as fh:
        html = fh.read()
    if head_js:
        snippet = f'<script>{head_js}</script>'
        at = re.search(r'<head[^>]*>', html, re.IGNORECASE)
        # html[at.end():] — a slice; the brackets of «html[at.end()]» would silently give
        # one symbol and cut the document off at <head>
        html = (html[:at.end()] + snippet + html[at.end():] if at
                else snippet + html)
    if inject_js:
        snippet = f'<script>{inject_js}</script>'
        at = html.lower().rfind('</body>')
        html = (html[:at] + snippet + html[at:] if at != -1
                else html + snippet)
    with open(dst, 'w', encoding='utf-8') as fh:
        fh.write(html)


def _find_playwright_browser():
    """A binary from the playwright cache or empty. The version in the directory name — we
    take the higher one: `sorted` by string lies on 1234 versus 999, so by number."""
    root = (os.environ.get('PLAYWRIGHT_BROWSERS_PATH')
            or os.path.expanduser('~/.cache/ms-playwright'))
    names = ('chrome-headless-shell-linux*/chrome-headless-shell',
             'chrome-linux*/chrome', 'chrome-linux*/headless_shell')
    found = []
    for entry in glob.glob(os.path.join(root, 'chromium*')):
        tail = entry.rsplit('-', 1)[-1]
        rank = int(tail) if tail.isdigit() else 0
        for name in names:
            found += [(rank, path) for path in glob.glob(os.path.join(entry, name))
                      if os.access(path, os.X_OK)]
    return max(found)[1] if found else ''


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='A web page screenshot with headless Chrome '
                    '(local HTML is served by itself).')
    ap.add_argument('src', help='a URL or a path to HTML')
    ap.add_argument('--out', default='/tmp/web_shot.png', help='where to put the PNG')
    ap.add_argument('--size', default='1080,2400', help='the viewport width,height')
    ap.add_argument('--budget', type=int, default=1200,
                    help='the virtual-time-budget in ms, 0 — shoot at once')
    ap.add_argument('--inject-js', default='',
                    help='JS before the page copy\'s </body> (open a popup, etc.)')
    ap.add_argument('--crop', default='', metavar='x0,y0,x1,y1',
                    help='trim the frame after the render (long shot + cutting)')
    ap.add_argument('--chrome', default='', help='the path to the browser binary')
    ns = ap.parse_args()
    try:
        w, h = (int(v) for v in ns.size.split(',', 1))
        crop = None
        if ns.crop:
            parts = tuple(int(v) for v in ns.crop.split(',', 3))
            if len(parts) != 4:
                raise ValueError('crop: x0,y0,x1,y1')
            crop = parts
        res = web_shot_capture(ns.src, ns.out, size=(w, h),
                               virtual_time_ms=ns.budget,
                               inject_js=ns.inject_js, chrome=ns.chrome,
                               crop=crop)
        print(f"{res['file']} ({res['width']}x{res['height']})")
    except (RuntimeError, FileNotFoundError, ValueError) as err:
        raise SystemExit(f'error: {err}')
