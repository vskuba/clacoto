"""Tests for `docx_paragraph` — paragraphs are built from a string into minidom, no binary fixtures."""
from xml.dom import minidom

import pytest

from clacoto.docx_.docx_ import docx_children, docx_text
from clacoto.docx_.docx_paragraph import (docx_paragraph_insert_after, docx_paragraph_new, docx_paragraph_replace,
                             docx_paragraph_runs, docx_paragraph_set)

_W = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')


def test_docx_paragraph_set_puts_props_in_schema_order():
    dom = _dom('<w:p>' + _runs('text') + '</w:p>')
    p = _para(dom)
    assert docx_paragraph_set(p, jc='<w:jc w:val="center"/>',
                         spacing='<w:spacing w:line="360" w:lineRule="auto"/>',
                         ind='<w:ind w:firstLine="709"/>') == []
    tags = [c.tagName for c in docx_children(_para(dom, 0), 'w:pPr')[0].childNodes]
    assert tags == ['w:spacing', 'w:ind', 'w:jc']


def test_docx_paragraph_set_none_removes_property():
    dom = _dom('<w:p><w:pPr><w:numPr/><w:jc w:val="both"/></w:pPr>' + _runs('text') + '</w:p>')
    docx_paragraph_set(_para(dom), numPr=None)
    assert [c.tagName for c in docx_children(_para(dom), 'w:pPr')[0].childNodes] == ['w:jc']


def test_docx_paragraph_set_refuses_page_break_after_section_break():
    body = ('<w:p><w:pPr><w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr></w:pPr></w:p>'
            '<w:p>' + _runs('first after section') + '</w:p>')
    dom = _dom(body)
    assert docx_paragraph_set(_para(dom, 1), pageBreakBefore='<w:pageBreakBefore/>') == \
        ['pageBreakBefore']
    assert docx_paragraph_set(_para(dom, 1), jc='<w:jc w:val="center"/>') == []
    body2 = '<w:p>' + _runs('plain') + '</w:p>'
    assert docx_paragraph_set(_para(_dom(body2)), pageBreakBefore='<w:pageBreakBefore/>') == []


def test_docx_paragraph_runs_bold_keeps_rpr_order():
    dom = _dom('<w:p><w:pPr><w:rPr><w:sz w:val="28"/></w:rPr></w:pPr>'
               '<w:r><w:rPr><w:sz w:val="28"/></w:rPr><w:t>one</w:t></w:r>'
               '<w:r><w:t>two</w:t></w:r></w:p>')
    assert docx_paragraph_runs(_para(dom), bold=True, italic=None) == 2
    runs = _para(dom).getElementsByTagName('w:r')
    assert [c.tagName for c in docx_children(runs[0], 'w:rPr')[0].childNodes] == \
        ['w:b', 'w:bCs', 'w:sz']
    assert docx_children(runs[1], 'w:rPr')[0].getElementsByTagName('w:b')


def test_docx_paragraph_runs_caps_uppercases_text_not_tag():
    dom = _dom('<w:p>' + _runs('intro') + '</w:p>')
    docx_paragraph_runs(_para(dom), caps=True)
    p = _para(dom)
    assert docx_text(p) == 'INTRO'
    assert not p.getElementsByTagName('w:caps')


def test_docx_paragraph_replace_finds_word_split_between_runs():
    dom = _dom('<w:p>' + _runs('The air', ' temperature', ' rose') + '</w:p>')
    p = _para(dom)
    assert docx_paragraph_replace(p, 'The air temperature', 'Warm-up') == 1
    assert docx_text(p) == 'Warm-up rose'
    assert all(t.getAttribute('xml:space') == 'preserve' for t in p.getElementsByTagName('w:t'))


def test_docx_paragraph_replace_allows_new_containing_old():
    dom = _dom('<w:p>' + _runs('cat and cat') + '</w:p>')
    p = _para(dom)
    assert docx_paragraph_replace(p, 'cat', 'kitten') == 2
    assert docx_text(p) == 'kitten and kitten'


def test_docx_paragraph_replace_reports_misses_without_touching_text():
    dom = _dom('<w:p>' + _runs('text') + '</w:p>')
    p = _para(dom)
    assert docx_paragraph_replace(p, 'nothing here', 'with') == 0
    assert docx_text(p) == 'text'
    with pytest.raises(ValueError):
        docx_paragraph_replace(p, '', 'with')


def test_docx_paragraph_new_and_insert_after():
    dom = _dom('<w:p>' + _runs('anchor') + '</w:p>')
    node = docx_paragraph_new(dom, 'Head & table', bold=True, size_pt=14, align='center')
    docx_paragraph_insert_after(_para(dom), [node])
    body = dom.getElementsByTagName('w:body')[0]
    blocks = [c for c in docx_children(body) if c.tagName == 'w:p']
    assert len(blocks) == 2 and docx_text(blocks[1]) == 'Head & table'
    run = blocks[1].getElementsByTagName('w:r')[0]
    assert docx_children(run, 'w:rPr')[0].getElementsByTagName('w:sz')[0].getAttribute('w:val') \
        == '28'
    assert docx_children(blocks[1], 'w:pPr')[0].getElementsByTagName('w:jc')[0] \
        .getAttribute('w:val') == 'center'


def _dom(body: str):
    """A document with the `body` body — enough for the paragraph edits."""
    return minidom.parseString(f'<w:document {_W}><w:body>{body}</w:body></w:document>')


def _para(dom, index: int = 0):
    return dom.getElementsByTagName('w:p')[index]


def _runs(*texts):
    return ''.join(f'<w:r><w:t>{t}</w:t></w:r>' for t in texts)
