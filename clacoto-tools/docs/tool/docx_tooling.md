# .docx without libraries — zip, XML and printed pages

> `.docx` is edited without `python-docx` and `lxml`: it is a plain zip with XML parts, so
> `zipfile` + `xml.dom.minidom` from the standard library is enough. The tool —
> `clacoto_tools/docx_`, CLI: `python3 -m clacoto_tools.docx_.docx_ info`, `python3 -m clacoto_tools.docx_.docx_page
> setup|number`, `python3 -m clacoto_tools.docx_.docx_toc fill`; no dependencies at all.

Search: edit docx without word, docx zip xml package, docx page size and margins, docx table of contents, fill docx toc from printed pages

<!-- pattern_lint: allow cyrillic — the quoted TOC line is generated document text -->

## 1. Purpose

Edit .docx files as zip and XML without python-docx or lxml, including printed pages.

## 2. Commands

```bash
python3 -m clacoto_tools.docx_.docx_ info FILE [--json]
python3 -m clacoto_tools.docx_.docx_page setup FILE --out OUT --size A4 --margins 20,15,20,25
python3 -m clacoto_tools.docx_.docx_page number FILE --out OUT --position bottom-right --from-section 2 --start 2 --hide-first
python3 -m clacoto_tools.docx_.docx_toc fill FILE --out OUT --toc-after N --headings 'REGEX'
```

## 3. How it works

### 3.1 The folder's devices

| Module | About | CLI |
|--------|-------|-----|
| `clacoto_tools/docx_/docx_.py` | package parts: unpack, assemble, read, passport | `info FILE [--json]` |
| `clacoto_tools/docx_/docx_paragraph.py` | paragraph: properties, runs, text edit | — |
| `clacoto_tools/docx_/docx_page.py` | page: size, margins, number in the header | `setup`, `number` |
| `clacoto_tools/docx_/docx_table.py` | table: width and centering | — |
| `clacoto_tools/docx_/docx_toc.py` | table of contents by actual pages | `fill` |

A public name must start with the file's name; all helpers live at the file's end.

### 3.2 The package: unpack first, then edit the file on disk

`.docx` is an archive, the main part is `word/document.xml`. Always work with an unpacked
directory: `docx_unpack(path, dir)` → edit via `docx_load(dir)` → `docx_save(dom, dir)` →
`docx_pack(dir, out)`. Editing in memory with whole-file rewriting is cheaper only for
reading, and misses cost more; `docx_part`/`docx_part_put` give text access to any part.

```python
from clacoto_tools.docx_.docx_ import docx_unpack, docx_load, docx_save, docx_body_blocks, docx_text

docx_unpack('work.docx', '/tmp/pkg')
dom = docx_load('/tmp/pkg')
for block in docx_body_blocks(dom):          # only top-level w:p and w:tbl
    print(docx_text(block))
docx_save(dom, '/tmp/pkg')
```

`docx_info` answers the page size, margins in mm, the number of sections, paragraphs, tables, images
and whether a PAGE field exists. `docx_body_blocks` deliberately does not descend into tables: a table of contents and
heading search over "all paragraphs in a row" give duplicates from cells.

### 3.3 The schema sets the child order, not convenience

In `w:pPr`, `w:rPr`, `w:sectPr`, `w:tblPr` children go in a fixed order. minidom
appends a node "anywhere" — Word opens such a file with a corruption message, while
LibreOffice silently shows it fine, and an "it opened" check catches nothing.
Therefore any edit ends with `docx_children_sort(node, PPR_ORDER)` (or
`SECTPR_ORDER`/`TBLPR_ORDER`), not a manual `appendChild`. Elements absent on the
document root are created via `docx_element(dom, xml)`: it appends missing
`xmlns:prefix` declarations, otherwise `importNode` loses the namespace and the part will not open.

### 3.4 A page number is a package part, not a section property

`docx_page_number(dir, ...)` draws the number where it is visible (the CLI takes a `.docx`
and writes the result to `--out`): it creates (or reuses)
a free footer/header part (`word/footerN.xml`/`word/headerN.xml`) with a PAGE field, registers
the relationship in `word/_rels/document.xml.rels` and the content type in
`[Content_Types].xml`, and puts `w:footerReference`/`w:headerReference` on the section. `--from-section` counts by sections, not pages: in theses
a title page, an introduction and a source list often live in different sections. `--hide-first`
adds `w:titlePg` and an empty "first" part — no number on the section's first page.

### 3.5 Table of contents: only over the printed document

`docx_toc_fill` prints the document with LibreOffice (`docx_toc_render`), finds headings in the
PDF's text layer (`pdf_.pdf_toc.pdf_toc_find_pages`) and writes the numbers as lines with a
right tab stop and `w:leader="dot"`. The loop is needed because inserting lines itself changes
the layout: the check after writing is a second pass, and `converged` is honest (`rounds` defaults to 2).
The numbering offset is set by `--first-title`/`--first-number`: a PDF page is not the same
as the number on paper.

