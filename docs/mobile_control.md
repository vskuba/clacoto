# Mobile control — to drive a phone from code

> To look at the device — `mobile_device.md`. Here the second thing: **to act**. Press,
> type, scroll, launch an app, read the journal. The key to everything is the
> screen map `adb_ui`: it gives exact element coordinates, and without coordinates there is
> nowhere to press.
>
> The third thing — **making sure the action worked**: `mobile_steps.md`. There is a layer on top
> of it: a step that waits for stillness itself and compares the screens before and after itself.
> A scenario longer than a pair of presses is written on it, not on bare `adb_input`.

## 1. The circle of work: map → action → check

Controlling a device is a loop of three steps, and skipping any of them turns work
into guessing:

```
adb_ui_text()        what is on the screen and exactly where (coordinates)
adb_input_tap_on()   an action by a caption, not by a pixel
adb_ui_wait()        wait for a new screen, then the next step
```

Why not "a snapshot and vision" at every step: **the model does not know coordinates.** It will honestly
describe a button, but will name its place on the screen roughly — and the press will go into a neighboring
element. A miss is outwardly indistinguishable from a hit: the screen changed, so
"it worked". The `uiautomator` dump knows every element's bounds exactly, costs one
command and does not spend a model turn.

Vision stays exactly for those screens where there is no tree (§ 2, "where the map does not reach").

## 2. The screen map — `tools/system/adb_/adb_ui.py`

| Function | Contract |
|---------|----------|
| `adb_ui_text(serial='', nodes=None) -> str` | a human-readable map: a line per target, a press coordinate, marks |
| `adb_ui_nodes(serial='', xml='') -> list[dict]` | elements as a list of dicts — for code, not for reading |
| `adb_ui_find(query, serial='', nodes=None, exact=False) -> dict` | find an element by a caption; `{}` — not found |
| `adb_ui_wait(query, serial='', timeout=15, exact=False) -> dict` | the same, but wait for its appearance; did not wait out — `TimeoutError` |
| `adb_ui_dump(serial='', tries=3) -> str` | raw XML, when you need to parse it yourself |

The map looks like this — a coordinate, a caption, marks:

```
com.example.app
[ 169, 175] Menu
[ 540, 413] Profile                                  press
[ 540, 690] Notifications                            press
[ 540,1500] Log out                                  press
[ 126,2115] Home                                     press
[ 953,2159] More
```

A live screen of 66 tree nodes collapses into a dozen and a half lines: that is the module's
goal — **to give the model what a decision can be made from**, not a tree one
has to sort out.

Three things worth knowing about the elements:

- **You must press by `tap`, not by the middle of `bounds`.** A caption and an icon usually lie
  inside a clickable wrapper that has neither text nor description. `tap` is the point
  where a press is accepted: the nearest clickable ancestor, not the caption's own center.
- **An element with bounds `[0,0][0,0]` is not junk.** That is how, for instance, bottom
  tab captions look: the caption itself has no size, the size is the wrapper's. Throwing them out means
  losing the tab names; their coordinate is taken from an ancestor.
- **A match is searched by caption, description and id, case-insensitively.** With several
  hits an exact match wins, and among equals — the element of smaller area:
  that is closer to the target than the container it lies inside.

**Where the map does not reach:** screens drawn on one canvas — Canvas, WebView and
part of cross-platform frameworks. They have a tree, but no text in it. The sign is
unambiguous: a map of two lines on a rich screen. That is where vision
(`adb_screen_describe`) remains. The reverse is true too: **the element was found in the dump — there is
no reason to ask the model.** For WebView there is also a third path — CDP (§ 8), when the page
is to be not described but computed or led somewhere.

## 3. Actions — `tools/system/adb_/adb_input.py`

