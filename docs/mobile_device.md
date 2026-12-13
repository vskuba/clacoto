# Mobile device — how to look at a phone and what it takes

> The phone connects over USB and **two independent eyes** are watched: `scrcpy` — a live
> picture for a person, `adb` + a vision model — "what is on the screen" for code. The modules `adb_` and
> `tools/dev/ai/vision/ai_vision` lie in this repository; one call `adb_screen_describe()` returns
> a text description of the current screen.
>
> Here — only **to look**. To press, type and launch — `mobile_control.md`;
> there too the screen map `adb_ui`, which for code is almost always more precise than vision. The small on
> a whole snapshot does not read — the reader already shrinks it; a cutout at full scale —
> `mobile_steps.md`, § 4.

## 1. Means and their roles

| Means | Role | Who looks with it |
|----------|------|----------------|
| `adb` (android-tools) | the only connection from code to the device: a list, a screen snapshot, Shell | code and modules |
| `scrcpy` | a live mirror of the screen with keyboard and mouse control, without root and servers on the phone | a person |
| a vision model | turns a screen frame into text | code through `ai_vision` |

The needed thing is installed once: `adb` and `scrcpy` are put into the system (`apt install adb scrcpy`
or an equivalent). Python dependencies are minimal: `Pillow` — already almost everywhere,
`pydantic-ai` — only where the model is actually addressed (see § 4).

The device must be connected with an **unlocked USB debugger**; on the first
connection the phone asks permission — without consent the device list is empty,
and this is not a code breakage.

## 2. Checking the connection — before looking at code

```bash
adb devices                        # a list: a serial + a state
python3 -m adb_.adb_ devices       # the same by the module's means
scrcpy                             # a live window for one connected device
```

`adb devices` is empty — look not in Python but in the physical world: the cable (some
"only charge"), the USB-debugging switch, whether permission is not accepted on the phone's
screen. `unauthorized` in the list — the same permission, but denied.

There is no real phone or nothing to connect it with — an emulator is raised:
`mobile_emulator.md`.

## 3. Ways to look — choose by the task

| Task | With what | Why |
|--------|-----|--------|
| to look and poke by hand | `scrcpy` | interactive, no delay for the model |
| to hand a frame to code (diff, saving, a second pass) | `adb_capture()` | JPEG bytes without alpha, ready to send |
| to save proof of a moment | `adb_capture_save(path)` | the file will outlive the screen's change |
| to get a textual "what is on the screen" | `adb_screen_describe()` | a snapshot + a model in one call |
| to learn what is on the screen **in order to press there** | `adb_ui_text()` (`mobile_control.md`) | captions with exact coordinates; the model does not know coordinates |

The last line matters more than it seems: vision and the map answer differently. The model will honestly
describe a button, but will name its place roughly — and the press will go past. Vision stays for
screens drawn on one canvas (Canvas, WebView): there is no text in the tree there.

The screen lives its own life: between the snapshot and the model's answer the user could
lead the phone into another app. A reproducible analysis is needed — save the frame
with `adb_capture_save()` and describe the file already, not the live screen.

## 4. This repository's tools

### `adb_` — the device (file `tools/system/adb_/adb_.py`)

| Function | Contract |
|---------|----------|
| `adb_devices() -> list[str]` | serials of connected devices |
| `adb_capture(serial='', max_side=0) -> bytes` | a screen frame straight into JPEG without alpha; `max_side` — reduce the long side |
| `adb_capture_save(path, serial='') -> str` | the same frame into a file, returns the path |
| `adb_screen_size(serial='') -> tuple[int, int]` | the screen's width and height in pixels — shares in gestures are counted from it |
| `adb_device_info(serial='') -> dict` | a passport: model, Android, SDK, resolution, density — take it live, do not remember (`mobile_hardware.md`) |
| `adb_screen_describe(prompt='', serial='', model_name='') -> str` | "to see the screen": a snapshot + `ai_vision_describe_wait` |

The package's neighboring modules (`adb_ui`, `adb_input`, `adb_app`, `adb_log`) differ by the command,
not by the way of calling it: the common `adb` launch and error parsing live here. What they do —
`mobile_control.md`.

CLI for manual checking without wrappers:

```bash
python3 -m adb_.adb_ devices
python3 -m adb_.adb_ info
python3 -m adb_.adb_ capture --out /tmp/screen.jpg
python3 -m adb_.adb_ describe ["a question about the screen"] [--serial ...] [--model ...]
```

