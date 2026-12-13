# A phone's video screen: `screenrecord` with an action mid-recording and parsing into frames

> A screenshot catches one moment; page transitions and flashing bursts are
> filmed as mp4: `adb_rec_record` writes the screen with a shell action mid-recording,
> `adb_rec_frames` lays a ready file into PNG frames at the given times,
> `adb_rec_sheet` shows the whole recording as one grid, `adb_rec_compare` joins
> two recordings shoulder to shoulder at identical moments.
> The tool is `.clacoto/core/adb_` (the module `adb_rec`), CLI: `python3 -m adb_.adb_rec`.

## 1. An mp4 is finished only at the end

`screenrecord` does not give a ready container while it writes: the file's atomicity is —
the `moov` header is appended on `SIGINT` or when `--time-limit` runs out.
A file pulled earlier is broken: ffmpeg will not open it, and it is unclear whether the recording
is to blame or the pull. Therefore the time ceiling is always set
(`ADB_REC_LIMIT` = 180 s — screenrecord's hardware maximum), and `adb pull`
starts only after the adb process has finished by itself; the temporary file
on the device is deleted in any outcome.

## 2. An action mid-recording and a pause before it

The recording does not start instantly: the adb process takes ~a second to come up. A tap given
in the same second as the recording lands in the silence before the first frame — and
a "verified" scenario silently verifies the wrong thing. Between the start and the action —
the exposure `ADB_REC_START_DELAY`; the action itself — one shell line on the device
(`input tap 540 2200`, `am start -n …`, `input keyevent 24`):

```python
rec = adb_rec_record('/tmp/tap.mp4', during='input tap 540 2200', seconds=6, serial=SERIAL)
```

The check that the action is in the frame is not by eye but by pixels: the difference of neighboring
frames before and after the moment — tens of millions per channel (for the volume-UI the burst
is visible between t=0.8 and t=1.6).

## 3. Frames: exact seeking, not fast

`adb_rec_frames` calls ffmpeg with `-ss` **after** `-i`: screenrecord's key frames
come once per second, a fast `-ss` before `-i` drags a frame to the nearest keyframe, and
"the tap's moment" would arrive a neighboring one, on which nothing happened.
Frame names carry the time (`f1.60.png`) — frames are stitched with log events without
a re-count by eye. The frequency mode (`fps=`) fits "to look in general",
the names `f-0007.png` — ordinal.

## 4. A sheet of the whole recording and comparing two recordings

A dozen single frames opened one by one lose the sequence: by the fifth one
does not remember what was "before". `adb_rec_sheet(mp4, out, fps=2, cols=5, width=270)`
gives one png — a grid of all frames, each cell captioned with a plate carrying the time
(`t=0.5`): the whole recording reads at one glance — where the transition started, what flashed
between the states.

Not with ffmpeg's `tile` — not a whim but a lost tail: the filter has no reset of an
incomplete row (in the working build the option simply is not there — the filtergraph does not initialize),
that is, the recording's end, usually the most interesting, would be lost silently. The module pulls
the frames with one decoding (`fps` + `scale`) and glues rows with Pillow: there are exactly
as many rows as there are, the incomplete last one is appended with black, the time captions
are drawn right there. Frames beyond `ADB_REC_SHEET_MAX_ROWS` rows thin the fps
automatically — the sheet must stay overviewable.

`adb_rec_compare(mp4_a, mp4_b, times, out, labels=('A','B'), cell_width=270)` —
a comparison tool "original against clone": it takes frames from both files at the same
and same moments (exact `-ss` through `adb_rec_frames`) and glues them in pairs; the columns
are captioned with plates of different colors — the eye assembles pairs before the
text finishes reading. The `times` list — the scenario's checkpoints: the moment of the press, the middle
of the transition, the final state. Colors are measured only recording against recording — § Rakes.

## CLI

```bash
python3 -m adb_.adb_rec record /tmp/rec.mp4 --serial SERIAL --seconds 6 --during "input keyevent 24"
python3 -m adb_.adb_rec frames /tmp/rec.mp4 --times 0.8,1.6,3.0
python3 -m adb_.adb_rec frames /tmp/rec.mp4 --fps 2 --out-dir /tmp/frames
python3 -m adb_.adb_rec sheet /tmp/rec.mp4 --out /tmp/sheet.png [--fps 2 --cols 5 --width 270]
python3 -m adb_.adb_rec compare /tmp/a.mp4 /tmp/b.mp4 --times 0.3,0.8,1.4 \
    --labels 'original,clone' --out /tmp/cmp.png [--cell-width 270]
```

## Rakes

1. **Pulling before the recording's end — a broken mp4**: `moov` is appended on
   `SIGINT`/timer; pull only after the adb process finished.
2. **An action in the first second does not land** — the recording takes ~s to come up; between
   the start and `during` there is an exposure, otherwise "verified" means "not filmed".
3. **The ceiling is 180 s** — the device does not write more; a long scenario is several
   recordings, not one.
4. **`ffmpeg` is a system package** (like poppler in the PDF generator): absence is
   a separate `FileNotFoundError`, not a quiet refusal; it is not installed by the pip wheel.
5. **Two devices without `--serial`** — adb falls with "more than one
   device/emulator"; the serial is mandatory when the emulator is also connected.
6. **The recording is darker than the screen** — screenrecord writes not the values set in
   hex and seen by the eye: the display's tinting prints on top. The measured
   background `#747f8a` (116,127,138) records as roughly (91,99,108), a light
   glyph `#989898` — as (94,102,113). Therefore the color in transition checks is
   only "recording against recording", never "recording against hex": the difference between two
   recordings of the same screen is smaller than the system shift and is not compared head-on.
7. **`FLAG_SECURE` windows record as black** — banks, password managers, biometrics
   dialogs: screenrecord has no right to film their pixels. Black frames
   inside a recording are not file damage and not a parsing error, but a sign of a protected
   window; "the recording went dark" mid-scenario is checked by `adb_app_current`
   and the screen map, not by a repeated recording.
8. **The launcher shows the icon before the app starts** — MIUI/HyperOS before the app's first
   frame draws a system startup window with a launcher icon at
   the center: "a black square at the start" is cured by the launch icon (and its background),
   not by splash settings — the splash window comes later. The startup window
   is visible at the first moments of `compare` and on the `sheet` at the very top of the sheet.
9. **HyperOS after a USB reconnect cuts the recording at ~0.3 s silently** —
   there is no permissions dialog on the screen, adb rights are not at fault, re-plugging is
   useless. `adb_rec_record` returns `recorded` (the duration by ffprobe) and falls with a
   clear error if the process lived noticeably less than ordered and the file is short; a short mp4 by itself
   is not a verdict (a static screen gives a small duration even with a working recording, an emulator
   of 2 s records 0.7 — the pair "how long the process lived + length" decides). The fallback is
   a series of frames: `python3 -m adb_.adb_burst launch PACKAGE` + `timeline`
   (`mobile_device.md`).