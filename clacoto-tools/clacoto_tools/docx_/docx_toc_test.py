"""Tests for `docx_toc` — the TOC is edited on a `zipfile` package; printing is swapped out but one probe."""
import shutil
import tempfile
import zipfile
from pathlib import Path

import pytest

import clacoto_tools.docx_.docx_toc as toc_module
import clacoto_tools.pdf_.pdf_toc as pdf_toc_module
from clacoto_tools.docx_.docx_ import (DOCX_MAIN, DOCX_RELS, DOCX_TYPES, docx_body_blocks, docx_info,
                         docx_load, docx_text, docx_unpack)
from clacoto_tools.docx_.docx_toc import (docx_toc_fill, docx_toc_headings, docx_toc_pages, docx_toc_render,
                            docx_toc_text_width, docx_toc_write)

_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
_CT = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
       'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
       '<Override PartName="/word/document.xml" ContentType="application/vnd.'
       'openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
_RELS = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
         'relationships/officeDocument" Target="word/document.xml"/></Relationships>')
_SECT = ('<w:p><w:pPr><w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" '
         'w:right="850" w:bottom="1134" w:left="1417" w:header="567" w:footer="567" '
         'w:gutter="0"/></w:sectPr></w:pPr></w:p>')
_LINE = lambda text: f'<w:p><w:r><w:t>{text}................. 4</w:t></w:r></w:p>'
_HEAD = lambda text: f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>'
_BODY = ('<w:p><w:r><w:t>ЗМІСТ</w:t></w:r></w:p>' + _LINE('ВСТУП')
         + _LINE('СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ') + _SECT + _HEAD('ВСТУП') + _HEAD('1.1. Пункт')
         + _HEAD('СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ')
         + '<w:tbl><w:tr><w:tc>' + _HEAD('ПІСЛЯМОВА') + '</w:tc></w:tr></w:tbl>' + _SECT)
_TITLES = {'ВСТУП': 5, '1.1. Пункт': 6, 'СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ': 25}


def test_docx_toc_headings_skips_toc_lines_and_table_text(tmp_path):
    got = docx_toc_headings(docx_load(_pkg(tmp_path)), r'^(ВСТУП|СПИСОК ВИКОРИСТАНИХ)\b',
                            r'^[0-9]+\.[0-9]+')
    assert [(e['text'], e['level']) for e in got] == [('ВСТУП', 0), ('1.1. Пункт', 1),
                                                      ('СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ', 0)]


def test_docx_toc_text_width_measures_last_section(tmp_path):
    assert docx_toc_text_width(docx_load(_pkg(tmp_path))) == 11906 - 1417 - 850


def test_docx_toc_write_replaces_lines_and_marks_missing_pages(tmp_path):
    dom = docx_load(_pkg(tmp_path))
    blocks = docx_body_blocks(dom)
    entries = [{'text': 'ВСТУП', 'level': 0, 'page': '5'}, {'text': '1.1. Пункт', 'level': 1,
                                                            'page': None}]
    assert docx_toc_write(dom, entries, 9639, after=blocks[0], remove=(blocks[1], blocks[2])) == 2
    first, second = docx_body_blocks(dom)[1:3]
    assert docx_text(first).endswith('5') and docx_text(second).endswith('?')
    assert 'w:leader="dot"' in first.toxml() and 'w:tab w:val="right"' in first.toxml()
    assert '.gutter' not in first.toxml() and '.....' not in docx_text(first)
    assert docx_body_blocks(dom)[3].tagName == 'w:p'       # the section break under the lines survives


def test_docx_toc_pages_applies_offset_and_reports_shift(monkeypatch):
    monkeypatch.setattr(pdf_toc_module, 'pdf_toc_find_pages',
                        lambda pdf_path, titles, skip_pages=(): {t: _TITLES[t] for t in titles})
    got = docx_toc_pages('fake.pdf', list(_TITLES), 'СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ', 25)
    assert got['pages'] == {'ВСТУП': '5', '1.1. Пункт': '6', 'СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ': '25'}
    assert got['offset'] == 0 and got['shifted'] == []
    back = docx_toc_pages('fake.pdf', ['СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ', 'ВСТУП'])
    assert back['shifted'] == ['ВСТУП']                    # pages go backwards — visible at once
    with pytest.raises(ValueError):
        docx_toc_pages('fake.pdf', ['ВСТУП'], 'no such title', 25)


