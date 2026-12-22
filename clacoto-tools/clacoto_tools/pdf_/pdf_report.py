"""
A PDF report from a folder of artifacts: printing, page previews, a contact sheet, layout checks.

Search: a pdf report from a folder of artifacts, print html and markdown to one pdf with previews, document pages and contact sheet of a report
Documentation: pdf_report

When a report is assembled by hand from stage-run artifacts (HTML or Markdown with
picture links), the layout breaks in two places, both visible only after printing: a
picture taller than the page body (in A4 landscape the body is ~132 mm, while
`img {max-height:172mm}` from a portrait template — the figure does not fit, the rest
of the section slides onto an empty page) and the empty page after it. Both rakes are
named outright here: when printing, the figure ceiling is appended over the author's
CSS — as an upper bound (`min`), not an order — and the finished PDF is checked —
ink on the page (`pdf_render` + the share of dark pixels) and the picture rectangles
(`pdf_xobject_get`).

Sources (in `src` — a directory or a file): `report.html` (the author's HTML is kept
as is, only the enforcement CSS is appended), `report.md` (headings, paragraphs,
lists, `|…|` tables, figures `![caption](path)`), `sections.json`
(`{'title','meta':{…}, 'sections':[{title,text,figure:{src,caption}}]}`).
Outward: a PDF, per-page PNG previews, a contact sheet, a problem list; checks
failed — the CLI leaves with a nonzero code. Secrets — the same insurance as the
card's: `--forbid` runs `data_.data_mask.data_mask_sweep` over the HTML and the PDF text.

A cover page (a meta table without text) the checks count as empty — both
subcommands can be told which pages not to look at for emptiness:
`--skip-page N` (repeatable) and `--cover` (= ignore page 1). The figure height
ceiling is an upper bound, not an order: an author's `max-height` below the ceiling
stands, above it — is clamped to `min(ceiling, value)`. When a page falls as empty,
the problem names the reason in layout terms: which band the tail occupies, how much
is free at the bottom, and how much the next figure asks for.

CLI:

    python -m pdf_.pdf_report build report-dir --out report.pdf --landscape
    python -m pdf_.pdf_report build report-dir --out report.pdf --cover
    python -m pdf_.pdf_report build report-dir --out report.pdf --skip-page 1 --skip-page 5
    python -m pdf_.pdf_report check report.pdf [--figure-max-height 132] [--min-ink 8]
    python -m pdf_.pdf_report build report-dir --out report.pdf --forbid secrets.txt
"""
import argparse
import html as _html_mod
import json
import os
from urllib.parse import unquote
import re
import tempfile

from clacoto_tools.data_.data_mask import data_mask_sweep, data_mask_values

PDF_REPORT_INK_MIN_PCT = 8.0  # a page with less ink is almost empty (orphan)
PDF_REPORT_INK_DPI = 80       # the density ink coverage is counted at
PDF_REPORT_INK_CUTOFF = 241   # a pixel darker than 240 in L is ink, not paper
PDF_REPORT_PREVIEW_DPI = 150  # per-page previews
PDF_REPORT_COVER_MIN = 10.0   # pictures over 10% of the area — the page is no longer empty
_MM = 25.4 / 72               # page points into millimeters
# The figure height ceiling: A4 landscape with an 11 mm margin — a ~132 mm body
# (measured on the 11.27 report); portrait — 160 mm, the title and text take the rest.
PDF_REPORT_FIGURE_MM = {'landscape': 132, 'portrait': 160}


