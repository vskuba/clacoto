# PDF — what to look with, what to check by, what to print with

> A PDF is looked at structurally (`pdf_info`: MediaBox, fonts, the presence of a text
> layer) and pixel-wise (`pdf_diff` against a reference). Generation is by browser
> printing (`pdf_print_html`) — then the document is vector and the page size is set by
> CSS `@page`. The tool is `clacoto_tools/pdf_`, CLI: `python3 -m clacoto_tools.pdf_.pdf_`
> (spans, pictures, table of contents, and a page sheet — separate CLIs: `pdf_.pdf_spans`,
> `pdf_.pdf_xobject`, `pdf_.pdf_toc`, `pdf_.pdf_sheet`);
> dependencies — `pip install -r .clacoto/core/requirements-doc.txt` (the module import
> passes without them too, the function call falls).

## 1. Structure: look at `pdf_info` first

`pdf_info(path)` — the passport: pages, `mediabox` of each (in points, 1 pt = 1/72 of
an inch), fonts, `text_chars`. The order of parsing someone else's PDF:

1. **MediaBox** — this is the real page size, not "A4 by default". A document printed
   by a browser from `@page` carries the size written in CSS, and it rarely matches A4
   to the hundredths.
2. **`text_chars == 0`** — there is no text layer, everything is baked into a raster:
   such a document can be neither checked by text extraction nor have a value copied
   from it.
3. **Fonts**: `subset` (the `ABCDEF+` prefix) — the file holds a subset, re-encodable
   by the printing engine (CFF→glyf, the upem scale). Comparing such with the master
   font by outlines is useless — see the font page of the `clacoto-patterns` extension.

The origin is different, and this is a frequent mistake:

| What | Origin |
|-----|------------------|
| `mediabox` from `pdf_info` | PDF: bottom left |
| the windows of `pdf_whiteout` / `pdf_diff` | HTML style: top left |

## 2. The bridge to fonts: `pdf_fonts_extract`

`pdf_fonts_extract(pdf)` gives the embedded fonts as bytes
(`{"basefont","format","subset","bytes","file"}`), with `--out-dir` it also writes them
as files. The bytes are a direct entry into the font tools — they live in the extension
plugin now (`docs/guide/ecosystem.md`), accept a path, bytes, and a stream, and are found by name
where the plugin is installed; temporary files are not needed:

```python
from pdf_.pdf_ import pdf_fonts_extract

subset = pdf_fonts_extract("card.pdf")[0]
# found through the tool roots and run there: font_compare(subset["bytes"], "master.ttf")
```

CLI: `python3 -m clacoto_tools.pdf_.pdf_ extract card.pdf --out-dir /tmp/fonts`.

## 3. Words with coordinates: `pdf_spans_get` — the file `clacoto_tools/pdf_/pdf_spans.py`

