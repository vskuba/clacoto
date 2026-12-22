# adb_hardware — read the device facts, cut at native pixels

> Resolution, density and Android version belong to the device, not to memory. Read them first, then use `adb_crop` when a reader needs a full-size piece of the screen instead of a downscaled shot.

Search: android device resolution and density, crop a phone screen at full size, convert crop coordinates back to screen, hardware facts of the device

## 1. Purpose

This page covers the two hardware questions: what the device reports about itself, and how to cut a native-resolution crop of an element that a vision reader cannot resolve in a full screenshot. The passport comes from `adb_` (`adb_device_info`, `adb_screen_size`); the crop comes from `adb_crop`.

Do not take coordinates from a viewed screenshot: the viewer shrinks a tall frame, and a tap from the shrunken copy lands between rows. Coordinates come from `adb_ui` bounds, or from `adb_crop` plus `adb_crop_point`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_ info
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_crop on 'Code' --out /tmp/code.jpg --pad 24
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_crop part bottom --out /tmp/bottom.jpg
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_crop box 100 200 500 700 --out /tmp/box.jpg
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_crop point 60 40 --box 100,200,500,700 --seen 200x250
```

`--source` cuts an already saved shot instead of taking a new one. `on` searches the label in the UI dump; `part` takes a named area (`top`, `bottom`, `left`, `right` or `center`); `box` takes `x0 y0 x1 y1`; `point` maps a point on the crop back to screen coordinates; `describe` sends the crop to a vision model.

## 3. How it works

`adb_device_info` reads model, Android version, resolution and density. `adb_screen_size` returns `(width, height)`. On a scaled display `wm size` prints a `Physical size` line first and an `Override size` line below it; the last named line is the one in effect, so taking the first line computes from a resolution that is not in force. `px = dp × density / 160`, so a 48 dp target is 144 px at density 480 and a different number on another phone. Without the module the same facts come from `getprop ro.product.model`, `getprop ro.build.version.release`, `wm size` and `wm density`.

`mCurrentFocus` names the window that receives touches; an empty value means a locked or dark screen, not a broken dump. A notification shade closes with `KEYCODE_BACK`; a system “Open with” dialog is not an application error, close it and treat the link as a dead end. The keyboard can cover the field that is visible; one `KEYCODE_BACK` closes the keyboard, not the screen. Biometrics or another system dialog own the focus even when the application is still visible underneath.

`adb_crop_on` takes the element bounds from the UI dump, adds the pad and cuts the region from a fresh screenshot. `adb_crop_box(box, ...)` cuts a rectangle and trims whatever sticks past the screen edge. `adb_crop_part` uses screen fractions. `adb_crop_point` takes the crop box and the size the reader saw (`--seen`) and returns the point in original screen pixels. `adb_crop_describe` reads the crop with the same vision model as `adb_screen_describe`, but the model sees only the crop.

## 4. Known problems

- **A baked-in pixel number is from another phone.** Read `wm size` and `wm density` each session; a margin of “110 px” is not portable.
- **The top strip belongs to the system.** A tap near the top edge opens the notification shade instead of the application; keep a margin and close the shade with `BACK`.
- **Swipe is not scroll.** A long swipe over a carousel flips a card or switches a tab; keep a list scroll short and inside the list.
- **The UI tree can be empty on Flutter release.** That is not an adb failure; use vision on the screen or a crop instead of digging into the dump.
- **The system dialog steals focus.** `adb_app_current` names the owner; believe it, not the screenshot.
- **A reader still sees a crop at reduced size.** A 1080×2400 screen can arrive as 922×2048, about a 1.17 multiplier; pass the size the reader actually saw to `adb_crop_point`, because without it the back-conversion is wrong.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e7c55970
adb_crop      ef002851
-->
