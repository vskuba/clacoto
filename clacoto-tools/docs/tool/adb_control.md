# adb_control — read the screen map, tap, type and manage apps

> Acting on a device starts with the UI dump, not with a coordinate from a picture. `adb_ui` gives the element tree and the tap point, `adb_input` sends the gesture, and `adb_app` starts, stops and inspects an application.

Search: tap android element by label, dump uiautomator screen map, type text on android device, start and stop app over adb

## 1. Purpose

`adb_control` is the action layer: find a control by its label, tap its tap point, scroll, type, press a key, and manage the application package. `adb_ui` is the map; `adb_input` and `adb_app` are the hands.

The rule is “label first”: a coordinate from a viewed screenshot is from a shrunken copy and misses. A vision model describes a button faithfully but places it approximately, and a miss looks the same as a hit because the screen changed. `adb_ui_find` returns the bounds and the tap point from the live dump without a model turn. Vision stays for canvas, WebView and other screens whose tree has no text.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_ui map
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_ui find 'Sign in' --exact
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_ui wait 'Continue' --timeout 15
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_input tap-on 'Sign in'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_input text 'hello@example.com'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_app start com.example.app
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_app stop com.example.app
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_app current
```

`--serial` selects the device. `adb_input swipe X1 Y1 X2 Y2 --ms 300` and `adb_input scroll down --part 0.6` cover gestures; `adb_input key BACK` and `adb_input wake-full` cover the system keys and the wake ritual.

## 3. How it works

`adb_ui_dump` reads the accessibility XML (three tries by default), `adb_ui_nodes` turns it into rows with text, class, bounds and a tap point. `adb_ui_find` and `adb_ui_wait` pick a row by text; `adb_ui_text` prints the screen as text. A `tap` point is the nearest clickable ancestor, not the middle of the label: the text and icon often sit inside a wrapper that has neither text nor description. A node with bounds `[0,0][0,0]` is not junk: bottom-tab captions can look like that, with the size on the wrapper; their coordinate comes from the ancestor. Matching checks label, description and id case-insensitively; an exact match wins, and among equals the smaller area wins.

`adb_input_tap` sends a tap at a point; `adb_input_tap_on` combines wait and tap and returns the element that was hit, so a repeated label in a title and on a button is visible. `adb_input_swipe` becomes a drag when it lasts over a second. `adb_input_scroll` uses a fraction of `adb_screen_size` and keeps away from the edges, where the system claims the gesture as back or the shade. `adb_input_text` types into the focused field and accepts ASCII only; `adb_input_key` maps a name to an Android key code and accepts `BACK`, `HOME`, `ENTER`, `DEL` and `APP_SWITCH` with or without the `KEYCODE_` prefix. `adb_input_wake` wakes the screen but does not lift the lock. `adb_input_wake_full` wakes the screen, dismisses the lock and the shade, goes home and returns `{'awake', 'focus', 'shade'}`; `shade=True` means the shade still holds the focus and a tap is too early. `adb_input_stayon` sets `svc power stayon` and must be switched back off when the work is done.

On HyperOS and MIUI a single `WAKEUP` does not wake from `Dozing`; `wake_full` presses `POWER` until `mWakefulness=Awake`, repeats `cmd statusbar collapse` with a pause and adds an upward swipe, because `mCurrentFocus` can stay on the AOD window or the shade even when `mFocusedApp` is already the launcher. A sleeping screen drains half of a series; set `stayon` for the run and restore it yourself.

`adb_app_start` launches the package (or an explicit activity); `adb_app_wait` polls until the package owns the foreground; `adb_app_current` returns `{}` when no window has focus, such as a locked or sleeping screen; `adb_app_list` hides system packages by default; `adb_app_version` reads the version and install dates; `adb_app_install` installs an APK and decodes a downgrade, a foreign signature or a cancelled install into a hint; `adb_app_pull_apk` pulls the base and every split package back for inspection (`apk_inspect`), with the base first and an optional output directory (default `/tmp/apk`); a package with no APK path raises `RuntimeError`. `adb_app_stop` force-stops without clearing data. `adb_app_clear` erases application data and needs `--confirm`; without it the call raises `ValueError` before any adb call. It is needed after an APK reinstall because `install -r` keeps the WebView cache and the page can still serve an old asset.

A whole run is a loop: clear the log, start the app and wait, read the map, tap by label, wait for the next screen, and on `TimeoutError` print the map and the crash buffer. `adb_ui_wait` raises `TimeoutError` rather than returning false, so a screen that never opened cannot be mistaken for a success. After a failed step, read the crash buffer first and then the log with the package and `level='E'` (`adb_log`). The checklist is: `adb devices`, map, scroll or check the current app or switch to vision, tap by label, wait for the next screen (or use `adb_step` to compare), then read the crash and error log.

## 4. Known problems

- **Not every application exposes a tree.** A Flutter release build can return an empty dump while the screen is alive; switch to vision (`adb_screen_describe`), not to a deeper dump.
- **A tap at the top edge opens the notification shade.** Keep a margin from the screen boundary and close the shade with `BACK` before retrying.
- **Text input needs focus.** Tap the field first; `adb_input_text` types into whatever has focus.
- **The keyboard covers the next control.** Close it with one `BACK` (not two; the second leaves the screen).
- **A system dialog steals the focus.** `adb_app_current` names the owner; believe it rather than the screenshot.
- **`clear` is irreversible.** It wipes application data to a fresh install; use it only with `--confirm` and only when that is the intended test. On a user's phone, never erase the data: accounts and local files do not come back.
- **The uiautomator dump fails during an animation.** “Could not get idle state” is healed by a pause between retries, not by retrying faster. The dump also has a vendor tail `UI hierchary dumped to: …` (with the typo); the module parses from `<?xml` to the last `</hierarchy>`.
- **`am start` and `monkey` can report failure with exit code zero.** The text says “Error:” or “No activities found to run”; check the output, not only the code.
- **`adb shell` arguments are parsed on the device, not by Python.** A space splits the argument, `$` substitutes a phone variable and a quote breaks the command; the module escapes by shell rules. A space in text passed to `input text` is not the only hazard.
- **`force-stop` of a foreign app dims the screen a person is looking at.** Stop what you started yourself.
- **The wrapper opens a system error dialog for a missing page.** An address that exists on the site but was not packed into the app's assets shows “Application Error” over the WebView; the dialog intercepts touches while navigation behind it appears to work.
- **A system `input tap` waits for a drawn frame.** On a cold or loaded WebView the touch can sit in the SurfaceFlinger queue for 3–5 seconds; use CDP `adb_cdp_tap` for a WebView tap, and keep the system tap for screens without debugging.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          506d918e
adb_app       0f0c7201  unverified
adb_input     ac67479e  unverified
adb_ui        9b8b8b9a  unverified
-->
