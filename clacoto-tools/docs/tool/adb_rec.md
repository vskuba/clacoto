# Phone video screen: `screenrecord` with an action in the middle of the recording and frame dissection

> A screenshot catches one moment; transitions between pages and fleeting
> flashes are recorded as mp4: `adb_rec_record` writes the screen with a shell
> action in the middle of the recording, `adb_rec_frames` lays the finished file
> out into PNG frames at the requested times, `adb_rec_sheet` shows the whole
> recording as one grid, `adb_rec_compare` puts two recordings shoulder to
> shoulder at the same moments.
> The tool lives in `clacoto_tools/adb_` (module `adb_rec`), CLI: `python3 -m clacoto_tools.adb_.adb_rec`.

## 1. The mp4 is appended only at the end

`screenrecord` does not hand over a finished container while it writes: the
file's atomicity is the `moov` header appended on `SIGINT` or when
`--time-limit` runs out. A file pulled earlier is broken: ffmpeg will not open
it, and it is unclear whether the recording or the pull is to blame. So the time
ceiling is always set (`ADB_REC_LIMIT` = 180 s — screenrecord's hardware
maximum), and `adb pull` runs only after the adb process has exited by itself;
the temporary file on the device is removed in any outcome.

## 2. The action in the middle of the recording and a pause before it

Recording does not start instantly: the adb process takes about a second to come
up. A tap given in the same second as the recording falls into the silence before
the first frame — and the "checked" scenario silently checks something else.
Between the start and the action — the `ADB_REC_START_DELAY` dwell; the action
itself — one shell string on the device (`input tap 540 2200`, `am start -n …`,
`input keyevent 24`):

```python
rec = adb_rec_record('/tmp/tap.mp4', during='input tap 540 2200', seconds=6, serial=SERIAL)
```

The check that the action is in the frame is by pixels, not by eyes: the
difference between neighboring frames before and after the moment — tens of
millions along the channel (for the volume UI the spike is visible between t=0.8
and t=1.6).

## 3. Frames: exact seeking, not fast

`adb_rec_frames` calls ffmpeg with `-ss` **after** `-i`: screenrecord has key
frames once a second, and a fast `-ss` before `-i` pulls the frame to the nearest
key frame, so the "moment of the tap" arrives at a neighboring one where nothing
happened. Frame names carry the time (`f1.60.png`) — frames are stitched to log
events without eyeball arithmetic. The frequency mode (`fps=`) suits "just take a
look", names like `f-0007.png` are ordinal.

## 4. The sheet of the whole recording and comparing two recordings

A dozen single frames opened one by one loses the sequence: by the fifth you no
longer remember what was "before". `adb_rec_sheet(mp4, out, fps=2, cols=5, width=270)`
returns one png — a grid of all frames, each cell labeled with a plaque with the
time (`t=0.5`): the whole recording reads in one glance — where the transition
started, what flashed between states.

Not ffmpeg's `tile` — not a whim but a lost tail: the filter has no flush for an
incomplete row (in the working build of the option simply does not exist — the
filtergraph is not initialized), meaning the end of the recording, usually the
most interesting, would be lost silently. The module pulls the frames in one
decoding pass (`fps` + `scale`) and glues the rows with Pillow: a row exactly as
long as it needs to be, the incomplete last one padded with black, time labels
drawn right there. Frames beyond `ADB_REC_SHEET_MAX_ROWS` rows are thinned by fps
automatically — the sheet must stay within sight.

`adb_rec_compare(mp4_a, mp4_b, times, out, labels=('A','B'), cell_width=270)` —
the tool for checking "the original against the clone": it takes frames from both
files at the same moments (exact `-ss` via `adb_rec_frames`) and glues them in
pairs; the columns are labeled with plaques of different colors — the eye
collects the pairs before the text is read. The `times` list is the scenario's
control points: the instant of the press, the middle of the transition, the final
state. Colors are measured only recording against recording — see Pitfalls.

## CLI

```bash
python3 -m clacoto_tools.adb_.adb_rec record /tmp/rec.mp4 --serial SERIAL --seconds 6 --during "input keyevent 24"
python3 -m clacoto_tools.adb_.adb_rec frames /tmp/rec.mp4 --times 0.8,1.6,3.0
python3 -m clacoto_tools.adb_.adb_rec frames /tmp/rec.mp4 --fps 2 --out-dir /tmp/frames
python3 -m clacoto_tools.adb_.adb_rec sheet /tmp/rec.mp4 --out /tmp/sheet.png [--fps 2 --cols 5 --width 270]
python3 -m clacoto_tools.adb_.adb_rec compare /tmp/a.mp4 /tmp/b.mp4 --times 0.3,0.8,1.4 \
    --labels 'original,clone' --out /tmp/cmp.png [--cell-width 270]
```

## Pitfalls

1. **Pulling before the end of the recording — a broken mp4**: `moov` is appended
   on `SIGINT`/timer; pull only after the adb process has exited.
2. **An action in the first second is not captured** — recording takes about a
   second to come up; a dwell between the start and `during`, otherwise "checked"
   means "not recorded".
3. **The 180 s ceiling** — the device does not record longer; a long scenario —
   several recordings, not one.
4. **`ffmpeg` is a system package** (like poppler in the PDF generator): its
   absence is a separate `FileNotFoundError`, not a quiet failure; it cannot be
   installed with a pip wheel.
5. **Two devices without `--serial`** — adb fails with "more than one
   device/emulator"; the serial is mandatory when an emulator is also connected.
6. **The recording is darker than the screen** — screenrecord writes not the values
   set in hex and not what the eye sees: display tinting is printed over. A
   measured background `#747f8a` (116,127,138) is recorded roughly as (91,99,108),
   a light glyph `#989898` — as (94,102,113). So the color in transition checks —
   only "recording against recording", never "recording against hex": the
   difference between two recordings of one screen is smaller than the system
   shift and cannot be compared head-on.
7. **Windows with `FLAG_SECURE` are recorded black** — banks, password managers,
   biometrics dialogs: screenrecord has no right to capture their pixels. Black
   frames inside a recording — not file corruption and not a parsing error, but a
   sign of a protected window; "the recording went dark" in the middle of a
   scenario is checked with `adb_app_current` and the screen map, not with a
   repeated recording.
8. **The launcher shows the icon before the app starts** — MIUI/HyperOS draws a
   system start window with the launcher icon in the center before the app's first
   frame: "a black square at start" is healed by the launch icon (and its
   background), not by splash settings — the splash window comes later. The start
   window is visible at the first moments of `compare` and at the very top of the
   `sheet`.
9. **HyperOS silently cuts the recording at ~0.3 s after a USB reconnect** — no
   permission dialog on screen, adb rights are not involved, re-plugging is
   useless. `adb_rec_record` returns `recorded` (the duration by ffprobe) and
   fails with a clear error if the process lived noticeably less than ordered and
   the file is short; a short mp4 on its own is not a verdict (a static screen
   gives a small duration even with a healthy recording, the emulator writes 0.7
   from 2 s — what decides is the pair "how long the process lived + length"). The
   fallback is a series of frames: `python3 -m clacoto_tools.adb_.adb_burst launch PACKAGE` +
   `timeline` (`tool/adb_device.md`).
