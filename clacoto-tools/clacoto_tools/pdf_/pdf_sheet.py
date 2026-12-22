"""
A contact sheet of a PDF's pages in one command — the document by eye in one frame.

Search: contact sheet of pdf pages, all pages of a document in one frame, page grid of a pdf by eye
Documentation: pdf_tooling

In the QA documents' print cycle the page grid was drawn by heredoc anew every time
(19 checks of "what moved" in one session): `pdf_render` of all pages, then a PIL
grid. `pdf_contact_sheet` = `pdf_render` + `image_sheet`: rendering pages is pdf_'s
responsibility, the grid with captions is `image_`'s, here is only the glue.

The sheet is for the eye, not for reading: the density is low, the text unreadable —
in exchange a layout that "jumped", an empty page and a picture that wandered off
show at once, without `pdftotext` over pages.
"""
import argparse
import json

PDF_SHEET_DPI = 50    # the sheet density: the eye catches the layout, reading is not expected
PDF_SHEET_COLS = 6    # columns: A4 at 300 px previews — a 1900 px screen almost level


def pdf_contact_sheet(pdf_path: str, out_png: str, dpi: int = PDF_SHEET_DPI,
                      cols: int = PDF_SHEET_COLS, thumb: int = 300,
                      pages: list | None = None) -> dict:
    """A PDF's pages in a grid into one PNG; return {'out', 'pages'}.

    Search: "view the whole document in one picture"; "all pdf pages on one sheet".

    Args:
        pdf_path: the document.
        out_png: where to put the sheet.
        dpi: the page raster density; above `thumb` is pointless — the preview
            squeezes down to it.
        cols, thumb: the sheet layout (`image_sheet`).
        pages: page numbers from 1; empty — all.

    Returns:
        {'out': the sheet path, 'pages': how many pages landed}.

    ⚠ The cell captions are the `page-N.png` file names from `pdf_render`, counted
      from 0: page 5 of the document is `page-4.png`.
    """
    import tempfile

    from clacoto_tools.image_.image_sheet import image_sheet
    from clacoto_tools.pdf_.pdf_ import pdf_render

    with tempfile.TemporaryDirectory(prefix='pdf-sheet-') as tmp:
        files = pdf_render(pdf_path, tmp, dpi=dpi)
        if pages:
            bad = [p for p in pages if not 1 <= p <= len(files)]
            if bad:  # an IndexError instead of a clear "the document has N pages" is evil
                raise RuntimeError(f'page {bad} is outside the document: it has {len(files)}')
            files = [files[p - 1] for p in pages]
        got = image_sheet(files, str(out_png), cols=cols, thumb=thumb, label='name')
    return {'out': got['out'], 'pages': got['n']}


if __name__ == '__main__':
    ap = argparse.ArgumentParser(prog='python -m pdf_.pdf_sheet',
                                 description='a contact sheet of the PDF pages')
    ap.add_argument('pdf')
    ap.add_argument('out_png')
    ap.add_argument('--dpi', type=int, default=PDF_SHEET_DPI)
    ap.add_argument('--cols', type=int, default=PDF_SHEET_COLS)
    ap.add_argument('--pages', default='', help='numbers from 1, comma-separated; empty — all')
    ns = ap.parse_args()
    pgs = [int(v) for v in ns.pages.split(',')] if ns.pages else None
    print(json.dumps(pdf_contact_sheet(ns.pdf, ns.out_png, dpi=ns.dpi,
                                       cols=ns.cols, pages=pgs), ensure_ascii=False))