| Function | Contract |
|---------|----------|
| `adb_input_tap_on(query, serial='', exact=False, timeout=15) -> dict` | the main entry: find by a caption, wait, press; returns the pressed element |
| `adb_input_tap(x, y, serial='')` | a press by a coordinate |
| `adb_input_swipe(x1, y1, x2, y2, ms=400, serial='')` | a gesture from point to point; over a second — a drag |
| `adb_input_scroll(direction='down', serial='', part=0.5, ms=400)` | scrolling by a screen share: `down`, `up`, `left`, `right` |
| `adb_input_text(value, serial='')` | input into the field that is **already** in focus; ASCII only |
| `adb_input_key(name, serial='')` | a key: `BACK`, `HOME`, `ENTER`, `DEL`, `APP_SWITCH` — the `KEYCODE_` prefix is optional |
| `adb_input_wake(serial='')` | wake the screen; does not take off the lock |
| `adb_input_wake_full(unlock=True, home=True, stayon=True, tries=5, serial='') -> dict` | the full ritual: screen → lock → curtain → home, with a re-read of `mCurrentFocus`; returns `{'awake','focus','shade'}`, `shade=True` — the curtain held the focus, it is early to touch the screen |
| `adb_input_stayon(on=True, serial='')` | `svc power stayon`: do not dim the screen on charge; on work completion **return `on=False`** |

On HyperOS/MIUI `adb_input_wake` wakes only the screen and gives up there, and by hand one
has to walk three system whims to reach the working state: with AOD
(`Dozing`) a single signal does not work — press `POWER` in a loop to
`mWakefulness=Awake` (`WAKEUP` does not wake a slept one at all); the `AOD` window or
the curtain hold `mCurrentFocus` even when `mFocusedApp` is already the launcher — taps
go into the system, with `cmd statusbar collapse` helping not always, and
`HOME` does not take AOD off at all: `wake_full` repeats `collapse` with a pause and
adds a swipe up (with the very gesture a live person uses to dismiss
AOD); sleep between actions eats half of the series — for
its duration `svc power stayon true`, back by yourself (otherwise the phone heats and
drains, and the measurements burst in).

The return of `adb_input_tap_on` is not a formality: by it one sees **what you hit in real
fact**. The "Save" caption may be found both in the title and on the button.

Screen shares instead of pixels are not style but portability: a hardcoded coordinate means
a wrong gesture on the very first other device. Hence scrolling counts its points from
`adb_screen_size()` and retreats from the edges: a gesture right at the edge is taken by the system
("back" from below, the curtain from above), and it does not reach the app at all.

## 4. Applications — `tools/system/adb_/adb_app.py`