def pdf_report_build(src: str, out_pdf: str, landscape: bool = False,
                     figure_mm: float | None = None, min_ink: float = PDF_REPORT_INK_MIN_PCT,
                     skip_pages=(), forbid=(), print_fn=None, chrome: str | None = None) -> dict:
    """Build a PDF report from `src` (a directory with report.html/report.md/sections.json or a file); return the summary.

    Search: "into a PDF"; "a PDF"; "build a PDF report from a folder of artifacts";
    "report into PDF"; "print documents into PDFs"; "build PDFs from artifacts".

    Printing is `pdf_print_html` (Skia: vector, CSS sets `@page`); printing is
    swapped by `print_fn(html_path, out_pdf)` — the tests live without chrome.
    Checks after printing: `pdf_report_check` + a sweep of forbidden values over
    the assembled HTML, the PDF text and the `src` tree.

    Args:
        src: the directory with the report source (or the source file itself).
        out_pdf: where the PDF lands; previews and the sheet go into `<out_pdf>-out/`.
        landscape: landscape A4 (`@page size:A4 landscape`).
        figure_mm: the figure height ceiling; by orientation by default.
        min_ink: the ink percent under which a page counts as empty (unless it
            carries a picture taking 10%+ of the area).
        skip_pages: page numbers (from 1) not to check for emptiness.
        forbid: values that must not land in the artifacts.
        print_fn: `fn(html_path, out_pdf)`; `pdf_print_html` by default.
        chrome: an explicit chrome binary for printing.

    Returns:
        {'pdf','html','pages','sheet','issues','sweep','ok'}; `ok` — no lie found
        in the layout or in the values.
    """
    cap = figure_mm or PDF_REPORT_FIGURE_MM['landscape' if landscape else 'portrait']
    html_path = _assemble_html(src, landscape, cap)
    do_print = print_fn or (lambda h, p: _print_default(h, p, chrome))
    out_pdf = os.fspath(out_pdf)
    work = os.path.splitext(out_pdf)[0] + '-out'
    os.makedirs(work, exist_ok=True)
    do_print(html_path, out_pdf)
    from clacoto_tools.pdf_.pdf_ import pdf_render, pdf_text
    from clacoto_tools.pdf_.pdf_sheet import pdf_contact_sheet
    pages = pdf_render(out_pdf, work, dpi=PDF_REPORT_PREVIEW_DPI)
    sheet = pdf_contact_sheet(out_pdf, os.path.join(work, 'contact-sheet.png'))['out']
    issues = _missing_images(html_path) + pdf_report_check(out_pdf, figure_mm=cap, min_ink=min_ink,
                                                           skip_pages=skip_pages)
    swept = None
    if forbid:
        values, err = data_mask_values(forbid) if isinstance(forbid, str) else (list(forbid), None)
        if err:
            raise RuntimeError(f'forbid: {err}')
        targets = ([src] if os.path.isdir(src) else [src]) + [html_path, out_pdf]
        swept, err = data_mask_sweep(targets, values, reader=pdf_text)  # the PDF text layer — pdf_'s own extractor
        if err:
            raise RuntimeError(f'forbid: {err}')
    return {'pdf': out_pdf, 'html': html_path, 'pages': pages, 'sheet': sheet,
            'issues': issues, 'sweep': swept,
            'ok': not issues and not (swept and swept['hits'])}


