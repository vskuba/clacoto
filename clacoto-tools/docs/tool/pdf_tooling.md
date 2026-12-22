# PDF — what to look with, what to check by, what to print with

> A PDF is looked at structurally (`pdf_info`: MediaBox, fonts, the presence of a text
> layer) and pixel-wise (`pdf_diff` against a reference). Generation is by browser
> printing (`pdf_print_html`) — then the document is vector and the page size is set by
> CSS `@page`. The tool is `clacoto_tools/pdf_`, CLI `python3 -m clacoto_tools.pdf_.pdf_`
> (spans, pictures, table of contents, and a page sheet — separate CLIs: `pdf_.pdf_spans`,
> `pdf_.pdf_xobject`, `pdf_.pdf_toc`, `pdf_.pdf_sheet`).

Search: inspect a pdf, render a pdf page, compare pdf against a reference, extract words with coordinates from pdf, pdf table of contents, pdf images with rectangles

## 1. Purpose

Inspect a PDF's structure and text, compare it against a reference, and print a new one from
HTML. The page covers the measurement order and the places where a PDF differs from the browser
that printed it.

## 2. Commands

```bash
python3 -m clacoto_tools.pdf_.pdf_ extract card.pdf --out-dir /tmp/fonts
python3 -m clacoto_tools.pdf_.pdf_spans get file.pdf [--page N]
python3 -m clacoto_tools.pdf_.pdf_xobject list file.pdf [--page N]
python3 -m clacoto_tools.pdf_.pdf_ print page.html out.pdf --seed 'reserveData=@data.json'
python3 -m clacoto_tools.pdf_.pdf_ diff gold.pdf cand.pdf --dpi 300 --out-dir /tmp/d
```

## 3. How it works

### 3.1 Structure: look at `pdf_info` first

`pdf_info(path)` — the passport: pages, `mediabox` of each (in points, 1 pt = 1/72 inch), fonts,
`text_chars`. The order of parsing someone else's PDF:

1. **MediaBox** — the real page size, not "A4 by default". A document printed by a browser from
   `@page` carries the size written in CSS.
2. **`text_chars == 0`** — there is no text layer, everything is baked into a raster: the document
   can be neither checked by text extraction nor have a value copied from it.
3. **Fonts**: `subset` (the `ABCDEF+` prefix) — the file holds a subset, re-encodable by the
   printing engine (CFF→glyf, the upem scale). Comparing such with the master font by outlines is
   useless.

The origin is different, and this is a frequent mistake:

| What | Origin |
|-----|------------------|
| `mediabox` from `pdf_info` | PDF: bottom left |
| the windows of `pdf_whiteout` / `pdf_diff` | HTML style: top left |

### 3.2 The bridge to fonts: `pdf_fonts_extract`

`pdf_fonts_extract(pdf)` gives the embedded fonts as bytes
(`{"basefont","format","subset","bytes","file"}`), with `--out-dir` it also writes them as files.
The bytes are a direct entry into the font tools — they live in the extension plugin
(`docs/rule/ecosystem.md`), accept a path, bytes, and a stream, and are found by name where the
plugin is installed. CLI: `python3 -m clacoto_tools.pdf_.pdf_ extract card.pdf --out-dir /tmp/fonts`.

### 3.3 Words with coordinates: `pdf_spans_get` — `clacoto_tools/pdf_/pdf_spans.py`

`pdf_spans_get(path, page=0)` — the page's words: `[{'text','x_mm','y_mm','size_pt','font'}]` in
reading order, the angle — millimeters from the top left (the same system as `pdf_whiteout`
windows). If `pdf_info.text_chars` answers "is there a text layer", the spans answer "where is
which word and in what size": a printed template check is done with them, not by pixel comparison.

Gluing `pypdfium2`'s per-character boxes into words: a new span starts on a font change, a size
change or baseline change, on a gap more than 0.3·size, and on a real space character — so
kerning stays inside the word. `size_pt` is the product of `get_font_size()` by the `d` factor of
the text matrix. CLI: `python3 -m clacoto_tools.pdf_.pdf_spans get file.pdf [--page N]`.

