"""The compatibility address: `font_.font_pick` re-exports the picker that moved to `image_`.

The old public names must stay the very same objects — a neighboring project
imports them and must not get a second copy of the machinery.
"""

from clacoto.font_ import font_pick as shim
from clacoto.image_ import image_font_pick as impl


def test_old_names_are_the_moved_objects():
    """The re-export is identity, not a copy: one implementation behind both addresses."""
    assert shim.font_pick is impl.image_font_pick
    assert shim.font_pick_covers is impl.image_font_pick_covers


def test_old_constants_are_the_moved_bindings():
    """The path lists and limits keep their old names at the old address."""
    assert shim.FONT_PICK_PATHS is impl.IMAGE_FONT_PICK_PATHS
    assert shim.FONT_PICK_DIRS is impl.IMAGE_FONT_PICK_DIRS
    assert shim.FONT_PICK_SCAN_MAX is impl.IMAGE_FONT_PICK_SCAN_MAX
    assert shim.FONT_PICK_ABSENT is impl.IMAGE_FONT_PICK_ABSENT
