# Picture tone: what to measure background brightness with and what to level a pack by a reference

> A picture's underlay brightness is measured by the color mode in a window (`image_measure`) and
> fitted to a reference with piecewise-linear levels (`image_match`).
> The tool is `clacoto_tools/image_` (the core, Pillow), CLI: `python3 -m clacoto_tools.image_.image_`.
> Everything about measured numbers and measurement rakes; there is no pixel editing for pixels' sake here.

## 1. Measurement: the background is a mode, not a mean

`image_measure(path, box)` returns the color mode (the most frequent paint),
its Rec.601 brightness and the mean over the window. The order of numbers is such because:

- **The mean over the frame lies.** White cards and dark text drag the mean to
  sides away from the underlay; on a pack of pages with rounded cards the difference of
  means is larger than the background shift itself.
- **The mode looks for the underlay honestly:** there is most of it in the frame. But the measurement
  window by frame shares (`box=(x0, y0, x1, y1)`) must lie on clean background:
  a mode taken over the whole frame of a page with a heading sometimes gathers the color
  of shadow text; the strip at the top edge of the screen's right half
  (`(0.55, 0.015, 0.95, 0.06)`) is knowingly letter-free.

Two rakes from a live run, both silent:

1. **Look for the mode over the whole 0–255 range.** The constraint "we look for a light
   underlay, floor 128" missed a background with a true mode of 108: a dark frame
   slid to 186 instead of 212, because the LUT was built from an invented point.
2. **Compare shots only within one device and Android version:**
   the panels differ, the same page on a phone and an emulator lies on a
   frame of a different height (`tool/adb_emulator.md`, §3).

`image_measure` additionally returns `spread` — the p95−p5 spread of brightness in
the window: on clean background it is units, a large spread means the window captured
a foreign object. With `top=N` (the `--top` flag) a list of the N most
frequent paints with counts comes — from it you see there is a second color cluster in the window
that the mode does not show.

## 2. The edit: levels with anchors, not "add brightness"

`image_match(path, target)` builds a piecewise-linear curve with three anchors:
`0 → 0`, `background → target`, `255 → 255`. Black is pinned — text does not merge with
the background and the "dark on light" contrast is kept; white is pinned — highlights
are not clipped. This is the only edit that makes a picture "just as
bright" without making it different in color; `brightness`/`gamma` shift everything,
including text.

Rakes:

1. **`Image.point` on RGB requires exactly 768 entries** — 256 repeated
   three times; on 256 Pillow throws `wrong number of lut entries`.
2. **JPEG by default is written at quality 75** — full-screen graphics
   around text get covered with moire. In `image_match` stands `IMAGE_JPEG_QUALITY = 95`.
3. **Transparency is preserved, but not just any.** Levels are applied only to the
   RGB channels, an RGBA file's alpha goes into the result untouched (of the verified
   run the alpha matches byte for byte). But JPEG has no alpha physically: saving
   into `.jpg` throws it away — that is a format limitation, not a tool bug;
   indexed pictures with transparency (`P` + `tRNS`) are flattened into RGB.

## 3. Idempotence: always edit from the original

The levels profile applied a second time adds up with the first: "a bit
brighter still" turns into a blown-out underlay. `image_match(..., backup='directory')`
remembers the first encountered file untouched and always edits from it:
a repeated run repeats the first, not winds it up. A run over already
fixed files without `backup` is a sure way to ruin everything; the
`changed: False` field (already within tolerance ±1) points at it too.

## 4. Audit: whether the measurement window is representative

`image_audit(path)` checks the frame's background before anything is fitted by it:
nine zones of a 3×3 grid, four narrow strips along the edges (2% of the frame, with an indent
so as not to capture the rounded corners) and a verdict — brightness groups over all
regions (clusters with a difference up to `IMAGE_AUDIT_FLAG`). More than one cluster —
a warning: the background is not single, and the measurement window must be taken inside the region
you are fitting to, not "at the top near the edge".

The classic miss this catches: the page's background is brighter than the card's background,
the measurement "at the top edge" returns the page's brightness, and the card is fitted
to someone else's tone — a light spot with a visible edge appears on screen. A median over zones lies here: in a frame with two backgrounds
it accepts one of them and looks plausible, therefore the verdict is exactly a grouping.

