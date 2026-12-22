# Mobile hardware — the iron is read from the device, not memorized

> Resolution, density, the Android version, and "where the edge of the screen
> is here" are facts of a specific device and machine, while the agent's memory
> and the notes of the previous session grow stale silently. Before computing
> coordinates, the passport is taken with commands from section 1; this file is
> about **how to get the facts and how not to misuse them**. What to look with
> (`adb_`, `ai_vision`) — `tool/adb_device.md`; how to press (`adb_ui`,
> `adb_input`) — `tool/adb_control.md`.

## 1. The passport: take it once per session

```bash
python3 -m clacoto_tools.adb_.adb_ info       # model, Android, resolution, density — at once, from the live device
```

Or `adb_device_info()` from code (`tool/adb_device.md`). Without clacoto — bare
adb, with the link check there too (`adb devices -l`): `getprop ro.product.model`,
`getprop ro.build.version.release`, `wm size`, `wm density`.

| Fact | Command | Why |
|------|---------|-------|
| Resolution | `wm size` | screen fractions in gestures are counted from it |
| Density | `wm density` | dp ↔ px conversion, size estimates of targets (section 3) |
| Android version | `getprop ro.build.version.release` | the behavior of system dialogs and permissions differs |

The conversion of magnitudes: `px = dp × density / 160`. On `density 480` a
finger-sized target of 48 dp is 144 px; on another phone the same 48 dp are
other pixels, and a number baked in from the previous session means a foreign
screen.

`wm size` with scaling enabled returns two lines — the **last one named**
(`Override`) is in effect; the physical one only describes it.

## 2. The screen: do not take coordinates with your eyes

A device screenshot is viewed through a tool that **shrinks the frame** (seeing
1080×2400 whole means seeing it at reduced scale). A coordinate taken by eye
from the viewed picture is from another system:

```text
❌  "the button is roughly at (540, 1900)" — from the viewed image
✅  coordinates from `bounds` of the dump (`adb_ui`) or an honest recomputation by scale
```

Recomputing is acceptable only for a scale known exactly (the sizes of the
original frame and the resulting one), not "looks similar by eye". More reliable
— not to compute at all: `adb_ui_find` gives the tap point by label, and for
what is not in the tree (an image without a caption) there is a cutout at the
original pixels — `adb_crop` with the back conversion through `adb_crop_point`
(`tool/adb_step.md`). Pixel measurements (bounds of pills and bars) are made on
the **file at native resolution** with a library, not on the viewed picture.

## 3. Input: target, edge, gesture

- **Target.** Estimate the size of the target before the tap: 48 dp in the
  pixels of this phone (section 1). A point 10 px from the edge of an element —
  a miss, outwardly indistinguishable from a hit; the check is a comparison of
  the screens before and after (`adb_state_diff`).
- **Edge.** A gesture started right against the top or bottom boundary of the
  screen is claimed by the system: instead of what you expected — the
  notification shade or the navigation panel. A margin is mandatory.
- **Swipe ≠ tap.** A long swipe over a carousel flips the card, over the edge —
  switches the tab. A "scroll the list" gesture in the area where the carousel
  lives takes you to a foreign screen; scrolling is set inside the list and kept
  short.

## 4. System interceptors: they silently break the scenario

| Interceptor | Symptom | What to do |
|-------------|---------|------------|
| Notification shade | a tap on the top strip opened the shade, not the element | close it (`KEYCODE_BACK`), tap lower; a margin — section 3 |
| Lock / dark screen | `mCurrentFocus` is empty | wake it up (`adb_input_wake`), unlock |
| Sleep during a long job | dumps and taps "are not heard", the screen went dark | `adb shell svc power stayon true` for the session, `false` when done |
| "Open with" dialog | an external link led out of the app into a system choice | it is not an app error; close it («Скасувати», "Cancel"), treat the link as a dead end of the scenario |
| Keyboard | the field is visible, a tap on it does not fire — the keyboard is under the finger | collapse it (a single `KEYCODE_BACK` closes the keyboard, not the screen) |
| Biometrics / a system dialog on top | the focus is foreign, taps go into the dialog | `adb_app_current` names the owner of the focus — believe it, not the screenshot |

## 5. The UI tree: not every app gives it up

`uiautomator`/`adb_ui` sees the tree of WebView apps and native ones — on Flutter
in a release build the tree is empty, and that is not an adb failure. An empty
dump with a live screen — a sign to switch to vision (`adb_screen_describe`,
`tool/ai_vision.md`), not to dig deeper into the dump. The Dart VM Service is not
available in release — "enable semantics" from the app's code is not possible.

## 6. The build toolchain: facts from the machine, habits — into the project

SDK paths, JDK and node versions — the property of the machine; they are shared
between projects but are still read, not remembered:

```bash
java -version && node -v && cordova -v 2>/dev/null
echo "${ANDROID_HOME:-not set}"      # SDK path: read from the environment, do not remember
```

Project-specifics (which JDK a particular wrapper requires, where the artifact
goes) live in the project documentation; here — only the way to get the facts.

## Checklist "new phone or new session"

1. `adb devices -l` — the link and the serial.
2. `wm size` + `wm density` — the resolution and density of this session.
3. `svc power stayon true` — for the duration of a long job.
4. Coordinates — only from the dump (`adb_ui`), not from the viewed picture.
5. After every action — a state comparison (`adb_state_diff`,
   `tool/adb_control.md`).

## Pitfalls

1. **"Coordinates with your eyes" miss by 100–200 px** — the viewed screenshot
   is shrunk, the eye measures the reduced copy; taps fall into the gaps between
   rows, while the dump looks like "the same screen". Coordinates come from
   `bounds`, measurements are on the file at native resolution.
2. **Baked-in numbers of a foreign screen** — "crop 110 px from the top" from one
   phone loses its worth on another; before cutting, read `wm size`, and the
   numbers go into the project, not into the shared one.
3. **`Override size` above `Physical`** — whoever took the first line of
   `wm size` computes from the resolution that is not in effect; the last one
   named is the one that counts.
4. **The shade instead of the button** — the top strip of the screen belongs to
   the system; a tap into it never reaches the app, and the miss looks like "the
   button does not press".
5. **Swipe carousel** — a long swipe over the card area flips it or goes into a
   tab; the "scroll" is lost, the state changes to something other than expected.
6. **An empty dump with a live screen** — Flutter release without semantics;
   digging into the dump is pointless, vision is needed.
