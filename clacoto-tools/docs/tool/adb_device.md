# Mobile device — how to look at the phone and what it takes

> The phone connects over USB and is watched through **two independent eyes**:
> `scrcpy` — a live picture for a human, `adb` + a vision model — "what is on
> screen" for code. The `adb_` modules and `clacoto_tools/ai_/vision/ai_vision` live
> in this repository; one call `adb_screen_describe()` returns a textual
> description of the current screen.
>
> Here — only **looking**. Tapping, typing, and launching are
> `tool/adb_control.md`; there is also the screen map `adb_ui`, which for code is
> almost always more precise than vision. Fine details do not read on an overall
> shot — the reader shrinks them; a cutout at actual size is `tool/adb_step.md`,
> § 4.

## 1. The means and their roles

| Means | Role | Who looks through it |
|----------|------|----------------|
| `adb` (android-tools) | the only link to the device from code: listing, screen capture, Shell | code and modules |
| `scrcpy` | a live screen mirror with keyboard and mouse control, no root and no servers on the phone | a human |
| vision model | turns a screen frame into text | code through `ai_vision` |

What is needed is installed once: `adb` and `scrcpy` go into the system
(`apt install adb scrcpy` or an equivalent). The Python dependencies are
minimal: `Pillow` — already present almost everywhere, `pydantic-ai` — only
where the model is really called (see § 4).

The device must be connected with **USB debugging unlocked**; on the first
connection the phone asks for permission — without consent the device list is
empty, and that is not a code failure.

## 2. Checking the link — before looking at code

```bash
adb devices                        # the list: serial + state
python3 -m clacoto_tools.adb_.adb_ devices       # the same through the module
scrcpy                            # a live window for one connected device
```

`adb devices` is empty — look not in Python but in the physical world: the
cable (some "only charge"), the USB-debugging switch, whether a permission was
left unaccepted on the phone's screen. `unauthorized` in the list — the same
permission, but declined.

There is no real phone or nothing to connect it with — an emulator is raised:
`tool/adb_emulator.md`.

## 3. Ways to look — choose by the task

| Task | With what | Why |
|--------|-----|--------|
| look and poke by hand | `scrcpy` | interactive, without a wait for the model |
| hand a frame to code (diff, saving, a second pass) | `adb_capture()` | JPEG bytes without alpha, ready to send |
| save proof of the moment | `adb_capture_save(path)` | the file survives a screen change |
| get a textual "what is on screen" | `adb_screen_describe()` | screenshot + model in one call |
| find out what is on screen **to tap there** | `adb_ui_text()` (`tool/adb_control.md`) | labels with exact coordinates; the model does not know coordinates |

The last line matters more than it seems: vision and the map give different
answers. The model will describe the button faithfully, but name its place only
approximately — and the tap will miss. Vision stays for screens drawn as one
canvas (Canvas, WebView): there is no text in the tree there.

The screen lives its own life: between the screenshot and the model's answer the
user may have moved the phone to another app. For a reproducible dissection —
save the frame with `adb_capture_save()` and describe the file, not the live
screen.

## 4. The tools of this repository

### `adb_` — the device (file `clacoto_tools/adb_/adb_.py`)

| Function | Contract |
|---------|----------|
| `adb_devices() -> list[str]` | serials of the connected devices |
| `adb_capture(serial='', max_side=0) -> bytes` | a screen frame straight into JPEG without alpha; `max_side` — shrink the long side |
| `adb_capture_save(path, serial='') -> str` | the same frame to a file, returns the path |
| `adb_screen_size(serial='') -> tuple[int, int]` | screen width and height in pixels — the fractions in gestures are counted from it |
| `adb_device_info(serial='') -> dict` | the passport: model, Android, SDK, resolution, density — shoot it live, do not remember it (`tool/adb_hardware.md`) |
| `adb_screen_describe(prompt='', serial='', model_name='') -> str` | "see the screen": screenshot + `ai_vision_describe_wait` |

The neighboring modules of the package (`adb_ui`, `adb_input`, `adb_app`,
`adb_log`) differ by the command, not by the way it is called: the shared `adb`
launch and error parsing live here. What they do — `tool/adb_control.md`.

CLI for manual checking without wrappers:

```bash
python3 -m clacoto_tools.adb_.adb_ devices
python3 -m clacoto_tools.adb_.adb_ info
python3 -m clacoto_tools.adb_.adb_ capture --out /tmp/screen.jpg
python3 -m clacoto_tools.adb_.adb_ describe ["a question about the screen"] [--serial ...] [--model ...]
```

