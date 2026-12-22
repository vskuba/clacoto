# Frame geometry — background field, content border, dots, rounded cutout

> The background "through" the content is built up from the side strips (`image_layout_bgfield`),
> the content block's border is searched by the steepest drop from this background
> (`image_layout_edge`), a row of indicator dots — by the maximum of a column's
> deviation (`image_layout_dots`), a card's glass is cut with SDF alpha into RGBA
> (`image_layout_alpha`, `image_layout_cutout`).
> The tool is `clacoto_tools/image_` (module `image_layout`), CLI:
> `python3 -m clacoto_tools.image_.image_layout`. About tone and seams — the neighboring `tool/image_tooling.md`.

Search: measure frame geometry, background field behind content, content border by gradient, indicator dots, rounded rectangle alpha cutout

## 1. Purpose

Measure the background field, content border, indicator dots and rounded cutout of a frame.

## 2. Commands

```bash
python3 -m clacoto_tools.image_.image_layout`. About tone and seams — the neighboring `tool/image_tooling.md`.
python3 -m clacoto_tools.image_.image_layout bgfield slide.png --xy 540,900 --xy 80,1700
```

## 3. How it works

### 3.1 The background field: what would be behind the picture if the picture were not there

`image_layout_bgfield(src)` returns a float32 array of the same shape as the frame:
"what color the background would be here". It is built from what the content did not cover:
medians of the side strips (4% of width each at the edges) are interpolated horizontally,
then the field is pulled to the medians of the top and bottom zones (the strip under
the status bar, the strip above the tab panel) — without this correction the horizontal
interpolation diverges from the real background at the frame's edges.

Why: an app's screen is half covered by a card, and the CSS underlay's tone
must match the picture (`tool/image_tooling.md`, the tone contract) —
one has to measure it where it is not visible. On a carousel of ten frames the
field + the card's mask give a delta that brings all frames' backgrounds to the
reference's background without touching the glass.

- **The zones' windows — always specific pixels of the frame, not "by eye" shares.** The defaults
  in the constants — just a typical mobile frame; before trusting them check
  with points: the CLI prints the field at arbitrary `--xy`, compare with the frame's clean
  spots (there |frame − field| must be units).

### 3.2 The content border: gradient maximum, not a threshold

`image_layout_edge(src, band, search)` by the response |frame − field| returns
`rise_at`/`fall_at` — the rows (or columns) where the content starts and
ends. The border — the row of the **new level**: the response jumped between i and i+1,
therefore 325, not 324.

- **A threshold lies in the larger direction.** The walk "first row where response > N"
  slips down onto bright trivia below the border: the card glass's true
  edge is 1616, and the threshold walk drifted to 1713 — onto a row of light dots under
  the card. The steepness of the drop stays on the content.
- **Smoothing shifts the border by half a window.** A moving average of the profile
  before differentiation dragged the glass's edge from 325 to 309; by default
  smoothing is off, noise is suppressed by the median across the `band`
  strip.
- **Take `band` over a glyph-free zone.** A median across a strip does not save from
  text lines running through the whole strip; a frame always has a vertical
  gap between the card and the edge — strip with it (in the examples `(700, 940)`).
- **`search` is mandatory when there are several transitions.** A photo inside the card
  gives a drop of 34 steps — steeper than the glass's border (16–17); the global argmax
  finds the photograph. One searches a window around the expected border: `search=(200, 450)`
  for the top, `(1450, 1750)` for the bottom — on three different slides this is stably
  325/1616.

### 3.3 Indicator dots: deviation peak, not brightness

`image_layout_dots(src, band)` over a dot-row band returns segments
`{center, width, peak}` and the active slot. For a column — the **maximum**
|frame − field| over the strip.

- **Averaging over the strip blurs the dot.** The dot is thin (~20 px in a 2400
  frame), the strip 60 px: the columns' mean brightness barely grows, five of six
  dots were lost. The maximum catches all six (the step between centers 44 px,
  exactly carousel-sized).
- **The active slot does not read by brightness.** The median brightness of all six
  dots differs by 1–2 steps — an argmax over it gave a random slot.
  The deviation peak from the field separates reliably: active 22–30, inactive 10–16,
  twofold. Verified on ten frames of the original — the slots converged with
  the inspected montage.

### 3.4 The cutout: rounded alpha over a live background

`image_layout_alpha(h, w, rect, radius, feather)` — a rounded
rectangle's mask (signed distance to it: `d = min(max(qx, qy), 0) +
hypot(max(qx,0), max(qy,0)) − r`), `image_layout_cutout(src, out, rect,
radius)` applies it and writes an RGBA file. Application: the page draws a live
background (a CSS gradient with animation), the picture as a layer carries only the card's glass.

- **`feather` is mandatory, JPEG shifts the edge by ±1 px.** A sharp mask on
  a live background under the cutout gives a whitish thread along the perimeter; an 8 px transition
  hides it from the eye completely.
- **`zero_hidden` — this is the file size.** Under full transparency lie
  gradient pixels the codec has no reason to preserve: the same slides 1080×1986
  — PNG 2.8 MB against WebP q90 ~170 KB with bit-in-bit matching alpha.
  Zeroing RGB under alpha by itself brings PNG down to 1.2 MB — little, the format
  decides more.
- **Measure the radius by the arc, not "a strip at the corner".** An attempt to estimate the rounding
  with a horizontal cut near the corner gave a false "there is no radius"; an SDF with
  a guessed radius is compared visually on a montage (`image_frames_grid`).

### 3.5 CLI

```bash
python3 -m clacoto_tools.image_.image_layout bgfield slide.png --xy 540,900 --xy 80,1700
python3 -m clacoto_tools.image_.image_layout edge slide.png --band 700,940 --search 200,450
python3 -m clacoto_tools.image_.image_layout dots shot.png --band 1740,1800
python3 -m clacoto_tools.image_.image_layout cutout slide.png --rect 86,325,992,1616 \
    --radius 48 --out card.webp
```

## 4. Known problems

1. **The content border is a gradient maximum**, not a threshold; a flat frame has no border.
2. **Indicator dots are deviation peaks**, not brightness maxima.
3. **A rounded cutout is an alpha operation over a live background**, not a crop.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          7b375f7b
image_layout  cbed91f2  unverified
-->
