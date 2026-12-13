# PDF — with what to look, with what to compare, with what to print

> A PDF is looked at structurally (`pdf_info`: MediaBox, fonts, the presence of a text
> layer) and pixel-wise (`pdf_diff` against a gold standard). They generate it by a browser
> print (`pdf_print_html`) — then the document is vector and the page size is set by the CSS
> `@page`. The tool — `.clacoto/core/pdf_`, CLI: `python3 -m pdf_.pdf_`
> (spans, pictures, the table of contents and a sheet of pages — separate CLIs: `pdf_.pdf_spans`,
> `pdf_.pdf_xobject`, `pdf_.pdf_toc`, `pdf_.pdf_sheet`);
> dependencies — `pip install -r .clacoto/core/requirements-doc.txt` (the module's
> import will pass even without them, the function call will fall).

## 1. Structure: look at `pdf_info` first

`pdf_info(path)` — a passport: pages, each page's `mediabox` (in points, 1 pt =
1/72 inch), fonts, `text_chars`. The order of parsing someone else's PDF:

1. **MediaBox** — that is the real page size, not "A4 by default".
   A document printed by a browser from `@page` carries the size written
   in the CSS, and it rarely matches A4 to the hundredths.
2. **`text_chars == 0`** — there is no text layer, everything is baked into a raster:
   such a document can be checked neither by text extraction nor can a value
   be copied out of it.
3. **Fonts**: a `subset` (the prefix `ABCDEF+`) — the file holds a subset,
   recoded by the print engine (CFF→glyf, upem scaling). Comparing such a one
   with a master font by contours is useless — see `font_tooling.md`.

The coordinate origin differs, and this is a frequent mistake:

| What | Coordinate origin |
|-----|------------------|
| `mediabox` from `pdf_info` | PDF: from the bottom left |
| the `pdf_whiteout` / `pdf_diff` windows | HTML-style: from the top left |

## 2. The bridge to fonts: `pdf_fonts_extract`

`pdf_fonts_extract(pdf)` returns embedded fonts by bytes
(`{"basefont","format","subset","bytes","file"}`), with `--out-dir` it also writes
them as files. The bytes are a direct entry into `font_` (its functions take a path, bytes and
a stream), temporary files are not needed:

```python
from pdf_.pdf_ import pdf_fonts_extract
from font_.font_ import font_compare

subset = pdf_fonts_extract("card.pdf")[0]
font_compare(subset["bytes"], "master.ttf")   # a comparison normalized by upem
```

CLI: `python3 -m pdf_.pdf_ extract card.pdf --out-dir /tmp/fonts`.

## 3. Words with coordinates: `pdf_spans_get` — the file `tools/media/pdf_/pdf_spans.py`

