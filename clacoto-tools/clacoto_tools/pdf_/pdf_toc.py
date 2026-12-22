"""
Page numbers in a PDF table of contents fill themselves: print → search headings in
page text → fix the numbers → print again, until the numbers agree.

Search: pdf table of contents page numbers, fill toc numbers automatically, find headings in page text.
Documentation: pdf_tooling

QA documents used to print by hand in two passes (clacoto-tools/docs/tool/pdf_tooling.md): a 25-line
`build.py` script with an "id → heading text" dictionary that was rewritten every
time an edit moved the layout — and the dictionary went stale in silence after a
heading changed. Here the input is only HTML: the search text comes from the
neighboring `<span class="t">` of the same TOC line, no dictionary at all.

The markup contract (the form a QA document's HTML carries; the report builder that
used to draw it graduated into an extension plugin, `docs/rule/ecosystem.md`):

    <li class="lvl2"><a href="#s-num"><span class="t">1. Coverage in numbers</span></a>
        <span class="dots"></span><span class="pg" data-for="s-num"></span></li>

Rounds: print → by the text layer (pypdf, `pdf_text`) find for each line the first
page carrying its heading → write the numbers into `<span class="pg">` → print
again. It converges in 2 rounds (the first prints empty numbers, the second
confirms the written numbers did not move the layout); a third is insurance.

⚠ The table-of-contents page holds all headings at once — it turns up for every
line. Pages where more than half the lines matched are declared the TOC and
excluded from the search; if the contents spans two pages or repeats in the
appendices, add `skip_pages` (page numbers from 1).
⚠ pypdf pulls Cyrillic text "letter by letter with spaces" («С К У Б А»,
rake 7 in clacoto-tools/docs/tool/pdf_tooling.md), so comparison goes over text without spaces;
for the same reason the search is blind to wraps: a heading torn over two lines
is met only if the PDF gives it as one.
⚠ The number is the first page after the search starts: a repeated heading in
the content (a link in the text, a header) below the first one does not count.
"""
import argparse
import json
import re
import sys

PDF_TOC_ROUNDS = 3  # rounds of "print → edit"; more is simply pricier

_SPAN = re.compile(r'(<span class="pg" data-for="([^"]+)"[^>]*>)([^<]*)(</span>)')
_LI = re.compile(r'<li\b.*?</li>', re.S)
_T = re.compile(r'<span class="t"[^>]*>(.*?)</span>', re.S)
_FIND = re.compile(r'data-find="([^"]*)"')
_TAGS = re.compile(r'<[^>]+>')


def pdf_toc_entries(html: str) -> list:
    """TOC lines from the HTML: [{'id', 'find'}] in document order.

    Search: toc lines from the html, table of contents rows of a page template, which headings does the toc list

    The text is taken from the `<span class="t">` of the same `<li>` line;
    `data-find="..."` on the span overrides it — for headings that read
    differently in the content than in the contents.
    """
    out = []
    for li in _LI.finditer(html):
        span = _SPAN.search(li.group(0))
        if not span:
            continue
        own = _FIND.search(span.group(1))
        if own:
            find = own.group(1)
        else:
            t = _T.search(li.group(0))
            find = _TAGS.sub(' ', t.group(1)) if t else ''
        out.append({'id': span.group(2), 'find': _condense(find)})
    return out


def pdf_toc_find_pages(pdf_path: str, titles: list, skip_pages: tuple = ()) -> dict:
    """Which printed page each heading stands on: a search over the PDF text layer.

    Search: which printed page each heading stands on, find headings in the pdf text layer, toc page numbers by searching the document

    `docx_.docx_toc` uses this same search — there the headings are sought in a printed
    `.docx`, not in an HTML contents, but the mechanics (squeeze the text, drop the TOC
    page itself, take the first meeting) are one.

    Args:
        pdf_path: a PDF readable by `pdf_text`.
        titles: heading texts; a substring search over the squeezed page text.
        skip_pages: pages where searching is forbidden (TOC duplicates), numbers from 1.

    Returns:
        {heading: page number from 1 or None}, input order kept.

    ⚠ A page with more than half the headings is the TOC itself, it is excluded from
    the search; a `.docx` printed by LibreOffice puts the number and page heading in
    the header, so a short heading may turn up too early.
    """
    from clacoto_tools.pdf_.pdf_ import pdf_info, pdf_text

    texts = [_condense(pdf_text(pdf_path, i)) for i in range(pdf_info(pdf_path)['pages'])]
    finds = [_condense(t) for t in titles]
    # the page where more than half the lines gathered is the TOC itself
    hits = [sum(1 for f in finds if f and f in txt) for txt in texts]
    toc = {i for i, h in enumerate(hits) if h > len(finds) / 2 and h >= 2}
    skip = set(skip_pages)
    return {title: next((i + 1 for i, txt in enumerate(texts)
                         if i + 1 not in skip and i not in toc and f and f in txt), None)
            for title, f in zip(titles, finds)}