def test_docx_toc_fill_converges_and_keeps_section_break(tmp_path, monkeypatch):
    calls: list = []
    _fake_print(monkeypatch, _TITLES, calls)
    out = str(tmp_path / 'filled.docx')
    got = docx_toc_fill(_docx(str(tmp_path / 'src.docx')), out, 0,
                        r'^(ВСТУП|СПИСОК ВИКОРИСТАНИХ)\b', r'^[0-9]+\.[0-9]+',
                        rounds=3, workdir=str(tmp_path / 'work'))
    assert got['converged'] and got['rounds'] == 2 and len(calls) == 2
    lines = [docx_text(b) for b in docx_body_blocks(docx_load(docx_unpack(
        out, str(tmp_path / 'check'))))[1:4]]
    assert lines[0].startswith('ВСТУП') and lines[0].endswith('5') and lines[2].endswith('25')
    assert '.....' not in '\n'.join(lines)                 # the old lines are scrubbed
    assert docx_info(out)['section_count'] == 2


def test_docx_toc_fill_refuses_junk_arguments(tmp_path, monkeypatch):
    _fake_print(monkeypatch, _TITLES, [])
    src, out = _docx(str(tmp_path / 'src.docx')), str(tmp_path / 'out.docx')
    with pytest.raises(ValueError):
        docx_toc_fill(src, out, 0, r'^(ВСТУП|СПИСОК)\b', rounds=0)
    with pytest.raises(ValueError):
        docx_toc_fill(src, out, 99, r'^(ВСТУП|СПИСОК)\b')
    with pytest.raises(ValueError):
        docx_toc_fill(src, out, 0, r'^(no such heading)\b')


def test_docx_toc_render_refuses_without_soffice(monkeypatch):
    monkeypatch.setattr(shutil, 'which', lambda name: None)
    with pytest.raises(FileNotFoundError):
        docx_toc_render('anything.docx')


@pytest.mark.skipif(shutil.which('soffice') is None, reason='LibreOffice not installed')
def test_docx_toc_render_prints_pdf(tmp_path):
    pdf = Path(docx_toc_render(_docx(str(tmp_path / 'src.docx')), str(tmp_path / 'out')))
    assert pdf.exists() and pdf.read_bytes()[:4] == b'%PDF' and pdf.stat().st_size > 1000


def _docx(path: str, body: str = _BODY) -> str:
    """A minimal .docx with a table of contents and two sections."""
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(DOCX_TYPES, _CT)
        z.writestr('_rels/.rels', _RELS)
        z.writestr(DOCX_RELS, _RELS)
        z.writestr(DOCX_MAIN, f'<?xml version="1.0" encoding="UTF-8"?>'
                              f'<w:document {_NS}><w:body>{body}</w:body></w:document>')
    return str(path)


def _pkg(tmp_path, body: str = _BODY) -> str:
    """An unpacked package: the `docx_toc_*` edits need the document on disk, not in memory."""
    target = str(Path(tmp_path if isinstance(tmp_path, str) else tempfile.mkdtemp()) )
    return docx_unpack(_docx(str(Path(target) / 'src.docx'), body), str(Path(target) / 'pkg'))


def _fake_print(monkeypatch, plan: dict, calls: list) -> None:
    """Printing and the PDF search are swapped: pages come from the plan, soffice is not called."""
    monkeypatch.setattr(toc_module, 'docx_toc_render', lambda src, out_dir=None: 'fake.pdf')

    def find(pdf_path, titles, skip_pages=()):
        calls.append(list(titles))
        return {t: plan[t] for t in titles if t in plan}

    monkeypatch.setattr(pdf_toc_module, 'pdf_toc_find_pages', find)
