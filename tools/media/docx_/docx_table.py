"""
Таблица .docx: ширину и центровку правят так, чтобы их видел и Word, и LibreOffice.

Центр таблицы — это `w:jc w:val="center"` внутри `w:tblPr`, но рисовать его начинают
только при известной ширине: пока `w:tblW` стоит `w:type="auto"`, таблица считается
во всю ширину строки, и `w:jc` ничем не выражается — в Word таблица посередине, в
LibreOffice прилипает к левому полю. Проверить это глазами по Word-скриншоту нельзя,
сверка идёт по рендеру LibreOffice.

Отсюда приём один: шириной делать сумму `w:gridCol` (`dxa`), и только тогда ставить
центрирование.
"""
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

from docx_.docx_ import docx_attr_num, docx_child, docx_children, docx_children_sort, docx_element

# Порядок детей w:tblPr (CT_TblPrBase): w:jc идёт сразу за w:tblW, раньше w:tblInd.
TBLPR_ORDER = ['w:tblStyle', 'w:tblpPr', 'w:tblOverlap', 'w:bidiVisual', 'w:tblStyleRowBandSize',
               'w:tblStyleColBandSize', 'w:tblW', 'w:jc', 'w:tblCellSpacing', 'w:tblInd',
               'w:tblBorders', 'w:shd', 'w:tblLayout', 'w:tblCellMar', 'w:tblLook', 'w:tblCaption',
               'w:tblDescription', 'w:tblPrChange']


def docx_table_center(tbl) -> int:
    """Центрировать таблицу так, чтобы центр увидел и LibreOffice: ширина = сумма колонок.

    Ищут словами: «таблица по центру в docx не стоит», «центрирование таблицы игнорируется».

    Args:
        tbl: элемент `w:tbl`.

    Returns:
        Ширина таблицы в twips; 0 — если сетки колонок (`w:tblGrid`) в ней нет.

    ⚠ Без `w:tblW w:type="dxa"` центровка — пустой жест: LibreOffice рисует таблицу во
    всю ширину, Word — по центру, и «проверено в Word» на этом расхождении обнуляется.
    ⚠ Считается только собственная `w:tblGrid`: вложенные таблицы (их `w:gridCol` внутри
    `w:tc`) в сумму не входят.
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
