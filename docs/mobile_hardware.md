# Mobile hardware — the hardware is read from the device, not memorized by heart

> The resolution, density, Android version and "where is the screen's edge here" are facts of the specific
> device and machine, and the agent's memory and the past session's notes age out silently.
> Before counting coordinates the passport is taken with the commands of section 1; this file is about
> **how to get facts and how not to err using them**. What to look with (`adb_`,
> `ai_vision`) — `mobile_device.md`; how to press (`adb_ui`, `adb_input`) — `mobile_control.md`.

## 1. The passport: take once per session

```bash
python3 -m adb_.adb_ info       # model, Android, resolution, density — at once, from a live device
```

Or `adb_device_info()` from code (`mobile_device.md`). Without clacoto — bare adb,
there the connection check too (`adb devices -l`): `getprop ro.product.model`,
`getprop ro.build.version.release`, `wm size`, `wm density`.

| Fact | Command | Why |
|------|---------|-------|
| Resolution | `wm size` | screen shares in gestures are counted from it |
| Density | `wm density` | the dp ↔ px conversion, target estimates (section 3) |
| Android version | `getprop ro.build.version.release` | the behavior of system dialogs and permissions differs |

Unit conversion: `px = dp × density / 160`. At `density 480` a finger target of 48 dp is
144 px; on another phone the same 48 dp are other pixels, a hardcoded number from a past
session means someone else's screen.

`wm size` with scaling on gives two lines — the **last named** one holds (`Override`),
the physical one only describes it.

## 2. The screen: do not take coordinates from your eyes

A device snapshot is viewed through a tool that **squashes the frame** (to see
1080×2400 whole means to see it at a reduced scale). A coordinate taken
by eye from the viewed picture is from another system:

```text
❌  "the button is roughly at (540, 1900)" — by the viewed image
✅  coordinates from the dump's `bounds` (`adb_ui`) or an honest re-count by the known scale
```

It is allowed to re-count only a scale known exactly (the source frame's and the
received one's sizes), not "looks close by eye". More reliable — do not count at all: the press
point by a caption is given by `adb_ui_find`, and for what is not in the tree (a picture without
a caption) there is a crop in native pixels — `adb_crop` with a reverse re-count through
`adb_crop_point` (`mobile_steps.md`). Pixel measurements (the boundaries of pills and bands)
are done over **a file at native resolution** with a library, not over a viewed picture.

## 3. Input: target, edge, gesture

- **Target.** Estimate the goal's size before the tap: 48 dp in this phone's pixels
  (section 1). A point 10 px from an element's edge is a miss outwardly indistinguishable from
  a hit; the check is comparing the screens before and after (`adb_state_diff`).
- **Edge.** A gesture started right at the screen's top or bottom border is taken by
  the system: instead of the expected one — the notification curtain or the navigation panel. An indent is mandatory.
- **A swipe ≠ a tap.** A long swipe over a carousel flips a card, over the edge —
  switches a tab. A "scroll the list" gesture in the area where a carousel lives
  leads to someone else's screen; scrolling is set inside the list and short.

## 4. System interceptors: they silently break the scenario

| Interceptor | Symptom | What to do |
|-------------|---------|------------|
| Notification curtain | a tap into the top band opened not an element but the curtain | close it (`KEYCODE_BACK`), tap lower; the indent — section 3 |
| Lock / screen gone dark | `mCurrentFocus` is empty | wake it (`adb_input_wake`), unlock |
| Sleep during long work | dumps and taps are "inaudible", the screen is dark | `adb shell svc power stayon true` for the session's duration, on completion — `false` |
| "Open with" dialog | an external link led out of the app into a system chooser | this is not the app's error; close ("Скасувати"), count the link a scenario dead-end |
| Keyboard | the field is visible, a tap on it does not work — under you there is a keyboard | fold it (`KEYCODE_BACK` once closes the keyboard, not the screen) |
| Biometrics / a system dialog on top | the focus is foreign, taps go into the dialog | `adb_app_current` names the focus's owner — believe it, not the screenshot |

## 5. The interface tree: not every app gives it

`uiautomator`/`adb_ui` sees the tree of WebView and native apps — on Flutter in a
release build the tree is empty, and this is not an adb breakage. An empty dump with a live screen is
a sign to switch to vision (`adb_screen_describe`, `vision_llm.md`), not to dig
deeper into the dump. Dart VM Service is unavailable in release — "turn on semantics" from the app's
code is impossible.

## 6. The build toolchain: facts from the machine, habits — into the project

SDK paths, JDK and node versions belong to the machine, are shared between projects, but still
are read, not recalled:

```bash
java -version && node -v && cordova -v 2>/dev/null
echo "${ANDROID_HOME:-not set}"      # the SDK path: read from the environment, do not remember
```

Project specifics (which JDK a specific wrapper requires, where the artifact is put)
are in the project's documentation; here — only the way to get the facts.

## A checklist "a new phone or a new session"

1. `adb devices -l` — the connection and the serial.
2. `wm size` + `wm density` — this session's resolution and density.
3. `svc power stayon true` — for the duration of long work.
4. Coordinates — only from the dump (`adb_ui`), not from a viewed picture.
5. After every action — a state comparison (`adb_state_diff`, `mobile_control.md`).

## Rakes

1. **"Coordinates from your eyes" miss by 100–200 px** — the viewed snapshot is squashed, the eye
   measures a reduced copy; taps fall into the gaps between lines, while the dump at that
   looks like "the same screen". Coordinates — from `bounds`, measurements — over a file at native
   resolution.
2. **Hardcoded numbers of someone else's screen** — "crop from the top 110 px" from one phone
   is voided on another; before the cut `wm size`, and the numbers — into the project, not into the common one.
3. **`Override size` is above `Physical`** — whoever took `wm size`'s first line counts
   from a non-working resolution; the last named one holds.
4. **A curtain instead of a button** — the screen's top band belongs to the system; a tap into it
   does not reach the app, and the miss looks like "the button is not pressable".
5. **A swipe-carousel** — a long swipe over a card's area flips it or
   goes into a tab; the "scroll" is lost, the state changes to not the awaited one.
6. **An empty dump with a live screen** — Flutter release without semantics; digging the dump
   is useless, vision is needed.