The module is deliberately lazy about the LLM stack: the screenshot
(`adb_capture`) works in a lean environment without `pydantic-ai` — only
`describe` pulls it in when the model is called. An empty `prompt` describes the
screen in detail, a short question — answers briefly; formulating the question
is cheaper than filtering a sheet.

### `adb_burst` — a series of frames with timestamps (file `clacoto_tools/adb_/adb_burst.py`)

| Function | Contract |
|---------|----------|
| `adb_burst_capture(n=10, interval=3.0, outdir, serial='', during='') -> dict` | `n` `screencap` shots with a pause; frames `frame_%03d.png`, each with a `t` mark — the moment of **receiving the bytes**, not the start of the capture; `during` — a shell string launched once after the first frame (it stays "before the action"); the same dict is written as `manifest.json` in outdir |
| `adb_burst_launch(package, n=10, interval=0.3, activity='', outdir, serial='') -> dict` | cold start as a series: force-stop → "before" frame → start (`am start -n` with `activity`, otherwise the launcher intent via `monkey`) → launch frames; the result like `capture` plus `package`/`start` |
| `adb_burst_timeline(frames, band=None, probes=(), luma_max=60, min_px=3000, shift_px=10) -> list` | lay the series out into rows `{'file','t','box':{'w','h','cx','cy'}│None,'colors','shift'}`: dark content in the `band (y0,y1,x0,x1)` strip, color at the `probes ((y,x),…)` points, `shift` — the bbox jumped by more than `shift_px` or an object appeared/disappeared; `frames` — dicts from capture/launch or just PNG paths |
| `adb_burst_timeline_text(rows) -> str` | the same layout as text: `+t` from the first frame, `WxH@(cx,cy)`, probe colors, `SHIFT` on changes |

The difference from a loop of `adb_capture_save` — an honest `Δt` and a dark-frame
flag. One `screencap` costs up to a second, so the actual spread of the series is
`interval` + ~1 s per frame (measured: 3 frames with `--interval 0.5` landed in
3.1 s); the motion speed is then counted from the marks, not from "interval ×
number" — otherwise it is understated by times. A dark frame (`luma < 20` and
`std < 2`) — the screen sleeps or the app hides the content: a series "all clean
but dark" is not the calm of an animation but a miss of the screen state.
Measuring motion over a series — `image_frames_shift` (`tool/image_frames.md`).

`launch` + `timeline` is a fallback where screen recording is unavailable:
HyperOS after a USB reconnect writes `screenrecord` ~0.3 s silently
(`tool/adb_rec.md`, pitfall 9). A pair of frames at ~0.3–0.45 s/frame catches
windows of 0.3–0.5 s, and `timeline` answers "did the splash hold for 2.4 s or
1.1" without ffmpeg: rows with the same bbox/color — one scene, `SHIFT` — its
change. Check absolute timings against the `Displayed com.example.app/...` line
of the log (`adb_log_read`) — it is the system truth about the start. The `band`
strip is taken by the content area (measured: `900 1500 250 850` on 1080×2400
catches the splash plate): for the whole screen the dark status-bar pixels and
text shift the bbox from any content.

CLI: `python3 -m clacoto_tools.adb_.adb_burst --n 10 --interval 2 --outdir /tmp/burst`
(the old call without a subcommand = `capture`),
`python3 -m clacoto_tools.adb_.adb_burst launch com.example.dia --n 12 --serial SERIAL`,
`python3 -m clacoto_tools.adb_.adb_burst timeline /tmp/burst --band 900 1500 250 850 --probe 400,100`.

### `adb_file` — files on the device (file `clacoto_tools/adb_/adb_file.py`)

| Function | Contract |
|---------|----------|
| `adb_file_push(local_path, remote_path, serial='', timeout=60) -> str` | put a file on the device, return its path there |
| `adb_file_pull(remote_path, local_dir='.', serial='', timeout=60) -> str` | take a file to the host, return the path on the host; the directory is created |
| `adb_file_ls(remote_dir, pattern='', serial='') -> list` | directory listing: `{'name','size','mtime','dir'}` |
| `adb_file_latest(remote_dir, pattern='*', serial='') -> dict` | the freshest by mtime — "did it download and what is it called" |

CLI: `python3 -m clacoto_tools.adb_.adb_file latest /sdcard/Download --pattern 'report*.pdf'`.