### 3.4 The page's pictures: `pdf_xobject_get` — `clacoto_tools/pdf_/pdf_xobject.py`

`pdf_xobject_get(path, page=0)` — `[{'name','rect_mm':[x,y,w,h],'width_px','height_px',
'transform':[a,b,c,d,e,f]}]` in draw order; `rect_mm` — millimeters from the top left corner,
`width_px`/`height_px` — the source's pixels. `transform` is the CTM at the moment of `/Do`:
rotation and reflection are more honestly seen by the matrix than by a bounding box.

The stream is walked by operators, not by regex over `Do`: the state is kept by the `q/Q` stack and
`cm` is pre-multiplied, `Resources` is read with page inheritance. Marked content
(`/Figure <</MCID 51 >>BDC … EMC`, how Word prints) is thinned at the `<<`/`>>` delimiter level —
without this a glued `>>BDC` loses the operator and the picture under the mark disappears. Nested
Form XObjects are not unfolded — only the page-level pictures. CLI:
`python3 -m clacoto_tools.pdf_.pdf_xobject list file.pdf [--page N]`.

### 3.5 Checking against a reference: `pdf_render` + `pdf_diff`

The pixel comparison renders both files to the same density and reports difference statistics:

- `max_diff` up to ~30 — the copies match within rasterization;
- single 200+ **on the edges of text glyphs** — anti-aliasing of different engines, not an error;
  look at the regions, not the pixels;
- a systematic shift of all content — look for a layout rounding: Chrome places raster boxes into
  whole CSS pixels (see §3.6), the compensation is `transform: scale(...)` with the factor "exact
  pt / whole px".

The density for text documents is 300 dpi: lower hides kerning divergences, higher adds
compression noise. The check windows (`regions`) are in pixels of this same density; the `"page"`
key (numbering from zero, first by default) moves the window to any page.

### 3.6 Generation: print with a browser, do not draw by hand

`pdf_print_html(html, out)` — the same engine (Skia) the browser prints pages with: a vector PDF,
`@page size … margin: 0` sets the MediaBox exactly. The flags are not accidental: without a
separate profile and `--virtual-time-budget` a web font does not load in time and the PDF comes out
with a placeholder font; without `--no-pdf-header-footer` the date and URL creep in.

⚠⚠ **The binary is found by the shared search with `web_`** — `web_shot_browser()`: first PATH,
then the playwright cache (`~/.cache/ms-playwright`). `pdf_chrome()` has no search of its own: in
an application container the browser is installed by `playwright install chromium-headless-shell`,
and it never gets into PATH.

The raster frame (a whited-out page PNG) is laid out with compensation: put the picture into
**whole** CSS pixels and return the exact sizes with `transform: scale(...)`.

**A page that reads `localStorage` is printed from the CLI like this:**
`python3 -m clacoto_tools.pdf_.pdf_ print page.html out.pdf --seed 'reserveData=@data.json'` (the
value is a JSON literal or `@file`). `pdf_print_seeded(html, out, storage)` prints in two passes of
one profile: the first opens a service seeding page that writes `localStorage` and goes to the
document; the second prints the document itself, already with the data. The service page is served
by the same temporary server and runs on `http://` — on `file://` the storage is another.

**The window crop for a check — `pdf_crop(src, box_mm, out_png, dpi=150)`:** `src` is a PDF or
PNG, the window in millimeters from the **top left** corner, `scale` — a Lanczos zoom over the
density. CLI: `python3 -m clacoto_tools.pdf_.pdf_ crop doc.pdf 40,120,120,140 /tmp/f.png --dpi 300 --scale 4`.

### 3.7 A QA document: skeleton → table of contents itself → page sheet

Three functions close the chain:

* `html_report(spec)` — the skeleton of a printed document: cover, legend, table of contents,
  parts and sections; the `@page` CSS is tuned for Chrome printing. The numbers in
  `<span class="pg" data-for>` stay empty. The builder lives in the extension plugin
  (`docs/rule/ecosystem.md`); the markup contract is what `pdf_build_toc` reads.
