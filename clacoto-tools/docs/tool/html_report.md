# HTML report — a printable report skeleton

> Returns the printable frame of a QA report — cover, legend, table of contents, parts and sections —
> with CSS fitted for Chrome A4 printing. Only section bodies remain to be written.

Search: printable html report skeleton, a4 report html with cover and contents, qa report template html, report with part pages and dotted contents

## 1. Purpose

Building a printed report used to spend half the time on markup: `@page` with running heads, part
page-breaks, dotted table of contents and the same pitfalls each time (columns' `break-inside`, an empty
cover running head). `html_report(spec)` returns that frame once; the caller writes HTML fragments for
section bodies. Page numbers in the contents stay empty until the print step fills them.

## 2. Commands

```bash
python3 -m clacoto_tools.html_.html_report spec.json -o report.html
```

The CLI reads a JSON spec and writes the HTML. The Python entry is `html_report(spec: dict) -> str`.
In the spec, strings are HTML fragments and escaping is the author's job. `--out` is required; the
command prints the written path. The optional `note` is rendered on the cover, and `accent` overrides
the stylesheet's accent colour.

```json
{
  "title": "E2E: coverage plan",
  "meta": "project · version",
  "lead": "<p>What is inside and why</p>",
  "legend": "<table>…</table>",
  "parts": [
    {"id": "p1", "num": "I", "title": "Current state", "sub": "what we live on now",
     "sections": [
       {"id": "s-num", "num": "1", "title": "Numbers",
        "body": "<p>…</p>", "page": false}
     ]}
  ]
}
```

## 3. How it works

The function fills one template. `title` and `meta` make the cover; `lead` is the lead paragraph; an
optional `legend` is inserted as the legend block; `parts` become part pages with their sections in
order. Each section has a stable `id`, a visible `num`, a `title` and an HTML `body`; `page: true` sets
`break-before: page` so the section starts on a new page, while without it sections flow tight and save
paper. A table of contents is generated from the parts and sections: each entry is a link with a
`<span class="pg" data-for="…">` placeholder.

The CSS lives in a single `<style>` and covers `@page` A4, running heads with the report title and
`counter(page) / counter(pages)`, a cover without running heads, styled tables, cards, the three-state
markers `.y`, `.n`, `.p`, tags and part breaks. `break-inside: avoid` keeps table rows and cards whole;
`break-after: avoid` keeps a heading with its body.

The table-of-contents page numbers are filled at print time by `pdf_.pdf_toc.pdf_build_toc`; an HTML
preview shows the placeholder empty. Override the stylesheet by adding your own `<style>` after the
frame, not by editing a line in the template.

## 4. Known problems

- **The spec strings are raw HTML.** Escaping is the author's job; `html_report` is a frame, not a
  sanitizer.
- **Page numbers need the PDF pass.** The standalone HTML leaves the dotted contents without numbers.
- **The frame targets Chrome A4 printing.** Another engine's page-break and running-head support may
  differ.
- **The document language is fixed.** The frame always writes `<html lang="ru">`; there is no language
  option in the spec.
- **The single `<style>` is intentional.** A later `<style>` block overrides it; changing the frame's own
  rules means changing the frame.
- **A section without `page: true` may flow across a page boundary.** Set it for a section that must
  start fresh.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          3b388116
html_report   3916c0db  unverified
-->
