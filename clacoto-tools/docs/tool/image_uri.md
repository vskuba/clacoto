# image_uri — a picture as a `data:` string, there and back

> Frames travel as data strings; this is the one pair of functions for bytes to data URI and back.

Search: image as a data uri, bytes to data url and back, parse a base64 image string, embed an image in json

The browser container gives frames as `data:image/jpeg;base64,…` strings: over HTTP
you cannot put bytes, and a picture must be returned. Everyone who worked with them wrote
their own two lines for encoding and parsing.

```python
from clacoto_tools.image_.image_uri import image_uri_make, image_uri_bytes

uri = image_uri_make(shot)      # bytes → 'data:image/jpeg;base64,…'
raw = image_uri_bytes(uri)      # and back; did not parse — b''
```

## 1. Purpose

Convert image bytes to a data URI and back.

## 2. Commands

```python
from clacoto_tools.image_.image_uri import image_uri_make, image_uri_bytes
```

## 3. How it works

The browser container gives frames as `data:image/jpeg;base64,…` strings: over HTTP
you cannot put bytes, and a picture must be returned. Everyone who worked with them wrote
their own two lines for encoding and parsing.
```python
from clacoto_tools.image_.image_uri import image_uri_make, image_uri_bytes
uri = image_uri_make(shot)      # bytes → 'data:image/jpeg;base64,…'
raw = image_uri_bytes(uri)      # and back; did not parse — b''
```

### 3.1 Why a separate module was needed

The audit found **four** places doing the same thing, and two pairs —
byte for byte, together with the docstring and comments:

| Where it was | What it did |
|---|---|
| `browser_scenario_run._film_uri` | bytes → string |
| `browser_scenario_store._film_bytes` | string → bytes |
| `browser_session` (inline) | string → bytes |
| a consumer project, `orders_run` | both sides, as a layer copy |

The copies did not diverge by accident, but they would have: an edit of the intake ("and if the
string came without a header?") would have to be repeated in four places, and the fourth
would be forgotten.

### 3.2 ⚠⚠ The parsing forgives a string without a header

The same picture comes both as `data:image/jpeg;base64,…` and as bare base64 —
it depends on the container's version. The tail after the comma is taken: in the first case that is
the body, in the second there is no comma at all and the tail equals the whole string.

### 3.3 ⚠ Empty bytes instead of an exception

A frame is a certificate about the work, not the work itself. A broken string must not drop
the run for which the frame was shot: the caller gets `b''` and decides itself
whether that is trouble or there is simply nothing to show.

⚠ For the same reason empty bytes at the input give an **empty string**, not
a header without a body: a browser shows `data:image/jpeg;base64,` as a broken
picture, and there would be nothing to distinguish that from "there is no frame".

### 3.4 ⚠ The type is hardcoded, not guessed

Frames in the layer are always JPEG (`browser_capture`, `browser_thumb`, the run's film).
If another is needed — that is the `head` parameter, not a parsing of contents.

## 4. Known problems

1. **One's own pair of lines nearby** — that is exactly how the four copies appeared
2. **Expecting the header** — bare base64 from another container version silently
   parses into garbage
3. **An exception on a broken string** — the run falls, not the frame

<!-- docs_lint:synced — written by docs_lint, do not edit
page          72b0e081
image_uri     407297b4
-->
