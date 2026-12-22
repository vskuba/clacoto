# Mobile control — driving the phone from code

> Looking at the device is `tool/adb_device.md`. This is the second half:
> **acting**. Tapping, typing, scrolling, launching an app, reading the log.
> The key to everything is the `adb_ui` screen map: it gives exact element
> coordinates, and without coordinates there is nowhere to tap.
>
> The third part is **making sure the action worked**: `tool/adb_step.md`. There
> is a layer on top of this one: a step that waits for calm by itself and
> compares the screens before and after by itself. A scenario longer than a
> couple of taps is written on it, not on bare `adb_input`.

## 1. The work cycle: map → action → check

Driving a device is a loop of three steps, and skipping any one of them turns
the work into guessing:

```
adb_ui_text()        what is on screen and exactly where (coordinates)
adb_input_tap_on()   an action by label, not by pixel
adb_ui_wait()        wait for the new screen, then the next step
```

Why not "screenshot and vision" at every step: **the model does not know
coordinates.** It will describe the button faithfully, but name its place on
screen only approximately — and the tap will land on a neighboring element. The
miss looks no different from a hit from the outside: the screen changed, so it
"worked". A `uiautomator` dump knows the bounds of every element exactly, costs
one command, and spends no model turn.

Vision stays exactly for the screens where the tree does not reach (§ 2, "where
the map falls short").

## 2. The screen map — `clacoto_tools/adb_/adb_ui.py`

| Function | Contract |
|---------|----------|
| `adb_ui_text(serial='', nodes=None) -> str` | human-readable map: one line per target, tap coordinate, annotations |
| `adb_ui_nodes(serial='', xml='') -> list[dict]` | elements as a list of dicts — for code, not for reading |
| `adb_ui_find(query, serial='', nodes=None, exact=False) -> dict` | find an element by label; `{}` — not found |
| `adb_ui_wait(query, serial='', timeout=15, exact=False) -> dict` | the same, but wait for it to appear; not waited — `TimeoutError` |
| `adb_ui_dump(serial='', tries=3) -> str` | raw XML, when you need to parse it yourself |

The map looks like this — coordinate, label, annotations:

```
com.example.app
[ 169, 175] Menu
[ 540, 413] Profile                                  tap
[ 540, 690] Notifications                            tap
[ 540,1500] Sign out                                 tap
[ 126,2115] Home                                     tap
[ 953,2159] More
```

A live screen of 66 tree nodes collapses into a dozen and a half lines: that is
the module's goal — **hand the model what a decision can be made from**, not a
tree you have to wade through.

Three things worth knowing about the elements:

- **Tap by `tap`, not by the middle of `bounds`.** The label and the icon
  usually lie inside a clickable wrapper that has neither text nor description.
  `tap` is the point where the press is accepted: the nearest clickable
  ancestor, not the center of the label itself.
- **An element with bounds `[0,0][0,0]` is not junk.** That is how, for
  example, bottom-tab captions look: the caption itself without a size, while
  the size belongs to the wrapper. Throwing them away means losing the tab
  names; their coordinate is taken from the ancestor.
- **The match is searched by label, description, and id, case-insensitively.**
  With several hits, an exact match wins, and among equals — the element of
  smaller area: it is closer to the target than the container it lies in.

**Where the map falls short:** screens drawn as one canvas — Canvas, WebView,
and part of the cross-platform frameworks. They have a tree, but there is no
text in it. The sign is unambiguous: a two-line map on a rich screen. That is
where vision stays (`adb_screen_describe`). The reverse is also true: **an
element found in the dump — no need to ask the model.** For WebView there is a
third way too — CDP (§ 8), when the page must not be described but computed in
or navigated somewhere.

## 3. Actions — `clacoto_tools/adb_/adb_input.py`

| Function | Contract |
|---------|----------|
| `adb_input_tap_on(query, serial='', exact=False, timeout=15) -> dict` | the main entry: find by label, wait, tap; returns the tapped element |
| `adb_input_tap(x, y, serial='')` | tap by coordinate |
| `adb_input_swipe(x1, y1, x2, y2, ms=400, serial='')` | a gesture from point to point; over a second — a drag |
| `adb_input_scroll(direction='down', serial='', part=0.5, ms=400)` | scroll by a fraction of the screen: `down`, `up`, `left`, `right` |
| `adb_input_text(value, serial='')` | type into a field that is **already** focused; ASCII only |
| `adb_input_key(name, serial='')` | a key: `BACK`, `HOME`, `ENTER`, `DEL`, `APP_SWITCH` — the `KEYCODE_` prefix is optional |
| `adb_input_wake(serial='')` | wake the screen; does not lift the lock |
| `adb_input_wake_full(unlock=True, home=True, stayon=True, tries=5, serial='') -> dict` | the full ritual: screen → lock → shade → home, re-reading `mCurrentFocus`; returns `{'awake','focus','shade'}`, `shade=True` — the shade held the focus, touching the screen is too early |
| `adb_input_stayon(on=True, serial='')` | `svc power stayon`: do not dim the screen while charging; **set `on=False` back** when done |

On HyperOS/MIUI `adb_input_wake` wakes only the screen and gives up there, and
getting to a working state by hand means walking past three system whims: from
AOD (`Dozing`) a single signal does not fire — press `POWER` in a loop until
`mWakefulness=Awake` (a sleeping `WAKEUP` does not wake at all); the `AOD`
window or the shade hold `mCurrentFocus` even when `mFocusedApp` is already the
launcher — taps go to the system, `cmd statusbar collapse` does not always
help, and `HOME` with AOD does not dismiss it at all: `wake_full` repeats
`collapse` with a pause and adds an upward swipe (the same gesture a live
person uses to dismiss AOD); sleep between actions eats half of a series — for
its duration `svc power stayon true`, and set it back yourself (otherwise the
phone heats up and drains, and the measurements lie).

The return of `adb_input_tap_on` is not a formality: it shows **what was really
hit**. The label "Save" can be found both in the title and on the button.

Fractions of the screen instead of pixels are not a style but portability: a
baked-in coordinate means a gesture to the wrong place on the first other
device. That is why the scroll counts points from `adb_screen_size()` and keeps
away from the edges: a gesture right up against the edge is claimed by the
system ("back" from the bottom, the shade from the top), and it never reaches
the app at all.

## 4. Apps — `clacoto_tools/adb_/adb_app.py`

| Function | Contract |
|---------|----------|
| `adb_app_current(serial='') -> dict` | what is in the foreground: `{'package', 'activity'}`; `{}` — no focus (screen off, lock) |
| `adb_app_list(serial='', query='', system=False) -> list[str]` | installed packages; system ones excluded by default |
| `adb_app_start(package, serial='', activity='')` | launch (or bring to front); without `activity` — the app's start screen |
| `adb_app_wait(package, serial='', timeout=20) -> dict` | wait for the app in the foreground |
| `adb_app_stop(package, serial='')` | `force-stop`: data stays, unsaved is lost |
| `adb_app_clear(package, serial='', confirm=False) -> str` | `pm clear`: erase data irreversibly; without `confirm=True` — `ValueError` and not a single adb call; on a user's phone — never (accounts and local data get erased). Needed to reset the WebView HTTP cache after an APK reinstall: `install -r` does not touch the cache, the page serves the old webp |
| `adb_app_version(package, serial='') -> dict` | version and install/update dates |
| `adb_app_install(apk, serial='', downgrade=False, timeout=120) -> str` | install an APK; a failure is decoded into a hint (a downgrade — `downgrade=True`, a foreign signature — remove the package, a cancellation — install without the user's finger nearby) |
| `adb_app_pull_apk(package, out_dir='/tmp/apk', serial='') -> list` | pull the app's APK to the machine: `pm path` + pull of base and splits (base first); no package — `RuntimeError` |

`adb_app_current()` answers "did the needed screen even open?" without a
screenshot and without a model. Neither vision nor the map answers that: they
see what is drawn, but cannot tell a foreign app over ours from our own.

The package name is **the only reliable app name**: the on-screen title gets
translated, changes between versions, and repeats across different programs.

`adb_app_pull_apk` is the bridge to dissecting someone else's APK on the
machine: the app under test often exists only on the device (you cannot unpack
the Play Market by hand), and its contents are more comfortable to inspect off
the phone. It accounts for apps having **split packages**
(`config.arm64_v8a.apk` and the like): resources and code do not lie only in
`base.apk`, so `pm path` returns the whole list and all files are pulled, while
a bare `base.apk` from half the apps gives an incomplete picture. Then —
`tool/apk_inspect.md`: the binary XML and resource tables are read from the machine.

## 5. The log — `clacoto_tools/adb_/adb_log.py`

| Function | Contract |
|---------|----------|
| `adb_log_read(serial='', package='', lines=200, level='', tag='') -> str` | log tail with filters |
| `adb_log_crash(serial='', lines=200) -> str` | the crash buffer: empty — the app did not crash |
| `adb_log_clear(serial='')` | clear the buffers **before** the action under test |
| `adb_log_pid(package, serial='') -> int` | the process number of the app |

The screen says the app "does not work"; the log says why. The dissection order
is: `adb_log_clear()` → action → `adb_log_read(package=…, level='E')`. Without
clearing, the cause is searched among thousands of unrelated lines.

## 6. A whole scenario

```python
from adb_.adb_app import adb_app_start, adb_app_wait
from adb_.adb_input import adb_input_tap_on, adb_input_text
from adb_.adb_log import adb_log_clear, adb_log_crash
from adb_.adb_ui import adb_ui_text, adb_ui_wait

adb_log_clear()
adb_app_start('<package>')
adb_app_wait('<package>')                      # the screen takes seconds to draw

print(adb_ui_text())                           # see what is offered
adb_input_tap_on('Sign in')
adb_ui_wait('Password')                        # wait for the next screen

adb_input_tap_on('Password')                   # put the cursor in the field
adb_input_text('<value>')
adb_input_tap_on('Continue')

try:
    adb_ui_wait('Done', timeout=30)
except TimeoutError:
    print(adb_ui_text())                       # what came instead of the expected screen
    print(adb_log_crash())                     # and whether the app crashed at all
```

Waiting here is not an ornament: `adb_app_start` and any tap return instantly,
while the screen takes seconds to draw. A wait that did not wait is a
`TimeoutError`, not `False`: silently passing by a screen that never opened is
not allowed — the next tap would land in someone else's.

The CLI of the same modules — for manual checking, without wrappers:

```bash
python3 -m clacoto_tools.adb_.adb_ui map                      # map of the current screen
python3 -m clacoto_tools.adb_.adb_ui find <label>
python3 -m clacoto_tools.adb_.adb_input tap-on <label>
python3 -m clacoto_tools.adb_.adb_input scroll down
python3 -m clacoto_tools.adb_.adb_app current
python3 -m clacoto_tools.adb_.adb_app list --query <part of the name>
python3 -m clacoto_tools.adb_.adb_app pull-apk <package> --out /tmp/apk   # base and splits to the machine
python3 -m clacoto_tools.adb_.adb_app clear <package> --confirm   # pm clear; without --confirm it refuses
python3 -m clacoto_tools.adb_.adb_log crash
```

## 7. Checklist for "do something on the phone"

1. `adb devices` — the device is there (`tool/adb_device.md`, § 2).
2. `adb_ui_text()` — the screen map: is your target on it?
3. No target → it is lower (`adb_input_scroll`), in another app
   (`adb_app_current`), or the screen is drawn as a canvas (§ 2) — then vision.
4. The action — `adb_input_tap_on` by label, not by coordinate.
5. The check — `adb_ui_wait` for the next screen, not "tapped, so it worked".
   The screen is not known in advance — use `adb_step_tap` instead of steps
   4–5: it will compare by itself (`tool/adb_step.md`).
6. It did not work — `adb_log_crash()`, then `adb_log_read(package=…, level='E')`.

## 8. WebView — the third channel: CDP — `clacoto_tools/adb_/adb_cdp.py`

`uiautomator` sees a WebView as a single node: neither the page's text nor its
buttons are in the tree; vision can describe such a screen but cannot compute
in it or tap it, and the second time it would answer differently. DevTools
inside the WebView is precise: DOM, `eval` with a return value, navigation —
reproducible, without a model. The condition is one: a debuggable build (debug
APK), otherwise the `webview_devtools_remote_<pid>` socket does not come up.

| Function | Contract |
|---------|----------|
| `adb_cdp_connect('package', serial='') -> dict` | pid → forward → the page list; the forward re-hangs onto a fresh pid at every call |
| `adb_cdp_restart('package', serial='', activity='', timeout=30) -> dict` | the whole ritual at once: stop → start → wait → connect with retries until the socket answers; needed after an APK reinstall or `pm clear`, when the first `/json/list` on a young process refuses |
| `adb_cdp_pages() -> list` | open pages: `{title, url, ws}` |
| `adb_cdp_eval('js', url_part='') -> value` | compute and return a value; `returnByValue` — data only, DOM objects cannot be returned this way |
| `adb_cdp_navigate('url', url_part='', waitfor='') -> str` | open and wait for load, return the final address; the `url_part` needle is checked against the final href, an exact `href == url` — success always; `waitfor` — a JS condition to wait for after the address changes |
| `adb_cdp_waitfor('js', url_part='', timeout=10, poll=0.3) -> value` | poll the expression until truthy and return the value; rides out the page's navigation (eval throws), failure — TimeoutError with the last value |
| `adb_cdp_capture_all('package', urls, 'out', serial='') -> list` | a batch: open each address, wait for the draw, take a screen PNG into the directory (the name comes from the address); one address failing does not sink the batch |
| `adb_cdp_element_at(x, y, url_part='') -> dict` | the element under the screenshot coordinates: `{tag, id, cls, text, href, rect, chain}`; division by `devicePixelRatio` is inside |
| `adb_cdp_element_rect('selector', url_part='', serial='') -> dict` | the reverse move: rectangles of all elements by CSS selector — `{count, dpr, origin, items: [{tag, cls, text, css, screen}]}`; `screen` — already screenshot pixels, adjusted for the WebView's start on screen |
| `adb_cdp_element_shot('selector', 'out', url_part='', serial='') -> dict` | an element cutout: `Page.captureScreenshot` with a clip on the first match — `{file, rect}`; `out` ending with `/` — the name comes from the selector; the frame in physical pixels (`captureBeyondViewport` multiplies by dpr, `scale` stays 1) |
| `adb_cdp_target_pick('substr', port=9222) -> dict` | the target page by part of the address: `{title, url, ws}`; not found or ambiguous — an error with the list of all pages |
| `adb_cdp_viewport(url_part='', serial='') -> dict` | the page geometry on screen: `{x0, y0, dpr, css_w, css_h}`; the origin comes from the WebView window in the uiautomator dump |
| `adb_cdp_tap(selector, url_part='', serial='') -> tuple` | tap the center of the element, returns screen pixels; delivery through CDP Input, see below |
| `adb_cdp_storage(items, url_part='', reload=False) -> dict` | pour `{key: value}` into the page's localStorage and read it back: `{seeded, values}`; values are laid as `JSON.stringify` (the bus contract — they are read with `JSON.parse`), `reload` reloads the page after writing; a string value that looks like ready JSON is rejected with `ValueError` before the page — otherwise it would be encoded twice |

CLI: `python3 -m clacoto_tools.adb_.adb_cdp connect com.example.app | restart com.example.app | pages | target bank | eval 'location.href' |
waitfor 'window.ready' | navigate https://localhost/menu.html --waitfor 'document.title' |
capture com.example.app shots/ <url...> | element 540 300 | element-rect .tab |
element-shot .tab shots/ | viewport | tap <selector> | storage diaData='{"name":"ACME"}' --reload`.
Flags: `--url-part` (the target), `--timeout`
(navigate/waitfor/restart), `--json` — print the value as JSON (`true`/`null`,
not Python `True`/`None`: the output is eaten by `jq` and scripts; without the
flag a readable repr goes). The transport is `adb_ws` (WebSocket on stdlib):
fragmentation of long answers and ping/pong are already accounted for in it.

`element_rect` is needed when you have to measure a picture with an element:
"where on the screenshot lies this lid/button/field", so the coordinates can be
fed into `image_seam` or `image_measure` (`tool/image_tooling.md`, §3.1, §3.5) — without
manual vw→px arithmetic. The WebView does not start at the top of the
screenshot but below the status bar, and the DOM does not know its height: the
function takes it from the list of system windows (`dumpsys`; on Android 16 it
is the `ty=STATUS_BAR` line), the raw offset lies in `origin`. The value is
device-dependent: 66 px on the emulator, 91 px on the phone — a miss by that
height means "measuring in the wrong place". An app that draws full-screen
including the status area will break the correction: in it, trust only `css`.

Asset pages open under the `https://localhost/<page>` scheme: on `file://` the
scheme handler does not react, and `chrome://` transitions are blocked by
WebView. Navigation is asynchronous — `Page.navigate` answers before the page
switches — so go through `adb_cdp_navigate`, otherwise the next step will run
against the old page and take it for the new one.

**Navigation completion is judged by the FINAL address, and the address is not
yet readiness.** The `url_part` needle is checked against the final href after
redirects: a needle from the source page (`auth` when redirecting to
`bank.html`) will never fire, and the `TimeoutError` message will say so. An
exact `href == url` match counts regardless of the needle: returning to the
current page is a success (otherwise "navigation is broken" would turn out to be
a false 15 s pause). When the address alone is not enough — the page lays out
the data after the href changes — ask for `waitfor`:
`navigate(..., waitfor='document.readyState === "complete"')` or a separate
`adb_cdp_waitfor`. A blind `sleep` instead of waiting is the source of flaky
tests: it either waits too much or not enough.

`element_shot` saves you from manual cropping: instead of "take the full screen
and subtract the status bar" it hands a frame exactly on the element — it is
measured by `image_seam`, `image_rect_seams`, and `image_audit`
(`tool/image_tooling.md`, §3.4–3.5). Chrome takes whole pixels rounding down, so `rect`
in the answer describes the recorded frame (the png IHDR), not the theoretical
`css×dpr` — measure by it.

**Page state — write straight into the bus, do not tap through the editor.**
Apps keep personal data and modes in localStorage (for dia the key is `diaData`),
and configuring them stage by stage through a secret editor is slower and less
reproducible than writing into the same place the app reads from.
`adb_cdp_storage` lays the values as `JSON.stringify` — put a dict, not a ready
string: manual escaping of quotes and Cyrillic in a JS expression is a typical
breakage point. A string value starting with `{` or `[` is ready JSON text; the
function serializes it itself, such a value would be encoded twice, the page
would read a string instead of an object, and the app would silently fall back
to the bus defaults (a subtler error than an empty screen). The trick is that
double encoding does not crash but lives on, so the function rejects it with
`ValueError` before any call to the page — pass an object or a parsed
`json.loads` value. The reverse read returns raw strings before any reload:
`reload` is asynchronous and would read a race. After `reload` the app
re-reads the bus at startup — the next step (a screenshot, a diff) must give
the page time to draw.

**The target is chosen by address, not by order.** After the printing loop a
second, offscreen WebView lives in the app (for one banking app — `bank_pdf.html`), and
it is visible to `pages()` too; "the first page with a ws" turns out to be it,
navigating into it bumps into `chrome-error://chromewebdata/` and does not heal
with retries — only `adb_app_stop`. Hence the rule: in multi-target apps always
pass a `url_part` with any call, and a blind empty one — only when `pages()`
honestly answers with a single page. A cold start is a race too: the app's start
page itself moves to the main one after a couple of seconds, navigation at that
moment collides with it — the target is taken from the page list, the move is
repeated itself.

**A tap is an event into the page, not a system `input tap`.** SurfaceFlinger
delivers a system touch to the window only after the frame it has drawn: a cold,
loaded WebView holds the click in the queue for 3–5 seconds, and "tapped — did
not open" looks like a dead listener, although the listener is alive.
`adb_cdp_tap` sends `Input.dispatchTouchEvent` straight into the renderer — into
the same queue as `eval` — and the delivery becomes as predictable as the
computation. The tap returns screen pixels (through `adb_cdp_viewport`) — to
check against the screenshot.

**The page's coordinate origin — a measurement, not a formula.** The WebView
content offset toward the center of the screen (`x0`, `y0`) is not derived from
`screen_h − dpr·css_h`: that formula assumes all the leftover space is on top,
but on a phone the top is the status bar, the bottom is the navigation panel, and
the remainder is split between them. `adb_cdp_viewport` takes the rectangle of
the largest WebView node from the uiautomator dump; on the example emulator this
is (0, 66) — the status bar, on a phone with its own panels — its own numbers,
and there is no point guessing them.

## 9. The document-save dialog — `clacoto_tools/adb_/adb_doc.py`

| Function | Contract |
|---------|----------|
| `adb_doc_save(save_dir='Download', serial='', timeout=40) -> str` | wait for the system save dialog, press "Save", wait for the file; return the path on the device |

The app does not hand over the file itself: it raises a `CREATE_DOCUMENT` — and
the screen is intercepted by `com.google.android.documentsui`, a foreign window
with its own labels (in Ukrainian — «Зберегти», "Save") and its own layout. The
order `adb_doc_save` verifies at every step: the focus was taken by documentsui
(is it our screen at all?), the save button was found among the nodes, the file
appeared and finished writing. Pressing "somewhere at the bottom right" is not
allowed: **a tap past the dialog's buttons is a cancel** — it closes silently
and without a trace, and the app may not send another `CREATE_DOCUMENT`.

The file in `Download` shows up with zero length before it is finished writing:
`MediaStore` registers the row before the bytes are ready. Settling is judged by
two consecutive matching `(size, mtime)` measurements at a non-zero size; a
single `size > 0` catches an empty file. If such a file already existed —
documentsui asks about replacement, and "replace" («замінити») is also pressed
here.

CLI: `python3 -m clacoto_tools.adb_.adb_doc save --dir Download`.

## Pitfalls

1. **`logcat` without `-d` never finishes** — the command hangs until the
   timeout while the caller waits. In the module `-d` is in every command; your
   own command outside the module — add it yourself.
2. **`input text` cannot do Cyrillic and emoji** — it sends the keystrokes of
   the current layout, and they are not in it: gaps or junk go to the device.
   The module refuses out loud rather than typing something spoiled. Non-ASCII
   input is done by a separate IME receiver keyboard, installed on the device and
   assigned for the duration of the work.
3. **`adb shell` arguments are parsed by the shell on the device, not by
   Python** — adb glues them into one string. A space in the text splits the
   argument in two, `$` substitutes a variable of the phone, a quote breaks the
   command. Everything that goes into `adb shell` is escaped by `sh` rules.
4. **The `uiautomator` dump fails during an animation** ("could not get idle
   state") — the transition between screens is shorter than a second, and the
   attempt lands exactly on it. It is healed not by the number of retries but by
   a pause between them; in the module this is already done.
5. **The dump has a tail `UI hierchary dumped to: …` attached** (yes, with the
   vendor typo) — it is not part of the XML and breaks parsing. It is cut by
   parsing from `<?xml` to the last `</hierarchy>`.
6. **`am start` and `monkey` report failure with a zero exit code** — "Error:"
   and "No activities found to run" lie in the ordinary output. Checking the exit
   code is not enough; you must look at the text.
7. **`force-stop` of a foreign app dims the screen a human is looking at** — on
   a shared device this is noticeable. It makes sense to stop what you started
   yourself.
8. **Filtering the log by app requires the app to be running** — logcat selects
   lines by process number, and an app that was never started has none. A crashed
   app is filtered not by package but through `adb_log_crash()`.
9. **The wrapper opens a nonexistent page with a system error dialog** — an
   address that exists on the site but not in the app's assets raises an
   "Application Error" window from the wrapper. The dialog is a separate window:
   it intercepts touches and is visible in screenshots, while the "navigation"
   behind it appears to work. Before a move, check that the page exists in the
   app.
10. **A system `input tap` reaches the window only after a drawn frame** — a
    cold or loaded WebView holds the touch in the SurfaceFlinger queue for 3–5
    seconds: the listener is alive, the tap is processed, but "not right away",
    and the "tapped — opened" check turns into an irreducible race. In WebView
    the tap is delivered by a CDP event (`adb_cdp_tap`); the native one stays for
    screens without debugging.
11. **A tap in the middle of an animation hits a neighbor** — the example app's shade
    travels for 0.28 s, and the button's center at that moment stands where the
    dimming backdrop still lies: a tap on it closes the shade. A waiting test
    checks the target's rectangle twice and moves when the measurements match.
12. **The DevTools socket is born later than the activity** — `adb_app_wait`
    returns as soon as the activity appeared, while `webview_devtools_remote_<pid>`
    stays silent or drops the connection for another second or two. A direct
    `adb_cdp_connect` call right after the start is a race that is not inside the
    module; retry the connection.
13. **A picker left over after a cancelled save holds the screen** — documentsui
    over the WebView breaks the background page's loading (the same one drifts
    into `chrome-error`) and does not let `adb_app_start` bring the app to the
    foreground. Before the scenario — `adb_app_stop('com.google.android.documentsui')`.
14. **A dimmed emulator screen — taps into the dark** — without "stay awake" the
    display goes dark within a minute, the invisible WebView sinks the loading
    into `chrome-error`, and every check after that lies. `svc power stayon true`
    on the emulator — once, forever.
15. **Direct CDP calls without `url_part` take the first page from the list** —
    and after the printing loop that is the offscreen page of the printing
    WebView; `eval` on it runs against a foreign DOM ("null.classList" where the
    element exists). A multi-page app — always with the address qualifier.
16. **`install -r` does not reset the WebView HTTP cache** — the reinstalled APK
    opens with the old webp inside: the tone measurement checks against bytes
    that are not the ones in the package. Healed by `adb_app_clear` (emulator
    only, `confirm=True`), after which the app comes up at once via
    `adb_cdp_restart`; on a user's phone the data is never erased.
