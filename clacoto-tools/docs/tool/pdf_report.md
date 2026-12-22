# pdf_report — a PDF report from a folder with artifacts: printing, previews, checks

> Pdf report from images / html report: the catalog holds the run's PNG screenshots
> and the source (`report.html`, `report.md`, or `sections.json`), outward — a PDF,
> per-page PNG previews, and a contact sheet, and between them two layout checks that
> are not measured by eye: empty pages and figures taller than the page body.

Search: pdf report from a folder of artifacts, print html and markdown to one pdf, pdf page previews and contact sheet, check a report layout

## 1. Purpose

Build a PDF report from a folder of artifacts, with previews and layout checks.

## 2. Commands

```bash
python3 -m clacoto_tools.pdf_.pdf_report build report-dir --out report.pdf --landscape
python3 -m clacoto_tools.pdf_.pdf_report check report.pdf
```

## 3. How it works

### 3.1 The work order

`pdf_report_build(src, out, landscape=True)` — one line: the source is assembled into
a printable HTML next to itself (the figure points to `png/…` relative to the source —
the printing goes over the same `file://`), printed by `pdf_print_html`, laid out by
`pdf_render` (previews) and `pdf_contact_sheet` (the sheet), checked by
`pdf_report_check`. `--forbid` adds a `data_mask_sweep` over the HTML, the PDF text,
and the source tree. Printing is substituted by `print_fn` — the tests live without
chrome.

### 3.2 Two pitfalls, named by number

- **a figure taller than the body**: in A4 landscape with an 11 mm margin the body is
  ~132 mm; the author's `img {max-height:172mm}` from a portrait template does not let
  the picture fit, and everything that went after it moves to the next page. So when
  printing the `132 mm` ceiling (portrait 160, outward — `--figure-mm` /
  `--figure-max-height`) is appended **after** the author's CSS, but as an upper bound,
  not an order: an inline `max-height` folds into `min(ceiling, value)` — a smaller
  author's one stays in force, a bigger one is clamped; the ones without inline are
  covered by a general `!important` rule via `:not([style*="max-height"])`, and an
  author's `!important` is not touched at all. The check measures every drawn
  Image-XObject via `pdf_xobject_get` — directly by the CTM, with rotation and scale.
- **an empty page**: a consequence of the first — less ink than `--min-ink` (8 % by
  default) on the `pdf_render` raster **and fewer images than 10 % of the area**; a
  screenshot of a live page is white and does not read by ink — whether it covers the
  page, the area of the Image-XObjects counts. A cover or a divider page is taken out
  of the count by `--skip-page N` (several are allowed), a short cover — `--cover`. A
  failure must name the reason by layout, not by a percentage: the problem carries
  the tail band's strip, `free_mm` of free space under the tail, and `figure_mm` of the
  nearest figure ahead — "did not fit, edit its size" or "would fit, edit the breaks".

The check is also called alone, on a finished PDF: `python3 -m clacoto_tools.pdf_.pdf_report check report.pdf`.

## 4. Known problems

- ⚠ Printing lives in chrome and does not tolerate silence: `print_fn` in the tests
  draws pages as pypdf streams — but the streams must go as indirect objects
  (`writer._add_object`), an inline stream inside a page dictionary pdfium unfolds into
  a white sheet.
- ⚠ The source HTML is not edited in place: the enforcement CSS is appended into a
  `-print.html` copy; the author's file stays as it was.
- ⚠ `report.html` takes precedence over `report.md`, that one over `sections.json`; in
  a catalog with both the first in the list is taken, silently.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          dee9f580
pdf_report    01a1c7cf
-->
