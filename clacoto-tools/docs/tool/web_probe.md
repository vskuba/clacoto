# web_probe — numbers from a page without a screenshot

> `web_probe` runs a JavaScript probe after the page's scripts and returns the result as JSON. It answers where elements landed, what state the page holds and what a click changed, without a CDP session and without reading pixels.

Search: measure element rects in headless chrome, run a js probe on a page, get json from a rendered page, check click effect by geometry

## 1. Purpose

`web_probe` is the geometry and state probe. `web_probe` runs a JavaScript function body in headless Chrome and returns its value; `web_probe_rects` is the common shape: CSS selectors to `getBoundingClientRect`. The probe runs at the end of `<body>`, after the page's own scripts, and can await timers that the virtual-time budget compresses.

Use it when a frame is not enough: coordinates, visibility, class state, a computed value or a click effect. For a visual check use `web_shot`; for real asynchrony with `FileReader` or storage use `web_drive`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_probe ./index.html --rect '#header' --rect '.card' --size 1280,900
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_probe ./index.html \
  --probe-js 'const el = document.querySelector("#card"); return {w: el.offsetWidth, hidden: el.hidden};'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_probe ./index.html \
  --seed-js 'localStorage.setItem("theme", "dark")' --probe-js 'return localStorage.getItem("theme")'
```

`--rect CSS` may repeat and is used instead of `--probe-js`; `--seed-js` runs right after `<head>`; `--size W,H` and `--budget MS` set the viewport and virtual time (default 2000 ms, longer than the shot's 1200 because fonts and line metrics must settle); `--chrome` chooses the binary. The default viewport is 1080×2400 (a phone) — pass `--size` for anything else. A probe takes a local HTML file only; an `http(s)` address is rejected with a hint to `web_drive`.

## 3. How it works

The probe splices a script into the page, runs it with `--dump-dom`, and lifts a hidden `<pre id="__probe__">` node out of the serialized DOM. The text is unescaped with `html.unescape` before `json.loads`; Chrome's dump turns quotes and ampersands into entities, and raw text would fail on the first string. The probe body runs inside an `async function` and awaits its return, so it may await a timer that the virtual-time budget compresses.

`--seed-js` goes right after `<head>` because a page reads `localStorage` at startup; a late seed needs a rerender call from the probe. The seed and the probe occupy two slots of `_served_page`: `head_js` and `inject_js`; a seed in the body slot would be read after the page's own scripts. `web_probe_rects` returns a dict keyed by selector, each value a viewport-relative `{'x', 'y', 'width', 'height'}` rectangle; a `y` beyond the viewport height or an `x` beyond its width is a fact, not an error. A selector the page did not find is `None`, also an answer. An animated transform is not captured because the probe measures at its execution moment, not at the dump. A JavaScript failure arrives as `RuntimeError` with the error text; a missing probe node means the page failed before the probe ran.

## 4. Known problems

- **The probe runs after the page scripts, not after real asynchrony.** A `FileReader` or an image load may not finish under the virtual-time budget; use `web_drive`.
- **The seed must be early.** A value set after `<head>` may be read too late; seed in `--seed-js` or rerender from the probe.
- **SVG `className` is not a string.** Use `getAttribute('class')` in a probe; a selector on `className` is a trap.
- **A probe can await timers only within the virtual-time budget.** A real network callback may not land; raise `--budget` or use CDP.
- **The probe is serialized through HTML.** The module unescapes, but a huge return value makes the DOM dump heavy; return only what is needed.
- **A missing selector returns `null`.** Check for `null` before reading a rectangle; an element below the fold is still measured.
- **A page without `<meta charset>` garbles Cyrillic.** Chrome itself decodes the page in the wrong encoding; the DOM breaks, not the Python side.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          99bbac58
web_probe     af6a17c4
-->
