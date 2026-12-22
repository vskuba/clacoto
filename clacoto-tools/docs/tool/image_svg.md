# SVG into raster of an exact size — supersampling instead of luck

> A vector icon (an Android `drawable/*.xml`, a logo from a mockup) one sometimes
> needs to get as a picture: a PNG of a given size with a transparent background. There is no browser
> render at hand, and "opened in ImageMagick and saved" gives jagged beveled edges on diagonals. `image_svg_render` renders with threefold
> oversampling and shrinks with LANCZOS — smoothing is computed on a large raster.
> The tool is `clacoto_tools/image_` (module `image_svg`), CLI:
> `python3 -m clacoto_tools.image_.image_svg`. To measure the result — `tool/image_scan.md`.

Search: render svg to png exact size, supersample an svg, rasterize a vector icon, transparent png from svg

## 1. Purpose

Render an SVG icon to a transparent PNG of an exact size with supersampling.

## 2. Commands

```bash
python3 -m clacoto_tools.image_.image_svg`. To measure the result — `tool/image_scan.md`.
python3 -m clacoto_tools.image_.image_svg icon.svg                    # png next to the source, 512
```

## 3. How it works

### 3.1 Why supersampling, not one pass

ImageMagick rasterizes SVG itself (its own renderer, without librsvg — it may be
absent), and at the target size the curves come out as steps: a smoothing filter
there is already beside the point, the geometry has had time to color into the pixel grid. A render at
`size × supersample` (by default ×3) with a subsequent LANCZOS shrink
computes the contour on a threefold denser grid — the edge comes out like from a browser.
The price — a temporary raster in a temporary directory; it is deleted in any
outcome.

### 3.2 Size and viewBox

The function `image_svg_render(svg, out='', size=512, supersample=3)` takes a path
to a `.svg` or the markup itself as a string; `size` — a side or a pair `(w, h)`.
The source `width`/`height` are removed, the canvas is set to `size ×
supersample`, the alpha is preserved (PNG RGBA, background transparent).

The content's scale is taken from `viewBox`. If there is none but there are numeric
`width`/`height` — `viewBox="0 0 W H"` is synthesized from them. Neither — `ValueError`: there is nothing to scale the content
by, silently drawing "however it goes" is worse than an honest error.

### 3.3 `magick` or `convert` — and how not to mix them up

One looks for `magick` (v7), then `convert` (v6). The treachery is that `convert` in
Linux is also a file-system conversion utility from util-linux: it exists
almost everywhere and does something completely different. Therefore a candidate is checked with a call
of `-version` by the word `ImageMagick`; if no real one is found — `FileNotFoundError` with
a text about what to install.

### 3.4 CLI

```bash
python3 -m clacoto_tools.image_.image_svg icon.svg                    # png next to the source, 512
python3 -m clacoto_tools.image_.image_svg logo.svg -o /tmp/logo.png --size 1024
python3 -m clacoto_tools.image_.image_svg glyph.svg --size 64 --supersample 6
```

## 4. Known problems

1. **A small raster gives "extra" pixels along the figure's edge** — the smoothing
   halo and filter ringing add 1–2 px of almost invisible pixels;
   `image_scan_bbox` on a 64 px raster will count an extent larger than the geometric
   one (on 1024 it converges to hundredths). Measure geometry — at ≥256 with a strict tone and
   a small `tol`.
2. **A transparent background is a check, not a presumption** — after the render it's worth
   looking that the frame's corner has alpha 0: if the renderer filled a gray background instead
   of none — the flag `-background none` went missing somewhere (in one's own code, outside
   the module, it is the first thing forgotten).
3. **Complex gradients and filters — as the renderer draws them** — ImageMagick's internal
   renderer does not support half of SVG 2; the final truth is
   the raster, it is what is compared (`image_scan_bbox`, `image_` comparison), not
   an expectation of "like in a browser".
4. **`convert` without the word ImageMagick in the version is not ImageMagick** — the util-linux
   utility answers the same call; the module's check is done, but during manual
   command debugging in a shell this is the first candidate for "the command exists, but
   does nonsense".

<!-- docs_lint:synced — written by docs_lint, do not edit
page          feb818cc
image_svg     23eb35b7  unverified
-->
