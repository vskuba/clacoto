"""Tests for `pdf_report` — offline: printing is swapped for a pypdf PDF, we never call chrome."""
import json
import os

import pytest

from clacoto_tools.pdf_ import pdf_report as m
from clacoto_tools.pdf_.pdf_report import _md_html, pdf_report_build, pdf_report_check


def test_build_from_markdown_is_clean(tmp_path):
    _report_md(tmp_path)
    got = pdf_report_build(str(tmp_path), str(tmp_path / 'r.pdf'), landscape=True,
                           print_fn=_printer(lambda w: _page(w), lambda w: _page(w)))
    assert got['ok'] and got['issues'] == []
    assert len(got['pages']) == 2 and os.path.isfile(got['sheet'])
    html = open(got['html'], encoding='utf-8').read()
    assert 'A4 landscape' in html and 'max-height: 132mm' in html
    assert '<th>a</th>' not in html                       # no tables in the body
    assert '<figure><img src="pic.png"' in html


def test_md_table_separator_row_not_rendered():
    html = _md_html('| a | b |\n|---|---|\n| 1 | 2 |')
    assert '<th>a</th>' in html and '<td>1</td>' in html and '<th>---</th>' not in html


def test_orphan_page_flagged(tmp_path):
    _report_md(tmp_path)
    out = str(tmp_path / 'r.pdf')
    got = pdf_report_build(str(tmp_path), out,
                           print_fn=_printer(lambda w: _page(w), lambda w: _page(w, dense=False)))
    bad = [i for i in got['issues'] if i['kind'] == 'empty-page']
    assert bad and bad[0]['page'] == 2 and not got['ok']
    # the same page skipped by an explicit list is not a problem
    assert pdf_report_check(out, skip_pages=(2,)) == []


def test_white_figure_counts_as_content(tmp_path):
    """A live page screenshot is white: no ink, but the picture is content."""
    _report_md(tmp_path)
    got = pdf_report_build(str(tmp_path), str(tmp_path / 'r.pdf'), landscape=True,
                           print_fn=_printer(lambda w: _page_with_image(
                               w, base_dense=False, tone=b'\xff')))
    assert got['ok'] and got['issues'] == []


def test_tall_figure_flagged(tmp_path):
    _report_md(tmp_path)
    got = pdf_report_build(str(tmp_path), str(tmp_path / 'r.pdf'), landscape=True,
                           print_fn=_printer(lambda w: _page_with_image(w, tall=True)))
    kinds = [i['kind'] for i in got['issues']]
    assert 'tall-figure' in kinds and not got['ok']
    # a fitted figure — clean
    ok = pdf_report_build(str(tmp_path), str(tmp_path / 'r2.pdf'), landscape=True,
                          print_fn=_printer(lambda w: _page_with_image(w, tall=False)))
    assert ok['ok']


def test_sections_json_source(tmp_path):
    from PIL import Image
    Image.new('RGB', (600, 300), 'white').save(str(tmp_path / 'pic.png'))
    (tmp_path / 'sections.json').write_text(json.dumps(
        {'title': 'R', 'meta': {'date': '2025-11-27'},
         'sections': [{'title': 'A', 'text': 'one\n\ntwo', 'figure': {'src': 'pic.png', 'caption': 'c'}}]},
        ensure_ascii=False), encoding='utf-8')
    got = pdf_report_build(str(tmp_path), str(tmp_path / 'r.pdf'),
                           print_fn=_printer(lambda w: _page(w)))
    html = open(got['html'], encoding='utf-8').read()
    assert got['ok'] and '<th>date</th>' in html and '<figcaption>c</figcaption>' in html


def test_forbid_catches_secret_in_source(tmp_path):
    _report_md(tmp_path, body='Data.\n\nkey supersecretvalue999\n')
    got = pdf_report_build(str(tmp_path), str(tmp_path / 'r.pdf'),
                           print_fn=_printer(lambda w: _page(w)),
                           forbid=['supersecretvalue999'])
    assert not got['ok'] and got['sweep']['hits']
    hit = got['sweep']['hits'][0]
    assert hit['value'] == 'supersecre'            # outward — only the prefix
    assert 'supersecretvalue999' not in str(got)


def test_html_source_gets_cap_over_author_css(tmp_path):
    (tmp_path / 'report.html').write_text(
        '<html><head><style>img{max-height:172mm}</style></head>'
        '<body><img src="pic.png"></body></html>', encoding='utf-8')
    got = pdf_report_build(str(tmp_path), str(tmp_path / 'r.pdf'), landscape=True,
                           print_fn=_printer(lambda w: _page(w)))
    html = open(got['html'], encoding='utf-8').read()
    assert html.index('max-height:172mm') < html.index('max-height:132mm!important')
    assert ':not([style*="max-height"])' in html  # the ceiling reaches those who stay silent


