"""Frames of checked areas over the shot.

Search: area frames drawn over the screenshot, marked frame of checked areas, e2e shot with boxes
Documentation: tests_e2e

There are two frames: plain and marked. The marked answers "what exactly
was checked and where it is on the screen", the plain is needed exactly when the frame landed
over a defect — cut text under a red line is not visible.

⚠⚠ The plain frame is taken **not here** but by the probe (`tests_e2e_probe`, argument
`shot`). This module deliberately has no own "take a frame" function: it had one, and
because of it the frame was taken by a separate Chrome launch — that is, BEFORE the case steps.
The clicked tab was not reflected in the frame, and the viewer saw not what was measured.

⚠ Frames are drawn in two passes: `image_hotspot_overlay` paints one color per
call, and two colors are needed — green "agreed" and red "not". First green
on the plain frame, then red over the result.
"""

import shutil

# ⚠⚠ `image_hotspot` (and after it numpy and Pillow) is imported INSIDE the function,
# not here. Frames are needed only during a run, but the module is read at application
# start — together with the page router. An installation without numpy did not raise the panel
# AT ALL because of this: `ModuleNotFoundError` on the router import, and
# it looked like a panel breakdown, not like a missing image library.
#
# ⚠ The price of lazy import is milliseconds on the first run, and only the one
# who really draws frames pays it.

# Frame colors. Green and red, not shades: the frame is glanced at, tiled at
# a quarter screen, and there is nothing to tell halftones with there.
TESTS_E2E_SHOT_OK = '#2f9e44'
TESTS_E2E_SHOT_BAD = '#e03131'
TESTS_E2E_SHOT_WIDTH = 3


def tests_e2e_shot_marked(plain: str, out: str, areas: list) -> str:
    """Frame with area frames; return the marked path.

    Search: screenshot with area boxes, draw frames over the plain shot, marked acceptance frame path

    Args:
        plain: the plain frame.
        out: where to put the marked one.
        areas: areas with `rect` (`[x, y, w, h]` or None), `name` and `status`.

    Returns:
        str: marked frame path. No areas with coordinates found —
        it is a copy of the plain one, not a missing file: the page always expects a frame.
    """
    good = [area for area in areas if area.get('status') == 'ok' and area.get('rect')]
    bad = [area for area in areas if area.get('status') != 'ok' and area.get('rect')]

    from clacoto_tools.image_.image_hotspot import image_hotspot_overlay

    step = plain
    for group, color in ((good, TESTS_E2E_SHOT_OK), (bad, TESTS_E2E_SHOT_BAD)):
        if not group:
            continue
        image_hotspot_overlay(step, [area['rect'] for area in group], out=out,
                              labels=[area['name'] for area in group],
                              color=color, width=TESTS_E2E_SHOT_WIDTH)
        step = out

    if step is plain:
        shutil.copyfile(plain, out)
    return out
