"""An image as a `data:` string — both ways, in one place for the whole layer.

Search: image as a data string both ways, bytes to data uri and back, embed an image as a data url
Documentation: image_uri

The browser container hands frames out as `data:image/jpeg;base64,…` strings:
bytes cannot go over HTTP yet an image must be returned. Everyone working with
them wrote their own two lines for encode and parse — and they drifted apart.

```python
from image_.image_uri import image_uri_make, image_uri_bytes

uri = image_uri_make(shot)             # bytes → 'data:image/jpeg;base64,…'
raw = image_uri_bytes(uri)             # and back; unparsable — b''
```

## ⚠⚠ Parsing forgives a header-less string

The same image arrives both as `data:image/jpeg;base64,…` and as bare base64 —
it depends on the container version. The tail after the comma is taken: in the
first case that is the body, in the second there is no comma at all and the
tail equals the whole string.

## ⚠ Empty bytes instead of an exception

A frame is a receipt of the work, not the work itself. A broken string must
not take down the run the frame was shot for: the caller gets `b''` and decides
itself whether that is trouble or just nothing to show.
"""

import base64

# The `data:` header for JPEG — both the container and the panel serve frames with it.
#
# ⚠ The type is hard-wired, not guessed: frames in the layer are always JPEG
# (`browser_capture`, `browser_thumb`, the run's film). Another one would be a
# parameter, not content sniffing.
IMAGE_URI_JPEG = 'data:image/jpeg;base64,'


def image_uri_make(raw: bytes, head: str = IMAGE_URI_JPEG) -> str:
    """The image bytes as a `data:` string; empty bytes give an empty string.

    Search: image bytes as a data string, bytes to data uri, encode an image as data url

    Args:
        raw: the image content.
        head: the string header; JPEG by default.

    ⚠ Empty bytes give an empty string, not a header without a body: a browser
    renders `data:…;base64,` as a broken image, and that would be
    indistinguishable from "no frame".
    """
    return f'{head}{base64.b64encode(raw).decode()}' if raw else ''


def image_uri_bytes(uri: str) -> bytes:
    """The image from a `data:` string as bytes; unparsable — empty.

    Search: image from a data string as bytes, data uri to bytes, decode a data url to image

    Accepts both a headed string and bare base64 (see the module header).

    ⚠ Does not raise: a broken frame is no reason to drop the work it was shot for.

    >>> image_uri_bytes('')
    b''
    """
    text = str(uri or '')
    if not text:
        return b''

    try:
        return base64.b64decode(text.split(',', 1)[-1])
    except Exception:  # noqa: BLE001 — a frame is not worth the run
        return b''