def test_author_inline_max_height_wins_under_cap(tmp_path):
    """An inline `max-height` below the ceiling stands; above it — min() clamps."""
    (tmp_path / 'report.html').write_text(
        '<html><head><style>img{max-height:172mm}</style></head><body>'
        '<figure><img src="pic.png" style="max-height:60mm">'
        '<img src="pic.png" style="max-height:300mm"></body></html>', encoding='utf-8')
    got = pdf_report_build(str(tmp_path), str(tmp_path / 'r.pdf'), landscape=True,
                           print_fn=_printer(lambda w: _page(w)))
    html = open(got['html'], encoding='utf-8').read()
    assert 'max-height:min(132mm,60mm)' in html      # the author asked less — the less stands
    assert 'max-height:min(132mm,300mm)' in html     # asked more — the ceiling sits on top
    assert '{max-height:132mm!important}' in html    # the general rule covers the silent ones


def test_cover_page_exempted_in_build(tmp_path):
    """A cover without ink is not a build failure: skip_pages (--cover) reaches the checks."""
    _report_md(tmp_path)
    makers = (lambda w: _page(w, dense=False), lambda w: _page(w))
    got = pdf_report_build(str(tmp_path), str(tmp_path / 'r.pdf'), landscape=True, print_fn=_printer(*makers))
    bad = [i for i in got['issues'] if i['kind'] == 'empty-page']
    assert bad and bad[0]['page'] == 1 and not got['ok']
    ok = pdf_report_build(str(tmp_path), str(tmp_path / 'r2.pdf'), landscape=True, skip_pages=(1,),
                          print_fn=_printer(*makers))
    assert ok['ok'] and ok['issues'] == []


def test_cli_cover_and_skip_page_reach_build(monkeypatch):
    seen = {}

    def fake_build(src, out, **kw):
        seen.update(kw)
        return {'pdf': out, 'pages': [], 'sheet': 'sheet.png', 'issues': [], 'sweep': None, 'ok': True}

    monkeypatch.setattr(m, 'pdf_report_build', fake_build)
    with pytest.raises(SystemExit) as stop:
        m._cli(['build', 'src', '--out', 'x.pdf', '--cover', '--skip-page', '3'])
    assert stop.value.code == 0
    assert sorted(seen['skip_pages']) == [1, 3]


def test_cli_figure_max_height_alias(monkeypatch):
    seen = {}

    def fake_build(src, out, **kw):
        seen.update(kw)
        return {'pdf': out, 'pages': [], 'sheet': 'sheet.png', 'issues': [], 'sweep': None, 'ok': True}

    monkeypatch.setattr(m, 'pdf_report_build', fake_build)
    with pytest.raises(SystemExit):
        m._cli(['build', 'src', '--out', 'x.pdf', '--figure-max-height', '120'])
    assert seen['figure_mm'] == 120.0


def test_empty_page_reason_names_the_layout(tmp_path):
    """A failure on emptiness must say what exactly to fix: the tail, the free room, the figure."""
    _report_md(tmp_path)
    out = str(tmp_path / 'r.pdf')
    pdf_report_build(str(tmp_path), out, landscape=True,
                     print_fn=_printer(lambda w: _page(w), lambda w: _page(w, dense=False)))
    bad = [i for i in pdf_report_check(out) if i['kind'] == 'empty-page'][0]
    assert 'tail' in bad['detail'] and 'no figures ahead' in bad['detail']
    assert bad['free_mm'] > 0


def test_empty_page_reason_points_to_the_figure(tmp_path):
    _report_md(tmp_path)
    got = pdf_report_build(
        str(tmp_path), str(tmp_path / 'r.pdf'), landscape=True,
        print_fn=_printer(lambda w: _page(w), lambda w: _page(w, dense=False),
                          lambda w: _page_with_image(w, tall=True, base_dense=False,
                                                     tone=b'\xff', wide=60)))
    bad = [i for i in got['issues'] if i['kind'] == 'empty-page' and i['page'] == 2][0]
    assert 'next figure' in bad['detail'] and 'did not fit' in bad['detail']
    assert bad['figure_mm'] > 130


