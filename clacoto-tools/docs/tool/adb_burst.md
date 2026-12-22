# adb_burst — timed screen frames for speed and launch measurements

> A single screenshot answers “what is on the screen now”; a speed question needs frames with honest timestamps. `adb_burst` takes a series, marks dark frames and turns the series into a timeline table.

Search: measure app launch speed with adb frames, timed android screenshots series, burst capture of the phone screen, frame timeline for android animation

## 1. Purpose

`adb_burst` captures `n` frames at an interval and records the real arrival time next to every frame. It has two scenarios: a running ticker (frames at equal intervals) and an application launch (stop, capture, start, capture). `adb_burst_timeline` turns the frames into a table of the dark content box and control-point colours per frame.

Use it when `screenrecord` is unavailable or when a single screenshot cannot tell how long a splash held.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_burst capture --n 12 --interval 3 --outdir /tmp/ticker
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_burst launch com.example.app --n 10 --interval 0.3 --outdir /tmp/launch
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_burst timeline /tmp/launch --band 300 900 0 1080 --probe 540,600
```

`--during` runs a shell line on the device after the first frame. `--activity` names the component instead of the launcher intent. `--probe Y,X` may be repeated. The old call without a subcommand is `capture`.

## 3. How it works

The capture loop writes `frame_%03d.png` and a `t` timestamp taken when the bytes arrive, not when the capture started; the gap between frames is computed from the timestamps, not from `interval × n`. `during` runs once after the first frame, so it is still “before the action”. The same manifest is written as `manifest.json` in the output directory. A frame with `luma < 20` and `std < 2` is marked `dark`, and the speed calculation ignores it. For motion over a series use `image_frames_shift` (`tool/image_frames.md`).

`adb_burst_launch` stops the package, takes a “before” frame, starts it with `am start -n` for an explicit activity or the launcher intent through `monkey`, and records the launch frames; the result carries `package` and `start`. `adb_burst_timeline` scans each frame for the dark content box in the `band` strip, reads the colours at the probe points, and marks `shift` when the box jumps by more than `shift_px` or an object appears or disappears. The row shape is `{'file', 't', 'box': {'w', 'h', 'cx', 'cy'} | None, 'colors', 'shift'}`; the defaults are `luma_max=60`, `min_px=3000`, `shift_px=10`. `adb_burst_timeline_text` prints `+t` from the first frame, `WxH@(cx,cy)`, probe colours and `SHIFT` on changes. The system boundary can be checked against the `Displayed` line in the device log (`adb_log_read`).

## 4. Known problems

- **A short interval lies.** One `screencap` costs up to a second, so the real spread is `interval` plus about a second per frame, and adjacent frames can be byte-equal when the interval is shorter: the transport returns the same buffer, and a shift measurement reports a calm that is not real. For a running ticker keep at least 1.5–2 seconds and check for duplicate bytes; `t` is written for exactly this.
- **The band must be the content area.** For the whole screen, dark status-bar pixels and text shift the box away from any content. On 1080×2400 the measured content strip is `900 1500 250 850`; the CLI example uses its own band.
- **A dark theme is not a sleeping screen.** Dispersion separates a dark application from screen sleep; use the `dark` mark instead of assuming a blank frame means the device is off.
- **Launch timing depends on the device.** A cold launch on a slow emulator is not a hardware measurement; compare like with like.
- **The device may be locked.** Wake and unlock it first (`adb_input_wake_full`); a lock screen is a valid frame but not the application.
- **`screenrecord` can fail silently.** On HyperOS after a USB reconnect it writes about 0.3 s and stops; the burst is the fallback, not an error path. A pair of frames at about 0.3–0.45 s per frame catches a 0.3–0.5 s window.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          2f0efbd6
adb_burst     d3c7f616  unverified
-->
