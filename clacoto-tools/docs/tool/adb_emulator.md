# Mobile emulator — a device without a phone

> The emulator is raised by `adb_emu_up()` and woken up right away by
> `adb_emu_ready()`: between checks the emulator falls asleep, and a broken
> screenshot looks plausible. Pixel baselines of different devices and Android
> versions are not comparable with each other — because of the system panels'
> height.

## 1. The lifecycle — `clacoto_tools/adb_/adb_emu.py`

| Function | Purpose |
|---------|------------|
| `adb_emu_up('name')` | start the AVD and wait for a real boot; returns `{'serial', 'started', 'log'}`; already running — the same serial, not a second instance |
| `adb_emu_ready()` | wake the screen, disable sleep, dismiss the keyguard |
| `adb_emu_sleep()` | give power management back to the system (undo `stayon`) |
| `adb_emu_kill(name='name')` | shut down and wait until it disappears from `adb devices` |

CLI: `python3 -m clacoto_tools.adb_.adb_emu up name | ready | sleep | kill name`.

`up` waits for `sys.boot_completed == 1`, not for `adb wait-for-device`: the
transport comes up noticeably earlier than the system, and commands before the
end of boot return empty answers or fail. The headless launch runs with
`swiftshader` — a software GPU: the frame does not depend on the host's video
driver, and a check that passed on one machine is the same on any.

## 2. Screen sleep — the main spoiler of checks

The emulator dims the brightness and falls asleep at any inopportune moment —
between two screenshots, between a tap and a capture. The consequence is more
subtle than the fact itself: the frames come out dimmed or black, and a check
comparing them with the reference takes a broken screenshot for an ordinary one
or plays tricks with the diff. The symptom — the same md5 of two knowingly
different screenshots.

The rule: before a run — `adb_emu_ready()` (wake up, `svc power stayon true`,
`wm dismiss-keyguard`), after — `adb_emu_sleep()`. On a live phone `stayon` is
not left on: it drains the screen on every run; power management goes back right
as soon as you are done.

## 3. Panels and pixel baselines

The height of the status bar and the navigation panel is a property of the
device **and** the Android version, a measured value, not a constant:

| Device | Screen | Status bar | Navigation panel |
|------------|-------|-----------|------------------|
| phone, Android 11 | 1080×2400 | 91 px | 123 px |
| emulator, Android 16 | 1080×2400 | 66 px | 66 px |

Hence the rule: **pixel comparison of screenshots makes sense only within one
device and one Android version.** The page baseline (the frame the margins and
coordinates are counted from) is taken on the device where the page is checked.
"A hole at the bottom on the emulator but not on the phone" is not a layout
defect but a panels' difference; and conversely, a page fitted to one frame will
shift by itself on another device.

## 4. Checklist "raise the emulator and check"

1. `adb_emu_up('name')` — wait for the return (no sooner): boot is not complete.
2. `adb_emu_ready()` — before the first frame is taken.
3. Then work like with an ordinary device: `adb_app_start`, `adb_ui`,
   `adb_step_*`; WebView content — `tool/adb_control.md`, § 8.
4. On completion: `adb_emu_sleep()` if the device is not destroyed, and
   `adb_emu_kill(name='name')`.

## Pitfalls

1. **A sleeping emulator passes broken screenshots for real ones** — a dimmed or
   black frame is indistinguishable from a dark theme; the same md5 of different
   screenshots is the sure sign. Healed by `adb_emu_ready()` before the run.
2. **`adb wait-for-device` returns before the end of boot** — the transport is
   earlier than the system; empty `getprop` and failing `uiautomator` in the
   first half minute — that is it. One waits for `sys.boot_completed == 1` (in
   `adb_emu_up` it is already done).
3. **The keyguard eats the first touches** — the tap goes to the unlock screen,
   the scenario presses "into nowhere", but looks quiet from the outside.
   `adb_emu_ready()` dismisses it.
4. **Different devices/versions — different panels** — the page "shifts" by tens
   of pixels when moved between them; compare pixels only within one baseline
   (§ 3).