def pdf_report_check(pdf_path: str, figure_mm: float | None = None,
                     min_ink: float = PDF_REPORT_INK_MIN_PCT, skip_pages=()) -> list:
    """Check a finished PDF for layout lies; return the problem list (empty — clean).

    Search: "check before publishing"; "is the PDF ready to send"; "empty pages
    in the PDF"; "check the laid-out PDF".

    Two checks: the share of dark pixels on the page raster (`ink_pct`) — a page
    below `min_ink` **and without pictures** is that very orphan after a figure
    that did not fit; a picture covering 10%+ of the area is already content:
    screenshots of live pages are white and unreadable by ink. And the height of
    every drawn Image-XObject — above the figure ceiling means the picture does
    not fit into the body and drags the rest of the section after it. `figure_mm`
    defaults to the first page's orientation.

    An empty page gets its reason in layout terms: the tail's band, how much the
    page itself has free at the bottom and how tall the nearest figure is —
    `free_mm` and `figure_mm` sit in the problem as separate fields.
    """
    import numpy as np
    from PIL import Image

    from clacoto_tools.pdf_.pdf_ import pdf_info, pdf_render
    from clacoto_tools.pdf_.pdf_xobject import pdf_xobject_get

    info = pdf_info(pdf_path)
    box = info['mediabox'][0]
    cap = figure_mm or (PDF_REPORT_FIGURE_MM['landscape'] if box[2] > box[3]
                        else PDF_REPORT_FIGURE_MM['portrait'])
    issues = []
    with tempfile.TemporaryDirectory(prefix='pdfreport-') as tmp:
        rasters = pdf_render(pdf_path, tmp, dpi=PDF_REPORT_INK_DPI)
        px_mm = 25.4 / PDF_REPORT_INK_DPI
        rows = []  # one raster per page: (dark row numbers, row height in mm)
        xos = []
        for number, raster in enumerate(rasters, start=1):
            try:
                got = pdf_xobject_get(pdf_path, page=number - 1)
            except Exception as exc:  # parsing a foreign PDF's stream may fail
                got = None
                issues.append({'page': number, 'kind': 'unreadable',
                               'detail': f'the page streams were not parsed: {exc}'})
            xos.append(got or ())
            img = Image.open(raster).convert('L')
            rows.append(np.flatnonzero((np.asarray(img) < PDF_REPORT_INK_CUTOFF).any(axis=1)))
            del img
        for number, raster in enumerate(rasters, start=1):
            page = info['mediabox'][min(number - 1, len(info['mediabox']) - 1)]
            if number in skip_pages:
                continue
            img = Image.open(raster).convert('L')
            hist = img.histogram()
            ink = 100.0 * sum(hist[:PDF_REPORT_INK_CUTOFF]) / max(1, img.width * img.height)
            cover = 0.0
            for xo in xos[number - 1]:  # we return no clipping — the rectangle area is what we count
                x, y, w, h = xo['rect_mm']
                clipped = (max(0.0, min(x + w, page[2] * _MM) - max(x, 0.0))
                           * max(0.0, min(y + h, page[3] * _MM) - max(y, 0.0)))
                cover += 100.0 * clipped / max(1.0, (page[2] - page[0]) * (page[3] - page[1]) * _MM ** 2)
            if ink < min_ink and cover < PDF_REPORT_COVER_MIN:
                page_h = img.height * px_mm
                free_mm = page_h - (rows[number - 1][-1] + 1) * px_mm if len(rows[number - 1]) else page_h
                nxt = _next_figure(xos, number)
                issue = {'page': number, 'kind': 'empty-page',
                         'ink_pct': round(ink, 1), 'cover_pct': round(cover, 1),
                         'free_mm': round(free_mm, 1)}
                if nxt:
                    issue['figure_mm'] = round(nxt[1], 1)
                issue['detail'] = _empty_reason(number, ink, min_ink, rows[number - 1],
                                                free_mm, nxt, px_mm)
                issues.append(issue)
            for xo in xos[number - 1]:
                height_mm = xo['rect_mm'][3]
                if height_mm > cap + 0.5:
                    issues.append({'page': number, 'kind': 'tall-figure', 'name': xo['name'],
                                   'height_mm': round(height_mm, 1),
                                   'detail': f'figure {height_mm:.0f} mm is taller than the body {cap} mm'})
    return issues


def pdf_report_summary(got: dict) -> str:
    """What to tell a person after building the PDF: where the file is, which problems, what to do.

    Search: "the pdf build result"; "why did pdf exit with an error"; "the report problem list".

    The PDF is built even when problems are found — the file is there, and the layout
    check says what is wrong with it. Without this summary wrappers printed "problems"
    as one word, and an agent spent minutes looking for whether the PDF was built at
    all (measured 2026-12-08).

    Args:
        got: the `pdf_report_build` answer (or `{'issues', 'sweep', 'ok'}` from the check).

    Returns:
        str: multiline text — a line about the file, one line per problem, a verdict.
    """
    lines = []
    if got.get('pdf'):
        pages = got.get('pages') or []
        lines.append(f"PDF built: {got['pdf']}" + (f' ({len(pages)} {"page" if len(pages) == 1 else "pages"})' if pages else ''))
    for issue in got.get('issues') or []:
        where = f"page {issue['page']}" if issue['page'] else 'source'
        lines.append(f"⚠ {where}: {issue['kind']} — {issue['detail']}")
    for hit in (got.get('sweep') or {}).get('hits', []):
        lines.append(f"⚠ {hit['file']}: forbidden value {hit['value']}… x{hit['count']}")
    problems = len(got.get('issues') or []) + len((got.get('sweep') or {}).get('hits', []))
    if got.get('ok'):
        lines.append('PASS: the layout check is clean')
    else:
        lines.append(f'FAIL: the check found problems: {problems} — the PDF is there, but into the report '
                     'as it stands it does not go: fix the source and build it again')
    return '\n'.join(lines)


