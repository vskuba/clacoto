# adb_emulator — bring up an AVD and keep it awake

> The emulator boots long before it is usable, and falls asleep between checks. `adb_emu` waits for a real boot, wakes the screen and lifts the keyguard, and shuts the AVD down.

Search: start android emulator headless, wait for emulator boot completed, wake android emulator screen, stop android emulator avd

## 1. Purpose

`adb_emu` manages an Android Virtual Device when there is no physical phone. `up` launches the AVD headless and waits for `sys.boot_completed`; `ready` wakes the screen, disables sleep and lifts the keyguard; `sleep` returns power management to the system; `kill` switches the emulator off.

The wait matters: `adb wait-for-device` returns while the boot animation is still running, and a screenshot taken then is not the application.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_emu up shop_avd
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_emu up shop_avd --window
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_emu ready --serial emulator-5554
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_emu sleep --serial emulator-5554
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_emu kill shop_avd
```

The AVD name is positional. `--window` opens the emulator window; the default is headless with software rendering.

## 3. How it works

`adb_emu_up` starts the emulator in its own session and polls until `sys.boot_completed == 1` and the device answers. Headless mode uses `-gpu swiftshader_indirect`. It looks for the emulator binary in `PATH` and in the standard SDK locations (`ANDROID_HOME`, `ANDROID_SDK_ROOT`). An already running AVD with the same name is reused and its serial returned. The result is `{'serial', 'started', 'log'}`; `started` says whether this call launched the process, and `log` is the path to the emulator log. Before boot, `getprop` returns empty and `uiautomator` fails — that is the boot, not a broken device.

The status bar and navigation panel heights belong to the device and the Android version, not to the screen size: a phone on Android 11 measures 91 px and 123 px, an emulator on Android 16 measures 66 px and 66 px. Pixel comparison is meaningful only within one device and one Android version; a baseline taken on one frame shifts by itself on another.

`adb_emu_ready` runs the wake sequence, sets `svc power stayon true` and lifts the keyguard with `wm dismiss-keyguard`. `adb_emu_sleep` restores the system default with `svc power stayon false`. `adb_emu_kill` sends `adb emu kill` and waits for the serial to disappear.

## 4. Known problems

- **A cold boot takes minutes.** The wait ceiling is several minutes; a timeout means the emulator is stuck, not merely slow.
- **The emulator sleeps while idle.** Call `ready` before a screenshot series; a black frame is often a sleeping screen, not a rendering bug.
- **`stayon` keeps the display draining.** It is for the duration of the checks; call `sleep` afterwards to return power management to the system.
- **A booting emulator gives empty `getprop` and failing `uiautomator`.** Do not treat that as a broken shell; wait for `sys.boot_completed == 1`.
- **The AVD must exist.** The module launches a named AVD; it does not create one or install a system image.
- **Headless has no window.** Use `--window` when a human needs to see the emulator; the headless mode is for checks.
- **Kill is forceful.** `adb_emu_kill` ends the emulator and every application in it; unsaved state in the AVD is lost.
- **Different AVDs have different system panel heights.** Pixel baselines are not comparable across images and Android versions.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          aeb4a41e
adb_emu       084fa642  unverified
-->
