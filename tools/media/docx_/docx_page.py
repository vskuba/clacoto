"""
Страница .docx: размер с полями и номер страницы в колонтитуле — без Word-a.

Поля и размер страницы живут в `w:sectPr` каждой секции, номер страницы — отдельной
частью пакета (`word/footer1.xml`), на которую секция ссылается отношением. Отсюда и
ддва места правки: DOM тела (секции) и пакет (часть, `.rels`, `[Content_Types].xml`).
Забыть одно из трёх — и Word молча покажет страницы без номеров.

Нумерацию просят по-разному: «со второй секции», «начиная с двойки», «на первой
странице раздела числа нет». Всё это атрибуты секции (`w:pgNumType w:start`,
`w:titlePg`) и тип ссылки (`default`/`first`), а не разные механизмы.

```bash
PYTHONPATH=. python -m docx_.docx_page number работа.docx --out with-num.docx \\
    --position bottom-right --from-section 2 --start 2 --hide-first
PYTHONPATH=. python -m docx_.docx_page setup работа.docx --out a4.docx --size A4 --margins 20,15,20,25
```
"""
import re
import shutil
import sys
import tempfile
import xml.dom.minidom as minidom
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

from docx_.docx_ import (DOCX_NS, DOCX_RELS, DOCX_TWIPS_PER_MM, DOCX_TYPES, docx_attr_num,
                         docx_child, docx_children, docx_children_sort, docx_element, docx_load,
                         docx_pack, docx_part, docx_part_put, docx_rels_map, docx_save, docx_unpack)
from tool_.tool_cli import ToolArgumentParser

DOCX_PAGE_SIZES = {'A3': (16838, 23811), 'A4': (11906, 16838), 'A5': (8391, 11906),
                   'Letter': (12240, 15840)}
DOCX_POSITIONS = {'bottom-right': ('footer', 'right'), 'bottom-center': ('footer', 'center'),
                  'top-right': ('header', 'right'), 'top-center': ('header', 'center')}
# Порядок детей w:sectPr (CT_SectPr): ссылки колонтитулов идут раньше pgSz, titlePg — после pgNumType.
SECTPR_ORDER = ['w:headerReference', 'w:footerReference', 'w:footnotePr', 'w:endnotePr', 'w:type',
                'w:pgSz', 'w:pgMar', 'w:paperSrc', 'w:pgBorders', 'w:lnNumType', 'w:pgNumType',
                'w:cols', 'w:formProt', 'w:vAlign', 'w:noEndnote', 'w:titlePg', 'w:textDirection',
                'w:bidi', 'w:rtlGutter', 'w:docGrid', 'w:printerSettings']
_REL_EMPTY = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>'
_REL_ID_RE = re.compile(r'\bId="rId(\d+)"')


