"""Tests for `docx_page` — the package on the fly, three sections, headers created by the edit."""
import zipfile

import pytest

from clacoto_tools.docx_.docx_ import (DOCX_MAIN, DOCX_RELS, DOCX_TYPES, DOCX_TWIPS_PER_MM, docx_attr_num,
                         docx_child, docx_children, docx_load, docx_pack, docx_part, docx_unpack)
from clacoto_tools.docx_.docx_page import DOCX_PAGE_SIZES, SECTPR_ORDER, docx_page_number, docx_page_setup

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
_LETTER = '<w:pgSz w:w="12240" w:h="15840"/>'
_MAR = ('<w:pgMar w:top="850" w:right="850" w:bottom="850" w:left="1417" w:header="708" '
        'w:footer="708" w:gutter="0"/>')


def test_docx_page_setup_sets_size_and_halves_header_distance(tmp_path):
    dom = docx_load(_pkg(tmp_path))
    assert docx_page_setup(dom, 'A4', (20, 15, 20, 25)) == 3
    for sect in dom.getElementsByTagName('w:sectPr'):
        assert [docx_attr_num(docx_child(sect, 'w:pgSz'), a) for a in ('w:w', 'w:h')] == \
            list(DOCX_PAGE_SIZES['A4'])
        mar = docx_child(sect, 'w:pgMar')
        assert docx_attr_num(mar, 'w:left') == round(25 * DOCX_TWIPS_PER_MM)
        assert docx_attr_num(mar, 'w:header') == round(20 * DOCX_TWIPS_PER_MM) // 2
        assert docx_attr_num(mar, 'w:footer') == round(20 * DOCX_TWIPS_PER_MM) // 2
        tags = [c.tagName for c in docx_children(sect)]
        assert sorted(tags, key=SECTPR_ORDER.index) == tags      # the schema order, not the edit order


def test_docx_page_setup_refuses_junk_arguments(tmp_path):
    dom = docx_load(_pkg(tmp_path))
    with pytest.raises(ValueError):
        docx_page_setup(dom, 'A2')
    with pytest.raises(ValueError):
        docx_page_setup(dom, 'A4', (20, 15, 20))
    with pytest.raises(ValueError):
        docx_page_setup(docx_load(_pkg(tmp_path, 0)))


def test_docx_page_number_adds_part_rels_and_content_type(tmp_path):
    pkg = _pkg(tmp_path)
    got = docx_page_number(pkg, 'bottom-right', from_section=2, start=2)
    assert got['parts'] == ['word/footer1.xml'] and got['sections'] == [2, 3]
    xml = docx_part(pkg, 'word/footer1.xml')
    assert '<w:jc w:val="right"/>' in xml and 'PAGE' in xml and 'w:hdr' not in xml
    assert 'footer1.xml' in docx_part(pkg, DOCX_RELS)
    assert '/word/footer1.xml' in docx_part(pkg, DOCX_TYPES)
    sects = docx_load(pkg).getElementsByTagName('w:sectPr')
    assert len(sects[0].getElementsByTagName('w:footerReference')) == 0
    assert len(sects[1].getElementsByTagName('w:footerReference')) == 1
    assert docx_attr_num(docx_child(sects[1], 'w:pgNumType'), 'w:start') == 2
    assert docx_child(sects[2], 'w:pgNumType') is None      # one counter for the whole numbering


def test_docx_page_number_second_call_reuses_the_same_part(tmp_path):
    pkg = _pkg(tmp_path)
    first = docx_page_number(pkg, 'bottom-center')
    second = docx_page_number(pkg, 'bottom-center')
    assert first['parts'] == second['parts'] == ['word/footer1.xml']
    rels = docx_part(pkg, DOCX_RELS)
    assert rels.count('footer1.xml') == 1
    assert len(docx_load(pkg).getElementsByTagName('w:footerReference')) == 3


def test_docx_page_number_hide_first_keeps_first_page_blank(tmp_path):
    pkg = _pkg(tmp_path)
    got = docx_page_number(pkg, from_section=2, hide_first=True)
    sects = docx_load(pkg).getElementsByTagName('w:sectPr')
    assert got['hidden'].startswith('word/footer')
    assert docx_child(sects[1], 'w:titlePg') is not None
    assert len(sects[1].getElementsByTagName('w:footerReference')) == 2
    assert 'PAGE' not in docx_part(pkg, got['hidden'])


def test_docx_page_number_pulls_footer_back_from_the_text(tmp_path):
    pkg = _pkg(tmp_path)                                  # footer 708 at a bottom margin of 850
    docx_page_number(pkg, 'bottom-right', from_section=2)
    mar = docx_child(docx_load(pkg).getElementsByTagName('w:sectPr')[1], 'w:pgMar')
    assert docx_attr_num(mar, 'w:footer') == 850 // 2      # no deeper than half the margin
    assert docx_attr_num(mar, 'w:top') == 850              # the top margin is untouched


def test_docx_page_number_refuses_junk_arguments(tmp_path):
    pkg = _pkg(tmp_path)
    with pytest.raises(ValueError):
        docx_page_number(pkg, 'middle-left')
    with pytest.raises(ValueError):
        docx_page_number(pkg, 'bottom-right', from_section=9)
    docx_pack(pkg, str(tmp_path / 'out.docx'))
    assert zipfile.ZipFile(str(tmp_path / 'out.docx')).namelist()[0] == DOCX_TYPES


def _sect(extra: str = '') -> str:
    """A paragraph with a section break — the letter `sectPr` inside `w:pPr`.

    The second and third sections deliberately lack `w:pgSz`: it is inherited, and the
    edit must add it itself, not count on a ready one.
    """
    return f'<w:p><w:pPr><w:sectPr>{_LETTER}{_MAR}{extra}</w:sectPr></w:pPr></w:p>'


def _pkg(tmp_path, sections: int = 3) -> str:
    body = '<w:p><w:r><w:t>one</w:t></w:r></w:p>'
    if sections:
        body += _sect() + _sect('<w:type w:val="continuous"/>') * (sections - 1)
    with zipfile.ZipFile(str(tmp_path / 'src.docx'), 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(DOCX_TYPES, _CT)
        z.writestr('_rels/.rels', _RELS)
        z.writestr(DOCX_RELS, _RELS.replace('rId1', 'rId0'))
        z.writestr(DOCX_MAIN, f'<?xml version="1.0" encoding="UTF-8"?>'
                              f'<w:document {_NS}><w:body>{body}</w:body></w:document>')
    return docx_unpack(str(tmp_path / 'src.docx'), str(tmp_path / 'pkg'))
