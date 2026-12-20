"""Tests for `pdf_sheet` — offline: a PDF of plain pypdf pages, rendering by pypdfium2."""
import pytest
from PIL import Image

from clacoto_tools.pdf_.pdf_sheet import pdf_contact_sheet


def test_pdf_contact_sheet_places_all_pages(tmp_path):
    out = tmp_path / 'sheet.png'
    got = pdf_contact_sheet(_pdf(tmp_path, 3), str(out))
    assert got['pages'] == 3 and out.exists()
    assert Image.open(out).size == (6 * 300, 330)  # cols*thumb, thumb+bar


def test_pdf_contact_sheet_takes_a_page_sample(tmp_path):
    out = tmp_path / 'two.png'
    got = pdf_contact_sheet(_pdf(tmp_path, 5), str(out), pages=[2, 4])
    assert got['pages'] == 2 and Image.open(out).size == (6 * 300, 330)


def test_pdf_contact_sheet_page_out_of_document_explains_itself(tmp_path):
    with pytest.raises(RuntimeError, match='it has 3'):
        pdf_contact_sheet(_pdf(tmp_path, 3), str(tmp_path / 'x.png'), pages=[4])
    with pytest.raises(RuntimeError, match='it has 3'):  # page 0 is not the last one
        pdf_contact_sheet(_pdf(tmp_path, 3), str(tmp_path / 'x.png'), pages=[0])


@pytest.fixture(autouse=True, scope='module')
def _pypdf_modules():
    """pypdf (~30 MB RSS) at run time, not at collection: every xdist worker collects every
    file, so a collection-time import lands in all workers at once. With `--dist loadfile`
    only the worker that owns this file pays."""
    global PdfWriter
    from pypdf import PdfWriter
    yield


def _pdf(tmp_path, n=3):
    path = tmp_path / 'doc.pdf'
    w = PdfWriter()
    for _ in range(n):
        w.add_blank_page(width=595, height=842)
    with open(path, 'wb') as fh:
        w.write(fh)
    return str(path)