`pdf_spans_get(path, page=0)` — the page's words: `[{'text','x_mm','y_mm',
'size_pt','font'}]` in reading order, the angle — millimeters from the top left (the
same system as the `pdf_whiteout` windows). If `pdf_info.text_chars` answers "is there
a text layer", the spans answer "where is which word and in what size": a printed
template check is done with them, not by pixel comparison — a field's value by name,
the coordinate in mm, the size in points.

Gluing `pypdfium2`'s per-character boxes into words: a new span starts on a font
change, a size change or baseline change, on a gap more than 0.3·size, and on a real
space character — so kerning stays inside the word, and the interval becomes a boundary.
`size_pt` is the product of `get_font_size()` by the `d` factor of the text matrix:
"the size already accounting for the scale" (see the pitfalls).

CLI: `python3 -m clacoto_tools.pdf_.pdf_spans get file.pdf [--page N]`.

## 4. The page's pictures: `pdf_xobject_get` — the file `clacoto_tools/pdf_/pdf_xobject.py`

`pdf_xobject_get(path, page=0)` — `[{'name','rect_mm':[x,y,w,h],'width_px',
'height_px','transform':[a,b,c,d,e,f]}]` in draw order; `rect_mm` — millimeters from the
top left corner, `width_px`/`height_px` — the source's pixels. `transform` is the CTM at
the moment of `/Do`: rotation and reflection are more honestly seen by the matrix, a
bounding box of a rotated picture always rounds to the "outer" corners.

The stream is walked by operators, not by regex over `Do`: the state is kept by the `q/Q`
stack and `cm` is pre-multiplied (see the pitfalls), `Resources` is read with page
inheritance. Marked content (`/Figure <</MCID 51 >>BDC … EMC`, that is how Word prints)
is thinned at the `<<`/`>>` delimiter level — without this a glued `>>BDC` loses the
operator and the picture under the mark disappears from the scanner (on the original original
exactly so the only QR block vanished). Nested Form XObjects are not unfolded — only the
page-level pictures.

CLI: `python3 -m clacoto_tools.pdf_.pdf_xobject list file.pdf [--page N]`.

## 5. Checking against a reference: `pdf_render` + `pdf_diff`

The pixel comparison — renders both files to the same density and the difference
statistics. The threshold "is it a difference or not":

- `max_diff` up to ~30 — the copies match within rasterization;
- single 200+ **on the edges of text glyphs** — anti-aliasing of different engines, not
  an error; look at the regions, not the pixels;
- a systematic shift of all content — look for a layout rounding: Chrome places raster
  boxes into whole CSS pixels (see §6), the compensation is `transform: scale(...)` with
  the factor "exact pt / whole px".

The density for text documents — 300 dpi: lower — the kerning divergences are not
visible, higher — compression noise. The check windows (`regions`) are set in the pixels
of this same density; the `"page"` key (numbering from zero, first by default) moves the
window to any page — the page comes back echoed in every window.

## 6. Generation: print with a browser, do not draw by hand

`pdf_print_html(html, out)` — the same engine (Skia) the browser itself prints pages
with: a vector PDF, `@page size … margin: 0` sets the MediaBox exactly. The flags in the
function are not accidental: without a separate profile and `--virtual-time-budget` a web
font does not load in time and the PDF comes out with a placeholder font; without
`--no-pdf-header-footer` the date and URL creep in.

⚠⚠ **The binary is found by the shared search with `web_`** — `web_shot_browser()`:
first PATH, then the playwright cache (`~/.cache/ms-playwright`). `pdf_chrome()` has no
search of its own anymore: it looked only into PATH, but in an application container the
browser is installed by `playwright install chromium-headless-shell`, and it never gets
into PATH. Printing answered "chrome not found" with a live browser the neighboring
`web_shot` was taking shots with in the same machine. Two answers to one question — always
a reason to fold them into one function.

The raster frame (a whited-out page PNG, data is overlaid on it) is laid out with
compensation: put the picture into **whole** CSS pixels and return the exact sizes with
`transform: scale(...)` — transformations are painted fractionally, and the layout is
rounded.

**A page that reads `localStorage` is printed from the CLI like this:**
`python3 -m clacoto_tools.pdf_.pdf_ print page.html out.pdf --seed 'reserveData=@data.json'` (the value
— a JSON literal or `@file`). `pdf_print_seeded(html, out, storage)` does not "mix" data
into the page but prints in two passes of one profile: the first opens a service seeding
page that writes `localStorage` and goes to the document; the second — the document
itself, already with the data. So the browser model is honest: `storage` belongs to the
origin and survives a navigation. The service page is served by the same temporary server
and runs on `http://` — on `file://` the storage is another (see "Pitfalls").

