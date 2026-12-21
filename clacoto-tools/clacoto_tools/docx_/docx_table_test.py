"""Tests for `docx_table` — tables are built from a string into minidom, no binary fixtures."""
from xml.dom import minidom

from clacoto_tools.docx_.docx_ import docx_child, docx_children
from clacoto_tools.docx_.docx_table import docx_table_center

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


_GRID = '<w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="3000"/><w:gridCol w:w="3609"/>' \
        '</w:tblGrid>'


def test_docx_table_center_sets_explicit_width_from_grid():
    tbl = _tbl(_table('<w:tblW w:w="0" w:type="auto"/><w:tblLook w:val="04A0"/>', _GRID))
    assert docx_table_center(tbl) == 9609
    pr = docx_child(tbl, 'w:tblPr')
    assert docx_child(pr, 'w:tblW').getAttribute('w:type') == 'dxa'
    assert docx_child(pr, 'w:tblW').getAttribute('w:w') == '9609'
    assert docx_child(pr, 'w:jc').getAttribute('w:val') == 'center'
    assert [c.tagName for c in docx_children(pr)] == ['w:tblW', 'w:jc', 'w:tblLook']


def test_docx_table_center_without_grid_reports_zero_and_writes_nothing():
    tbl = _tbl(_table('<w:tblW w:w="5000" w:type="pct"/>', ''))
    assert docx_table_center(tbl) == 0
    assert docx_child(docx_child(tbl, 'w:tblPr'), 'w:jc') is None


def test_docx_table_center_creates_tblpr_when_absent():
    tbl = _tbl('<w:tbl><w:tblGrid><w:gridCol w:w="4000"/></w:tblGrid>'
               '<w:tr><w:tc><w:p/></w:tc></w:tr></w:tbl>')
    assert docx_table_center(tbl) == 4000
    assert docx_child(tbl, 'w:tblPr') is tbl.firstChild


def test_docx_table_center_counts_only_own_grid():
    nested = _table('<w:tblW w:w="0" w:type="auto"/>',
                    '<w:tblGrid><w:gridCol w:w="999"/><w:gridCol w:w="999"/></w:tblGrid>')
    tbl = _tbl(_table('<w:tblW w:w="0" w:type="auto"/>', _GRID, nested))
    assert docx_table_center(tbl) == 9609                      # the foreign 1998 is not in the sum


def _table(pr: str, grid: str, inside: str = '') -> str:
    """A table with `w:tblPr`, a column grid and, if ordered, a nested table inside a cell."""
    return (f'<w:tbl><w:tblPr>{pr}</w:tblPr>{grid}<w:tr><w:tc>{inside}</w:tc></w:tr></w:tbl>'
            if inside else f'<w:tbl><w:tblPr>{pr}</w:tblPr>{grid}<w:tr><w:tc><w:p/></w:tc>'
                           f'</w:tr></w:tbl>')


def _tbl(body: str):
    return minidom.parseString(f'<w:document {_W}><w:body>{body}</w:body></w:document>'
                               ).getElementsByTagName('w:tbl')[0]