The module is lazy to the LLM stack on purpose: a snapshot (`adb_capture`) works in a thin
environment where there is no `pydantic-ai` — only `describe` pulls it in when the model
is addressed. An empty `prompt` describes the screen in detail, a short question — to answer
shortly; formulating a question is cheaper than filtering a sheet.

### `adb_burst` — a series of frames with labels (file `tools/system/adb_/adb_burst.py`)

| Function | Contract |
|---------|----------|
| `adb_burst_capture(n=10, interval=3.0, outdir, serial='', during='') -> dict` | `n` `screencap` snapshots with a pause; frames `frame_%03d.png`, each with a `t` label — the moment of **receiving the bytes**, not of starting the capture; `during` — a shell line launched once after the first frame (it stays "before the action"); the same dict is written to `manifest.json` in outdir |
| `adb_burst_launch(package, n=10, interval=0.3, activity='', outdir, serial='') -> dict` | a cold launch by a series: force-stop → a "before" frame → a start (`am start -n` with `activity`, otherwise a launcher intent through `monkey`) → launch frames; the result as `capture` plus `package`/`start` |
| `adb_burst_timeline(frames, band=None, probes=(), luma_max=60, min_px=3000, shift_px=10) -> list` | lay a series into rows `{'file','t','box':{'w','h','cx','cy'}│None,'colors','shift'}`: dark content in the `band (y0,y1,x0,x1)` strip, color at the `probes ((y,x),…)` points, `shift` — the bbox jumped > `shift_px` or an object appeared/disappeared; `frames` — dicts from capture/launch or just PNG paths |
| `adb_burst_timeline_text(rows) -> str` | the same layout as text: `+t` from the first frame, `WxH@(cx,cy)`, probe colors, `SHIFT` on changes |

The difference from a loop out of `adb_capture_save` — an honest `Δt` and a dark-frame flag.
One `screencap` costs up to a second, therefore the series' actual spread is
`interval`+~1 s per frame (measured: 3 frames with `--interval 0.5` landed in 3.1 s);
the movement speed is later counted from the labels, not from "interval × number" —
otherwise it is understated many times. A dark frame (`luma < 20` and `std < 2`) — the screen
is sleeping or the app hides its content: a series "all clean, but dark" is not
an animation's stillness but a miss past the screen's state. Measuring movement by a series —
`image_frames_shift` (`image_frames.md`).

`launch` + `timeline` — a fallback where screen recording is unavailable: HyperOS
after a USB reconnect records `screenrecord` for ~0.3 s silently (`mobile_rec.md`,
rake 9). A pair of frames ~0.3–0.45 s/frame catches windows of 0.3–0.5 s, and `timeline`
answers "did the splash hold for 2.4 s or 1.1" without ffmpeg: rows with an identical
bbox/color are one scene, `SHIFT` is its change. Absolute timings are compared with
the journal's `Displayed com.example.app/...` line (`adb_log_read`) — it is
the system's truth about the start. The `band` strip is taken over the content's area (measured:
`900 1500 250 850` on 1080×2400 catches the splash plate): over the whole screen the status
bar's and text's dark pixels shift the bbox from any content.

CLI: `python3 -m adb_.adb_burst --n 10 --interval 2 --outdir /tmp/burst`
(an old call without a subcommand = `capture`),
`python3 -m adb_.adb_burst launch com.example.dia --n 12 --serial SERIAL`,
`python3 -m adb_.adb_burst timeline /tmp/burst --band 900 1500 250 850 --probe 400,100`.

### `adb_file` — files on the device (file `tools/system/adb_/adb_file.py`)

| Function | Contract |
|---------|----------|
| `adb_file_push(local_path, remote_path, serial='', timeout=60) -> str` | put a file onto the device, return its path there |
| `adb_file_pull(remote_path, local_dir='.', serial='', timeout=60) -> str` | take a file onto the host, return the path on the host; creates the directory |
| `adb_file_ls(remote_dir, pattern='', serial='') -> list` | a directory listing: `{'name','size','mtime','dir'}` |
| `adb_file_latest(remote_dir, pattern='*', serial='') -> dict` | the freshest by mtime — "did it download and what is it called" |

CLI: `python3 -m adb_.adb_file latest /sdcard/Download --pattern 'eVOD*.pdf'`.

