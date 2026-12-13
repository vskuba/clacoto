# Mobile emulator — a device without a phone

> The emulator is raised by `adb_emu_up()` and immediately woken by `adb_emu_ready()`: between
> checks the emulator falls asleep, and a broken snapshot looks plausible.
> Pixel bases of different devices and Android versions are incomparable with each other —
> because of the height of the system panels.

## 1. The life cycle — `tools/system/adb_/adb_emu.py`

| Function | Purpose |
|---------|------------|
| `adb_emu_up('name')` | launch the AVD and wait for a real boot; returns `{'serial', 'started', 'log'}`; an already launched one — the same serial, not a second instance |
| `adb_emu_ready()` | wake the screen, disable sleep, remove the keyguard |
| `adb_emu_sleep()` | return power management to the system (cancel `stayon`) |
| `adb_emu_kill(name='name')` | turn off and wait for it to disappear from `adb devices` |

CLI: `python3 -m adb_.adb_emu up name | ready | sleep | kill name`.

`up` waits for `sys.boot_completed == 1`, not `adb wait-for-device`: the transport
comes up noticeably earlier than the system, and commands before the end of the boot give empty
answers or fall. The headless launch goes with `swiftshader` — a software GPU:
the frame does not depend on the owner's video driver, and a check that passed on one
machine is identical on any.

## 2. Screen sleep — the main spoiler of checks

The emulator dims brightness and goes to sleep at any inconvenient moment — between
two snapshots, between a tap and the capture. The consequence is more insidious than the fact itself:
the frames come out dimmed or black, and a check comparing them with
a reference accepts a broken snapshot as an ordinary one or tricks up with the diff. The symptom —
an identical md5 of two knowingly different snapshots.

The rule: before a run — `adb_emu_ready()` (a wake-up, `svc power stayon
true`, `wm dismiss-keyguard`), after — `adb_emu_sleep()`. On a live phone
one does not leave `stayon`: it drains the screen at every run; power management
is returned right when you are done.

## 3. Panels and pixel bases

The status bar's and the navigation panel's height is a property of the device **and** the Android
version, a measured value, not a constant:

| Device | Screen | Status bar | Navigation panel |
|------------|-------|-----------|------------------|
| phone, Android 11 | 1080×2400 | 91 px | 123 px |
| emulator, Android 16 | 1080×2400 | 66 px | 66 px |

Hence the rule: **a pixel comparison of snapshots makes sense only within one
device and one Android version.** The page's base (the frame from which
the indents and coordinates are counted) is taken on the device where the page
is checked. "On the emulator there is a hole at the bottom, but not on the phone" is not a markup
defect but a panel difference; and vice versa, a page fitted to one
frame will shift by itself on another device.

## 4. A checklist "raise the emulator and check"

1. `adb_emu_up('name')` — wait for the return (not earlier): the boot is not finished.
2. `adb_emu_ready()` — before the very first frame is taken.
3. Further work as with an ordinary device: `adb_app_start`, `adb_ui`,
   `adb_step_*`; the WebView content — `mobile_control.md`, § 8.
4. On completion: `adb_emu_sleep()` if the device is not destroyed, and
   `adb_emu_kill(name='name')`.

## Rakes

1. **A sleeping emulator passes off broken snapshots as real ones** — a dimmed or
   black frame is indistinguishable from a dark theme; an identical md5 of different snapshots is
   a sure sign. It is cured by `adb_emu_ready()` before the run.
2. **`adb wait-for-device` returns before the boot is over** — the transport earlier than
   the system; empty `getprop` and falling `uiautomator` in the first half-minute — that
   is it. They wait for `sys.boot_completed == 1` (already done in `adb_emu_up`).
3. **The keyguard eats the first touches** — a tap goes into the unlock screen,
   the scenario presses "into nowhere", but outwardly quietly. `adb_emu_ready()` removes it.
4. **Different devices/versions — different panels** — a page "runs" by tens
   of pixels when moved between them; compare pixels only within one
   base (§ 3).