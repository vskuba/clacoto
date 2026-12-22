"""Tests for `docx_` — the package is built on the fly with `zipfile`, no binary fixtures in the repo."""
import stat
import zipfile

import pytest

from clacoto_tools.docx_.docx_ import (DOCX_MAIN, DOCX_RELS, DOCX_TYPES, docx_attr_num, docx_body_blocks,
                         docx_child, docx_children, docx_children_sort, docx_element, docx_info,
                         docx_load, docx_pack, docx_part, docx_rels_map, docx_save, docx_text,
                         docx_unpack)
from clacoto_tools.docx_.docx_paragraph import PPR_ORDER

_CT = ('<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
       'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
       '<Override PartName="/word/document.xml" ContentType="application/vnd.'
       'openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
_RELS = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
         'relationships/officeDocument" Target="word/document.xml"/></Relationships>')
_EMPTY_RELS = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
               'relationships"/>')
_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
       'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"')
_SECT = ('<w:p><w:pPr><w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
         '<w:pgMar w:top="1134" w:right="850" w:bottom="1134" w:left="1417" w:header="708" '
         'w:footer="708" w:gutter="0"/></w:sectPr></w:pPr></w:p>')


def test_docx_unpack_pack_keeps_part_list(tmp_path):
    src = _docx(str(tmp_path / 'a.docx'), _para('one') + _SECT)
    docx_unpack(src, str(tmp_path / 'pkg'))
    assert zipfile.ZipFile(docx_pack(str(tmp_path / 'pkg'), str(tmp_path / 'b.docx'))).namelist() \
        == zipfile.ZipFile(src).namelist()


def test_docx_pack_puts_content_types_first(tmp_path):
    _dir_of(tmp_path, _para('one') + _SECT)
    names = zipfile.ZipFile(docx_pack(str(tmp_path / 'pkg'), str(tmp_path / 'b.docx'))).namelist()
    assert names[0] == DOCX_TYPES and not any(n.endswith('/') for n in names)


def test_docx_unpack_refuses_zip_slip(tmp_path):
    with zipfile.ZipFile(str(tmp_path / 'evil.docx'), 'w') as z:
        z.writestr('../../outside.xml', 'data')
    with pytest.raises(ValueError):
        docx_unpack(str(tmp_path / 'evil.docx'), str(tmp_path / 'pkg'))


def test_docx_unpack_refuses_symlink_member(tmp_path):
    with zipfile.ZipFile(str(tmp_path / 'link.docx'), 'w') as z:
        info = zipfile.ZipInfo('word/secret.xml')
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(info, '../../../../etc/passwd')
    with pytest.raises(ValueError):
        docx_unpack(str(tmp_path / 'link.docx'), str(tmp_path / 'pkg'))


def test_docx_load_save_roundtrip_keeps_body_text(tmp_path):
    pkg = _dir_of(tmp_path, _para('one') + _SECT)
    dom = docx_load(pkg)
    docx_save(dom, pkg)
    assert docx_text(docx_body_blocks(dom)[0]) == 'one'
    assert docx_text(docx_load(pkg).getElementsByTagName('w:body')[0]).startswith('one')


def test_docx_body_blocks_skips_paragraphs_inside_table(tmp_path):
    body = _para('outside') + '<w:tbl><w:tr><w:tc>' + _para('inside') + '</w:tc></w:tr></w:tbl>'
    blocks = docx_body_blocks(docx_load(_dir_of(tmp_path, body + _SECT)))
    assert [b.tagName for b in blocks] == ['w:p', 'w:tbl', 'w:p']   # the paragraph with sectPr closes


def test_docx_text_reads_math_runs(tmp_path):
    body = ('<w:p><w:r><w:t>before</w:t></w:r><m:oMath><m:r><m:t>=1</m:t></m:r></m:oMath>'
            '<w:r><w:t>after</w:t></w:r></w:p>') + _SECT
    blocks = docx_body_blocks(docx_load(_dir_of(tmp_path, body)))
    assert docx_text(blocks[0]) == 'before=1after'