`pdf_spans_get(path, page=0)` — a page's words: `[{'text','x_mm','y_mm',
'size_pt','font'}]` in reading order, the corner — millimeters from the top left
(the same system as the `pdf_whiteout` windows'). If `pdf_info.text_chars`
answers "is there a text layer", then spans — "where which word is and in what
type size": a print template's check is done by them, not by a pixel comparison —
a field's value by its name, a coordinate in mm, a type size in points.

The gluing of per-character `pypdfium2` boxes into words: a new span starts at
a change of font, type size or baseline, at a gap larger than 0.3·size and at a
real space character — that is how kerning stays inside a word, and an interval
becomes a border. `size_pt` — the product of `get_font_size()` by the multiplier
`d` of the text matrix: "the type size already with the scale accounted for" (see the rakes).

CLI: `python3 -m pdf_.pdf_spans get file.pdf [--page N]`.

## 4. A page's pictures: `pdf_xobject_get` — the file `tools/media/pdf_/pdf_xobject.py`

`pdf_xobject_get(path, page=0)` — `[{'name','rect_mm':[x,y,w,h],'width_px',
'height_px','transform':[a,b,c,d,e,f]}]` in drawing order; `rect_mm` —
millimeters from the top left corner, `width_px`/`height_px` — the source's pixels.
`transform` — the CTM at the moment of `/Do`: a rotation and a reflection are more honest
to see by the matrix, a rotated picture's bounding box always
rounds up to the "outer" corners.

The stream's walk — by operators, not by a regex over `Do`: the state is kept by a `q/Q` stack
and pre-multiplies `cm` (see the rakes), `Resources` is read with the page's
inheritance. Marked content (`/Figure <</MCID 51 >>BDC … EMC`, that is how Word
prints) is thinned out at the level of the `<<`/`>>` delimiters — without this
a glued `>>BDC` loses an operator and the picture under the mark disappears from the scanner
(on the original eVOD — that is exactly how the single QR block used to vanish). Nested
Form XObjects are not unfolded — only page-level pictures.

CLI: `python3 -m pdf_.pdf_xobject list file.pdf [--page N]`.

## 5. Comparison with a gold standard: `pdf_render` + `pdf_diff`

A pixel comparison — rendering both files at the same density and the statistics of
the difference. The threshold "is this a difference or not":

- `max_diff` up to ~30 — the copies match within rasterization;
- single 200+ **on the edges of text glyphs** — anti-aliasing of different engines,
  not an error; one must look at regions, not pixels;
- a systematic shift of the whole content — look for a layout rounding: Chrome
  aligns raster boxes to whole CSS pixels (see §6), the compensation —
  a `transform: scale(...)` with a coefficient of "exact pt / whole px".

The density for text documents — 300 dpi: lower — kerning divergences are not visible,
higher — compression noise. The check windows (`regions`) are set in pixels
of this same density; the `"page"` key (numbering from zero, the first by default)
moves a window onto any page — a page rides back into the answer as an echo in
every window.

## 6. Generation: print by a browser, do not draw by hand

`pdf_print_html(html, out)` — the same engine (Skia) with which a browser itself
prints pages: a vector PDF, `@page size … margin: 0` sets the MediaBox
exactly. The flags in the function are not random: without a separate profile and
`--virtual-time-budget` a web font does not have time to load and the PDF comes out
in a stub font; without `--no-pdf-header-footer` a date and a URL climb in.

⚠⚠ **The binary is looked for by a general search with `web_`** — `web_shot_browser()`: first
the PATH, then the playwright cache (`~/.cache/ms-playwright`). There is no longer
a search of its own at `pdf_chrome()`: it looked only into the PATH, and in an application's
container the browser is installed by `playwright install chromium-headless-shell`, and into
the PATH it never gets. The print answered "chrome not found" with a live
browser with which the neighboring `web_shot` in the same machine took frames. Two
answers to one question — always a reason to merge them into one function.

A raster framework (a whitened PNG of a page, data is laid on top of it)
is laid out with a compensation: put the picture into **whole** CSS pixels and
return the exact sizes by `transform: scale(...)` — transformations are painted fractionally,
while the layout — is rounded.

**A page reading `localStorage` is printed from the CLI like this:**
`python3 -m pdf_.pdf_ print page.html out.pdf --seed 'reserveData=@data.json'`
(the value — a JSON literal or `@file`). `pdf_print_seeded(html, out, storage)`
does not "stir" data into the page, but prints in two passes of one profile:
first a service seed page opens, which writes `localStorage` and leaves
for the document; second — the document itself, already with data. That is how the browser's model
is honest: `storage` belongs to the source (origin) and survives a transition.
The service page is served by the same temporary server and works over `http://` —
on `file://` the storage is a different one (see "Rakes").

**Cut a window for a check — `pdf_crop(src, box_mm, out_png, dpi=150)`:**
`src` — a PDF or a PNG, a window in millimeters from the **top left** corner (the same
system as `pdf_whiteout`'s, not pdfium's bottom-left), `scale` — a zoom by Lanczos over the density.
It is needed to look at a document's margin by eye
without third-party viewers: `pdf_crop(doc.pdf, (40, 120, 120, 140), "/tmp/f.png", scale=4)`.
CLI: `python3 -m pdf_.pdf_ crop doc.pdf 40,120,120,140 /tmp/f.png --dpi 300 --scale 4`.

## 7. A document QA: a skeleton → the TOC itself → a sheet of pages

