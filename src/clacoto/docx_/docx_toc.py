"""
Table-of-contents lines in a .docx against truly printed pages: edit → PDF → numbers → edit.

Search: table of contents real page numbers, docx TOC via PDF render, heading pages after LibreOffice print.

A page number in a `.docx` is written nowhere: whoever prints computes it. Hence "put
real pages into the table of contents" is a loop: print the document with LibreOffice,
find every heading in the PDF text layer, write what was found into the TOC lines,
print again and check. Two passes usually suffice; more — if the edit moved the layout.

The page lookup by heading is shared with `pdf_.pdf_toc.pdf_toc_find_pages`: the same
table-of-contents page, where all headings sit at once, is excluded, and the first
meeting is taken.

```bash
PYTHONPATH=. python -m docx_.docx_toc fill работа.docx --out filled.docx \\
    --toc-after 3 --headings '^(РОЗДІЛ [0-9]+|[0-9]+(\\.[0-9]+)*\\s)' --subs '^[0-9]+\\.[0-9]+' \\
    --first-title 'СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ' --first-number 25
```
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

from clacoto.docx_.docx_ import (docx_attr_num, docx_body_blocks, docx_child, docx_element, docx_load,
                         docx_pack, docx_save, docx_text, docx_unpack)
from clacoto.docx_.docx_paragraph import docx_paragraph_insert_after
from clacoto.cli_.cli_argparse import ToolArgumentParser

DOCX_TOC_ROUNDS = 2          # passes of "print → check"; a third is insurance
DOCX_TOC_SIZE_PT = 14        # the size of TOC lines — like the paper's main text
DOCX_TOC_LINE = 360          # one-and-a-half spacing (240 is single)
DOCX_TOC_SUB_INDENT = 284    # the subheading line indent, twips
DOCX_SOFFICE_TIMEOUT = 600   # seconds per document print; a hung soffice eats the loop
_DENSE = re.compile(r'\s+')
_END_DIGIT = re.compile(r'\d\s*$')
_TAIL = re.compile(r'[.…·]{2}\s*\d*\s*$')


def docx_toc_render(docx_path: str, out_dir: str | None = None) -> str:
    """Print a .docx into PDF with LibreOffice — otherwise real page numbers stay unseen.

    Search: print a docx into pdf with libreoffice, render the document to see real page numbers, headless soffice conversion to pdf

    Args:
        docx_path: what to print.
        out_dir: where to put the PDF; a temporary directory by default.

    Returns:
        The path to the resulting PDF.

    Raises:
        FileNotFoundError: no `soffice`/`libreoffice` in PATH — returning emptiness in
            silence is not allowed.
        RuntimeError: the process ended fine yet the PDF did not appear.

    ⚠ Word and LibreOffice count pages differently: the numbers from this PDF are the
    truth for LibreOffice, and Word may show one page more. The answer to "how many
    pages" is decided by whichever Word prints the final version.
    """
    soffice = shutil.which('soffice') or shutil.which('libreoffice')
    if soffice is None:
        raise FileNotFoundError('LibreOffice not found in PATH (soffice) — there is nothing to print a .docx with')
    out = out_dir or tempfile.mkdtemp(prefix='docx_toc_')
    Path(out).mkdir(parents=True, exist_ok=True)
    subprocess.run([soffice, '--headless', '--convert-to', 'pdf', '--outdir', out, docx_path],
                   check=True, capture_output=True, timeout=DOCX_SOFFICE_TIMEOUT)
    pdf = Path(out, Path(docx_path).stem + '.pdf')
    if not pdf.exists():
        raise RuntimeError(f'{Path(soffice).name} ended without an error, yet {pdf.name} never appeared')
    return str(pdf)


def docx_toc_pages(pdf_path: str, titles: list, first_numbered_title: str | None = None,
                   first_number: int = 1) -> dict:
    """Which printed page each heading stands on, corrected by the page counter.

    Search: which page each heading stands on, heading pages from the pdf corrected by the counter, real page numbers of headings

    Args:
        pdf_path: the PDF printed by `docx_toc_render`.
        titles: headings in document order; searched in the page text without spaces.
        first_numbered_title: the heading that must carry `first_number` — for instance
            «СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ» at 25: numbering in the paper did not start at
            the first page.
        first_number: what number this page must get.

    Returns:
        {'pages': {heading: '25' or None}, 'offset': the shift, 'shifted': [headings
        whose pages do not go in order]}

    ⚠ Without `first_numbered_title` the offset counts as zero: a PDF page is not the
    number on paper, and in a paper with a title page everything would drift by one.
    """
    from clacoto.pdf_.pdf_toc import pdf_toc_find_pages

    hits = pdf_toc_find_pages(pdf_path, titles)
    offset = 0
    if first_numbered_title is not None:
        raw = hits.get(first_numbered_title)
        if raw is None:
            raise ValueError(f'heading {first_numbered_title!r} was not found in the PDF — '
                             f'nothing to determine the page-number offset with')
        offset = first_number - raw
    shifted = [t for i, t in enumerate(titles) if i and hits[t] and hits[titles[i - 1]]
               and hits[t] < hits[titles[i - 1]]]
    return {'pages': {t: (str(p + offset) if p else None) for t, p in hits.items()},
            'offset': offset, 'shifted': shifted}


def docx_toc_headings(dom, heading_re: str, sub_re: str | None = None) -> list:
    """What belongs in the table of contents: body headings by regular expression, in document order.

    Search: which headings belong in the table of contents, body headings by regex in order, collect headings for the toc

    Args:
        heading_re: the major heading (level 0) — searched in the whole paragraph text, case-insensitive.
        sub_re: the subheading (level 1); checked when the major one is not recognized.

    Returns:
        [{'text', 'level', 'index'}] — text squeezed to single spaces, index — the body block number.

    ⚠ The TOC's own lines are thrown out of the list: «ВСТУП……… 3» starts with the same
    word as the heading and without the filter would land in the TOC twice. A paragraph
    counts as a line when after its text comes a dot line (the number may already be
    erased) or a tab and a number. Identical text is kept once — the last occurrence is
    taken, that is the heading itself, not its mention in the contents.
    ⚠ Paragraphs inside tables are not counted: their text is data, not document structure.
    """
    big, sub = re.compile(heading_re, re.I), re.compile(sub_re, re.I) if sub_re else None
    found: dict[str, dict] = {}
    for i, block in enumerate(docx_body_blocks(dom)):
        if block.tagName != 'w:p' or _toc_line(block):
            continue
        text = ' '.join(docx_text(block).split())
        level = 0 if text and big.search(text) else 1 if sub and text and sub.search(text) else None
        if level is not None:
            found.setdefault(text, {}).update({'text': text, 'level': level, 'index': i})
    return list(found.values())


def docx_toc_text_width(dom) -> int:
    """The text column width in twips per the last section — the lines' right tab goes there.

    Search: text column width in twips, right tab position per last section, width of the text column of a page
    """
    sect = dom.getElementsByTagName('w:sectPr')[-1]
    pg, mar = docx_child(sect, 'w:pgSz'), docx_child(sect, 'w:pgMar')
    return docx_attr_num(pg, 'w:w') - docx_attr_num(mar, 'w:left') - docx_attr_num(mar, 'w:right')


def docx_toc_write(dom, entries: list, text_width_twips: int, after, remove: tuple = ()) -> int:
    """Insert "heading …. number" TOC lines into the document — with dots to the right margin.

    Search: insert toc lines with dots and numbers, write the table of contents into the document, heading dot leader to the right margin

    Args:
        dom: the document the lines go into.
        entries: [{'text', 'page', 'level'}] — level 0 bold, level 1 indented.
        text_width_twips: how far the dots reach (see `docx_toc_text_width`).
        after: the anchor — the element right after which the lines stand (usually the «ЗМІСТ» paragraph).
        remove: paragraphs to drop before inserting (the old TOC lines).

    Returns:
        How many paragraphs were inserted.

    ⚠ The anchor is usually the «ЗМІСТ» paragraph: the lines stand right after it, the
    heading not being duplicated; anchoring on the paragraph after the contents sends
    the lines to the end of a foreign part.
    ⚠ Numbers not found — the line carries `?` instead of emptiness: an empty spot in a
    TOC reads as "meant to be", a question mark gets noticed.
    ⚠ The dots are a right tab with `w:leader="dot"`, not a dot string in the text: on a
    heading wrap such a line tears and slides onto a new line.
    """
    for node in remove:
        node.parentNode.removeChild(node)
    lines = [docx_element(dom, _line_xml(entry, text_width_twips)) for entry in entries]
    docx_paragraph_insert_after(after, lines)
    return len(lines)


def docx_toc_fill(docx_path: str, out_path: str, toc_after: int, heading_re: str,
                  sub_re: str | None = None, first_numbered_title: str | None = None,
                  first_number: int = 1, rounds: int = DOCX_TOC_ROUNDS,
                  workdir: str | None = None) -> dict:
    """Fill the TOC with real page numbers: print, search, write — until it converges.

    Search: fill the toc with real page numbers, iterate toc until page numbers converge, regenerate a table of contents

    Args:
        docx_path: the paper with empty (or stale) TOC lines.
        out_path: where to put the finished .docx.
        toc_after: the body block number after which the TOC lines lie (0 — the first block);
            it is the insert anchor and the border of the old lines.
        heading_re, sub_re: the headings for `docx_toc_headings`.
        first_numbered_title, first_number: the numbering offset (see `docx_toc_pages`).
        rounds: how many times to print and check; 2 suffices for a certainly converging document.
        workdir: where to print and unpack; a temporary directory by default.

    Returns:
        {'pages', 'offset', 'shifted', 'rounds', 'converged', 'pdf', 'out'}

    ⚠ The TOC lines are removed and re-set every iteration — everything standing between
    the anchor and the first heading without a section break gets deleted.
    ⚠ `converged=False` means the edit did not calm the layout within `rounds`: the
    numbers written are the last found, but the confirmation did not match — raise `rounds`.
    """
    work = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix='docx_toc_'))
    if rounds < 1:  # else the loop is empty, no check — an unchecked document comes out
        raise ValueError(f'rounds={rounds}: at least one print→check pass is needed')
    pack = work / 'pkg'
    docx_unpack(docx_path, str(pack))
    dom = docx_load(str(pack))
    blocks = docx_body_blocks(dom)
    if not 0 <= toc_after < len(blocks):
        raise ValueError(f'there is no body block {toc_after}, the body has {len(blocks)}')
    anchor = blocks[toc_after]
    titles = docx_toc_headings(dom, heading_re, sub_re)
    if not titles:
        raise ValueError(f'the expression {heading_re!r} found no heading at all in the body')
    width, written, last, converged, pdf = docx_toc_text_width(dom), {}, {}, False, ''
    for round_no in range(1, rounds + 1):
        printed = work / f'pass{round_no}.docx'
        docx_pack(str(pack), str(printed))
        pdf = docx_toc_render(str(printed), str(work))
        last = docx_toc_pages(pdf, [t['text'] for t in titles], first_numbered_title, first_number)
        if last['pages'] == written:
            converged = True
            break
        entries = [{**t, 'page': last['pages'][t['text']]} for t in titles]
        docx_toc_write(dom, entries, width, after=anchor, remove=_stale_lines(anchor, titles[0]['text']))
        docx_save(dom, str(pack))
        written = last['pages']
    docx_pack(str(pack), out_path)
    return {**last, 'rounds': round_no, 'converged': converged, 'pdf': pdf, 'out': out_path}


def _line_xml(entry: dict, text_width_twips: int) -> str:
    """The TOC line XML: text, a right tab with dots, the page number at the end."""
    bold = '<w:b/><w:bCs/>' if not entry.get('level') else ''
    indent = '0' if not entry.get('level') else str(DOCX_TOC_SUB_INDENT)
    rpr = (f'<w:rPr>{bold}<w:sz w:val="{round(DOCX_TOC_SIZE_PT * 2)}"/>'
           f'<w:szCs w:val="{round(DOCX_TOC_SIZE_PT * 2)}"/></w:rPr>')
    page = entry.get('page') or '?'
    return (f'<w:p><w:pPr><w:tabs><w:tab w:val="right" w:leader="dot" '
            f'w:pos="{text_width_twips}"/></w:tabs>'
            f'<w:spacing w:before="0" w:after="0" w:line="{DOCX_TOC_LINE}" w:lineRule="auto"/>'
            f'<w:ind w:left="{indent}" w:right="567" w:hanging="0"/><w:jc w:val="left"/></w:pPr>'
            f'<w:r>{rpr}<w:t xml:space="preserve">{_esc(entry["text"])}</w:t></w:r>'
            f'<w:r>{rpr}<w:tab/></w:r><w:r>{rpr}<w:t>{page}</w:t></w:r></w:p>')


def _stale_lines(anchor, first_title: str) -> list:
    """The old TOC lines: paragraphs from the anchor to the first heading, section breaks untouched.

    The first heading is searched among paragraphs unlike TOC lines: «ВСТУП…… 2» starts
    with the same word and would stop the search on the very first line.
    """
    want = _dense(first_title)
    out, node = [], anchor.nextSibling
    while node is not None:
        if node.nodeType == node.ELEMENT_NODE and node.tagName == 'w:p':
            if not _toc_line(node) and _dense(docx_text(node)).startswith(want):
                return out
            if not node.getElementsByTagName('w:sectPr'):
                out.append(node)
        node = node.nextSibling
    return out


def _toc_line(p) -> bool:
    """A TOC line: after the text comes a dot line (with or without the number) or a tab and a number."""
    text = docx_text(p)
    if _TAIL.search(text):
        return True
    return bool(p.getElementsByTagName('w:tab')) and bool(_END_DIGIT.search(text))


def _dense(text: str) -> str:
    """The text without spaces — the same sense as the search in `pdf_toc_find_pages`."""
    return _DENSE.sub('', text)


def _esc(text: str) -> str:
    """Escape &, < and > in the TOC line text."""
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


if __name__ == '__main__':
    ap = ToolArgumentParser(description='docx_: the table of contents by printed pages (LibreOffice needed).')
    sub = ap.add_subparsers(dest='cmd', required=True)
    fill = sub.add_parser('fill', help='put real page numbers into the TOC lines')
    fill.add_argument('docx', help='.docx input')
    fill.add_argument('--out', required=True, help='where to put the finished .docx')
    fill.add_argument('--toc-after', type=int, required=True,
                      help='the body block number after which the TOC lines sit')
    fill.add_argument('--headings', required=True, help='regular expression of the major heading')
    fill.add_argument('--subs', default=None, help='regular expression of the subheading')
    fill.add_argument('--first-title', default=None, help='the heading with the numbering offset')
    fill.add_argument('--first-number', type=int, default=1, help='what number --first-title carries')
    fill.add_argument('--rounds', type=int, default=DOCX_TOC_ROUNDS)
    ns = ap.parse_args()
    result = docx_toc_fill(ns.docx, ns.out, ns.toc_after, ns.headings, ns.subs,
                           ns.first_title, ns.first_number, ns.rounds)
    for title, page in result['pages'].items():
        print(f'{page or "?":>4}  {title}')
    print(f"rounds {result['rounds']}, converged: {result['converged']}, "
          f"offset {result['offset']}, pdf: {result['pdf']}")