* `pdf_build_toc(html, out_pdf)` — printing → finding the headings by the text layer → writing the
  numbers in → reprinting until the numbers stop changing (two passes normally, a third as
  insurance). The search text is taken from `<span class="t">` of the table of contents' own
  lines (`data-find` on the span overrides it); the page where more than half of the headings
  gathered (and at least two) is declared the table of contents and excluded. A heading not found
  stays with `?` and lands in `unresolved`; the CLI exits nonzero on unresolved ones. The source
  HTML is edited atomically (temp + rename).
* `pdf_contact_sheet(pdf, out_png)` — the pages as a grid into one PNG (`pdf_render` +
  `image_sheet`).

CLI: `python3 -m clacoto_tools.pdf_.pdf_toc doc.html doc.pdf [--skip 1,9]`,
`python3 -m clacoto_tools.pdf_.pdf_sheet doc.pdf sheet.png [--pages 2,5]`.

⚠ `pdf_build_toc` edits the HTML source in place: a repeated print is idempotent, the written-in
numbers are recognized and do not move until the layout shifts.

### 3.8 The acceptance checklist for a generated PDF

1. `pdf_info` of the candidate: pages, MediaBox like the reference; `text_chars > 0` where the
   text layer is promised.
2. `pdf_diff(reference, candidate, dpi=300, out_dir=…)` — statistics and a side-by-side look for
   the text blocks.
3. The font is not a placeholder (`pdf_info.fonts[].basefont`).
4. CLI: `python3 -m clacoto_tools.pdf_.pdf_ diff gold.pdf cand.pdf --dpi 300 --out-dir /tmp/d`.

## 4. Known problems

1. **MediaBox ≠ A4** — the page size can be 595.92×841.92 pt; compare against the reference.
2. **Chrome rounds raster boxes to whole CSS pixels** — the background picture stretches by a
   fraction of a pixel, the text "drifts"; use a whole box + `transform: scale(...)`.
3. **HTML text is not placed by the baseline** — exact typography needs SVG `<text>` with the
   baseline `y`.
4. **A web font at printing without `--virtual-time-budget` does not finish loading** — the PDF
   looks "similar, but not it"; check `pdf_info.fonts`.
5. **A PDF font subset is not the master** — its outlines are re-encoded; the "master vs file"
   check by glyphs lies.
6. **`FontFile2` is not always a stream** — a dictionary without `stream` (a formal embedding):
   `pdf_fonts_extract` gives `b""` on such, does not fall.
7. **`pypdf.extract_text` spreads letters with spaces** — "ACME" becomes "A C M E"; use
   `pdf_spans_get`, which glues pypdfium2's boxes back.
8. **The size from resources is before the scale** — the text matrix carries the factor `d`;
   `Tf 35`, printed 17.5, is not an error; `pdf_spans_get` gives the live size.
9. **`/Do` without `cm` — a square at the origin** — a regex extraction of pictures does not know
   the matrix; the honest rectangle comes from the CTM walk (`pdf_xobject_get`).
10. **`>>BDC` without a space** — Word prints marked content with a glue; a tokenizer that lets
    `\S+` swallow it loses the operator and the picture under the mark.
11. **`localStorage` lives by origin, not by file** — a page opened with `file://` does not see
    data written with `http://`; print such pages only through `pdf_print_seeded`.
12. **The seed page is ASCII only** — a `<script>` without `<meta charset>` guesses the encoding
    wrong; `pdf_seed_page` writes `ensure_ascii=True` and escapes `<`/`>`.
13. **The table-of-contents page passes itself off as every section** — `pdf_build_toc` excludes
    such itself (more than half the headings, at least two); a partial duplicated table of contents
    in an appendix has to be added to `--skip`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          d362790f
pdf           eeadbf17
pdf_sheet     8e5f101b
pdf_spans     baa740ce
pdf_toc       6ae19b6a
pdf_xobject   27e82b12
-->