HTML→PDF in practice is ~36 minutes per document: the markup was composed by hand,
the table-of-contents numbers were edited by a dictionary "id → heading", and after a layout
shift — by reprinting and comparing by `pdftotext`. The chain is closed by three functions:

* `html_.html_report(spec)` — a skeleton of a print document: a cover, a legend,
  a table of contents, parts and sections; the CSS `@page` is already fitted to Chrome's print
  (running headers, part breaks, TOC dots). The numbers in
  `<span class="pg" data-for>` stay empty — the next one will fill them in.
* `pdf_build_toc(html, out_pdf)` — a print → searching headings by the text
  layer → entering the numbers → a reprint, until the numbers stop changing
  (it converges in two passes). The search text is taken from the `<span class="t">`
  lines of the table of contents itself — there is no dictionary and nothing to go stale; a page where
  more than half of the headings gathered is declared the table of contents and excluded
  from the search. A heading not found in the content stays with a `?` and
  lands in `unresolved` — that is not convergence, but a signal to look at the markup;
  the CLI at unresolved ones exits with a nonzero number, the build will not pass silently.
  The source's HTML is edited atomically (temp + rename): a failure in the middle of entering
  does not leave a half-killed document.
* `pdf_contact_sheet(pdf, out_png)` — pages by a grid into one PNG
  (`pdf_render` + `image_sheet`): "the layout jumped" is visible by eye over the sheet,
  not by reading pages one by one.

CLI: `python3 -m html_.html_report spec.json -o doc.html`,
`python3 -m pdf_.pdf_toc doc.html doc.pdf [--skip 1,9]`,
`python3 -m pdf_.pdf_sheet doc.pdf sheet.png [--pages 2,5]`.

⚠ `pdf_build_toc` edits the HTML source in place: the file remains both the source
and the carrier of the numbers — a repeated print is idempotent, entered numbers
are recognized and do not move as long as the layout has not shifted.

## 8. A minimal PDF for a test — write it by hand