| Function | Contract |
|---------|----------|
| `adb_app_current(serial='') -> dict` | what is in front: `{'package', 'activity'}`; `{}` — there is no focus (screen dark, lock) |
| `adb_app_list(serial='', query='', system=False) -> list[str]` | installed packages; by default without system ones |
| `adb_app_start(package, serial='', activity='')` | launch (or bring forward); without `activity` — the app's start screen |
| `adb_app_wait(package, serial='', timeout=20) -> dict` | wait for the app in front |
| `adb_app_stop(package, serial='')` | `force-stop`: the data intact, unsaved is lost |
| `adb_app_clear(package, serial='', confirm=False) -> str` | `pm clear`: erase data irrevocably; without `confirm=True` — `ValueError` and zero adb calls; on a user's phone — never (accounts and local data get erased). Needed to reset the WebView HTTP cache after an APK reinstall: `install -r` does not touch the cache, the page serves the old webp |
| `adb_app_version(package, serial='') -> dict` | the version and install/update dates |
| `adb_app_install(apk, serial='', downgrade=False, timeout=120) -> str` | install an APK; the failure is decrypted into a hint (downgrade — `downgrade=True`, foreign signature — remove the package, cancel — install without a user's finger nearby) |
| `adb_app_pull_apk(package, out_dir='/tmp/apk', serial='') -> list` | pull an app's APK onto the machine: `pm path` + pull base and splits (base first); no package — `RuntimeError` |

`adb_app_current()` answers the question "did the wanted screen open at all?" without a snapshot and without
a model. Neither vision nor the map answers it: they see what is drawn, but cannot
tell someone else's app on top of ours from ours.

The package name is **the only reliable app name**: a title on screen is translated,
changes from version and repeats across different programs.

`adb_app_pull_apk` — a bridge to analyzing someone else's APK on the machine: an installable
app is often found only on the device (you cannot unpack Play Market by hand),
and it is more convenient to look at the content not on the phone. It stands on the fact that apps
have **split packages** (`config.arm64_v8a.apk` and the like): resources and code lie
not only in `base.apk`, therefore `pm path` gives the whole list and all
files are pulled, and a bare `base.apk` from half of the apps gives an incomplete picture. Further —
`apk_inspect.md`: binary XML and resource tables are read from the machine.

## 5. The journal — `tools/system/adb_/adb_log.py`

| Function | Contract |
|---------|----------|
| `adb_log_read(serial='', package='', lines=200, level='', tag='') -> str` | a journal tail with filters |
| `adb_log_crash(serial='', lines=200) -> str` | the crash buffer: empty — the app did not crash |
| `adb_log_clear(serial='')` | clear the buffers **before** the checked action |
| `adb_log_pid(package, serial='') -> int` | the app's process number |

The screen says the app "does not work", the journal — why. The analysis order is:
`adb_log_clear()` → an action → `adb_log_read(package=…, level='E')`. Without clearing the cause
is searched among thousands of foreign lines.

## 6. A scenario whole

```python
from adb_.adb_app import adb_app_start, adb_app_wait
from adb_.adb_input import adb_input_tap_on, adb_input_text
from adb_.adb_log import adb_log_clear, adb_log_crash
from adb_.adb_ui import adb_ui_text, adb_ui_wait

adb_log_clear()
adb_app_start('<package>')
adb_app_wait('<package>')                      # the screen takes seconds to draw

print(adb_ui_text())                           # look at what it offers
adb_input_tap_on('Log in')
adb_ui_wait('Password')                        # wait for the next screen

adb_input_tap_on('Password')                   # put the cursor into the field
adb_input_text('<value>')
adb_input_tap_on('Continue')

try:
    adb_ui_wait('Done', timeout=30)
except TimeoutError:
    print(adb_ui_text())                       # what is there instead of the expected screen
    print(adb_log_crash())                     # and whether the app crashed at all
```

The wait here is not decoration: `adb_app_start` and any press return instantly, while
the screen takes seconds to draw. A wait that did not wait out — is a `TimeoutError`, not a `False`:
passing by an unopened screen silently, the next press will go into someone else's.

The CLI of the same modules — for manual checking, without wrappers:

```bash
python3 -m adb_.adb_ui map                      # the current screen's map
python3 -m adb_.adb_ui find <caption>
python3 -m adb_.adb_input tap-on <caption>
python3 -m adb_.adb_input scroll down
python3 -m adb_.adb_app current
python3 -m adb_.adb_app list --query <name part>
python3 -m adb_.adb_app pull-apk <package> --out /tmp/apk   # base and splits onto the machine
python3 -m adb_.adb_app clear <package> --confirm   # pm clear; without --confirm it refuses
python3 -m adb_.adb_log crash
```

## 7. A checklist "to do something on the phone"

1. `adb devices` — the device is there (`mobile_device.md`, § 2).
2. `adb_ui_text()` — the screen's map: is the target on it?
3. No target → it is lower (`adb_input_scroll`), in another app (`adb_app_current`)
   or the screen is drawn on a canvas (§ 2) — then vision.
4. The action — `adb_input_tap_on` by a caption, not by a coordinate.
5. The check — `adb_ui_wait` for the next screen, not "pressed, so it worked".
   The screen is not known in advance — `adb_step_tap` instead of steps 4–5: it will compare
   itself (`mobile_steps.md`).
6. It did not work — `adb_log_crash()`, then `adb_log_read(package=…, level='E')`.

## 8. WebView — a third channel: CDP — `tools/system/adb_/adb_cdp.py`

`uiautomator` sees WebView as one node: neither the page's text nor its buttons are in the
tree; vision can describe such a thing, but cannot compute nor press, and will answer
differently the second time. DevTools inside WebView is exact: DOM, `eval` with a return
value, navigation — reproducible, without a model. The condition is one: a debuggable build
(a debug APK), otherwise the `webview_devtools_remote_<pid>` socket does not come up.

| Function | Contract |
|---------|----------|
| `adb_cdp_connect('package', serial='') -> dict` | pid → forward → the list of pages; forward re-hangs onto a fresh pid at every call |
| `adb_cdp_restart('package', serial='', activity='', timeout=30) -> dict` | the whole ritual at once: stop → start → wait → connect with repeats until the socket answers; needed after an APK reinstall or `pm clear`, when the first `/json/list` on a young process refuses |
| `adb_cdp_pages() -> list` | open pages: `{title, url, ws}` |
| `adb_cdp_eval('js', url_part='') -> value` | compute and return a value; `returnByValue` — data only, DOM objects cannot be returned this way |
| `adb_cdp_navigate('url', url_part='', waitfor='') -> str` | open and wait for the load, return the final address; the `url_part` needle is compared against the final href, exact `href == url` — success always; `waitfor` — a JS condition to wait out after the address change |
| `adb_cdp_waitfor('js', url_part='', timeout=10, poll=0.3) -> value` | poll an expression until true and return the value; survives the page's navigation (eval throws), a failure — TimeoutError with the last value |
| `adb_cdp_capture_all('package', urls, 'out', serial='') -> list` | a batch: open each address, wait for the draw-out, take a screen PNG into a directory (the name — from the address); one address's failure does not bounce the batch |
| `adb_cdp_element_at(x, y, url_part='') -> dict` | the element under the snapshot's screen coordinates: `{tag, id, cls, text, href, rect, chain}`; the division by `devicePixelRatio` — inside |
| `adb_cdp_element_rect('selector', url_part='', serial='') -> dict` | the reverse way: rectangles of all elements by a CSS selector — `{count, dpr, origin, items: [{tag, cls, text, css, screen}]}`; `screen` — already the snapshot's pixels, with the correction for the WebView's start on the screen |
| `adb_cdp_element_shot('selector', 'out', url_part='', serial='') -> dict` | an element's pattern: `Page.captureScreenshot` with a clip on the first match — `{file, rect}`; an `out` ending with `/` — the name from the selector; the frame in physical pixels (`captureBeyondViewport` multiplies by dpr, `scale` is kept at 1) |
| `adb_cdp_target_pick('substr', port=9222) -> dict` | the target page by a part of the address: `{title, url, ws}`; not found or ambiguous — an error with the list of all pages |
| `adb_cdp_viewport(url_part='', serial='') -> dict` | the page's geometry on the screen: `{x0, y0, dpr, css_w, css_h}`; the origin — from the WebView window in the uiautomator dump |
| `adb_cdp_tap(selector, url_part='', serial='') -> tuple` | a tap at an element's center, returns screen pixels; delivery through CDP Input, see below |
| `adb_cdp_storage(items, url_part='', reload=False) -> dict` | pour `{key: value}` into the page's localStorage and read it back: `{seeded, values}`; values are put as `JSON.stringify` (the bus contract — they read with `JSON.parse`), `reload` reloads the page after the write; a value-string that looks like ready JSON is refused with `ValueError` before the page — otherwise it would be encoded twice |

CLI: `python3 -m adb_.adb_cdp connect com.example.app | restart com.example.app | pages | target reserve | eval 'location.href' |
waitfor 'window.ready' | navigate https://localhost/menu.html --waitfor 'document.title' |
capture com.example.app shots/ <url...> | element 540 300 | element-rect .tab |
element-shot .tab shots/ | viewport | tap <selector> | storage diaData='{"name":"СКУБА"}' --reload`.
Flags: `--url-part` (the target), `--timeout`
(navigate/waitfor/restart), `--json` — print the value as JSON (`true`/`null`, not Python's `True`/`None`:
`jq` and scripts eat the output, without the flag a readable repr goes).
The transport — `adb_ws` (WebSocket on stdlib): fragmentation of long answers and
ping/pong are already accounted for in it.

`element_rect` is needed when an element is to measure a picture: "where on the snapshot this
cover/button/field lies", to feed coordinates into `image_seam` or
`image_measure` (`image_tooling.md`, §4–5) — without manual vw→px arithmetic.
WebView does not start from the snapshot's top, but lower than the status bar, and the DOM does not
know its height: the function takes it from the system's window list (`dumpsys`, on Android 16 it is
the `ty=STATUS_BAR` line), the raw shift lies in `origin`. The value is
device-dependent: 66 px on the emulator, 91 px on a phone — a miss by this
height means "I measure not there". An app drawing over the whole screen including
the status area will break the correction: in it only `css` is to be trusted.

