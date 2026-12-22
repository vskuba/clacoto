# web_shot — render a page or a served directory into PNG

> `web_shot` raises headless Chrome, serves the page's directory over HTTP, waits out CSS transitions with a virtual-time budget and writes a frame. A local page is served, never opened by `file://`.

Search: screenshot a page with headless chrome, render a local html directory to png, capture a page after animations, crop a page screenshot

## 1. Purpose

`web_shot` takes a page or a local HTML path and writes a PNG. It serves the directory so root links (`/public/...`) resolve, gives the page a virtual-time budget so a CSS transition finishes, and optionally injects a script to open a popup or set state before the shot. `web_shot_argv` builds the Chrome command, `web_shot_capture` does the capture and `web_shot_serve` runs the temporary HTTP server.

Use it for a visual check of a static or self-rendering page. For numbers or state after the page's scripts, use `web_probe` or `web_drive`; for a page that must live longer than one call, use `browser_control`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_shot ./index.html --out /tmp/page.png
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_shot https://example.com --out /tmp/page.png --size 1280,900 --budget 1500
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_shot ./index.html --out /tmp/crop.png --crop 0,0,640,720
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.web_.web_shot ./index.html --out /tmp/popup.png --inject-js 'document.querySelector("#open").click()'
```

`--size W,H` sets the viewport (default 1080×2400, a phone); `--budget MS` is the virtual-time budget (default 1200; 0 shoots at once); `--inject-js` runs before the closing body of a local page copy; `--crop x0,y0,x1,y1` trims after the render; `--chrome` chooses the browser binary. `--out` defaults to `/tmp/web_shot.png`. `web_shot_capture` returns `{'file', 'url', 'width', 'height'}` with the PNG's actual dimensions (Chrome may write one pixel more than the window asked for).

## 3. How it works

`web_shot_serve` starts an `http.server` in a background thread on an ephemeral port and returns its base URL, so root-relative links work. `web_shot_serve(directory, port=0)` is also useful on its own, to feed a link to `curl` or open it in a browser; a manual `python3 -m http.server &` from a script leaves an orphaned process on a port if the script falls before `kill`. `web_shot_capture` builds the argv with `web_shot_argv`, runs Chrome and writes the PNG. The argv always includes `--force-device-scale-factor=1`, `--window-size=W,H` and `--hide-scrollbars`, so one CSS pixel is one image pixel and the scrollbar does not change the layout width. Under root, or inside the test sandbox marker, `web_shot_argv` adds `--no-sandbox`; otherwise Chrome keeps its sandbox. The virtual-time budget advances timers and CSS transitions before the frame is taken.

A viewport height is not the phone frame height. A `1080×2265` viewport covers a frame from `y 91` to `2356`, because the status and navigation bars sit outside the page; a coordinate read from a shot is shifted by that offset when compared with a device screenshot.

`inject_js` is only for a local file: the module makes a copy of the page under a temporary directory of symlinks, so neighboring assets still resolve and the original stays untouched. With an `http(s)://` source there is no copy to edit, and the call raises `ValueError` instead of silently returning the page without the state. A network page is brought into a state by a run (`web_drive`), not by a shot.

## 4. Known problems

- **A short budget catches a half-drawn animation.** Increase `--budget`; a semitransparent layer at 90% breaks nearby pixel thresholds.
- **A virtual-time budget breaks real asynchrony.** A `FileReader`/`Image` chain (`readAsDataURL → Image.onload`) may never fire under virtual time; use `web_drive` for a page that must load a file or wait for a real callback.
- **A local page is served over HTTP, not `file://`.** Root links such as `/public/...` resolve; a `file://` page draws without its assets.
- **The viewport width changes with the scrollbar.** `--hide-scrollbars` is set for that reason; do not remove it from a manual argv.
- **A viewport is not a whole page.** A tall page needs a tall `--size` and then `--crop`; a `scrollTop` set from `inject_js` leaves a white half in a headless shot because a headless Chrome does not play out the scroll. Stitching scroll frames with `image_frames_stitch` remains for phones, where hardware sets the frame height.
- **`--crop` trims after rendering.** The pixels before the crop are untouched; the crop does not change layout.
- **A long page needs `document.body.scrollHeight` first.** Measure it with `web_probe`, then choose the viewport height and crop; do not guess the bottom.
- **Chrome under root refuses to start without `--no-sandbox`.** The helper detects the effective user; a manual Chrome command can exit 0 and write nothing.
- **No browser in `PATH` is not the end.** The search falls into the Playwright cache (`~/.cache/ms-playwright`, highest version) before giving up; a render is capped at 90 seconds.
- **The injected script runs on a copy of the page.** It opens a popup or sets state for the shot; it does not edit the original file.
- **The tool answers “how it looks”, not “what the handler does”.** Use `web_drive` for state, `web_probe` for geometry.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f6f35902
web_shot      fc97c977
-->