A test does not need a real generator: a document is assembled from object bodies, and
the xref offsets are computed at assembly. A body — a string (a dictionary) or bytes (a stream:
a font's is binary, a string cannot express it):

```python
def raw_pdf(path, objects) -> str:
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        body_bytes = body if isinstance(body, bytes) else body.encode()
        out += f"{i} 0 obj\n".encode() + body_bytes + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<</Size {len(objects) + 1}/Root 1 0 R>>\n"
            f"startxref\n{xref}\n%%EOF").encode()
    with open(path, "wb") as fh:
        fh.write(out)
    return str(path)
```

**The tail of xref, trailer and `%%EOF` is not a formality**, it is for it that the function
exists. A file without it pypdf rejects, but the exception points the wrong way:
`PdfStreamError: Stream has ended unexpectedly` — about the end of a stream, while
the matter is in the missing table. The real hint arrives a line above and
separately from the exception — as a warning `EOF marker not found`.

The objects are numbered from one in the list's order, `/Root` — always `1 0 R`, references
inside the bodies are placed by hand. A two-page document with text and
a composite Type0 whose descriptor lies at the descendant (§1):

```python
content = b"BT /F1 12 Tf 72 720 Td (Hello PDF) Tj ET"
raw_pdf(path, [
    "<</Type/Catalog/Pages 2 0 R>>",
    "<</Type/Pages/Kids[3 0 R 8 0 R]/Count 2>>",
    "<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R"
    "/F2 5 0 R>>>>/Contents 7 0 R>>",
    "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>",
    "<</Type/Font/Subtype/Type0/BaseFont/ABCDEF+TestFont/Encoding/Identity-H"
    "/DescendantFonts[6 0 R]>>",
    "<</Type/Font/Subtype/CIDFontType2/BaseFont/ABCDEF+TestFont/CIDSystemInfo"
    "<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>/FontDescriptor 9 0 R>>",
    f"<</Length {len(content)}>>\nstream\n{content.decode()}\nendstream",
    "<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]/Resources<<>>>>",
    "<</Type/FontDescriptor/FontName/ABCDEF+TestFont/Flags 4/FontFile2 <</Length 0>>>>",
])
```

A raster sample (without a text layer) is simpler to assemble with Pillow: `img.save(path,
save_all=True, append_images=[...])` — that is enough for the MediaBox, the pages and
the `text_chars == 0` check.

## 9. The acceptance checklist of a generated PDF

1. `pdf_info` of the candidate: pages, MediaBox — like the gold standard's; `text_chars > 0`
   where a text layer was promised.
2. `pdf_diff(gold, candidate, dpi=300, out_dir=…)` — statistics +
   side-by-side by eye over text blocks.
3. A font — not a stub (`pdf_info.fonts[].basefont`).
4. CLI: `python3 -m pdf_.pdf_ diff gold.pdf cand.pdf --dpi 300 --out-dir /tmp/d`.

## Rakes

1. **MediaBox ≠ A4** — a page's size can be 595.92×841.92 pt; compare
   with the gold standard's fact, not with "a standard sheet".
2. **Chrome rounds raster boxes to whole CSS pixels** — a background picture
   stretches by fractions of a pixel, text "rides off"; it is treated by a whole box +
   a `transform: scale(...)`.
3. **HTML text is not set by the baseline** — a line's position in the print
   engine is not deterministic; exact typography — an SVG `<text>` with a `y`
   of the baseline.
4. **A web font when printing without `--virtual-time-budget` does not finish loading** —
   the PDF looks "alike, but not it"; check `pdf_info.fonts`.
5. **A font subset in a PDF is not a master** — its contours are recoded;
   a "master vs file" comparison by glyphs lies, see `font_tooling.md`.
6. **`FontFile2` is not always a stream** — a dictionary without a `stream`
   occurs (a formal embedding): the flag is in place, the bytes empty; `pdf_fonts_extract`
   at such ones returns `b""`, and does not fall.
7. **`pypdf.extract_text` spreads all letters with spaces** — «СКУБА» into
   «С К У Б А» in the haul, a substring is not searchable; words are taken from `pdf_spans_get`,
   which glues pypdfium2's per-character boxes back.
8. **The type size from the resources — before the scale** — the text matrix carries a multiplier
   `d` (and the baseline in `f`): a `Tf 35` printed as 17.5 is not a generator
   error; the live size is the product, and `pdf_spans_get` returns it as that.
9. **A `/Do` without a `cm` — a square at the coordinate origin** — a regex extraction of
   pictures from a content stream knows nothing of the matrix: a stretched picture
   looks unit-sized; an honest rectangle gives only a walk with a CTM
   (`pdf_xobject_get`), and pypdfium2's origin is the bottom left, into mm from the top
   the function already translates it.
10. **A `>>BDC` without a space** — Word prints marked content by gluing;
     a tokenizer where `\S+` is stronger than the delimiters swallows `>>BDC` whole,
     the operator is lost and the picture under the mark is not found at all (that is how it was with
     the original eVOD's QR block until `<<`/`>>` became separate tokens).
11. **`localStorage` lives by origin, not by file** — a page opened from
     `file://` does not see data written from `http://`, and printed "head-on"
     it comes out empty without any error. Printing such pages — only through
     `pdf_print_seeded`: the seed in the same origin, two passes of one profile,
     both must share one `--user-data-dir`.
12. **A seed page — ASCII only** — Chrome guesses the encoding of a `<script>`
     without a `<meta charset>`, non-ASCII in a literal is guessed wrong, and
     mojibake arrives into the storage; and a `"</script>"` inside a string closes the
     script. `pdf_seed_page` writes with `ensure_ascii=True` and escapes `<`/`>` —
     your own first generation seeded this by hand, both rakes were stepped on.
13. **A table-of-contents page passes itself off as every section** — all the
     headings lie on it at once; `pdf_build_toc` excludes such ones itself (more than half of the
     lines on a page), but a table of contents duplicated in an appendix
     must be added into `--skip` — otherwise a section will ride into the appendix.

## What to read nearby

| Question | File |
|--------|------|
| Fonts: a passport, a master vs a subset | `font_tooling.md` |
| A phone, screen shots | `mobile_device.md` |