**The window crop for a check — `pdf_crop(src, box_mm, out_png, dpi=150)`:** `src` is a
PDF or PNG, the window in millimeters from the **top left** corner (the same system as
`pdf_whiteout`, not pdfium's bottom-left), `scale` — a Lanczos zoom over the density.
Needed to look at a document's field by eye without third-party viewers:
`pdf_crop(doc.pdf, (40, 120, 120, 140), "/tmp/f.png", scale=4)`.
CLI: `python3 -m clacoto_tools.pdf_.pdf_ crop doc.pdf 40,120,120,140 /tmp/f.png --dpi 300 --scale 4`.

## 7. A QA document: skeleton → table of contents itself → page sheet

HTML→PDF in practice ~36 minutes per document: the markup was composed by hand, the
table-of-contents numbers were edited by an "id → heading" dictionary, and after a layout
shift — by reprinting and checking with `pdftotext`. Three functions close the chain:

* `html_report(spec)` — the skeleton of a printed document: cover, legend, table
  of contents, parts and sections; the `@page` CSS is already tuned for Chrome printing
  (headers, part breaks, table-of-contents dots). The numbers in
  `<span class="pg" data-for>` stay empty — the next one will fill them in. The builder
  graduated with its domain into an extension plugin (`docs/guide/ecosystem.md`); the markup
  contract above is what `pdf_build_toc` reads, wherever the skeleton is drawn.
* `pdf_build_toc(html, out_pdf)` — printing → finding the headings by the text layer →
  writing the numbers in → reprinting until the numbers stop changing (converges in two
  passes). The search text is taken from `<span class="t">` of the table of contents' own
  lines — there is no dictionary and nothing can rot; the page where more than half of
  the headings gathered is declared the table of contents and excluded from the search. A
  heading not found in the content stays with a `?` and lands in `unresolved` — this is
  not convergence, but a signal to look at the markup; the CLI exits with a nonzero number
  on unresolved ones, the build will not pass silently. The source HTML is edited
  atomically (temp + rename): a failure mid-write leaves no half-done document.
* `pdf_contact_sheet(pdf, out_png)` — the pages as a grid into one PNG (`pdf_render` +
  `image_sheet`): "the layout jumped" is visible by eye on the sheet, not by reading the
  pages one by one.

CLI: `cct html_report spec.json -o doc.html` (the extension plugin's tool),
`python3 -m clacoto_tools.pdf_.pdf_toc doc.html doc.pdf [--skip 1,9]`,
`python3 -m clacoto_tools.pdf_.pdf_sheet doc.pdf sheet.png [--pages 2,5]`.

⚠ `pdf_build_toc` edits the HTML source in place: the file stays both the source and the
carrier of the numbers — a repeated print is idempotent, the written-in numbers are
recognized and do not move until the layout shifts.

## 8. A minimal PDF for a test — write it by hand

A test does not need a real generator: the document is assembled from object bodies, and
the xref offsets are computed at assembly. The body — a string (dictionaries) or bytes (a
binary font stream, it cannot be expressed as a string):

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

**The tail of the xref, trailer, and `%%EOF` is not a formality**, the function exists for
it. A file without it pypdf rejects, but the exception points not there:
`PdfStreamError: Stream has ended unexpectedly` — about the end of the stream, while the
matter is the missing table. The real hint comes a line above and separately from the
exception — the `EOF marker not found` warning.

Objects are numbered from one in list order, `/Root` is always `1 0 R`, references inside
bodies are set by hand. A two-page document with text and a composite Type0 whose
descriptor lies at the descendant (§1):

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

A raster sample (without a text layer) is easier to assemble with Pillow: `img.save(path,
save_all=True, append_images=[...])` — this is enough for MediaBox, pages, and the
`text_chars == 0` check.

## 9. The acceptance checklist for a generated PDF

1. `pdf_info` of the candidate: pages, MediaBox — like the reference; `text_chars > 0`
   where the text layer is promised.
2. `pdf_diff(reference, candidate, dpi=300, out_dir=…)` — statistics + side-by-side by
   eye for the text blocks.
3. The font — not a placeholder (`pdf_info.fonts[].basefont`).
4. CLI: `python3 -m clacoto_tools.pdf_.pdf_ diff gold.pdf cand.pdf --dpi 300 --out-dir /tmp/d`.

## Pitfalls

1. **MediaBox ≠ A4** — the page size can be 595.92×841.92 pt; compare against the
   reference's fact, not against the "standard sheet".
2. **Chrome rounds raster boxes to whole CSS pixels** — the background picture stretches
   by a fraction of a pixel, the text "drifts"; cured by a whole box +
   `transform: scale(...)`.
3. **HTML text is not placed by the baseline** — the line position in the printing engine
   is not deterministic; exact typography — SVG `<text>` with the baseline `y`.
4. **A web font at printing without `--virtual-time-budget` does not finish loading** —
   the PDF looks "similar, but not it"; check `pdf_info.fonts`.
5. **A PDF font subset is not the master** — its outlines are re-encoded; the "master vs
   file" check by glyphs lies, see the font page of the `clacoto-patterns` extension.
6. **`FontFile2` is not always a stream** — there is a dictionary without a `stream` (a
   formal embedding): the mark is in place, the bytes are empty; `pdf_fonts_extract` gives
   `b""` on such, does not fall.
7. **`pypdf.extract_text` spreads all letters with spaces** — "ACME" comes out as "A C M E",
   a substring is not found; the words are taken from `pdf_spans_get`, which glues
   pypdfium2's per-character boxes back.
8. **The size from resources — before the scale** — the text matrix carries the factor `d`
   (and the baseline in `f`): `Tf 35`, printed 17.5, is not a generator error; the live
   size is the product, and `pdf_spans_get` gives it as such.
9. **`/Do` without `cm` — a square at the origin** — regex extraction of pictures from the
   content stream does not know about the matrix: a stretched picture looks unit; an honest
   rectangle is given only by the walk with the CTM (`pdf_xobject_get`), and pypdfium2's
   origin is bottom left, the function already converts it to mm from the top.
10. **`>>BDC` without a space** — Word prints marked content with a glue; a tokenizer where
    `\S+` is stronger than the delimiters swallows `>>BDC` whole, the operator is lost and
    the picture under the mark is not found at all (that is how it was with the QR block of
    the original original, until `<<`/`>>` became separate tokens).
11. **`localStorage` lives by origin, not by file** — a page opened with `file://` does not
    see the data written with `http://`, and printed "head-on" it comes out empty without
    any error. Printing such pages — only through `pdf_print_seeded`: the seed is in the
    same origin, two passes of one profile, both must share one `--user-data-dir`.
12. **The seed page — ASCII only** — a `<script>` without a `<meta charset>` Chrome guesses
    the encoding, a non-ASCII in a literal is guessed wrong, and mojibake arrives into the
    storage; and a `"</script>"` inside a string closes the script. `pdf_seed_page` writes
    `ensure_ascii=True` and escapes `<`/`>` — its own first generation seeded this by hand,
    both pitfalls were stepped on.
13. **The table-of-contents page passes itself off as every section** — all the headings lie
    on it at once; `pdf_build_toc` excludes such itself (more than half of the lines on a
    page), but a table of contents duplicated in an appendix has to be added to `--skip` —
    otherwise the section will go into the appendix.

## What to read alongside

| Question | File |
|--------|------|
| Fonts: the passport, master vs subset | the font page of the `clacoto-patterns` extension |
| The phone, screenshots | `tool/adb_device.md` |