def _missing_images(html_path: str) -> list[dict]:
    """The layout pictures whose files are missing: in the PDF they vanish in silence, only an empty page shows."""
    base = os.path.dirname(html_path)
    with open(html_path, encoding='utf-8') as handle:
        html_text = handle.read()
    missing = []
    for ref in re.findall(r'<img[^>]+src=["\']([^"\']+)["\']', html_text):
        if re.match(r'^(https?:|data:|file:)', ref):
            continue
        path = ref if os.path.isabs(ref) else os.path.join(base, unquote(ref))
        if not os.path.exists(path):
            missing.append({'page': 0, 'kind': 'missing-image',
                            'detail': f'there is no file {ref} — the picture did not make it into the PDF'})
    return missing


def _next_figure(xos: list, number: int):
    """The nearest figure from page `number` (from 1) onward: (page, height mm) or None."""
    for offset in (0, 1):  # on this page or the next: beyond that there is nothing to guess by
        idx = number - 1 + offset
        if idx < len(xos) and xos[idx]:
            xo = max(xos[idx], key=lambda one: one['rect_mm'][3])
            return idx + 1, xo['rect_mm'][3]
    return None


def _empty_reason(number: int, ink: float, min_ink: float, dark_rows, free_mm: float,
                  nxt, px_mm: float) -> str:
    """The reason a page is empty, in layout terms: the tail, the free room, the next figure."""
    if not len(dark_rows):
        where = 'not a single line'
    else:
        top, bottom = dark_rows[0] * px_mm, (dark_rows[-1] + 1) * px_mm
        where = f'a tail {bottom - top:.0f} mm in the band {top:.0f}-{bottom:.0f} mm from the top'
    if nxt:
        return (f'ink {ink:.1f}% < {min_ink}%, {where}; {free_mm:.0f} mm free at the bottom, '
                f'the next figure is {nxt[1]:.0f} mm on page {nxt[0]} — '
                + ('did not fit, fix its size or the margins' if nxt[1] > free_mm
                   else 'it would fit — fix the wraps/page-break'))
    return f'ink {ink:.1f}% < {min_ink}%, {where}; no figures ahead — fix the section text'


# ── private ──


def _print_default(html_path: str, out_pdf: str, chrome) -> None:
    from clacoto_tools.pdf_.pdf_ import pdf_print_html
    pdf_print_html(html_path, out_pdf, chrome=chrome)


def _assemble_html(src: str, landscape: bool, cap: float) -> str:
    """Assemble printable HTML next to the source; return its path.

    "Next to" is no whim: figures refer to `png/…` relative to the source, and
    chrome prints `file://` exactly from there.
    """
    root = src if os.path.isdir(src) else os.path.dirname(os.path.abspath(src))
    for name in ('report.html', 'report.htm'):
        if os.path.isfile(os.path.join(root, name)):
            body = open(os.path.join(root, name), encoding='utf-8').read()
            return _write_sibling(root, name, _inject_css(body, cap))
    source = os.path.join(src, 'report.md') if os.path.isdir(src) else src
    if os.path.isfile(source) and source.endswith('.md'):
        text = open(source, encoding='utf-8').read()
        return _write_sibling(os.path.dirname(source) or '.', 'report.md',
                              _shell(landscape, cap, _md_html(text)))
    spec_path = os.path.join(src, 'sections.json') if os.path.isdir(src) else src
    if os.path.isfile(spec_path) and spec_path.endswith('.json'):
        spec = json.load(open(spec_path, encoding='utf-8'))
        return _write_sibling(os.path.dirname(spec_path) or '.', 'sections.json',
                              _shell(landscape, cap, _sections_html(spec)))
    raise FileNotFoundError(
        f'there is no source in {src}: expected report.html, report.md or sections.json')


def _write_sibling(root: str, source_name: str, html_text: str) -> str:
    path = os.path.join(root, os.path.splitext(source_name)[0] + '-print.html')
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(html_text)
    return path


def _inject_css(body: str, cap: float) -> str:
    """Append the enforcement CSS AFTER the author's: equal specificity, the
    last rules win; `!important` — against inline styles.

    The ceiling is an upper bound, not an order: an inline `max-height` folds into
    `min(ceiling, value)` and such tags step out of the `!important` rule via
    `:not()` — the author's smaller value stands, a bigger one is clamped anyway.
    We do not touch `!important` on an inline declaration (the author insists)."""
    body = _clamp_inline_max(body, cap)
    style = ('<style>figure img,figure svg,img{max-width:100%!important}'
             'figure img:not([style*="max-height"]),figure svg:not([style*="max-height"]),'
             f'img:not([style*="max-height"]){{max-height:{cap:g}mm!important}}'
             'figure{page-break-inside:avoid;break-inside:avoid}</style>')
    head = re.search(r'</head\s*>', body, flags=re.I)
    if head:
        return body[:head.start()] + style + body[head.start():]
    return style + body