```bash
PYTHONPATH=. python3 -m clacoto_tools.docx_.docx_toc fill in.docx --out out.docx --toc-after 92 \
  --first-title ВСТУП --first-number 3 --headings '^(ВСТУП|РОЗДІЛ [0-9IІ])\b' \
  --subs '^[0-9]+\.[0-9]+[.\s]'
```

The `--toc-after` anchor — the 0-based number of the top-level block (a `w:p` or `w:tbl`) after
which the TOC lines stand; `info --json` counts paragraphs and tables but does not list block
indices. The module itself does not invent headings: exactly what
`--headings`/`--subs` found in the document body lands in the TOC.

### 3.6 Work order

1. `docx_info` — page size, margins, sections; always compare with it, not with "it's A4 there".
2. `docx_page_setup` — margins and size. Do it before numbering: editing margins changes the page count.
3. `docx_page_number` — the number where it belongs.
4. Text edits (`docx_paragraph_replace`, `docx_paragraph_runs`) — after layout, otherwise the heading
    search counts by old lines.
5. `docx_toc_fill` — last, and a final render for the check.

### 3.7 Checking

```bash
PYTHONPATH=clacoto-tools python3 -m pytest -q -p no:cacheprovider clacoto-tools/clacoto_tools/docx_   # fixtures — zipfile+minidom
PYTHONPATH=. python3 -m clacoto_tools.docx_.docx_ info file.docx --json                      # passport
soffice --headless --convert-to pdf --outdir /tmp/r file.docx && pdfinfo /tmp/r/file.pdf
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo                                        # prose — before a commit
```

`pytest` builds `.docx` right in the test (`zipfile` + `minidom`), no binary fixtures in
the repository; the LibreOffice probe skips when `soffice` is not installed.

## 4. Known problems

1. **The number pushes into the text, the layout shifts by 3 pages** — `w:pgMar`/`w:header` stands
   past half of the margin: the header eats the text's space. `docx_page_setup` and
   `docx_page_number` reduce the distance to half the margin; "fixed one margin —
   everything changed" — this case.
2. **The file will not open after adding an element** — the child order in `w:pPr` is broken
   or `xmlns` was lost on an imported node. See §3.3; check by opening in Word, not
   in LibreOffice.
3. **A table "centered" in Word and at the left margin in LibreOffice** — with `w:tblW
   w:type="auto"` centering is expressed by nothing. `docx_table_center` makes the width equal
   to the sum of `w:gridCol` and only then sets `w:jc`.
4. **An extra blank page** — `pageBreakBefore` on a paragraph that goes right after a
   section break: the break already started a new page. `docx_paragraph_set` drops such a name
   and returns it in `skipped`; Word shows a blank sheet, LibreOffice — does not.
5. **The same edit run twice breeds `footer2.xml`, `footer3.xml`** — a repeated call must
   reuse the part the section already references; `docx_page_number`
   looks for an existing relationship, not creates a new one.
6. **`[Content_Types].xml` not the archive's first line, and the package counts as broken** —
   `docx_pack` puts it first; directories are not written into the archive at all.
7. **Unpacking someone else's `.docx` wrote a file outside the directory** — `docx_unpack` refuses on
   absolute paths, `..` and symlinks in part names; without this zip-slip passes
   unnoticed because "normal" documents are clean.
8. **The TOC numbers disagree with mine** — Word and LibreOffice count pages
   differently. The answer belongs to the Word that prints the final version; `docx_toc_pages`
   honestly returns `shifted` where the page order is broken.
9. **The TOC's own lines landed in the TOC** — "ВСТУП……… 3" starts with the same
   word as the heading. `docx_toc_headings` drops paragraphs that look like a TOC
   line (a tail of dots or a tab with a number), and of duplicates keeps the last.
10. **A regex over XML** — editing a part's structure by a text template breaks the part on
    the first tag wrap. There are no regular expressions for structure: only DOM, `docx_text` and `docx_children`.
11. **The edit's text not found though visible by eye** — the word is split across runs
    (`w:r`). `docx_paragraph_replace` gathers the paragraph's text into one line and writes the result into
    the run where the match began, clearing the touched tails of the following runs; mid-phrase
    formatting is lost this way.
12. **`caps` in the wrong place** — Word and LibreOffice draw `w:caps` differently, so
    `docx_paragraph_runs(caps=True)` uppercases the letters in the text instead of adding the attribute.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          16b3f34f
docx          84b35c35
docx_page     2973e925
docx_paragraph 9917870b
docx_table    840cef3f
docx_toc      58a29330
-->