Asset pages are opened by the `https://localhost/<page>` scheme: on `file://`
the scheme handler does not react, and `chrome://` transitions WebView blocks.
Navigation is asynchronous — `Page.navigate` answers before the page change — therefore
they go through `adb_cdp_navigate`, otherwise the next step will run on the old page
and take it for the new one.

**Navigation completion — by the FINAL address, and the address is not readiness yet.**
The `url_part` needle is compared with the final href after redirects: a needle from the source
page (`auth` on a redirect to `reserve.html`) will never work, and
`TimeoutError` will say so in its message. An exact `href == url` match
counts regardless of the needle: a return to the current page — success (otherwise
"navigation does not work" turned out to be a false 15 s pause). When the address itself
is little — the page lays out its data after the href change — ask with `waitfor`:
`navigate(..., waitfor='document.readyState === "complete"')` or separately
`adb_cdp_waitfor`. A blind `sleep` instead of waiting — a source of flaky
tests: it either waits too much or does not wait out.

`element_shot` spares you manual cropping: instead of "take the full screen and subtract
the status bar" it gives a frame exactly by the element — it is measured by `image_seam`,
`image_rect_seams` and `image_audit` (`image_tooling.md`, §5–6). Chrome takes
whole pixels rounding down, so the `rect` in the answer describes the written
frame (the png's IHDR), not the theoretical `css×dpr` — you must measure by it.

**The page's state — write straight into the bus, do not tap through the editor.**
Apps keep the person's data and modes in localStorage (dia's — the `diaData` key),
and setting them by stages through the secret editor is slower and less
reproducible than writing into the same place the app reads from.
`adb_cdp_storage` puts values as `JSON.stringify` — you must put a dict, not
a ready string: manual escaping of quotes and Cyrillic in a JS expression is
a typical place of breakage. A string value starting with `{` or `[` is
ready JSON text; the function serializes itself, such a value would be encoded
twice, the page would read a string instead of an object and the app would silently
ride off to the bus defaults (an error subtler than an empty screen). The trick is that double
encoding does not fall, it lives, therefore the function refuses it with `ValueError`
before any addressing of the page — pass an object or a parsed
`json.loads` value. The reverse read returns raw strings before any
reload: `reload` is asynchronous and would read a race. After `reload` the app
re-reads the bus at start — the next step (a snapshot, a diff) must let the
page draw itself out.