def _clamp_inline_max(body: str, cap: float) -> str:
    """Fold the inline `max-height` of img/svg into `min(ceiling, value)`."""
    def fix_style(match):
        quote, value = match.group(1), match.group(2)

        def fix_decl(decl):
            if '!important' in decl.group(0) or 'min(' in decl.group(1).lower():
                return decl.group(0)
            return f'max-height:min({cap:g}mm,{decl.group(1).strip()})'

        return f'style={quote}{re.sub(r"max-height\s*:\s*([^;\"]+)", fix_decl, value,
                                      flags=re.I)}{quote}'

    def fix_tag(match):
        return re.sub(r'''style\s*=\s*(["'])(.*?)\1''', fix_style, match.group(0),
                      flags=re.I | re.S)

    return re.sub(r'<(?:img|svg)\b[^>]*>', fix_tag, body, flags=re.I)


def _shell(landscape: bool, cap: float, body: str) -> str:
    size = 'A4 landscape' if landscape else 'A4'
    css = f"""@page {{ size: {size}; margin: 11mm; }}
html {{ -webkit-print-color-adjust: exact; }}
body {{ font: 10.5pt/1.5 Arial, sans-serif; color: #111827; margin: 0; }}
h1 {{ font-size: 17pt; margin: 0 0 4pt; }} h2 {{ font-size: 12.5pt; margin: 8pt 0 3pt; }}
h3 {{ font-size: 11pt; margin: 6pt 0 2pt; }}
p {{ margin: 3pt 0; }} code {{ font-family: ui-monospace, Menlo, monospace; background: #f1f5f9; }}
table {{ border-collapse: collapse; margin: 4pt 0; }}
td, th {{ border: 1px solid #cbd5e1; padding: 2px 6px; font-size: 9.5pt; text-align: left; }}
figure {{ page-break-inside: avoid; break-inside: avoid; margin: 5pt 0; }}
img {{ max-width: 100%; max-height: {cap}mm; }}
figcaption {{ font-size: 9pt; color: #475569; }}
.sec {{ page-break-before: always; }} .sec:first-of-type {{ page-break-before: auto; }}
"""
    return (f'<!doctype html><html><head><meta charset=utf-8><style>{css}</style>'
            f'</head><body>{body}</body></html>')


_MD_HEADING = re.compile(r'^(#{1,4})\s+(.*)$')
_MD_FIGURE = re.compile(r'^!\[([^\]]*)\]\(([^)]+)\)$')


def _md_html(text: str) -> str:
    """Markdown → HTML subset: headings, paragraphs, lists, tables, figures `![c](src)`."""
    out, para, items, rows = [], [], [], []

    def flush():
        if rows:
            # `-` at the end of the class: in the middle `:-|` turns into the range `:`-`|`
            cells = [[_inline(c.strip()) for c in r.strip().strip('|').split('|')]
                     for r in rows if not re.match(r'^\|?[\s|:-]+\|?$', r)]
            head = f'<tr><th>{"</th><th>".join(cells[0])}</th></tr>' if cells else ''
            out.append(f'<table>{head}' +
                       ''.join(f'<tr><td>{"</td><td>".join(c)}</td></tr>' for c in cells[1:]) +
                       '</table>')
            rows.clear()
        if items:
            out.append('<ul>' + ''.join(f'<li>{_inline(i)}</li>' for i in items) + '</ul>')
            items.clear()
        if para:
            out.append('<p>' + _inline(' '.join(para)) + '</p>')
            para.clear()

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        if stripped.startswith('|'):
            if para or items:
                flush()
            rows.append(stripped)
            continue
        heading = _MD_HEADING.match(stripped)
        figure = _MD_FIGURE.match(stripped)
        if heading:
            flush()
            level = len(heading.group(1))
            out.append(f'<h{level}>{_inline(heading.group(2))}</h{level}>')
        elif figure:
            flush()
            caption = f'<figcaption>{_inline(figure.group(1))}</figcaption>' if figure.group(1) else ''
            out.append(f'<figure><img src="{figure.group(2)}" alt="">{caption}</figure>')
        elif stripped.startswith(('- ', '* ')):
            if para:
                flush()
            items.append(stripped[2:])
        else:
            if items:
                flush()
            para.append(stripped)
    flush()
    return ''.join(out)


