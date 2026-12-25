"""
A printable QA-report skeleton: cover, legend, table of contents, parts and sections —
with CSS fitted for Chrome A4 printing.

Search: printable html report skeleton, a4 report html with cover and contents, qa report template html
Documentation: html_report

Half the time of building a PDF document used to go not to printing but to markup:
`@page` with running heads, part page-breaks, dotted table of contents — every
document was composed anew and every time the same pitfalls surfaced (columns'
`break-inside`, an empty cover running head). Here the frame is one function:
`html_report(spec)` returns HTML in which all that is left to write is section
bodies; the table-of-contents `<span class="pg" data-for>` are empty — page
numbers are filled in by `pdf_.pdf_toc.pdf_build_toc` at print time.

Spec structure (strings are HTML fragments, escaping is the author's job):

    {'title': 'E2E: coverage plan', 'meta': '26.11 · Acme · v2',
     'lead': '<p>What is inside and why</p>', 'legend': '<table>…</table>',
     'parts': [{'id': 'p1', 'num': 'I', 'title': 'Current state',
                'sub': 'what we live on now',
                'sections': [{'id': 's-num', 'num': '1', 'title': 'Numbers',
                              'body': '<p>…</p>', 'page': False}]}]}

⚠ `page: true` on a section sets `break-before:page` — the section starts on a
new page; without it sections flow tight and save paper.
⚠ The CSS lives in a single `<style>`: override it with your own `<style>`
after, not by editing a line in the template.
"""
import argparse
import json

_CSS = """
  @page { size:A4; margin:17mm 16mm 18mm 16mm;
    @bottom-left { content:"__TITLE__"; font-family:"DejaVu Sans", Arial, sans-serif;
      font-size:7.5pt; color:#8a92a3; }
    @bottom-right { content:counter(page) " / " counter(pages);
      font-family:"DejaVu Sans", Arial, sans-serif; font-size:7.5pt; color:#8a92a3; } }
  @page :first { @bottom-left { content:none; } @bottom-right { content:none; } }
  :root { --ink:#1d2330; --muted:#5b6475; --line:#d9dde5; --accent:__ACCENT__;
    --soft:#f3f5f9; --warn:#a4570a; --warnbg:#fff6ea; --ok:#1f7a45; --okbg:#eaf6ef;
    --bad:#b3261e; }
  * { box-sizing:border-box; }
  body { font-family:"DejaVu Sans", Arial, sans-serif; color:var(--ink); background:#fff;
    font-size:10.3pt; line-height:1.55; margin:0; }
  a { color:inherit; text-decoration:none; }
  p { margin:0 0 3mm; }
  ul, ol { margin:0 0 3mm; padding-left:6mm; }
  li { margin:0 0 1.2mm; }
  code { font-family:"DejaVu Sans Mono", monospace; font-size:8.6pt; background:var(--soft);
    padding:0 1.2mm; border-radius:2px; }
  table { width:100%; border-collapse:collapse; margin:2mm 0 5mm; font-size:9.2pt; }
  th, td { border:1px solid var(--line); padding:2mm 2.6mm; text-align:left; vertical-align:top; }
  th { background:var(--soft); font-weight:600; }
  tr { break-inside:avoid; }
  .y { color:var(--ok); font-weight:600; } .n { color:var(--bad); font-weight:600; }
  .p { color:var(--warn); font-weight:600; }
  .tag { display:inline-block; font-size:7.8pt; font-weight:600; padding:.3mm 1.8mm;
    border-radius:6px; margin-right:1mm; white-space:nowrap; }
  .stage { background:var(--warnbg); color:var(--warn); }
  .prod { background:var(--okbg); color:var(--ok); }
  .api { background:#e9eefc; color:var(--accent); } .ui { background:#f1e9fc; color:#6b2fd3; }

  /* parts and sections */
  .part { break-before:page; margin:0 0 7mm; }
  .part .num { color:var(--accent); font-size:9pt; font-weight:700;
    letter-spacing:.8px; text-transform:uppercase; }
  .part h2 { font-size:17pt; margin:1mm 0 2mm; line-height:1.25; }
  .part p.sub { color:var(--muted); margin:0; font-size:10pt; }
  .part hr { border:none; border-top:2px solid var(--accent); margin:4mm 0 0; }
  h3 { font-size:12.5pt; margin:0 0 4mm; padding-bottom:1.6mm;
    border-bottom:1px solid var(--line); break-after:avoid; line-height:1.3; }
  h3 .no { color:var(--accent); margin-right:2mm; }
  .page { break-before:page; }
  section { break-inside:auto; margin:0 0 6mm; }
  .card { border:1px solid var(--line); border-radius:3px; padding:3mm 4mm;
    margin:0 0 4mm; break-inside:avoid; }
  .card h4 { margin:0 0 1.5mm; font-size:10pt; }

  /* cover */
  h1 { font-size:22pt; margin:6mm 0 3mm; letter-spacing:-.3px; line-height:1.22; }
  .cover-meta { color:var(--muted); font-size:9.5pt; margin-bottom:7mm; }
  .lead { background:var(--soft); border-left:3px solid var(--accent);
    padding:4mm 5mm; margin:0 0 5mm; }
  .note { background:var(--warnbg); border-left:3px solid var(--warn);
    padding:3.5mm 5mm; margin:0 0 6mm; }
  .legend { border:1px solid var(--line); border-radius:3px; padding:3.5mm 4.5mm;
    font-size:9pt; }
  .legend h4 { margin:0 0 2mm; font-size:9.5pt; }
  .legend table { margin:0; font-size:8.8pt; }
  .legend td, .legend th { padding:1.4mm 2.2mm; }

  /* table of contents */
  .toc-title { font-size:14pt; font-weight:700; margin:2mm 0 4mm;
    padding-bottom:1.6mm; border-bottom:2px solid var(--accent); }
  .toc { list-style:none; padding:0; margin:0; }
  .toc li { display:flex; align-items:baseline; margin:0; padding:1.15mm 0; }
  .toc li.lvl1 { font-weight:700; margin-top:3mm; font-size:10.6pt; }
  .toc li.lvl2 { padding-left:6mm; font-size:9.6pt; }
  .toc .t { white-space:nowrap; }
  .toc .dots { flex:1; border-bottom:1px dotted #aab1bf; margin:0 2mm;
    transform:translateY(-1.2mm); }
  .toc .pg { font-variant-numeric:tabular-nums; min-width:7mm; text-align:right; }

  /* numbers */
  .stat { display:grid; grid-template-columns:repeat(4, 1fr); gap:4mm; margin:2mm 0 7mm; }
  .stat div { background:var(--soft); border-radius:3px; padding:3mm; text-align:center; }
  .stat b { display:block; font-size:16pt; color:var(--accent); }
  .stat span { font-size:8pt; color:var(--muted); }
"""


