"""
A "before / after" page for a rewritten report: original on the left, edit on the right, words highlighted.

Search: before and after page for a rewritten report, original on the left edit on the right, what exactly did humanize change
Documentation: text_humanize

Shows what exactly `text_humanize` did to an HTML report: only the changed
paragraphs, items and cells, grouped by the source's sections, with word-level
highlighting (red — gone, green — arrived). The page is self-contained: one
file, dark theme, on a phone the columns stack under each other.

CLI:

    python -m text_.text_humanize_diff report.html report.human.html --out diff.html
"""
import argparse
import difflib
import html
import re
import sys

from clacoto_tools.text_.text_humanize import text_humanize_leaves

TEXT_HUMANIZE_DIFF_CSS = """
:root{--bg:#fafaf7;--fg:#1d1d1b;--mut:#6b6b66;--card:#fff;--line:#e3e2dc;--del:#fbd9d4;--deltx:#8a1f11;--ins:#d4f0d9;--instx:#14602a}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#15161a;--fg:#e8e8e4;--mut:#9a9a94;--card:#1d1f25;--line:#2f323a;--del:#4a2320;--deltx:#ffb4a8;--ins:#1c3d26;--instx:#9be3ae}}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 system-ui,sans-serif}
main{max-width:1180px;margin:0 auto;padding:24px 16px 64px}
h1{font-size:1.5rem;margin:0 0 4px}h2{font-size:1.15rem;margin:32px 0 10px;padding-top:8px;border-top:1px solid var(--line)}
.sub{color:var(--mut);margin:0 0 20px}.row{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:0 0 12px}
.cell{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px;overflow-wrap:anywhere}
.cell small{display:block;color:var(--mut);font-size:.75rem;text-transform:uppercase;letter-spacing:.04em;margin-bottom:4px}
del{background:var(--del);color:var(--deltx);text-decoration:none;border-radius:3px;padding:0 1px}
ins{background:var(--ins);color:var(--instx);text-decoration:none;border-radius:3px;padding:0 1px}
@media (max-width:720px){.row{grid-template-columns:1fr}}
"""


def text_humanize_diff_html(src_html: str, new_html: str, title: str = '') -> dict:
    """Build the "original on the left, edit on the right" page; return {'html', 'changed', 'total'}.

    Search: build the side by side diff page, changed paragraphs highlighted in two columns, html diff of the humanized report

    ⚠ The markup of both texts must be identical (that is what `text_humanize`
    produces): elements are matched by index, not by text. Counts disagree — ValueError.
    """
    a_spans, b_spans = text_humanize_leaves(src_html), text_humanize_leaves(new_html)
    if len(a_spans) != len(b_spans):
        raise ValueError(f'markup diverged: {len(a_spans)} elements vs {len(b_spans)}')
    title = title or _title(src_html)
    rows, section, changed = [], '', 0
    for (a0, a1), (b0, b1) in zip(a_spans, b_spans):
        left, right = _plain(src_html[a0:a1]), _plain(new_html[b0:b1])
        if re.match(r'h[1-3]\b', src_html[src_html.rfind('<', 0, a0) + 1:a0]):
            section = left
            rows.append(f'<h2>{html.escape(left)}</h2>')
            continue
        if left == right:
            continue
        changed += 1
        l_html, r_html = _words(left, right)
        rows.append('<div class="row"><div class="cell"><small>before</small>' + l_html
                    + '</div><div class="cell"><small>after</small>' + r_html + '</div></div>')
    body = _drop_empty_sections(rows)
    page = (f'<!doctype html><html lang="ru"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(title)}: before and after</title><style>{TEXT_HUMANIZE_DIFF_CSS}</style></head>'
            f'<body><main><h1>{html.escape(title)}: before and after</h1>'
            f'<p class="sub">Changed {changed} of {len(a_spans)} text blocks. '
            f'Original on the left, the edit on the right; <del>red</del> — what left, <ins>green</ins> — what arrived. '
            f'Unchanged blocks are not shown.</p>{body}</main></body></html>')
    return {'html': page, 'changed': changed, 'total': len(a_spans)}


# ── private ──


def _plain(fragment: str) -> str:
    text = html.unescape(re.sub(r'<[^>]+>', '', re.sub(r'</(?:span|b|i|a)>', ' \\g<0>', fragment)))
    return re.sub(r'\s+([.,;:!?)»])', r'\1', re.sub(r'\s+', ' ', text)).strip()


def _title(src_html: str) -> str:
    m = re.search(r'<title>(.*?)</title>', src_html, re.S | re.I)
    return _plain(m.group(1)) if m else 'Report'


def _words(left: str, right: str):
    a, b = re.findall(r'\S+|\s+', left), re.findall(r'\S+|\s+', right)
    l_out, r_out = [], []
    for op, i0, i1, j0, j1 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        l_txt, r_txt = html.escape(''.join(a[i0:i1])), html.escape(''.join(b[j0:j1]))
        if op == 'equal':
            l_out.append(l_txt)
            r_out.append(r_txt)
            continue
        if l_txt.strip():
            l_out.append(f'<del>{l_txt}</del>')
        if r_txt.strip():
            r_out.append(f'<ins>{r_txt}</ins>')
    return ''.join(l_out), ''.join(r_out)


def _drop_empty_sections(rows: list) -> str:
    """A heading with no fix under it is not shown."""
    out = []
    for i, row in enumerate(rows):
        if row.startswith('<h2>') and (i + 1 == len(rows) or rows[i + 1].startswith('<h2>')):
            continue
        out.append(row)
    return '\n'.join(out)


def _cli(argv=None):
    ap = argparse.ArgumentParser(prog='python -m text_.text_humanize_diff',
                                 description='"before / after" page for a rewritten HTML report')
    ap.add_argument('src', help='source HTML')
    ap.add_argument('new', help='rewritten HTML (the text_humanize result)')
    ap.add_argument('--out', default='diff.html')
    ap.add_argument('--title', default='')
    ns = ap.parse_args(argv)
    try:
        got = text_humanize_diff_html(open(ns.src, encoding='utf-8').read(),
                                      open(ns.new, encoding='utf-8').read(), ns.title)
    except (ValueError, OSError) as exc:
        print(f'refused: {exc}', file=sys.stderr)
        return 1
    open(ns.out, 'w', encoding='utf-8').write(got['html'])
    print(f"{ns.out}: changed {got['changed']} of {got['total']}")
    return 0


if __name__ == '__main__':
    sys.exit(_cli())
