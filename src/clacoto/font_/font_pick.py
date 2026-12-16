"""The old address of the caption font picker: it moved to `image_` as `image_font_pick`.

Search: font_pick compatibility address, old font picker import, font_pick moved to image_.

The picker is universal image-rendering groundwork, not font forensics: it left
the `font_` domain package for `image_` (`docs/ecosystem.md` — the base never
reads a domain, and `image_film` captions its frames with this picker). This
module keeps the old public names importable — they are the very same objects,
not a second copy of the machinery:

```python
from font_.font_pick import font_pick, font_pick_covers   # still works
```

New code imports `clacoto.image_.image_font_pick`. To monkeypatch the path
lists in a test, patch `clacoto.image_.image_font_pick`: the constants here
are re-exported bindings, and a patch on this module does not reach the picker.
"""

from clacoto.image_.image_font_pick import (
    IMAGE_FONT_PICK_ABSENT as FONT_PICK_ABSENT,
    IMAGE_FONT_PICK_DIRS as FONT_PICK_DIRS,
    IMAGE_FONT_PICK_PATHS as FONT_PICK_PATHS,
    IMAGE_FONT_PICK_SCAN_MAX as FONT_PICK_SCAN_MAX,
    image_font_pick as font_pick,
    image_font_pick_covers as font_pick_covers,
)
