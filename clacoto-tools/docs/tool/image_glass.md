# Image Glass — a glass tile: transparent webp with a translucent plate

> The card must be translucent glass over live wallpaper, not
> an opaque patch? `image_glass_plate` bakes an RGBA underlay: outside
> the rounding — zero alpha, inside — a fill with alpha, along the contour — a dark
> rim; `image_glass_bake` lays glyphs from the dump on top and saves a
> lossless webp. The fill color is taken not by eye but by the glass contract from
> `tool/image_tone.md`.

Search: glass tile as transparent webp, translucent plate with rim, bake a glass panel, glass underlay for a card

## 1. Purpose

Bake a translucent glass tile into an RGBA webp with a plate and rim.

## 2. Commands

```bash
python3 -m clacoto_tools.image_.image_glass dump.png tile.webp \
    --rects 86,325,992,960 --fill 190,218,190,69 --radius 40 --rim 0,0,0,12
python3 -m clacoto_tools.image_.image_glass dump.png plain.webp --rects 0,0,100,50 --fill 190,218,190,69 --no-ink
```

## 3. How it works

### 3.1 Interface

```python
image_glass_rounded_mask(size, rects, radius, ss=4)      # -> (h, w) float 0..1, soft edge
image_glass_rim_mask(size, rects, radius, rim_w=2, ss=4) # -> a ring: outer mask minus inner
image_glass_plate(size, rects, fill, radius=0, rim=None, rim_w=2, ss=4)   # -> PIL RGBA
image_glass_bake(src, out, rects, fill, radius=0, rim=None, rim_w=2, ink=True,
                 ink_offset=10, ink_slope=30.0, crop=None, ss=4)
# -> {'out', 'size', 'bytes', 'alpha_share', 'rects'}
```

The plates' `rects` are canvas rectangles in pixels; the canvas is the source's size
(after `crop`, when given). The fill and the rim are `(r, g, b, a)` with alpha 0..255
**as it is stored in webp** (not a percent); a triple gets alpha 255. A rim `rim=None` — without one; the working
glass setting of the batch is `rim=(0, 0, 0, 12)` 2 px wide: a living card
is finished with a dark crisp outline, a light frame fakes the original.

```bash
python3 -m clacoto_tools.image_.image_glass dump.png tile.webp \
    --rects 86,325,992,960\;86,982,992,1616 --fill 190,218,190,69 \
    --radius 40 --rim 0,0,0,12 --crop 0,91,1080,2077
python3 -m clacoto_tools.image_.image_glass dump.png plain.webp --rects 0,0,100,50 --fill 190,218,190,69 --no-ink
```

### 3.2 Where this fits in work

A glass card in an interface clone: a pixel picture over a live
background cannot follow the wallpaper — on the wallpaper's light phase the patch is whiter than the
surroundings, on the dark one blacker, and the eye sees a square. The right answer is RGBA: a plate with
alpha, and the WebView itself blends the wallpaper in.

The color and alpha are not fitted by eye — they are decided by the glass from the tone contract
(`tool/image_tone.md`, §3.2): measure the original's live delta
`image_tone_row_delta`, decide with `image_tone_glass_solve(bg, delta,
alpha)` — its `fill` is the plate color (`clipped` lists channels that went out of bounds);
after assembly verify with a live shot of the clone
`image_tone_glass_verify`. The alpha is taken the one that holds the glyphs' shape: the
smaller the alpha, the harder the darkening "pulls up" the translucency, and
the compromise is checked on the text's edge.

The glyphs' layer (`ink=True`) lifts from the source everything darker than the plate's background:
the field's brightness median is taken for "glass", `ink_offset` — how much darker
than that median a glyph starts getting alpha, `ink_slope` — how much darker still it
becomes fully opaque (`ink_offset + ink_slope` below the median).
The card's background (exactly the median) gives alpha zero and does not spoil the plate; therefore
the fields' windows for measurements and the glyphs' median look into the same dump.

## 4. Known problems

1. **Lossy WebP at a small alpha draws a dark fringe along the rounding** —
   we always save `lossless=True, exact=True` (built into `bake`); with q90
   the glass's edge is a ladder of black dots, and "fix the alpha" will not help here —
   what is lost is color interpolation under the transparency.
2. **RGB under alpha=0 is black after compositing** — `alpha_composite` kills
   the color where both layers are transparent; a browser interpreting files as
   premultiplied will show a dark haze around the whole plate. `bake` and `plate`
   repaint the emptiness to the fill's color (`_fill_under_alpha`).
3. **A hard mask along the rounding reads as a ladder** — Pillow draws the radius
   as an arc without halftones, and at 25% alpha every step is visible; the mask is drawn
   ×4 and shrunk by BOX — the edge becomes soft over 4–5 px, like in the original.
4. **`img.alpha_composite(over)` without assignment spoils the base** — the method
   mutates the receiver and returns `None`; compose is the module function
   `Image.alpha_composite(base, over)`, and only its result goes further.
5. **`ink=False` gives the plain plate, not the dump** — the source contributes only with
   `ink=True`, where glyph alpha is `(field - lum - ink_offset) / ink_slope` (clipped) inside
   the rounding; the card background (the field's luma median) yields exactly zero and does
   not spoil the plate. The threshold comes from the field's median, not a constant.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          324e611d
image_glass   a23f42a8
-->
