"""
A full-size crop from the screen — read the small stuff and do not recount the coordinates.

Search: full size crop of the phone screen, read small text without recounting coordinates, zoom into a screen region
Documentation: adb_hardware

The whole shot is downscaled by the reader under its limit: a 1080×2400 screen arrives as
922×2048. Two troubles follow at once — the small text stops being readable, and everything
noticed on such a shot lives in a foreign scale: the coordinate has to be multiplied by eye,
and the tap misses.

The crop removes both. The area is taken in the original pixels and is not downscaled, so
the label is visible; and `adb_crop_point` translates what was noticed on the crop back into
the screen coordinates — no multiplier to count.

When the crop is not needed: the element is in the dump — its coordinate is already exact, and
`adb_ui`/`adb_step` are cheaper and truer. The crop is about what the tree does not have at all:
images, codes, numbers on a card, screens on Canvas and WebView.
"""
import argparse
import io
import os
import tempfile

from PIL import Image

from clacoto_tools.adb_.adb_ import adb_capture
from clacoto_tools.adb_.adb_ui import adb_ui_find

# The pad around the element: the bounds from the dump cut exactly along the label, and a crop
# by them comes out without margins — it is harder to read than the same label with padding.
ADB_CROP_PAD = 24

# The named areas: fractions of the screen `(left, top, right, bottom)`. Half
# of the screen, and the center — the middle on both sides.
ADB_CROP_PARTS = {
    'top': (0.0, 0.0, 1.0, 0.5),
    'bottom': (0.0, 0.5, 1.0, 1.0),
    'left': (0.0, 0.0, 0.5, 1.0),
    'right': (0.5, 0.0, 1.0, 1.0),
    'center': (0.25, 0.25, 0.75, 0.75),
}


def adb_crop_box(box, serial: str = '', path: str = '', source: str = '') -> dict:
    """
    Cut a rectangle of the screen at full size.

    Search: cut a rectangle of the screen at full size, crop a screen region, full resolution crop

    Args:
        box: `(left, top, right, bottom)` in the screen pixels; what sticks out
            of the edge is trimmed.
        serial: the device; empty — the only connected one.
        path: where to save the crop; empty — to a temporary file.
        source: a ready shot as a file; empty — take your own.

    Returns:
        The dict `{'path', 'box', 'size'}`: `box` — the area after the trim,
        `size` — the crop size. A point on the crop is translated by `adb_crop_point`.

    Raises:
        ValueError: the area is empty or entirely outside the screen.
    """
    return _crop_save(_image_open(serial, source), box, path)


def adb_crop_on(query: str, serial: str = '', pad: int = ADB_CROP_PAD,
                path: str = '', exact: bool = False) -> dict:
    """
    Cut an element by its label — with a pad around.

    Search: crop an element by its label with padding, cut around a named element, crop by text

    The bounds are taken from the dump, not by eye: `adb_ui` knows them exactly.

    Args:
        query: the element label or its part.
        serial: the device; empty — the only connected one.
        pad: the pad around the element, pixels.
        path: where to save the crop; empty — to a temporary file.
        exact: only an exact match of the label.

    Returns:
        The crop dict (see `adb_crop_box`).

    Raises:
        RuntimeError: the label is not on the screen or the element has no bounds of its own
            (a tab label lives by the ancestor coordinates) — then cut by the area.
    """
    node = adb_ui_find(query, serial=serial, exact=exact)
    if not node:
        raise RuntimeError(f'the label «{query}» is not on the screen — the map is in adb_ui_text()')
    bounds = node['bounds']
    if len(bounds) != 4 or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
        raise RuntimeError(f'the element «{query}» has no bounds of its own — cut by the area '
                           f'or by the tap point {node["tap"]}')
    return adb_crop_box((bounds[0] - pad, bounds[1] - pad, bounds[2] + pad, bounds[3] + pad),
                        serial=serial, path=path)


def adb_crop_part(name: str = 'top', serial: str = '', path: str = '',
                  source: str = '') -> dict:
    """
    Cut a named area of the screen — without counting pixels.

    Search: crop a named area of the screen, cut a region without counting pixels, named screen crop

    Args:
        name: `top`, `bottom`, `left`, `right` or `center`.
        serial: the device; empty — the only connected one.
        path: where to save the crop; empty — to a temporary file.
        source: a ready shot as a file; empty — take your own.

    Returns:
        The crop dict (see `adb_crop_box`).

    Raises:
        ValueError: the area is named outside the list.
    """
    if name not in ADB_CROP_PARTS:
        raise ValueError(f'the area «{name}»: expected {", ".join(ADB_CROP_PARTS)}')
    image = _image_open(serial, source)
    width, height = image.size
    left, top, right, bottom = ADB_CROP_PARTS[name]
    return _crop_save(image, (left * width, top * height, right * width, bottom * height), path)


def adb_crop_point(crop: dict, x: int, y: int, seen: tuple = ()) -> tuple:
    """
    A point on the crop — into the screen coordinates.

    Search: map a crop point back to screen coordinates, crop point to screen, translate crop coordinates

    Args:
        crop: the crop dict.
        x: the horizontal coordinate on the crop.
        y: the vertical coordinate on the crop.
        seen: the crop size as the reader saw it — if it did downscale it under
            its limit. Empty — the crop was read as is.

    Returns:
        `(x, y)` in the screen pixels — this is the pair to tap with.
    """
    width, height = crop['size']
    if len(seen) == 2 and seen[0] and seen[1] and tuple(seen) != (width, height):
        x, y = x * width / seen[0], y * height / seen[1]
    return int(crop['box'][0] + x), int(crop['box'][1] + y)