The thin strips along the edges are not for beauty: a light 4% band along the top
of the picture does not fall into a third-zone at all, only the edge notices it.

## 5. The seam: whether the patch is visible as an edge on a live screen

`image_seam(path, pos)` looks at the brightness profile across the assumed border:
the median brightness of rectangular one-pixel-wide cuts, `span` cells on each
side. The verdict is decided by the brightness step near the border itself
(±`IMAGE_SEAM_WINDOW`), the difference of the halves' medians is `delta`. The step is looked for
only near the border, because letters on the patch and around it also make
large steps but are not a seam; they stay in `profile_max` and
`profile` for debugging.

The band (`at`) is chosen where there are no glyphs, and the check is done several times
at different `at` — a real step does not run away wherever you move it, while a textual
one freezes in place. The mode `best=True` (`--best`) iterates these `at` itself:
the band positions go across the axis with a step no smaller than its thickness
(`IMAGE_SEAM_SCAN` probes), the verdict is given by the calmest position,
and `agree`/`scanned` show the steadiness — how many probes agree with the verdict.
On text the step is inflated, and one unlucky `at` would declare a seam where
there is none; `--best` removes the manual choice entirely.
The coordinates are taken from the same screen shot; if the border is
a DOM element's edge, `adb_cdp_element_rect` gives the screen rectangles
(`tool/adb_control.md`, §8).

## 6. All four sides of a rectangle: `image_rect_seams`

One border is not enough: a flat CSS layer is invisible only when the joint reads
from none of the four sides, and four `seam` calls with manual counting
of the sides' coordinates is a way to count the wrong way. `image_rect_seams(path, rect)`
takes a rectangle (the `screen` record from `adb_cdp_element_rect` or a tuple
`x,y,w,h`) and runs each side as `seam --best`, looking for the band inside
the rectangle (with an indent from the corners: beyond it a neighboring layer is already measured).
A side lying exactly on the frame's edge is marked `skip` — there is nothing to compare there.
The verdict — `ok`: True when no edge reads as an edge.

## 7. A pair of frames: `image_diff_zones`

"Fixed the contrast" is usually measured with two `image_measure` calls and the
numbers are subtracted in the head — that way it is just as easy to subtract the wrong window as to
look at the wrong one. `image_diff_zones(path_a, path_b)` walks the grid (frame shares, as in the audit)
on two frames at once and gives per zone the modes' brightness and the verdict "not like
in the reference" (the same step, `IMAGE_AUDIT_FLAG`). The windows — shares of each frame,
so a frame of a different height (its own status bar) will not throw off the coordinate; but the
shares count each frame's own arithmetic — hence the warning in which
zones the frames differ, so the measurement window is taken inside your own region.

## 8. An inventory of markup colors: `image_literals`

The tone contract obliges after every tone edit of pictures to re-measure
all CSS tone literals — before that this was grep over the file and eyes.
`image_literals(path)` reads HTML/CSS as text and gives a statement: every
unique color (hex 3/4/6/8 digits without alpha, `rgb()`/`rgba()` reduced to
them) with Rec.601 brightness and the number of occurrences. Next to `image_measure` on
a frame this answers "what is declared in CSS and has the tone not left" in one glance.

## 9. The outline: where the frame is, how many pixels and what color — `image_stroke`

