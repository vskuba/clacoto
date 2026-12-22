# A screenshot and a probe of a web page: a headless Chrome with serving, a time budget, and a state

> A page → PNG is done by a `web_shot_capture` (with a `crop`): a directory
> serves itself over HTTP, a frame waits for the counting-out of CSS transitions
> (`virtual-time-budget`), and a popup opens by an `inject_js` without editing an
> original. Where a page placed elements — by numbers, without a shot and without a CDP —
> a `web_probe`/`web_probe_rects` through a `--dump-dom`. A page
> under control (`FileReader`, `localStorage`, a console) is run by a `web_drive_eval` over CDP, and
> the logic of its handlers — a `web_unit_run` on a node without a browser. The tool is
> `clacoto_tools/web_` (the modules `web_shot`, `web_probe`, `web_drive`, `web_unit`),
> the CLI: `python3 -m clacoto_tools.web_.web_shot`, `python3 -m clacoto_tools.web_.web_probe`.

⚠️ **The boundary with `browser_`.** Here each call has **its own clean page**: a Chrome
is raised, shots, goes out. As soon as a task demands that a page live longer
than a query — a login by a form and work under it, waiting for a message in a chat, a DOM observer,
a scenario by steps — that is `tool/browser_control.md`: there session-contexts live for weeks. And
the reverse: to raise a service's session for one frame is dearer than the frame itself.

## 1. A serving, not a `file://`

A Chrome with a `--screenshot file:///…` does not load up root links (`/public/...`):
on mobile and Cordova pages the assets resolve from the root of a web-view, and on
a `file://` the page draws itself without pictures and fonts. Which is why a local HTML
is always served by a `web_shot_serve` — an `http.server` in a daemon thread on
an ephemeral port, extinguished on leaving a block. A manual `python3 -m http.server &`
from a script — is the same task with an orphaned process on a port if the script fell
before a `kill`.

A `web_shot_serve(directory, port=0)` is also useful by itself: to run a link
through a `curl`, to open in a browser, to feed to another tool.

## 2. `virtual-time-budget`: a shot "after a transition", not in the middle

A `sheet`-popup with a `transition: .25s` on a bare shot stands in the middle of the way:
a semi-transparent layer gives a gray 233 instead of a white 255, and threshold measurements
(`image_scan_runs` "where is a white stripe") cut it into pieces and report wrong
boundaries. It is cured by a `--virtual-time-budget=1200`: a Chrome counts animations out to
a mark and fires the shutter after. A default of 1200 ms is built into
a `web_shot_capture`; a 0 — to shot right away (sometimes the middle of an animation is itself the subject
of the shot).

## 3. A page's state: an `inject_js` on a copy of symlinks

A popup/modal from a command line cannot be opened with a tap. An `inject_js` inserts
a `<script>` before the last `</body>` of a **copy** of a page: the copy lies in
a temporary directory, where all neighboring files (and the `public/` itself) are symlinked —
the root and relative links keep hitting the real assets, and the
original on the disk is untouched:

⚠⚠ **Only for a local file.** A copy cannot be made out of anything when a page is
served by someone else's server: the extra mixing lives on the file's branch, and with an `http(s)://` the
argument simply did not used to arrive — the frame came out "as is".
It looked like "the state did not set", and half an hour went into searching inside the page:
they shot a panel's tab with a switching injection, got the first tab. Now
this is a `ValueError` with words, not a quiet skip.

A page **by address** is brought into a needed state by a run, not by a frame:
a `web_drive` clicks for real and gives out a shot by a `shot` argument (`§ 6`).

```bash
python3 -m clacoto_tools.web_.web_shot www/documents.html --out /tmp/menu.png --size 1080,2265 \
    --inject-js "document.getElementById('docmenu').classList.add('open')"
```

A typical cycle of checking a laid-out state: a shot → `image_scan runs` along
a column of the center → to compare the boundaries with a phone (frames are reconciled with a correction for
a status bar, see `tool/image_tooling.md` / `tool/adb_hardware.md`).

## 4. A pixel into a pixel

A `--force-device-scale-factor=1` + `--window-size=W,H` + `--hide-scrollbars`
are on always: without the last one a Chrome draws a scroll panel **over**
the layout, a viewport's width stops equaling a shot's width (verified: a shift
of the layout by 15 px at a declared 1080). A viewport of a phone frame's height is not equal:
a `1080×2265` covers whole frames `y 91..2356`, the coordinates from a shot are recomputed
`+91` — the same arithmetic as for a status bar's crop.

## 5. A page's probe: a `web_probe` — numbers instead of a shot