def adb_crop_describe(crop: dict, prompt: str = '', model_name: str = '') -> str:
    """
    Show the crop to a vision model.

    Search: show a screen crop to a vision model, describe the cropped region, read the crop with vision

    The small stuff on the crop is readable where it was not on the whole screen: the model also
    downscales the picture under its limit, and the small text is eaten by it, not by the model.

    Args:
        crop: the crop dict.
        prompt: the question; empty — a detailed description with transcription.
        model_name: a vision model with the service prefix; empty — the default.

    Returns:
        The model answer text.
    """
    from clacoto_tools.ai_.vision.ai_vision import ai_vision_describe_wait
    with open(crop['path'], 'rb') as fh:
        return ai_vision_describe_wait(fh.read(), prompt=prompt, model_name=model_name)


def _image_open(serial: str, source: str) -> Image.Image:
    """The shot for cutting: a ready file or a fresh one from the device, at the natural resolution."""
    if source:
        return Image.open(source)
    return Image.open(io.BytesIO(adb_capture(serial=serial, max_side=0)))


def _crop_save(image: Image.Image, box, path: str) -> dict:
    """Cut and write; the quality is high — the crop is then read for the small stuff on it."""
    fit = _box_fit(box, image.size)
    out = _crop_path(path)
    image.crop(fit).save(out, quality=95)
    return {'path': out, 'box': fit, 'size': (fit[2] - fit[0], fit[3] - fit[1])}


def _box_fit(box, size: tuple) -> tuple:
    """The area within the screen bounds, whole numbers; empty after the trim — an error, not an empty file."""
    width, height = size
    left, top = max(0, int(box[0])), max(0, int(box[1]))
    right, bottom = min(width, int(box[2])), min(height, int(box[3]))
    if right <= left or bottom <= top:
        raise ValueError(f'the area {tuple(int(value) for value in box)} is empty on the screen {width}x{height}')
    return left, top, right, bottom


def _crop_path(path: str, name: str = 'adb_crop.jpg') -> str:
    """Where to write: the named path or a temporary file next to the others."""
    return path or os.path.join(tempfile.gettempdir(), name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='A full-size crop from the screen.',
        epilog="on 'Menu' | box 100 200 500 700 | part top | "
               "point 60 40 --box 100,200,500,700 [--seen 200x250] | "
               "describe --box … --source shot.jpg what is on the crop; "
               "the numbers and the question go BEFORE the keys — otherwise argparse takes them for itself")
    parser.add_argument('command', choices=['on', 'box', 'part', 'point', 'describe'])
    parser.add_argument('--serial', default='', help='the device; by default the only one')
    parser.add_argument('--out', default='', help='where to save the crop')
    parser.add_argument('--pad', type=int, default=ADB_CROP_PAD, help='the pad around the element (on)')
    parser.add_argument('--source', default='', help='cut a ready shot, not take your own')
    parser.add_argument('--box', default='',
                        help='the crop we read from: x0,y0,x1,y1 (point/describe)')
    parser.add_argument('--seen', default='',
                        help='the crop size as the reader saw it: WxH (point)')
    parser.add_argument('--model', default='', help='the vision model (describe)')
    parser.add_argument('args', nargs='*',
                        help='the label, the area coordinates, its name, «x y» (point) '
                             'or the question (describe)')
    ns = parser.parse_args()

    def _crop_arg():
        # point/describe work on an already taken crop: its frame is called
        # `--box`, the picture — `--source`. This way the step «shot → read → tapped»
        # is assembled from the CLI without python in the middle.
        if not ns.box:
            raise SystemExit('--box x0,y0,x1,y1 is needed — the crop frame on the screen')
        edges = [int(v) for v in ns.box.replace(',', ' ').split()]
        return {'path': ns.source, 'box': tuple(edges),
                'size': (edges[2] - edges[0], edges[3] - edges[1])}

    try:
        if ns.command == 'point':
            seen = tuple(int(v) for v in ns.seen.lower().replace('x', ' ').split())
            x, y = adb_crop_point(_crop_arg(), int(ns.args[0]), int(ns.args[1]), seen=seen)
            print(f'{x} {y}')
            raise SystemExit(0)
        if ns.command == 'describe':
            print(adb_crop_describe(_crop_arg(), ' '.join(ns.args),
                                    model_name=ns.model))
            raise SystemExit(0)
        if ns.command == 'on':
            cut = adb_crop_on(' '.join(ns.args), serial=ns.serial, pad=ns.pad, path=ns.out)
        elif ns.command == 'box':
            cut = adb_crop_box([int(value) for value in ns.args[:4]], serial=ns.serial,
                               path=ns.out, source=ns.source)
        else:
            cut = adb_crop_part(ns.args[0] if ns.args else 'top', serial=ns.serial,
                                path=ns.out, source=ns.source)
        print('{}\n{}x{} from [{},{}] — a point (x, y) on the crop reads as ({} + x, {} + y)'.format(
            cut['path'], cut['size'][0], cut['size'][1],
            cut['box'][0], cut['box'][1], cut['box'][0], cut['box'][1]))
    except (IndexError, ValueError) as err:
        raise SystemExit(f'error in the arguments: {err}')
    except (RuntimeError, OSError) as err:
        raise SystemExit(f'error: {err}')