A drawn frame (a picture with an outlined object) is brought into CSS: "two
pixels `#646464`, corner twenty". `image_stroke(path, rect)` measures the stroke
over all four sides of the rectangle: the core's center position and the shift from the given
side, the core's width, the color (the core's mode), the brightness — and the hint in CSS
by viewport-width shares (`--rect`, the `screen` record from `adb_cdp_element_rect`;
without it — the frame along the frame's edge).

How it looks and why exactly so:

- **Each section's brightness profile is a median across the band**
  (`IMAGE_STROKE_BAND`): a text glyph that fell into the section is one-two pixels,
  the median throws it out; a mean would have drifted to the letters' color.
- **The line is looked for by deviation from the local background, not "darker"**
  (`IMAGE_STROKE_CONTRAST`): a frame can also be light (on a dark photo);
  the threshold survives both a dark stroke and a light one.
- **The center's shift is legal up to half the stroke's width:** both PIL and CSS
  `border` draw the border *inward* from the nominal edge, so a 2 px core on
  side 100 lies at 100–101 with center 100.5 — offset will show exactly that.
- **The corner radius — by fitting arc points onto a circle, not by the maximum
  departure of the center.** Right at the corner the stroke stands vertically, there is no median
  section there, and the maximum would underestimate the radius by about twofold; the arc's center lives
  at `(r, r)` from the corner — one degree of freedom, scanning `r` up to `pad` minimizes
  the residual. The estimate's ceiling is `pad`: a radius eaten by the field is not visible at all.
  Corners merging with the neighboring side are filtered by the core's width.

## 10. Transferring tone between frames: `image_expose`

`image_match` makes a frame *the same as* the reference. The reverse question arises
when the tone has already left for its own reason (another exposure, another run):
"this hex from CSS — what will it become on a tinted frame?".
`image_expose(path_a, path_b, pairs)` builds the transfer by reference windows
(`(x0, y0, x1, y1)` in frame shares, the very same in both frames): per each
channel pair of values — a piecewise-linear curve with anchors 0 and 255,
the colors to transfer (`colors=`) are run through it. The amplifier (`gains`)
is counted by the darkest reference: at the light ends the curve more often
hits clipping, and `residual` speaks exactly of that — the maximum
deviation of the prediction from the fact at the references.

Two traps, both raised into an error: references indistinguishable by brightness
(the transfer will not build) and an unclear channel (at least one reference is needed,
otherwise there is nothing to interpolate).

## 11. The markup's tone contract: `image_contract`

The project rule: every hex literal of handwritten markup is copied from
a picture, and a comment nearby names the file and the measurement window. Words in
a comment are not checkable — `image_contract(path)` checks them mechanically:
for each literal it looks for the nearest comment (within
`IMAGE_CONTRACT_GAP` characters) with a picture name and a window in frame shares, loads
the picture (next to the markup, in `public/images/`, `public/`, `images/`) and
compares with the window's mode. Statuses: `ok`, `drifted` (a channel difference larger
than `IMAGE_CONTRACT_TOL` — the tone left after the pictures were edited), `unattributed`
(no file, no window — not checkable by hand) and `missing` (the picture is not
in place). Literals inside comments are not counted: these are quotes ("it was
#aabbcc"), not declarations.

The meaning is not in the green output but in the list of violations: exactly `drifted` is
a forgotten-after-`image_match` re-measurement, and `unattributed` is a literal whose
origin, after a month, nobody will remember.

## 12. Hotspots: pixels ↔ frame shares — `image_frac`

The hotspot arithmetic (`(y − 91) / 2186`) is counted by hand in every assembly.
`image_frac(path, rect=…|box=…, crop=…)` converts both ways: `rect`
(x, y, w, h in pixels of the whole frame, the same `screen` record) — into shares, `box`
(shares) — into pixels. `crop` — **a PIL-box of the cropped window of the whole frame, the very
record the pipeline's `.crop(...)` holds** (`0,91,1080,2277`), not
indents from the sides: the project's numbers are already stored in this form, and
the second form can only make a mistake. It returns `px_cropped` (coordinates in the cropped
frame — the share is counted exactly from them), `frac` (to 4 digits, as in the markup),
`vw` (the same numbers in CSS units — percentages of the cropped frame's **width** for x, y,
w and h: by the mobile convention in vw they set both `top` and `height` so that the layout
scales proportionally; `vw.x` meanwhile is not equal to `frac.x0`, but
`px.x / width × 100`) and `px` (for box — in whole frame pixels).

## 13. Hotspots by eye and by markup: sibling `image_hotspot`

The arithmetic of § 12 is right but mute: the eye believes the picture, and the layout wants ready-made
lines. The sibling module `image_hotspot` (a separate CLI `python -m
image_.image_hotspot`) finishes two loose ends without duplicating `image_frac`:

- `image_hotspot_overlay(shot, rects, crop=…, boxes=…, points=…)` — frames with
  captions over a shot: "whether the window is in place" is visible before the hotspot
  leaves into the layout and the lie surfaces on the phone; coordinates are drawn by
  pixels of the whole frame, `crop` only fixes what the page sees;
- `image_hotspot_markup(rects, hrefs, labels, crop=…)` — ready-made `<a
  href=… class=… aria-label=… style="position:absolute;left:3.7037%…">`
  in percentages of the crop window (the status bar is already subtracted: `top=(y−91)/2186`);
  percentages to 4 digits — the same precision as `frac` in § 12, and the lines can be
  pasted into `<div class="zones">` without manual counting.

⚠ The module is called not only for layout. The second application — **check the measurement
window**: `boxes` takes the record `(x0, y0, x1, y1)` (the same as `crop`,
`image_grain_measure(box=…)` and `ai_landmark_zones`) has, `points` draws the
landmarks the window was built from. One picture answers both "is the window in
place" and "why is it there". The skin measurement window in AnotherAi stood for half a year not on
a cheek but on an eye — caught only by this.

## 14. The caption font on a picture: `image_font`

Pillow's built-in font has no Cyrillic and draws squares — a montage built
for reading by eye becomes unreadable. `image_font(size)`
picks DejaVu from the system, otherwise gives the built-in one.

⚠ **In a thin container there may be no font at all** (verified: on the host
DejaVu is there, in `app_photo_gen` — not). The sign: the object has no `path`
attribute. It is cured by a line in the image (`fonts-dejavu-core`); until it is cured —
write captions in Latin.

⚠ The same pick lies privately in `clacoto_tools/adb_/adb_rec.py:_label_font` — it was
the first. Collapse it at the next edit of that file; do not start a third copy.

## 14a. Arrows on a screenshot for a ticket: `image_arrow`

A frame over a dense table gets lost, an arrow without a frame does not say what
it points at. `image_arrows(shot, [{'box': (x, y, w, h), 'label': '…'}], out)` —
both at once: a rounded frame around the place, an arrow to the right (does not fit — to the left),
a caption in white on a plate by the tail; labels at one height are spread vertically.
The font is `image_font`, Cyrillic does not turn into squares.

⚠ Coordinates — frame pixels. Do not take them by eye: from a browser page —
`locator.bounding_box()` (that is what `browser_login_shots --mark` does); with
`device_scale_factor` ≠ 1 multiply by it.

```bash
python3 -m clacoto_tools.image_.image_arrow shot.png out.png --mark '120,240,600,40=Payco in the cascade'
```

## CLI

```bash
python3 -m clacoto_tools.image_.image_ measure page.png --box 0.55,0.015,0.95,0.06
python3 -m clacoto_tools.image_.image_ measure page.png --top 5
python3 -m clacoto_tools.image_.image_ audit card.png
python3 -m clacoto_tools.image_.image_ seam shot.png --pos 362 --at 690
python3 -m clacoto_tools.image_.image_ seam shot.png --pos 655 --at 232 --axis y
python3 -m clacoto_tools.image_.image_ seam shot.png --pos 908 --best   # finds the band itself
python3 -m clacoto_tools.image_.image_ rect-seams shot.png --rect 908,144,99,115
python3 -m clacoto_tools.image_.image_ diff original.jpg shot.png
python3 -m clacoto_tools.image_.image_ literals www/document.html
python3 -m clacoto_tools.image_.image_ match a.png b.jpg --target ref.jpg --backup orig/ --box ...
python3 -m clacoto_tools.image_.image_ stroke framed.png --rect 908,144,99,115 --pad 30
python3 -m clacoto_tools.image_.image_ expose before.png after.png --pair 0,0,0.2,0.2 --pair 0.4,0.4,0.6,0.6 --color 114,113,105
python3 -m clacoto_tools.image_.image_ contract www/app.html
python3 -m clacoto_tools.image_.image_ frac shot.png --rect 66,290,949,1542 --crop 0,91,1080,2277
python3 -m clacoto_tools.image_.image_ frac shot.png --box 0.0611,0.0914,0.9407,0.7991 --crop 0,91,1080,2277
```

`--target` — a reference file (its background's brightness is taken) or a number 0–255;
`--out` — a directory, otherwise in place; the output is per line:
`was → became (target, written|already within tolerance) → file`.