"Where did a page place an element" is simpler to ask by numbers than to search a frame by
pixels and without raising a CDP session `web_drive`: a `web_probe` embeds into a page
an async-IIFE probe (a body executes inside an `async function` and waits for a result
through an `await` — the probe itself also can `await`: a page's timers compress under a virtual
time, but live to the dump), which writes a result's `JSON.stringify` into a hidden
`<pre id="__probe__">`, and a Chrome with a `--dump-dom` serializes a DOM after
a virtual time — the function takes out a node, straightens entities
(`html.unescape`: a Chrome escapes quotes, a `json.loads` on raw text
falls) and gives out a Python object. A `--virtual-time-budget` here is 2000 ms by
default — a probe needs counted-out fonts (a string's metrics), a shot's 1200
is sometimes little.

```python
from web_.web_probe import web_probe, web_probe_rects

rects = web_probe_rects('www/documents.html', ['#tax-num', '.ticker.tax'])
# {'#tax-num': {'x': 1212.9, 'y': 1451.6, 'width': 446.6, 'height': 78.1}, ...}
# not found — None, that is also an answer; the rect's are viewport-relative, a carousel's slide
# beyond the right edge gives an honest x > 1080

num = web_probe('www/documents.html',
                "return document.getElementById('tax-num').textContent",
                seed_js="localStorage.setItem('diaData', JSON.stringify("
                        "{rnokpp: '1234567890'}))")
```

A `seed_js` is inserted right after an opening `<head>` — before a page's
scripts: a seed in an `inject_js` (before a `</body>`) a page would have read already
after its own render. A probe executes at the end of a `<body>`, that is, it sees
the home state of all a page's scripts, but measures the moment of its own launch:
an animated `transform` does not get into the values, that is a snapshot of a state, not
a recording (for recordings — a `web_drive`). A probe's fall arrives as a `RuntimeError` with
the text of a JS error; there is no node in the dump — the page fell before the probe.

## 6. A long frame: shot with a margin, cut by a `crop`

A viewport is finite, a page is not; a vertical scroll a headless does not play out
(a `scrollTop` from an `inject_js` gives a white half of the frame), which is why "a whole frame"
is shot by a tall viewport and cut:
`web_shot_capture(src, out, size=(1080, scrollH + 120), crop=(0, 1400, 1080, 2400))`
— a crop applies to a ready render, the pixels before it are untouched. A height
of the content is measured beforehand by the same `web_probe`
(`document.body.scrollHeight`), and the geometry of a sheet's windows — by `web_probe_rects`, and
only with ready numbers do they set a `crop` and compare with a standard. A stitching
of a scroll (`image_frames_stitch`) remains for phones, where a frame's height is set
by hardware.

## 7. A page under control: a `web_drive` over CDP

A screenshot is one action; when a page must be **run** (to feed a file into an
input, to wait for an asynchronous chain, to read a `localStorage`, to collect a
`console`), a shot with a `virtual-time-budget` does not serve: a virtual time
breaks the asynchrony of a `FileReader`/`Image` — the callbacks never come
(verified on a QR loader: a `readAsDataURL → Image.onload` chain in a dump
does not execute). A `web_drive_eval` raises a headless Chrome with
a `--remote-debugging-port=0`, connects over CDP on top of an `adb_ws` transport
(a raw WebSocket without dependencies) and runs code inside a page:

```python
res = web_drive_eval('www/menu_secret.html', """
  const dt = new DataTransfer();
  dt.items.add(new File([bytes], 'qr.png', {type: 'image/png'}));
  const inp = document.getElementById('zpass_qr');
  inp.files = dt.files;                          // a direct assignment — is allowed
  inp.dispatchEvent(new Event('change', {bubbles: true}));
  await new Promise(r => setTimeout(r, 400));    // wait out FileReader+Image
  return document.getElementById('qrNote').textContent;
""", storage=('diaData',), shot='/tmp/after.png')
```

The code — a body of an async function (a `return` or a `done(v)`); an `awaitPromise` waits for
a promise, a `returnByValue` returns a JSON; an answer — `{value, console,
storage, shot}`; a console is collected from `Runtime.consoleAPICalled`,
`Runtime.exceptionThrown` and `Log.entryAdded` — a page's fall is visible, and does not
keep silent, and arrives with a `where` ('url:line') and a `chunk` (this line of a source): a
non-parsing module's stack is empty — the module did not execute at all, and an address with a piece is the
single trace. A local HTML is served by the same `web_shot_serve`, a port we wait for
through a `DevToolsActivePort` of a profile.

### A panel's page like a human's: `web_drive_page`

A live panel's page adds to a `web_drive_eval` three pieces of boilerplate
that each script wrote anew: a login (a password into a script through a `sed` — an
empty variable at the moment of substitution, and instead of a page's answer — a 422 "login"), taking
an embedded ES-module out of an HTML page and calling its
initialization, and its own `wait`, which without a baseline contented itself with
an old table: a line already stood in the DOM from a former render, the condition
"appeared" was true right away, and a script read former numbers while a page
was still redrawing new ones. A `web_drive_page(url, script)` takes all this upon
itself: logs in with an account from a `.env` **at the moment of a call**, connects a page's module
and calls an initialization — an `init={'file','name','argument'}` names them directly, and
without an `init` an auto-search takes the first import whose name is called with a string
argument, and on a page with two modules makes a mistake, — sets the markup into a DOM,
— and gives a script a `wait(fn, ms, base)`: to return a value when `fn()` DIFFERS
from a `base` (or becomes true without a `base`). To the script remains the work itself.

```python
res = web_drive_page('<panel page url>', """
    const card = await wait(() => [...document.querySelectorAll('[data-id]')]
        .find(n => n.textContent.includes('<entity>')));   // waits for a CHANGE
    return document.querySelector('<field>').value;
""")
```

## 8. A page as a unit: a `web_unit` without a browser

To check the logic of handlers (defaults, `window.X_SET` bridges, percents)
is faster without a Chrome: a `web_unit_run` pulls out the last inline `<script>`
of a page as is, appends tests and runs on a node with stubs of
a DOM/`FileReader`/`Image` — pulling a script out into a separate js-file is not needed,
a page is tested in the form it lies in. The tests — a body of an async function with
helpers `t(name, cond.)`, `fire(id, 'change')`, `await tick()`; a stub
`Image` takes sizes from a hook `__image_size(url)` (`null` — "a broken picture",
fires an `onerror`).

## CLI

```bash
python3 -m clacoto_tools.web_.web_shot https://example.com --out /tmp/shot.png
python3 -m clacoto_tools.web_.web_shot www/page.html --out /tmp/s.png --size 390,844
python3 -m clacoto_tools.web_.web_shot www/page.html --out /tmp/s.png --budget 0   # shot right away
python3 -m clacoto_tools.web_.web_shot www/page.html --out /tmp/cut.png \
    --size 1080,2520 --crop 0,1400,1080,2400                         # a long frame + a cut
python3 -m clacoto_tools.web_.web_probe www/page.html --rect '#tax-num' --rect '.ticker.tax'
python3 -m clacoto_tools.web_.web_probe www/page.html --probe-js "return document.title" \
    --seed-js "localStorage.setItem('diaData', JSON.stringify({…}))"
python3 -m clacoto_tools.web_.web_drive www/page.html --js-file probe.js --storage diaData --shot /tmp/a.png
python3 -m clacoto_tools.web_.web_drive_page <panel page url> -e 'return document.querySelector("<field>").value'
python3 -m clacoto_tools.web_.web_unit www/page.html tests.js      # a return code 1 — there are failures
```

## Pitfalls

1. **A shot catches the middle of an animation** — layers in a transition are semi-transparent,
   threshold color measurements lie (233 instead of 255); a `--budget` is needed.
2. **A `file://` without assets** — root links `/…` do not resolve; from this the whole
   construction with a serving.
3. **A scrollbar eats 15 px of a viewport's width** — the layout shifts, the measurements
   "from 1080" drift apart; do not switch off the `--hide-scrollbars` flag.
4. **A `window-size` ≠ "a whole page"** — a viewport is shot, a long
   page is cut by height; for a "whole page" one must scroll and stitch
   (`image_frames_stitch`).
5. **A virtual time eats asynchrony** — under a `virtual-time-budget`
   a `FileReader`/`Image` never fire; one must run a page by a `web_drive`
   (§ 7), and a pure logic — by a `web_unit` (§ 8).
6. **A `web_unit`'s stubs repeat browser signatures** — a `File(parts,
   name, opts)`, callbacks through a `setTimeout`, a `navigator` in node ≥ 21 is a getter
   only; to simplify them "in one's own way" means to check not a page, but a stub.
7. **A JSON from a dump — after an `html.unescape`** — a Chrome's serialization turns
   quotes and an `&` into entities, a `json.loads` on a raw text of a node falls on
   the very first string value.
8. **A seed — into a `<head>`, a measurement — at the end of a `<body>`** — a page reads
   a `localStorage` at a start: what was seeded late it will not see; but a probe,
   the reverse, is obliged to go after its scripts, otherwise it will measure a markup before
   a render. Both — two different slots of a `_served_page` (`head_js`,
   `inject_js`).
9. **A probe measures the moment of launch, not the moment of a dump** — an animated `transform`
   does not get into the numbers (a time budget moves an animation, but the state at the moment t of a probe's
   launch is what is read); for dynamics — a `web_drive` with explicit
   `setTimeout` pauses.
10. **A template's first import is not a page's module** — templates call a common
    `api.js` before their own module; taking a first `import {…}`, you argue an
    initialization in the wrong place. An import is right whose name is called in the page itself with a
    string argument (`<xxx>Init("…")`) — that is how `web_drive_page` takes it.
11. **Without a session a target page leaves by a redirect to a login page** —
   a DevTools target is searched by URL and misses. A `web_drive_page` seats a
   browser on a login handler, and opens a target inside a shell through a
   `fetch` — a target's URL stays its own.