A separate module, not bare `adb push/pull`: after `pull` it is checked that the
file really appeared on the host (bare adb is not always honest about that), and
`ls` parses the toybox format — minutes in the date are its ceiling, a name with
spaces goes to the end of the line, `total` and junk must not land in the result.

### `clacoto_tools/ai_/vision/ai_vision` — vision (file `clacoto_tools/ai_/vision/ai_vision.py`)

| Function | Contract |
|---------|----------|
| `ai_vision_normalize(image, max_side=1600) -> bytes` | any Pillow-readable image — into JPEG without alpha |
| `ai_vision_describe(image, ...) -> str` (async) | describe a frame with the model; the address and key come from the provider registry (`docs/rule/llm.md`) |
| `ai_vision_describe_wait(...) -> str` | a synchronous wrapper |

CLI — for an image from disk, not from a phone (a clipboard screenshot, a scheme,
someone else's screenshot):

```bash
python3 -m clacoto_tools.ai_.vision.ai_vision describe [--model ...] [--tokens N] <file> ["a question"]
python3 -m clacoto_tools.ai_.vision.ai_vision normalize <file> --out <file.jpg>
```

The keys go **before** the path, the question last: between positional arguments
the parser does not accept keys. `normalize` without a model call is useful on
its own — it checks the guess "the server rejected the image because of the
format" without spending a model turn.

How the request to the vision model itself is built — the `data:`-URI contract,
the price of a frame in tokens, and the places where the model confidently lies —
`tool/ai_vision.md`.

The model comes from the `AI_VISION_MODEL_NAME` setting (or the `model_name=`
parameter) with the service prefix; the address is taken from the provider
strategy, not hardcoded. `max_tokens=2500` by default — the **answer** ceiling in
the request; the server's context is many times larger, a detailed dissection of
a whole screen does not fit into a tight ceiling, and a specific call can raise
it with the parameter.

## 5. Checklist for "look at the phone"

1. `adb devices` — the device in the list and without `unauthorized`.
2. Choose the way from the § 3 table; for code — `adb_screen_describe()`.
3. The model key must be in the environment (the service setting from `.env`);
   without it `describe` fails on an empty `Authorization` — that is about the
   environment, not the module.
4. The answer does not look like the screen — save the frame `adb_capture_save()`
   and check it with a second call: the difference between a frame and a
   hallucination is that the frame does not change.

## Pitfalls

1. **`400 Failed to load image or audio file` from a local mtmd server** — the
   image arrived with an alpha channel or in WebP: the server cannot decode them.
   `screencap` returns RGBA-PNG, and GUI wrappers expensively re-encode screenshots
   into WebP. All frames go through `ai_vision_normalize()` — it converts to
   RGB-JPEG; the screenshot itself is returned already normalized for that.
2. **`400 Failed to tokenize prompt` on the next turn after a harmless request** —
   a raw dump of the server device (the output of `/props`, a chat template,
   service tokens of the form `<name>`) got into the conversation history, and on
   sending it back the tokenizer breaks on it. Do not print dumps of server
   innards into the correspondence whole; pull them out as separate fields; an
   already poisoned exchange — remove it from the history.
3. **The description cuts off mid-way** — the `max_tokens` ceiling in the request
   (default 2500) is smaller than the screen; raise it with the parameter of the
   specific call. This is the answer ceiling, not a server limit: the server's
   context is orders of magnitude larger.
4. **The module fails with `ModuleNotFoundError: pydantic_ai` in a lean venv** —
   that is by design for `describe`; but if `adb_capture` itself fails, the import
   laziness was broken and the heavy import was returned to the module header.
5. **Frames of some apps are a black rectangle** — the window's security flag;
   there is no adb workaround and no model for it. This is how payment screens
   and some banking screens behave; check the link on the home screen, not on a
   protected one.
6. **A very short answer to a question about the screen may collapse the details** —
   under a tight ceiling the model loses part of the frame's details; for "retell
   the screen" do not spare the ceiling.
7. **Adjacent frames of a series are byte-equal when `interval` is less than the
   `screencap` turn** — the transport stalls and returns the same buffer; on such
   a series `image_frames_shift` reports `dx=0, correlation 1.00` — a calm that
   it is not. Between frames used to measure motion keep ≥1.5–2 s and check the
   bytes of duplicates (`adb_burst` writes `t` for exactly this).