A separate module, not bare `adb push/pull`: after `pull` it is verified that the file
really appeared on the host (bare adb is not always honest about this too), and `ls` parses
the toybox format — minutes in a date are its ceiling, a name with spaces goes to the end of the line,
`total` and junk must not get into the result.

### `tools/dev/ai/vision/ai_vision` — vision (file `tools/dev/ai/vision/ai_vision.py`)

| Function | Contract |
|---------|----------|
| `ai_vision_normalize(image, max_side=1600) -> bytes` | any Pillow-readable picture — into JPEG without alpha |
| `ai_vision_describe(image, ...) -> str` (async) | a description of the frame by the model; the address and key — from the provider registry (`llm_rules.md`) |
| `ai_vision_describe_wait(...) -> str` | a synchronous wrapper |

The CLI — for a picture from disk, not from a phone (a snapshot from the buffer, a diagram, someone else's screenshot):

```bash
python3 -m ai.vision.ai_vision describe [--model ...] [--tokens N] <file> ["question"]
python3 -m ai.vision.ai_vision normalize <file> --out <file.jpg>
```

Keys go **before** the path, the question is last: between positional arguments the parser does not
accept keys. `normalize` without addressing the model is useful on its own — with it they check the guess
"the server rejected the picture because of the format", without spending a model turn.

How the request to a vision model is built itself — the `data:`-URI contract, a frame's price in
tokens and the places where the model lies confidently — `vision_llm.md`.

The model — from the `AI_VISION_MODEL_NAME` setting (or the `model_name=` parameter) with
the service's prefix, the address is taken from the provider's strategy, not hardcoded.
`max_tokens=2500` by default — the ceiling **of the answer in the request**; the server's context
is many times larger, a detailed analysis of a whole screen does not fit into a tight ceiling,
and a specific call can be raised by a parameter.

## 5. A checklist "look at the phone"

1. `adb devices` — the device is in the list and without `unauthorized`.
2. Choose a way from the table of § 3; for code — `adb_screen_describe()`.
3. The model's key must be in the environment (the service's setting from `.env`); without it
   `describe` falls on an empty `Authorization` — this is about the environment, not about the module.
4. The answer does not look like the screen — save the frame with `adb_capture_save()` and check it
   with a second call: a frame's difference from a hallucination is that a frame does not change.

## Rakes

1. **`400 Failed to load image or audio file` from a local mtmd server** — the picture
   arrived with an alpha channel or in WebP: the server cannot decode them. `screencap`
   gives an RGBA-PNG, and GUI wrappers expensively re-lay screenshots into WebP. All frames
   go through `ai_vision_normalize()` — it brings them to RGB-JPEG; the snapshot itself for this
   is already returned normalized.
2. **`400 Failed to tokenize prompt` on the turn after a harmless request** —
   a raw dump of the server device's guts (the `/props` output, a chat template, service tokens of the form `<name>`)
   got into the conversation history, and on forwarding back the tokenizer
   breaks on it. Do not print server-guts dumps into the exchange in full,
   pull them out field by field; an already poisoned exchange — delete from the history.
3. **The description cuts off mid-way** — the `max_tokens` ceiling in the request (2500
   by default) is smaller than the screen; raise it by the specific call's parameter. This is the answer's ceiling,
   not the server's limit: the server's context is orders of magnitude larger.
4. **The module falls on `ModuleNotFoundError: pydantic_ai` in a thin venv** — it is meant
   so for `describe`; but if `adb_capture` itself falls, it means the import's laziness was broken
   and a heavy import was returned as the module's header.
5. **Frames of some apps are a black rectangle** — the window's protection flag;
   there is neither an adb workaround nor a model for this. The payment screen and part of banking
   screens behave this way; check the connection on the desktop, not on a protected screen.
6. **A very short answer to a question about the screen may collapse details** — at a tight
   ceiling the model loses part of the frame's details; for "retell the screen" do not spare the ceiling.
7. **Neighboring frames of a series are byte-equal at an `interval` below the `screencap` turn** —
    the transport stalls and gives the same buffer; over such a series `image_frames_shift`
    reports `dx=0, correlation 1.00` — a stillness that it is not. Between
    the frames by which movement is measured, keep ≥1.5–2 s and compare the duplicates' bytes
    (`adb_burst` writes `t` exactly for this).