def test_summary_names_the_file_every_problem_and_the_verdict():
    """The summary says the PDF is built, lists the problems one by one and gives a verdict."""
    from clacoto_tools.pdf_.pdf_report import pdf_report_summary

    bad = {'pdf': 'out/r.pdf', 'pages': ['p1.png', 'p2.png'], 'ok': False,
           'issues': [{'page': 2, 'kind': 'empty', 'detail': 'the picture did not load'}],
           'sweep': {'hits': [{'file': 'r.html', 'value': '4111', 'count': 2}]}}
    text = pdf_report_summary(bad)
    assert 'PDF built: out/r.pdf (2 pages)' in text
    assert 'page 2: empty — the picture did not load' in text
    assert 'r.html' in text and 'problems: 2' in text and text.splitlines()[-1].startswith('FAIL')

    good = {'pdf': 'out/r.pdf', 'pages': ['p1.png'], 'ok': True, 'issues': [], 'sweep': None}
    assert pdf_report_summary(good).splitlines() == ['PDF built: out/r.pdf (1 page)',
                                                     'PASS: the layout check is clean']


def test_missing_image_is_named_by_file(tmp_path):
    """A layout picture without a file — a problem naming the file; with a file or an external link — silence."""
    from clacoto_tools.pdf_.pdf_report import _missing_images

    (tmp_path / 'ok.png').write_bytes(b'png')
    html = tmp_path / 'report.html'
    html.write_text('<img src="ok.png"><img src="gone.png"><img src="https://x.example/a.png">',
                    encoding='utf-8')
    found = _missing_images(str(html))
    assert [issue['kind'] for issue in found] == ['missing-image']
    assert 'gone.png' in found[0]['detail'] and found[0]['page'] == 0


@pytest.fixture(autouse=True, scope='module')
def _pypdf_modules():
    """pypdf (~30 MB RSS) at run time, not at collection: every xdist worker collects every
    file, so a collection-time import lands in all workers at once. With `--dist loadfile`
    only the worker that owns this file pays."""
    global PdfWriter, ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject
    from pypdf import PdfWriter
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject,
                               NameObject, NumberObject)
    yield


# The stream must move into an indirect object: otherwise pypdf writes the stream
# inside the page dictionary — pypdf reads such a thing, pdfium (`pdf_render` raster) does not.


def _stream(writer, data):
    s = DecodedStreamObject()
    s.set_data(data)
    return writer._add_object(s)


def _page(writer, dense=True):
    """A dense page — a gray square over the whole field; a sparse one — a dot in a corner."""
    p = writer.add_blank_page(width=842, height=595)
    box = b'0.5 0.5 0.5 rg 0 0 842 595 re f' if dense else b'0 0 0 rg 10 10 6 6 re f'
    p[NameObject('/Contents')] = _stream(writer, box)
    return p


def _page_with_image(writer, tall=False, base_dense=True, tone=b'\x80', wide=800):
    """A page with an Image XObject: tall — a 500pt (176 mm) figure, above the landscape body;
    wide — the frame width in pt (a narrow figure barely affects the coverage)."""
    p = _page(writer, dense=base_dense)
    img = DecodedStreamObject()
    img.set_data(tone * 64)
    img.update({NameObject('/Type'): NameObject('/XObject'), NameObject('/Subtype'): NameObject('/Image'),
                NameObject('/Width'): NumberObject(8), NameObject('/Height'): NumberObject(8),
                NameObject('/ColorSpace'): NameObject('/DeviceGray'),
                NameObject('/BitsPerComponent'): NumberObject(8)})
    xres = DictionaryObject()
    xres[NameObject('/Im0')] = writer._add_object(img)
    res = DictionaryObject()
    res[NameObject('/XObject')] = xres
    p[NameObject('/Resources')] = res
    h = 500 if tall else 100
    p[NameObject('/Contents')] = ArrayObject([
        _stream(writer, b'0.5 0.5 0.5 rg 0 0 842 595 re f' if base_dense else b'0 0 0 rg 10 10 6 6 re f'),
        _stream(writer, f'q {wide} 0 0 {h} 20 20 cm /Im0 Do Q'.encode())])
    return p


def _printer(*makers):
    def print_fn(html_path, out_pdf):
        w = PdfWriter()
        for make in makers:
            make(w)
        with open(out_pdf, 'wb') as fh:
            w.write(fh)
    return print_fn


def _report_md(tmp_path, body='Run data.\n\n![Deposit](pic.png)\n'):
    from PIL import Image
    Image.new('RGB', (600, 300), 'white').save(str(tmp_path / 'pic.png'))
    md = tmp_path / 'report.md'
    md.write_text(f'# Report 11.27\n\n{body}', encoding='utf-8')
    return md