**The target is chosen by address, not by order.** After a print cycle a second, offscreen
WebView lives in the app (Reserve's — `evod_pdf.html`), and `pages()` sees it
too; "the first page with ws" turns out to be it, navigation into it runs into
`chrome-error://chromewebdata/` and is not cured by repeats — only `adb_app_stop`.
Hence the rule: in multi-target apps any call with a `url_part`, and a blind
empty one — only when `pages()` honestly answers one page. A cold start
is also a race: the app's start page itself rides to the main one after a couple of seconds,
navigation collides with it at that moment — the target is taken from the page list,
the transition itself is repeated.

**A tap — as an event into the page, not a system `input tap`.** SurfaceFlinger gives a system touch
to a window only after a frame it has drawn: a cold, busy WebView holds a click in the queue for 3–5 seconds, and
"pressed — did not open" looks like a
dead listener, although the listener is alive. `adb_cdp_tap` sends
`Input.dispatchTouchEvent` straight into the renderer — into the same queue as `eval` —
and delivery becomes as predictable as a computation. A tap returns screen
pixels (through `adb_cdp_viewport`) — compare with the snapshot.

**The page's origin — by measurement, not a formula.** The shift of WebView's content
to the screen's center (`x0`, `y0`) is not derived from `screen_h − dpr·css_h`:
that formula assumes all the uneaten place is on top, while on a phone
the status bar is on top, the navigation panel at the bottom, and the remainder is divided between
them. `adb_cdp_viewport` takes the rectangle of the largest WebView node from the uiautomator
dump; on the Reserve emulator it is (0, 66) — the status bar, on a phone with
its own panels — its own numbers, and there is no reason to guess them.

## 9. The document save dialog — `tools/system/adb_/adb_doc.py`

| Function | Contract |
|---------|----------|
| `adb_doc_save(save_dir='Download', serial='', timeout=40) -> str` | wait for the system save dialog, press «Зберегти», wait for the file; return the path on the device |

The app does not give the file itself: it raises `CREATE_DOCUMENT` — and the screen
is taken by `com.google.android.documentsui`, someone else's window with its own captions
(in Ukrainian — «Зберегти») and its own markup. The order `adb_doc_save` checks at every
step: documentsui took the focus (is it even not our screen?), the save button
was found among the nodes, the file appeared and was finished writing. Pressing "somewhere bottom
right" is forbidden: **a tap past the dialog's buttons is a cancel**, it closes silently and without
a trace, and the app may not send a repeated `CREATE_DOCUMENT`.

A file in `Download` shows zero length before it is finished writing:
`MediaStore` registers the row before the bytes are ready. Settling — by two
matching `(size, mtime)` measurements in a row with a nonzero size; a single
`size > 0` catches an empty file. If such a file already was there — documentsui asks
about replacement, and «замінити» is pressed here too.

CLI: `python3 -m adb_.adb_doc save --dir Download`.

## Rakes

1. **`logcat` without `-d` never finishes** — the command hangs until the timeout, and the caller
   waits. In the module `-d` stands in every command; your own command past the module — install it yourself.
2. **`input text` does not know Cyrillic and emoji** — it sends keypresses of the current layout, and
   they are not in it: gaps or junk will travel to the device. The module refuses out loud, not
   printing the spoiled thing. Non-ASCII input is done by a separate receiver keyboard (IME)
   installed onto the device and assigned for the work's duration.
3. **The arguments of `adb shell` are parsed by the shell on the device, not Python** — adb joins
   them into one line. A space in the text tears the argument in half, `$` substitutes a phone's
   variable, a quote breaks the command. Everything that goes into `adb shell` is escaped by
   `sh` rules.
4. **The `uiautomator` dump falls through on animation** ("could not get idle state") — a transition
   between screens is shorter than a second, and the attempt lands exactly on it. It is cured not by the number
   of attempts but by a pause between them; in the module this is already done.
5. **A tail `UI hierchary dumped to: …` is appended to the dump** (yes, with a vendor typo) —
   it is not part of the XML and breaks parsing. It is cut out by parsing from `<?xml` to the last
   `</hierarchy>`.
6. **`am start` and `monkey` report a failure with a zero return code** — "Error:" and
   "No activities found to run" lie in the ordinary output. Checking the return code
   is not enough, one must look at the text.
7. **`force-stop` of someone else's app puts out the screen a person is looking at** — on a shared
   device this is noticeable. It makes sense to stop what you launched yourself.
8. **The journal filter by app requires a running app** — logcat picks lines by process number, and an
   unstarted one has none. A crashed app is filtered not by package but through
   `adb_log_crash()`.
9. **A wrapper opens a nonexistent page with a system error dialog** — an address that exists
   on the site but not in the app's assets raises an "Application Error" window from the wrapper.
   The dialog is a separate window: it takes touches and is visible
   on snapshots, while the "navigation" behind it seems to work. Before a transition they check that the
   page exists in the app.
10. **A system `input tap` reaches a window only after a drawn frame** —
     a cold or busy WebView holds a touch in the SurfaceFlinger queue for 3–5
     seconds: the listener is alive, the press was handled, but "not at once", and the check
     "tapped — it opened" turns into an irresolvable race. In WebView a tap is delivered
     by a CDP event (`adb_cdp_tap`), the native one stays for screens without debugging.
11. **A tap mid-animation hits a neighbor** — the Reserve curtain rides 0.28 s, and
     the button's center during that stands where the dimming backdrop still lies: a tap
     on it closes the curtain. A waiting test compares the target's rectangle twice and
     starts moving when the measurements matched.
12. **The DevTools socket is born later than the activity** — `adb_app_wait` returns
     as soon as the activity appeared, while `webview_devtools_remote_<pid>` is silent
     or drops the connection for another second or two. A direct `adb_cdp_connect` call
     right after start — a race that does not exist inside the module; repeat the connection.
13. **A picker that settled after a canceled save holds the screen** — documentsui
     on top of WebView breaks the background page's loading (that one rides off into
     `chrome-error`) and does not let `adb_app_start` bring the app forward.
     Before a scenario — `adb_app_stop('com.google.android.documentsui')`.
14. **A dark emulator screen — taps into the dark** — without power the display goes out
     in a minute, the invisible WebView rides the load into `chrome-error`, and all checks
     after this lie. `svc power stayon true` on the emulator — once, forever.
15. **Direct CDP calls without `url_part` take the first page from the list** — but after
     a print cycle it is the offscreen page of the printing WebView; `eval` on it runs
     over someone else's DOM ("null.classList" where the element exists). A multipage
     app — always with an address proviso.
16. **`install -r` does not reset the WebView HTTP cache** — a reinstalled APK
     opens with the old webp inside: the tone measurements are compared not with the bytes
     in the package. It is cured by `adb_app_clear` (emulator only, `confirm=True`), after
     which the app is raised at once by `adb_cdp_restart`; on a user's phone
     data is never erased.