def _sections_html(spec: dict) -> str:
    """sections.json → HTML: a title, a meta table, sections with text and a figure."""
    parts = [f'<h1>{_inline(spec.get("title", ""))}</h1>']
    meta = spec.get('meta')
    if isinstance(meta, dict) and meta:
        parts.append('<table>' + ''.join(
            f'<tr><th>{_inline(k)}</th><td>{_inline(str(v))}</td></tr>'
            for k, v in meta.items()) + '</table>')
    elif meta:
        parts.append(f'<p>{_inline(str(meta))}</p>')
    for sec in spec.get('sections') or []:
        parts.append('<div class=sec>')
        if sec.get('title'):
            parts.append(f'<h2>{_inline(sec["title"])}</h2>')
        for chunk in re.split(r'\n\s*\n', str(sec.get('text', ''))):
            if chunk.strip():
                parts.append(f'<p>{_inline(chunk.strip())}</p>')
        figure = sec.get('figure') or {}
        if figure.get('src'):
            caption = f'<figcaption>{_inline(figure.get("caption", ""))}</figcaption>' \
                if figure.get('caption') else ''
            parts.append(f'<figure><img src="{figure["src"]}" alt="">{caption}</figure>')
        parts.append('</div>')
    return ''.join(parts)


def _inline(text) -> str:
    out = _html_mod.escape(str(text), quote=False)
    out = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', out)
    out = re.sub(r'`([^`]+)`', r'<code>\1</code>', out)
    out = re.sub(r'\[([^\]]+)\]\((https?[^)]*)\)', r'<a href="\2">\1</a>', out)
    return out


def _cli(argv=None):
    ap = argparse.ArgumentParser(prog='python -m pdf_.pdf_report',
                                 description='a PDF report from a folder: printing, previews, layout checks')
    ap.add_argument('cmd', choices=('build', 'check'))
    ap.add_argument('src', help='a directory with report.html/report.md/sections.json (build) or a PDF (check)')
    ap.add_argument('--out', default='report.pdf', help='build: the PDF path')
    ap.add_argument('--landscape', action='store_true', help='build: landscape A4')
    ap.add_argument('--figure-mm', '--figure-max-height', dest='figure_mm', type=float,
                    default=None, metavar='MM',
                    help='the figure height ceiling (same as --figure-max-height); '
                         '132 (landscape) / 160 by default')
    ap.add_argument('--min-ink', type=float, default=PDF_REPORT_INK_MIN_PCT, metavar='PCT',
                    help='the ink share under which a page counts as empty')
    ap.add_argument('--skip-page', action='append', default=[], type=int,
                    help='a page (from 1) not to check for emptiness; repeatable')
    ap.add_argument('--cover', action='store_true',
                    help='do not check page 1 (the cover) for emptiness; same as --skip-page 1')
    ap.add_argument('--forbid', default='', metavar='FILE',
                    help='a list of values (a JSON array or line by line) that must not land in the report')
    ns = ap.parse_args(argv)
    forbid = ns.forbid
    skip_pages = list(ns.skip_page) + ([1] if ns.cover else [])
    if ns.cmd == 'build':
        got = pdf_report_build(ns.src, ns.out, landscape=ns.landscape, figure_mm=ns.figure_mm,
                               min_ink=ns.min_ink, skip_pages=skip_pages, forbid=forbid)
        print(f"preview: {os.path.dirname(got['pages'][0]) if got['pages'] else '?'}"
              f"\nsheet: {got['sheet']}")
    else:
        issues = pdf_report_check(ns.src, figure_mm=ns.figure_mm, min_ink=ns.min_ink,
                                  skip_pages=skip_pages)
        hits = []
        if forbid:
            from clacoto_tools.pdf_.pdf_ import pdf_text
            values, err = data_mask_values(forbid)
            if err:
                raise SystemExit(f'error: forbid: {err}')
            swept, err = data_mask_sweep([ns.src], values, reader=pdf_text)
            if err:
                raise SystemExit(f'error: forbid: {err}')
            hits = swept['hits']
        got = {'issues': issues, 'sweep': {'hits': hits},
               'ok': not issues and not hits}
    print(pdf_report_summary(got))
    raise SystemExit(0 if got['ok'] else 1)


if __name__ == '__main__':
    _cli()
