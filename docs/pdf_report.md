# pdf_report — a PDF report from a folder of artifacts: printing, previews, checks

> Pdf report from images / html report: the directory holds PNG screenshots of a run
> and the source (`report.html`, `report.md` or `sections.json`), outside goes a PDF,
> per-page PNG previews and a contact sheet, and between them two layout checks
> that cannot be measured by eye: empty pages and figures taller than the page body.

## 1. The order of work

`pdf_report_build(src, out, landscape=True)` — one line: the source is assembled into
a print HTML next to itself (a figure refers to `png/…` relative to
the source — printing goes by the same `file://`), printed by `pdf_print_html`,
laid out by `pdf_render` (previews) and `pdf_contact_sheet` (a sheet), checked by
`pdf_report_check`. `--forbid` adds a `data_mask_sweep` sweep over the HTML,
the PDF text and the source tree. The print is substituted by `print_fn` — tests live without
chrome.

## 2. Two rakes named by a number

- **a figure taller than the body**: in A4 landscape with an 11 mm margin the body is ~132 mm; the author's
  `img {max-height:172mm}` from a portrait template does not let a picture fit, and
  everything that went after it rides onto the next page. Therefore when printing
  the ceiling `132 mm` (portrait 160, outside — `--figure-mm` /
  `--figure-max-height`) is appended **after** the author's CSS, but as an upper
  bound, not an order: an inline `max-height` collapses into
  `min(ceiling, value)` — the author's smaller one stays in force, a larger one
  is clamped; silent ones without an inline are closed by a general `!important` rule through
  `:not([style*="max-height"])`, and the author's `!important` is not touched at all.
  The check measures every drawn Image-XObject by `pdf_xobject_get` —
  directly by the CTM, with rotation and scale.
- **an empty page**: a consequence of the first — less ink than `--min-ink` (8 % by
  default) on a `pdf_render` raster **and fewer pictures than 10 % of the area**;
  a screenshot of a live page is white and does not read by ink — whether it covers
  the page is counted by the area of Image-XObjects. A cover or a divider page
  is taken out of the counter by `--skip-page N` (several are allowed), a cover briefly —
  `--cover`. A failure must name the reason by layout, not by a number of percents: in
  detail there are the tail's band, `free_mm` of free space under the tail and `figure_mm`
  of the nearest figure ahead — "did not fit, fix its size" or "it would fit, fix the
  line breaks".

The check is also called alone, onto a finished PDF: `python3 -m pdf_.pdf_report check
report.pdf`.

## 3. Rakes

- ⚠ Printing lives in chrome and tolerates no silence: `print_fn` in tests draws
  pages with pypdf streams — but the streams must ride off as indirect objects
  (`writer._add_object`), an inline stream inside a page dictionary pdfium
  unfolds as a white sheet.
- ⚠ The source's HTML is not edited in place: the enforcement-CSS is appended into
  a `-print.html` copy; the author's file stays as it was.
- ⚠ `report.html` takes priority over `report.md`, that one — over `sections.json`; in a directory
  with both, the first by the list is taken, silently.