def test_docx_element_declares_missing_prefixes(tmp_path):
    dom = docx_load(_dir_of(tmp_path, _para('one') + _SECT))
    node = docx_element(dom, '<w:p><w:r><w:drawing><pic:pic/></w:drawing></w:r></w:p>')
    assert 'xmlns:pic' in node.attributes.keys()          # the root package knows nothing of pic
    assert 'xmlns:w' not in node.attributes.keys()        # and w is already declared on the root


def test_docx_children_sort_restores_schema_order(tmp_path):
    dom = docx_load(_dir_of(tmp_path, _para('one') + _SECT))
    ppr = docx_child(docx_body_blocks(dom)[1], 'w:pPr')      # the paragraph with the section break
    ppr.appendChild(docx_element(dom, '<w:jc w:val="center"/>'))
    ppr.insertBefore(docx_element(dom, '<w:spacing w:line="360"/>'), ppr.firstChild)
    assert [c.tagName for c in docx_children(ppr)] == ['w:spacing', 'w:sectPr', 'w:jc']
    docx_children_sort(ppr, PPR_ORDER)         # the schema order from docx_paragraph, not invented
    assert [c.tagName for c in docx_children(ppr)] == ['w:spacing', 'w:jc', 'w:sectPr']


def test_docx_info_reports_sections_and_page_field(tmp_path):
    footer = ('<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
              '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
              '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r></w:p></w:ftr>')
    rels = _EMPTY_RELS.replace('/>', '<Relationship Id="rId9" Type="http://schemas.'
                           'openxmlformats.org/officeDocument/2006/relationships/footer" '
                           'Target="footer1.xml"/></Relationships>')
    body = _para('one') + _SECT.replace('</w:sectPr>', '<w:footerReference w:type="default" '
                                                      'r:id="rId9"/></w:sectPr>')
    info = docx_info(_docx(str(tmp_path / 'a.docx'), body, rels, {'word/footer1.xml': footer}))
    assert info['section_count'] == 1 and info['page_numbers'] is True
    assert info['footers'] == ['footer1.xml']
    assert info['sections'][0]['footer'] == {'default': 'footer1.xml'}
    assert info['sections'][0]['size_twips'] == [11906, 16838]
    assert info['sections'][0]['margins_mm']['left'] == 25.0


def test_docx_rels_map_and_empty_part_helpers(tmp_path):
    assert docx_rels_map(_RELS) == {'rId1': 'word/document.xml'}
    assert docx_part(str(tmp_path), DOCX_RELS) == ''
    assert docx_attr_num(None, 'w:w') == 0 and docx_child(None, 'w:p') is None


def _docx(path: str, body: str, rels: str = _EMPTY_RELS, extra: dict | None = None) -> str:
    """Build a minimal .docx: body, package rels, types — plus whatever is ordered from above."""
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(DOCX_TYPES, _CT)
        z.writestr('_rels/.rels', _RELS)
        z.writestr(DOCX_RELS, rels)
        z.writestr(DOCX_MAIN, f'<?xml version="1.0" encoding="UTF-8"?>'
                              f'<w:document {_NS}><w:body>{body}</w:body></w:document>')
        for name, text in (extra or {}).items():
            z.writestr(name, text)
    return str(path)


def _para(text: str, extra: str = '') -> str:
    """A paragraph with text and anything inside `w:pPr`."""
    return f'<w:p><w:pPr>{extra}</w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>'


def _dir_of(tmp_path, body: str, rels: str = _EMPTY_RELS, extra: dict | None = None) -> str:
    """An unpacked package in tmp_path — what body edits work on."""
    return docx_unpack(_docx(str(tmp_path / 'src.docx'), body, rels, extra), str(tmp_path / 'pkg'))