def html_report(spec: dict) -> str:
    """HTML skeleton of a printable report from `spec`; returns a whole-document string.

    Search: build a report html from a spec, cover table of contents parts sections, html skeleton for a pdf report

    The table of contents is built from parts and sections; each row has an
    empty `<span class="pg" data-for="...">` — `pdf_build_toc` fills the number.
    Empty spec fields simply do not render (a cover without lead — title only).

    Args:
        spec: {'title', 'meta', 'lead', 'legend', 'note', 'accent', 'parts'};
            strings are the author's HTML fragments, see the module docstring.

    Returns:
        full HTML (doctype + style + cover + contents + parts).
    """
    parts = spec.get('parts', [])
    css = (_CSS.replace('__ACCENT__', spec.get('accent', '#2f5bd3'))
              .replace('__TITLE__', _footer_escape(spec.get('title', ''))))
    toc, body = [], []
    for part in parts:
        num = f"{part.get('num', '')} " if part.get('num') else ''
        toc.append(f'<li class="lvl1"><a href="#{part["id"]}">'
                   f'<span class="t">{num}{part["title"]}</span></a>'
                   f'<span class="dots"></span>'
                   f'<span class="pg" data-for="{part["id"]}"></span></li>')
        inner = []
        for sec in part.get('sections', []):
            sno = f'<span class="no">{sec["num"]}.</span>' if sec.get('num') else ''
            prefix = f'{sec["num"]}. ' if sec.get('num') else ''
            wrap = '<div class="page">' if sec.get('page') else ''
            inner.append(f'{wrap}<section id="{sec["id"]}">'
                         f'<h3>{sno}{sec["title"]}</h3>{sec.get("body", "")}</section>'
                         + ('</div>' if wrap else ''))
            toc.append(f'<li class="lvl2"><a href="#{sec["id"]}">'
                       f'<span class="t">{prefix}{sec["title"]}</span></a>'
                       f'<span class="dots"></span>'
                       f'<span class="pg" data-for="{sec["id"]}"></span></li>')
        sub = f'<p class="sub">{part["sub"]}</p>' if part.get('sub') else ''
        body.append(f'<div class="part" id="{part["id"]}">'
                    f'<div class="num">{"Part " + str(part["num"]) if part.get("num") else ""}</div>'
                    f'<h2>{part["title"]}</h2>{sub}<hr></div>' + ''.join(inner))
    cover = [f'<h1>{spec.get("title", "")}</h1>']
    if spec.get('meta'):
        cover.append(f'<div class="cover-meta">{spec["meta"]}</div>')
    if spec.get('lead'):
        cover.append(f'<div class="lead">{spec["lead"]}</div>')
    if spec.get('note'):
        cover.append(f'<div class="note">{spec["note"]}</div>')
    if spec.get('legend'):
        cover.append(f'<div class="legend"><h4>Legend</h4>{spec["legend"]}</div>')
    return ('<!doctype html>\n<html lang="ru">\n<head>\n<meta charset="utf-8">\n'
            f'<title>{spec.get("title", "")}</title>\n<style>{css}</style>\n</head>\n'
            '<body>\n' + ''.join(cover) +
            '<div class="page"><div class="toc-title">Contents</div><ul class="toc">'
            + ''.join(toc) + '</ul></div>\n' + ''.join(body) + '\n</body>\n</html>\n')


def _footer_escape(title: str) -> str:
    """The title into CSS `content:"…"`: escape quotes and backslashes."""
    return title.replace('\\', '\\\\').replace('"', '\\"')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(prog='python -m html_.html_report',
                                 description='HTML skeleton of a printable QA report')
    ap.add_argument('spec', help='the spec JSON file (see the module docstring)')
    ap.add_argument('-o', '--out', required=True)
    ns = ap.parse_args()
    with open(ns.spec, encoding='utf-8') as fh:
        html = html_report(json.load(fh))
    with open(ns.out, 'w', encoding='utf-8') as fh:
        fh.write(html)
    print(ns.out)