def docx_page_setup(dom, size: str = 'A4', margins_mm=(20, 15, 20, 25)) -> int:
    """Задать всем секциям размер страницы и поля — «сделать А4 с полями 20/15/20/25».

    Args:
        size: ключ `DOCX_PAGE_SIZES` ('A4' по умолчанию).
        margins_mm: (верх, право, низ, лево) в миллиметрах.

    Returns:
        Число секций, которым поставлены поля.

    Raises:
        ValueError: неизвестный размер, не четыре числа в полях или секций в теле нет.

    ⚠ Расстояния до колонтитулов (`w:header`, `w:footer`) ставятся половиной верхнего и
    нижнего поля: колонтитул, втиснутый в поле глубже половины, отъедает место у текста,
    и документ переставляется — было 25 страниц, стало 28.
    """
    if size not in DOCX_PAGE_SIZES:
        raise ValueError(f'размер {size!r} не из DOCX_PAGE_SIZES ({", ".join(sorted(DOCX_PAGE_SIZES))})')
    if len(margins_mm) != 4:
        raise ValueError('margins_mm — четыре числа: (верх, право, низ, лево) в миллиметрах')
    w, h = DOCX_PAGE_SIZES[size]
    twips = [round(mm * DOCX_TWIPS_PER_MM) for mm in margins_mm]
    sections = dom.getElementsByTagName('w:sectPr')
    if not sections:
        raise ValueError('в документе нет ни одной секции — править страницу нечего')
    for sect in sections:
        _attrs(dom, sect, 'w:pgSz', (('w:w', w), ('w:h', h)))
        _attrs(dom, sect, 'w:pgMar', (('w:top', twips[0]), ('w:right', twips[1]),
                                      ('w:bottom', twips[2]), ('w:left', twips[3]),
                                      ('w:header', twips[0] // 2), ('w:footer', twips[2] // 2)))
        docx_children_sort(sect, SECTPR_ORDER)
    return len(sections)


def docx_page_number(dir: str, position: str = 'bottom-right', from_section: int = 1,
                     start: int | None = None, hide_first: bool = False,
                     font: str = 'Times New Roman', size_pt: float = 14) -> dict:
    """Проставить номера страниц в колонтитул с нужной секции — «нумерация с третьей страницы».

    Работает в распакованном пакете `dir`: правит часть колонтитула, `.rels`,
    `[Content_Types].xml` и ссылки секций, тело сохраняет сама; собирать zip — `docx_pack`.

    Args:
        position: ключ `DOCX_POSITIONS` — куда в колонтитуле и по какой стороне.
        from_section: номер секции, с которой нумерация начинается (1 — со всего файла).
        start: какое число напечатать на первой странице этих секций; None — счётчик не трогать.
        hide_first: на первой странице первой нумеруемой секции номер не показывать.
        font, size_pt: гарнитура и кегль номера — обычно как основной текст.

    Returns:
        {'parts': [части, которых коснулась правка], 'sections': [номера секций],
        'position': position, 'start': start, 'hidden': имя части-заглушки или None}

    ⚠ Повторный вызов не множит части: если у целевых секций уже есть ссылка `default`,
    её цель переиспользуется, а содержимое части перезаписывается полем PAGE — чужой
    текст колонтитула тем самым теряется. Ссылку `first` (для `hide_first`) это тоже
    касается.
    ⚠ Секции до `from_section` остаются как были: номера на них не появятся, только если
    они сами ни на что не ссылаются — колонтитул наследуется от предыдущей секции.
    ⚠ Расстояние до колонтитула уменьшается до половины поля, если было больше: иначе
    номер лезет в текст и вёрстка уезжает на несколько страниц.
    """
    if position not in DOCX_POSITIONS:
        raise ValueError(f'позиция {position!r} не из DOCX_POSITIONS ({", ".join(sorted(DOCX_POSITIONS))})')
    kind, jc = DOCX_POSITIONS[position]
    dom = docx_load(dir)
    sections = dom.getElementsByTagName('w:sectPr')
    if not 1 <= from_section <= len(sections):
        raise ValueError(f'секции {from_section} нет, в документе их {len(sections)}')
    targets = sections[from_section - 1:]
    part = _linked_part(dir, targets[0], kind, 'default') or _free_part(dir, kind)
    docx_part_put(dir, part, _part_xml(kind, jc, font, size_pt))
    parts = [part]
    for sect in targets:
        _reference(dir, dom, sect, kind, 'default', part)
        _fit_distance(sect, kind)
    if start is not None:
        _attrs(dom, targets[0], 'w:pgNumType', (('w:start', start),))
    hidden = None
    if hide_first:
        hidden = _linked_part(dir, targets[0], kind, 'first') or _free_part(dir, kind)
        docx_part_put(dir, hidden, _part_xml(kind, jc, font, size_pt, empty=True))
        _reference(dir, dom, targets[0], kind, 'first', hidden)
        _flag(dom, targets[0], 'w:titlePg')
        parts.append(hidden)
    docx_save(dom, dir)
    return {'parts': parts, 'sections': list(range(from_section, len(sections) + 1)),
            'position': position, 'start': start, 'hidden': hidden}


def _attrs(dom, sect, tag: str, pairs: tuple) -> None:
    """Атрибуты элемента внутри секции: элемент создаётся при отсутствии, порядок правит сортировка."""
    node = docx_child(sect, tag) or sect.appendChild(docx_element(dom, f'<{tag}/>'))
    for name, value in pairs:
        node.setAttribute(name, str(value))


def _flag(dom, sect, tag: str) -> None:
    """Однострочный флаг секции (`w:titlePg`): поставить, не плодя дубль."""
    if docx_child(sect, tag) is None:
        sect.appendChild(docx_element(dom, f'<{tag}/>'))
        docx_children_sort(sect, SECTPR_ORDER)


def _reference(dir: str, dom, sect, kind: str, type_: str, part: str) -> None:
    """Ссылка секции на часть колонтитула: старая такого же типа снимается, новая встаёт по схеме."""
    tag = f'w:{kind}Reference'
    for old in docx_children(sect, tag):
        if old.getAttribute('w:type') == type_:
            sect.removeChild(old)
    sect.insertBefore(docx_element(dom, f'<{tag} w:type="{type_}" r:id="{_link(dir, kind, part)}"/>'),
                      sect.firstChild)
    docx_children_sort(sect, SECTPR_ORDER)


def _linked_part(dir: str, sect, kind: str, type_: str) -> str | None:
    """Часть, на которую секция уже ссылается этим типом: иначе повторный вызов плодил бы файлы."""
    rid = next((r.getAttribute('r:id') for r in docx_children(sect, f'w:{kind}Reference')
                if r.getAttribute('w:type') == type_), None)
    target = docx_rels_map(docx_part(dir, DOCX_RELS)).get(rid)
    return f'word/{target.rsplit("/", 1)[-1]}' if target else None


def _fit_distance(sect, kind: str) -> None:
    """Расстояние до колонтитула не больше половины поля: глубже — номер встаёт в текст."""
    mar = docx_child(sect, 'w:pgMar')
    if mar is None:
        return
    margin, side = (('w:top', 'w:header') if kind == 'header' else ('w:bottom', 'w:footer'))
    limit = docx_attr_num(mar, margin) // 2
    if limit and docx_attr_num(mar, side) > limit:
        mar.setAttribute(side, str(limit))


def _part_xml(kind: str, jc: str, font: str, size_pt: float, empty: bool = False) -> str:
    """XML части колонтитула: пустой абзац либо абзац с полем PAGE, выровненный по стороне."""
    root = 'w:hdr' if kind == 'header' else 'w:ftr'
    if empty:
        body = '<w:p/>'
    else:
        rpr = (f'<w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}"/>'
               f'<w:sz w:val="{round(size_pt * 2)}"/><w:szCs w:val="{round(size_pt * 2)}"/></w:rPr>')
        body = ('<w:p><w:pPr><w:jc w:val="%s"/></w:pPr>' % jc
                + f'<w:r>{rpr}<w:fldChar w:fldCharType="begin"/></w:r>'
                + f'<w:r>{rpr}<w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
                + f'<w:r>{rpr}<w:fldChar w:fldCharType="separate"/></w:r>'
                + f'<w:r>{rpr}<w:t>1</w:t></w:r>'
                + f'<w:r>{rpr}<w:fldChar w:fldCharType="end"/></w:r></w:p>')
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<{root} xmlns:w="{DOCX_NS["w"]}">{body}</{root}>')


def _free_part(dir: str, kind: str) -> str:
    """Первое свободное имя части колонтитула: word/header3.xml, если 1 и 2 заняты."""
    taken = {int(m.group(1)) for p in Path(dir, 'word').glob(f'{kind}*.xml')
             if (m := re.fullmatch(rf'{kind}(\d+)\.xml', p.name))}
    index = next(i for i in range(1, 1000) if i not in taken)
    return f'word/{kind}{index}.xml'


def _link(dir: str, kind: str, part: str) -> str:
    """Отношение пакета на часть колонтитула: существующее по цели переиспользуется, иначе rId следующий."""
    xml = docx_part(dir, DOCX_RELS)
    base = part.rsplit('/', 1)[-1]
    rid = next((r for r, target in docx_rels_map(xml).items() if target.rsplit('/', 1)[-1] == base), None)
    if rid is not None:
        return rid
    rid = f'rId{max((int(n) for n in _REL_ID_RE.findall(xml)), default=0) + 1}'
    dom = minidom.parseString(xml or _REL_EMPTY)
    rel = dom.createElement('Relationship')
    rel.setAttribute('Id', rid)
    rel.setAttribute('Type', f'{DOCX_NS["r"]}/{kind}')
    rel.setAttribute('Target', base)
    dom.documentElement.appendChild(rel)
    Path(dir, DOCX_RELS).write_bytes(dom.toxml(encoding='UTF-8'))
    _content_type(dir, kind, part)
    return rid


def _content_type(dir: str, kind: str, part: str) -> None:
    """Override части в [Content_Types].xml: без него пакет считается испорченным на открытии."""
    xml = docx_part(dir, DOCX_TYPES)
    if f'PartName="/{part}"' in xml:
        return
    dom = minidom.parseString(xml)
    node = dom.createElement('Override')
    node.setAttribute('PartName', f'/{part}')
    node.setAttribute('ContentType', 'application/vnd.openxmlformats-officedocument.'
                                     f'wordprocessingml.{kind}+xml')
    dom.documentElement.appendChild(node)
    Path(dir, DOCX_TYPES).write_bytes(dom.toxml(encoding='UTF-8'))


if __name__ == '__main__':
    ap = ToolArgumentParser(description='docx_: страница .docx — поля, размер, номера страниц.')
    sub = ap.add_subparsers(dest='cmd', required=True)
    num = sub.add_parser('number', help='номер страницы в колонтитуле')
    num.add_argument('docx', help='.docx вход')
    num.add_argument('--out', required=True, help='куда положить поправленный .docx')
    num.add_argument('--position', choices=sorted(DOCX_POSITIONS), default='bottom-right')
    num.add_argument('--from-section', type=int, default=1, help='номер секции, с которой нумеровать')
    num.add_argument('--start', type=int, default=None, help='число на первой странице секций')
    num.add_argument('--hide-first', action='store_true', help='на первой странице номер не показывать')
    setup = sub.add_parser('setup', help='размер страницы и поля')
    setup.add_argument('docx', help='.docx вход')
    setup.add_argument('--out', required=True, help='куда положить поправленный .docx')
    setup.add_argument('--size', choices=sorted(DOCX_PAGE_SIZES), default='A4')
    setup.add_argument('--margins', default='20,15,20,25', help='верх,право,низ,лево в мм')
    ns = ap.parse_args()
    work = tempfile.mkdtemp(prefix='docx_page_')
    try:
        docx_unpack(ns.docx, work)
        if ns.cmd == 'number':
            docx_page_number(work, ns.position, ns.from_section, ns.start, ns.hide_first)
        else:
            body = docx_load(work)
            docx_page_setup(body, ns.size, [int(v) for v in ns.margins.split(',')])
            docx_save(body, work)
        print(docx_pack(work, ns.out))
    finally:
        shutil.rmtree(work, ignore_errors=True)
