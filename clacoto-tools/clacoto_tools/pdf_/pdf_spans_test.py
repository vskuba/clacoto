"""Tests for `pdf_spans` — offline: a pypdf PDF (the stream as an indirect object), pypdfium2 as the reader.

Gluing into words is pure geometry: `_starts_span` is checked by a matrix of conditions
directly, and the end-to-end runs — on real pages, because the glyph's right edge and
the text matrix come only from a live `textpage`.
"""
import pytest

from clacoto_tools.pdf_.pdf_spans import MM_PER_PT, PDF_SPANS_GAP_FACTOR, _starts_span, pdf_spans_get


# ————— the break conditions: pure geometry —————

def test_starts_span_without_current():
    assert _starts_span(None, 'Helvetica', 20.0, 700.0, (0, 0, 1, 1)) is True


def test_starts_span_same_font_continues():
    assert _starts_span(_current(), 'Helvetica', 20.0, 700.0, (100.0, 0, 105, 10)) is False


def test_starts_span_on_font_change():
    assert _starts_span(_current(), 'Times', 20.0, 700.0, (100.0, 0, 105, 10)) is True


def test_starts_span_on_size_change_beyond_tol():
    assert _starts_span(_current(), 'Helvetica', 20.05, 700.0, (100.0, 0, 105, 10)) is True
    assert _starts_span(_current(), 'Helvetica', 19.995, 700.0, (100.0, 0, 105, 10)) is False


def test_starts_span_on_baseline_shift():
    """A baseline shift beyond the tolerance (0.5 pt) — another line."""
    assert _starts_span(_current(), 'Helvetica', 20.0, 700.4, (100.0, 0, 105, 10)) is False
    assert _starts_span(_current(), 'Helvetica', 20.0, 700.6, (100.0, 0, 105, 10)) is True


def test_starts_span_on_gap_over_factor_of_size():
    gap = PDF_SPANS_GAP_FACTOR * 20.0
    assert _starts_span(_current(), 'Helvetica', 20.0, 700.0,
                        (100.0 + gap - 0.1, 0, 105, 10)) is False
    assert _starts_span(_current(), 'Helvetica', 20.0, 700.0,
                        (100.0 + gap + 0.1, 0, 105, 10)) is True


def test_starts_span_measures_gap_by_unsigned_size():
    """Mirrored text (a negative scale): the break threshold goes by the size's absolute value."""
    assert _starts_span(_current(size=-20.0), 'Helvetica', -20.0, 700.0,
                        (100.0 + 6.1, 0, 105, 10)) is True


def test_mm_per_pt_is_exact_conversion():
    assert abs(MM_PER_PT - 25.4 / 72.0) < 1e-12


# ————— end-to-end runs through a live text page —————

def test_spans_word_and_position(tmp_path):
    """`SCUBA DIVER` in one Tj: two words, the top left corner in mm from the sheet top."""
    path = _pdf(tmp_path, b'BT /F1 20 Tf 50 700 Td (SCUBA DIVER) Tj ET')
    got = pdf_spans_get(path)
    assert [s['text'] for s in got] == ['SCUBA', 'DIVER']
    assert got[0]['x_mm'] == pytest.approx(50 * MM_PER_PT, abs=0.1)
    assert got[0]['y_mm'] == pytest.approx(got[1]['y_mm'], abs=0.01)  # one line
    assert got[1]['x_mm'] > got[0]['x_mm']
    assert got[0]['size_pt'] == pytest.approx(20.0)
    assert got[0]['font'] == 'Helvetica'


def test_spans_big_gap_starts_new_word(tmp_path):
    path = _pdf(tmp_path, b'BT /F1 20 Tf 50 700 Td (WORD) Tj ET '
                         b'BT /F1 20 Tf 200 700 Td (NEXT) Tj ET')
    got = pdf_spans_get(path)
    assert [s['text'] for s in got] == ['WORD', 'NEXT']
    assert got[1]['x_mm'] == pytest.approx(200 * MM_PER_PT, abs=0.1)


def test_spans_size_counts_in_ctm_scale(tmp_path):
    """Size 20 under a 0.5 scale — the live size is 10: the matrix's doing, not Tf."""
    path = _pdf(tmp_path, b'q 0.5 0 0 0.5 0 0 cm BT /F1 20 Tf 100 1400 Td (SCUBA) Tj ET Q')
    [span] = pdf_spans_get(path)
    assert span['size_pt'] == pytest.approx(10.0)
    assert span['x_mm'] == pytest.approx(50 * MM_PER_PT, abs=0.1)  # 100 pt under a .5 scale


def test_spans_second_line_lands_lower(tmp_path):
    path = _pdf(tmp_path, b'BT /F1 20 Tf 50 700 Td (FIRST) Tj ET '
                         b'BT /F1 20 Tf 50 680 Td (SECOND) Tj ET')
    got = pdf_spans_get(path)
    assert [s['text'] for s in got] == ['FIRST', 'SECOND']
    assert got[1]['y_mm'] - got[0]['y_mm'] == pytest.approx(20 * MM_PER_PT, abs=0.2)


def test_spans_blank_page_is_empty(tmp_path):
    assert pdf_spans_get(_pdf(tmp_path, b'')) == []


@pytest.fixture(autouse=True, scope='module')
def _pypdf_modules():
    """pypdf (~30 MB RSS) at run time, not at collection: every xdist worker collects every
    file, so a collection-time import lands in all workers at once. With `--dist loadfile`
    only the worker that owns this file pays. RES is built here too — it is a pypdf object."""
    global PdfWriter, DecodedStreamObject, DictionaryObject, NameObject, RES
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
    RES = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): DictionaryObject({
        NameObject('/Type'): NameObject('/Font'),
        NameObject('/Subtype'): NameObject('/Type1'),
        NameObject('/BaseFont'): NameObject('/Helvetica')})})})
    yield


def _pdf(tmp_path, content: bytes, size=(595, 842)):
    """One page with the `content` stream. An indirect `/Contents` is required:
    on an inline stream pdfium hands back an empty text page."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=size[0], height=size[1])
    stream = DecodedStreamObject()
    stream.set_data(content)
    page[NameObject('/Contents')] = writer._add_object(stream)  # the private registry
    page[NameObject('/Resources')] = RES
    path = tmp_path / 'doc.pdf'
    with open(path, 'wb') as fh:
        writer.write(fh)
    return str(path)


def _current(text='WORD', font='Helvetica', size=20.0, baseline=700.0, right=100.0):
    return {"text": text, "font": font, "size_pt": size,
            "_baseline": baseline, "_right": right}