def pdf_build_toc(html_path: str, out_pdf: str, rounds: int = PDF_TOC_ROUNDS,
                  print_fn=None, chrome: str | None = None,
                  skip_pages: tuple = ()) -> dict:
    """Bring the HTML to a PDF with correct TOC numbers; return {'pages','rounds','unresolved'}.

    Search: print html with correct toc page numbers, iterate rounds until contents match pages, html to pdf with resolved toc

    Each round prints the document, reads the text layer and checks the numbers.
    Matched — the PDF is already printed from the final HTML, done. No — write in,
    print again. Rounds over — the last print is still fresh, and the gap shows in
    `unresolved` and in `converged`.

    Args:
        html_path: the document with empty (or stale) `<span class="pg">`;
            edited in place (atomically, temp + rename) — it is the source,
            it is what goes to print.
        out_pdf: where to print.
        rounds: rounds of editing; 2 suffices for a certainly converging document.
        print_fn: `fn(html_path, out_pdf)`; `pdf_print_html` (with `chrome=`) by
            default; your own function lets you substitute `pdf_print_seeded`.
        skip_pages: pages where searching is forbidden (the TOC in two places),
            numbers from 1.
        chrome: the Chrome binary for the default printing.

    Returns:
        {'pages': {id: page_number_or_None}, 'rounds': how many rounds were
        printed, 'converged': bool, 'unresolved': [id]}.

    Raises:
        RuntimeError: printing failed (from `print_fn`).
    """
    from clacoto_tools.pdf_.pdf_ import pdf_print_html

    if rounds < 1:  # else the loop is empty, no check — a "?" document printed in silence
        raise ValueError(f'rounds={rounds}: at least one print→check round is needed')
    do_print = print_fn or (lambda h, p: pdf_print_html(h, p, chrome=chrome))
    skip = set(skip_pages)
    pages_found: dict = {}
    converged = False
    r = 0  # rounds exiting at zero does not happen, yet r in the report must be a number
    for r in range(1, rounds + 1):
        do_print(html_path, out_pdf)
        with open(html_path, encoding='utf-8') as fh:
            html = fh.read()
        entries = pdf_toc_entries(html)
        if not entries:
            raise RuntimeError(f'{html_path} has no TOC lines '
                               f'(<span class="pg" data-for=…>)')
        found = pdf_toc_find_pages(out_pdf, [e['find'] for e in entries], skip_pages=skip)
        pages_found = {e['id']: found[e['find']] for e in entries}
        current = {m.group(2): m.group(3).strip() for m in _SPAN.finditer(html)}
        expected = {k: (str(v) if v is not None else '?')
                    for k, v in pages_found.items()}
        if {k: current.get(k, '') for k in pages_found} == expected:
            converged = True  # the PDF printed from HTML that already carries these numbers
            break
        html = _SPAN.sub(lambda m: f'{m.group(1)}'
                         f'{pages_found.get(m.group(2)) or "?"}'
                         f'{m.group(4)}', html)
        # the source is edited atomically (temp + rename): a failure mid-write
        # must not leave half-baked HTML where the full document lay
        _atomic_write(html_path, html)
    if not converged and r >= rounds:
        do_print(html_path, out_pdf)  # the final PDF — from the final HTML
    return {'pages': pages_found, 'rounds': r, 'converged': converged,
            'unresolved': [k for k, v in pages_found.items() if v is None]}


def _condense(text: str) -> str:
    """Text without whitespace: pypdf's «С К У Б А» is «СКУБА» again."""
    return re.sub(r'\s+', '', text)


def _atomic_write(path: str, text: str) -> None:
    """Replace a file's whole content atomically: a temp in its own directory + rename.

    `os.replace` renames atomically on POSIX: a reader sees either the old file or
    the new one; the temp next to the target — same filesystem, otherwise the rename
    is not atomic.
    """
    import os
    import tempfile

    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=os.path.basename(path) + '.',
                               suffix='.tmp')
    try:
        if os.path.exists(path):  # mkstemp gives 600 — we keep the source's rights
            os.chmod(tmp, os.stat(path).st_mode & 0o777)
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


if __name__ == '__main__':
    ap = argparse.ArgumentParser(prog='python -m pdf_.pdf_toc',
                                 description='a PDF with filled-in TOC page numbers')
    ap.add_argument('html', help='the document with <span class="pg" data-for=…>; edited in place')
    ap.add_argument('out_pdf')
    ap.add_argument('--rounds', type=int, default=PDF_TOC_ROUNDS)
    ap.add_argument('--skip', default='', metavar='1,2',
                    help='pages where searching is forbidden (TOC duplicates), from 1')
    ap.add_argument('--chrome', default=None)
    ns = ap.parse_args()
    skip = tuple(int(v) for v in ns.skip.split(',')) if ns.skip else ()
    res = pdf_build_toc(ns.html, ns.out_pdf, rounds=ns.rounds,
                        chrome=ns.chrome, skip_pages=skip)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    # the return code = the number of unresolved lines: the build script will not
    # pass where the contents still carry '?'
    sys.exit(min(len(res['unresolved']), 125))
