# adb_device — screenshots and the device passport over adb

> `adb_` is the entry to an Android device: take the screen, read the model and resolution, and ask a vision model what is on the screen. The rest of the package builds on these calls.

Search: android screenshot over adb, read the phone screen with a vision model, device passport and screen size, capture android screen as jpeg

## 1. Purpose

`adb_` talks to a device through `adb` from `PATH`. It answers three questions: which devices are connected, what the screen looks like, and what the device calls itself. The capture is normalized to JPEG because the vision servers reject the RGBA PNG that `screencap` returns.

Use it before every other `adb_` family: a wrong serial or a wrong screen size costs more than one extra call.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_ devices
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_ info --serial emulator-5554 --json
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_ size
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_ capture --out /tmp/now.jpg
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_ describe --model local/qwen-large what is on the screen
```

The question goes after `describe`, the flags before it.

From Python:

```python
from clacoto_tools.adb_.adb_ import adb_capture, adb_device_info, adb_screen_size

info = adb_device_info(serial='emulator-5554')  # model, Android version, resolution, density
w, h = adb_screen_size(serial='emulator-5554')
frame = adb_capture(serial='emulator-5554')     # RGB JPEG bytes
```

## 3. How it works

`adb_devices` lists the connected serials. `adb_capture` runs `screencap` and converts the frame to JPEG; `max_side` shrinks the long side when a smaller frame is enough. `adb_capture_save` writes the same frame to a file. `adb_device_info` reads the model, Android version, SDK, resolution and density. `adb_screen_size` returns `(width, height)` in pixels.

The device is connected over USB with debugging unlocked; the first connection asks for permission on the phone, and an empty list or an `unauthorized` entry is about the cable, the switch or that prompt, not about Python. A human can watch the same device through `scrcpy`, a live mirror with keyboard and mouse; code uses `adb` and, for a description, the vision model.

The vision call is optional and lazy: `adb_capture` works without `pydantic_ai`; only the model call inside `ai_vision_describe` imports the provider registry (and with it `pydantic_ai`), so a missing package raises `ModuleNotFoundError` at `describe`, not at `adb_capture` or at import. The model comes from `AI_VISION_MODEL_NAME` or the `model_name` argument; the answer ceiling defaults to `max_tokens=2500` in the underlying `ai_vision_describe_wait`, and `adb_screen_describe` does not expose it. The model address comes from the provider registry, not hardcoded. `ai_vision_normalize` converts any Pillow-readable image to JPEG without alpha; its CLI `normalize FILE --out FILE` is useful without a model call to check whether a 400 is about the image format. When the question is about a control, the dump (`adb_ui`) is cheaper and gives exact bounds; when the question is about an image, a code or a canvas, the screen shot or a crop (`adb_crop`) is the right input.

The screen changes while a model thinks: for a reproducible dissection, save the frame with `adb_capture_save` and describe that file, not the live screen. An empty `prompt` asks for a detailed description; a short question gets a short answer.

## 4. Known problems

- **Several devices connected.** `adb` does not guess: every call needs `--serial`, otherwise the call fails.
- **A vision answer is not a coordinate.** `adb_screen_describe` can describe a screen but cannot click it; use `adb_ui` and `adb_step` for actions.
- **The shot is not full resolution for a reader.** A vision model downscales a tall screen; for small text use `adb_crop` (`adb_hardware.md`) instead of multiplying coordinates by eye.
- **`adb` must be in `PATH`.** The module does not ship a binary and does not fall back to a stub; `adb` and `scrcpy` are installed system tools, while `Pillow` and `pydantic-ai` are the Python dependencies, the latter only where the model is called.
- **The frame is normalized.** Do not expect the original PNG bytes from `adb_capture`; use the raw capture helper only when the exact pixels matter.
- **`400 Failed to load image or audio file` means alpha or WebP.** `screencap` returns RGBA PNG and some wrappers save WebP; `adb_capture` and the vision normalizer convert to RGB JPEG before the request.
- **`400 Failed to tokenize prompt` can come from a poisoned history.** A raw server dump, chat template or token-shaped text left in the conversation breaks the next turn; keep dumps out of the dialogue or remove the exchange.
- **A black frame can be the app's security flag.** Payment and some banking screens set `FLAG_SECURE`; there is no adb workaround and no model for it. Check the link on the home screen.
- **A long description can be cut by the answer ceiling.** The ceiling is `max_tokens=2500` in `ai_vision_describe_wait`, which `adb_screen_describe` does not expose; call `ai_vision_describe_wait` directly to raise it. The server context is much larger than 2500.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e53043b5
adb           6b156063
-->
