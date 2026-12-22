# adb_rec — record the screen and cut the mp4 into frames

> A screenshot catches one moment; transitions live in the movement. `adb_rec` records with an action in the middle, breaks the finished mp4 into frames at chosen times, makes a contact sheet and compares two recordings at the same moments.

Search: record android screen with an action in the middle, break screenrecord mp4 into png frames, contact sheet of a phone recording, compare two screen recordings side by side

## 1. Purpose

`adb_rec` records the device screen with `screenrecord`, performs a shell action during the recording, and dissects the finished file. It answers “what flashed between these two screens” and “does the clone behave like the original”.

It requires `ffmpeg` on the machine for frames, sheets and comparisons. The recording itself uses the device `screenrecord`; the duration is capped at 180 seconds.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_rec record /tmp/demo.mp4 --seconds 8 --during 'input tap 540 1200'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_rec frames /tmp/demo.mp4 --out-dir /tmp/frames --times 0.5,1.5,2.5
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_rec sheet /tmp/demo.mp4 --out /tmp/sheet.png --fps 2 --cols 5 --cell-width 270
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_rec compare /tmp/a.mp4 /tmp/b.mp4 --out /tmp/cmp.png --times 0.5,1.5 --labels original,clone
```

For `record` the mp4 path is positional. `frames` takes `--times` or `--fps`; `sheet` takes `--fps`, `--cols` and `--cell-width`; `compare` takes `--labels`.

## 3. How it works

`adb_rec_record` starts `screenrecord` with `--time-limit` (`ADB_REC_LIMIT` = 180 seconds, the device maximum), waits `ADB_REC_START_DELAY` before the action, runs the `--during` command on the device, lets the recorder finish and only then pulls the file. `screenrecord` appends the `moov` header on `SIGINT` or when the time limit runs out; a file pulled earlier is broken. The temporary device file is removed in every outcome. The result includes `recorded`, the duration from ffprobe; if the process lived much less than ordered and the file is short, the call fails with a clear error.

`adb_rec_frames` runs `ffmpeg` at the requested times or at a frame rate. Exact seeking is `-ss` after `-i`: screenrecord has key frames about once a second, and a fast seek before `-i` would return a neighboring key frame. Time mode names frames by time (`f0.50.png`); fps mode names them by ordinal (`f-0007.png`). `adb_rec_sheet` samples frames in one decoding pass with `fps` and `scale`, glues them with Pillow, pads an incomplete last row with black and labels every cell with `t=…`; ffmpeg's `tile` filter has no flush for an incomplete row and would silently lose the recording's tail. Frames beyond `ADB_REC_SHEET_MAX_ROWS` rows are thinned by lowering fps automatically. `adb_rec_compare` puts the two recordings side by side at the same timestamps, with labels under the columns and plaques of different colors so the eye collects the pairs before reading the text; `cell_width` defaults to 270 px.

## 4. Known problems

- **An early pull breaks the mp4.** The module waits for `screenrecord` to exit; do not interrupt it or pull the file from another shell.
- **The first action can fall before the first frame.** `screenrecord` starts with a delay; the module waits before running `--during`, so put the action there, not in a parallel command.
- **A short file can be a device quirk.** HyperOS after a USB reconnect stops `screenrecord` after about 0.3 seconds; the process lived long but the file is short. Check the duration together with how long the process lived, and fall back to `adb_burst launch PACKAGE` plus `timeline`. A static screen also yields a short metadata duration, so length alone is not a verdict.
- **The recording is darker than the screen.** screenrecord writes neither the hex values nor what the eye sees; measured background `#747f8a` was recorded around (91, 99, 108), a light glyph `#989898` around (94, 102, 113). Compare recording against recording, never against hex.
- **`FLAG_SECURE` windows are recorded black.** Banks, password managers and biometric dialogs leave black frames; this is a protected window, not corruption. Check the app and the map instead of recording again.
- **The launcher shows its icon before the app starts.** On MIUI/HyperOS a system start window with the launcher icon appears first; “a black square at start” comes from that window, not from the splash settings.
- **Two devices need `--serial`.** adb refuses with “more than one device/emulator”; the serial is mandatory when an emulator is also connected.
- **`ffmpeg` is a system dependency.** Its absence is reported as an error, not silently replaced; frames, sheets and comparisons all need it.
- **The device ceiling is 180 seconds.** Longer work needs several recordings or another tool.
- **A recording of a sleeping screen is not evidence.** Call `adb_emu_ready` or wake the device before recording.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          38b72188
adb_rec       5c80a990  unverified
-->
