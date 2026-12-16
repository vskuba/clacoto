"""
A .docx table: width and centering are set so both Word and LibreOffice see them.

Search: docx table width and centering, table centered in word and libreoffice, why the table center is not drawn

The table center is a `w:jc w:val="center"` inside `w:tblPr`, but it starts being drawn
only at a known width: while `w:tblW` stays `w:type="auto"`, the table counts as the
full row width and `w:jc` shows in nothing — in Word the table sits in the middle, in
LibreOffice it sticks to the left margin. You cannot check this by eye on a Word
screenshot; the check goes by the LibreOffice render.

Hence one trick: make the width the sum of `w:gridCol` (`dxa`), and only then set the
centering.
"""
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

from clacoto.docx_.docx_ import docx_attr_num, docx_child, docx_children, docx_children_sort, docx_element

# The order of w:tblPr children (CT_TblPrBase): w:jc goes right after w:tblW, before w:tblInd.
TBLPR_ORDER = ['w:tblStyle', 'w:tblpPr', 'w:tblOverlap', 'w:bidiVisual', 'w:tblStyleRowBandSize',
               'w:tblStyleColBandSize', 'w:tblW', 'w:jc', 'w:tblCellSpacing', 'w:tblInd',
               'w:tblBorders', 'w:shd', 'w:tblLayout', 'w:tblCellMar', 'w:tblLook', 'w:tblCaption',
               'w:tblDescription', 'w:tblPrChange']


def docx_table_center(tbl) -> int:
    """Center the table so LibreOffice sees the center too: width = the sum of columns.

    Search: "docx table not centered", "table centering ignored".

    Args:
        tbl: the `w:tbl` element.

    Returns:
        The table width in twips; 0 if it has no column grid (`w:tblGrid`).

    ⚠ Without `w:tblW w:type="dxa"` the centering is a futile gesture: LibreOffice draws
    the table full width, Word centers it, and "checked in Word" is voided by this gap.
    ⚠ Only the table's own `w:tblGrid` counts: nested tables (their `w:gridCol` inside
    `w:tc`) are not in the sum.
    """
    dom = tbl.ownerDocument
    grid = docx_child(tbl, 'w:tblGrid')
    width = sum(docx_attr_num(col, 'w:w') for col in docx_children(grid, 'w:gridCol'))
    if not width:
        return 0
    pr = docx_child(tbl, 'w:tblPr')
    if pr is None:
        pr = tbl.insertBefore(docx_element(dom, '<w:tblPr/>'), tbl.firstChild)
    for tag, xml in (('w:tblW', f'<w:tblW w:w="{width}" w:type="dxa"/>'),
                     ('w:jc', '<w:jc w:val="center"/>')):
        for old in docx_children(pr, tag):
            pr.removeChild(old)
        pr.appendChild(docx_element(dom, xml))
    docx_children_sort(pr, TBLPR_ORDER)
    return width
