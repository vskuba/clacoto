"""
A .docx page: size with margins and a page number in the header — without Word.

Search: docx page size and margins, page number in the header footer, docx numbering from a section.

Margins and page size live in every section's `w:sectPr`, the page number is a separate
package part (`word/footer1.xml`) the section links to through a relationship. Hence
the two edit sites: the body DOM (sections) and the package (the part, `.rels`,
`[Content_Types].xml`). Forget one of the three and Word silently shows pages without
numbers.

Numbering is asked for differently: "from the second section", "starting at two", "no
number on the first page of the part". All of these are section attributes
(`w:pgNumType w:start`, `w:titlePg`) and the link type (`default`/`first`), not different
mechanisms.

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
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

from clacoto.docx_.docx_ import (DOCX_NS, DOCX_RELS, DOCX_TWIPS_PER_MM, DOCX_TYPES, docx_attr_num,
                         docx_child, docx_children, docx_children_sort, docx_element, docx_load,
                         docx_pack, docx_part, docx_part_put, docx_rels_map, docx_save, docx_unpack)
from clacoto.cli_.cli_argparse import ToolArgumentParser

DOCX_PAGE_SIZES = {'A3': (16838, 23811), 'A4': (11906, 16838), 'A5': (8391, 11906),
                   'Letter': (12240, 15840)}
DOCX_POSITIONS = {'bottom-right': ('footer', 'right'), 'bottom-center': ('footer', 'center'),
                  'top-right': ('header', 'right'), 'top-center': ('header', 'center')}
# The order of w:sectPr children (CT_SectPr): header links go before pgSz, titlePg after pgNumType.
SECTPR_ORDER = ['w:headerReference', 'w:footerReference', 'w:footnotePr', 'w:endnotePr', 'w:type',
                'w:pgSz', 'w:pgMar', 'w:paperSrc', 'w:pgBorders', 'w:lnNumType', 'w:pgNumType',
                'w:cols', 'w:formProt', 'w:vAlign', 'w:noEndnote', 'w:titlePg', 'w:textDirection',
                'w:bidi', 'w:rtlGutter', 'w:docGrid', 'w:printerSettings']
_REL_EMPTY = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>'
_REL_ID_RE = re.compile(r'\bId="rId(\d+)"')


def docx_page_setup(dom, size: str = 'A4', margins_mm=(20, 15, 20, 25)) -> int:
    """Set every section's page size and margins — "make it A4 with margins 20/15/20/25".

    Search: set page size and margins of all sections, make the docx a4 with margins, change page geometry of a document

    Args:
        size: a `DOCX_PAGE_SIZES` key ('A4' by default).
        margins_mm: (top, right, bottom, left) in millimeters.

    Returns:
        The number of sections the margins were set on.

    Raises:
        ValueError: unknown size, not four numbers in the margins, or no sections in the body.

    ⚠ The header distances (`w:header`, `w:footer`) are set to half the top and bottom
    margin: a header crammed deeper than half the margin eats the text's room and the
    document reflows — it was 25 pages, it became 28.
    """
    if size not in DOCX_PAGE_SIZES:
        raise ValueError(f'size {size!r} is not in DOCX_PAGE_SIZES ({", ".join(sorted(DOCX_PAGE_SIZES))})')
    if len(margins_mm) != 4:
        raise ValueError('margins_mm — four numbers: (top, right, bottom, left) in millimeters')
    w, h = DOCX_PAGE_SIZES[size]
    twips = [round(mm * DOCX_TWIPS_PER_MM) for mm in margins_mm]
    sections = dom.getElementsByTagName('w:sectPr')
    if not sections:
        raise ValueError('the document has no section at all — there is no page to edit')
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
    """Put page numbers into the header starting at the wanted section — "numbering from the third page".

    Search: page numbers from a chosen section, numbering from the third page, put page numbers into headers

    Works in the unpacked package `dir`: edits the header part, `.rels`,
    `[Content_Types].xml` and the section links, saves the body itself; zipping up is
    `docx_pack`.

    Args:
        position: a `DOCX_POSITIONS` key — where in the header and along which side.
        from_section: the section number where numbering starts (1 — the whole file).
        start: what number to print on the first page of these sections; None — leave the counter.
        hide_first: do not show the number on the first page of the first numbered section.
        font, size_pt: the typeface and size of the number — usually like the main text.

    Returns:
        {'parts': [parts the edit touched], 'sections': [section numbers],
        'position': position, 'start': start, 'hidden': the stub part name or None}

    ⚠ A repeated call does not breed parts: if the target sections already have a
    `default` link, its target is reused and the part content is rewritten with the PAGE
    field — foreign header text is thereby lost. The `first` link (for `hide_first`) is
    the same.
    ⚠ Sections before `from_section` stay as they were: no numbers appear on them unless
    they link to something themselves — headers inherit from the previous section.
    ⚠ The header distance shrinks to half the margin if it was more: otherwise the number
    climbs into the text and the layout runs off by several pages.
    """
    if position not in DOCX_POSITIONS:
        raise ValueError(f'position {position!r} is not in DOCX_POSITIONS ({", ".join(sorted(DOCX_POSITIONS))})')
    kind, jc = DOCX_POSITIONS[position]
    dom = docx_load(dir)
    sections = dom.getElementsByTagName('w:sectPr')
    if not 1 <= from_section <= len(sections):
        raise ValueError(f'there is no section {from_section}, the document has {len(sections)}')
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
    """Attributes of an element inside a section: the element is created when absent, sorting fixes the order."""
    node = docx_child(sect, tag) or sect.appendChild(docx_element(dom, f'<{tag}/>'))
    for name, value in pairs:
        node.setAttribute(name, str(value))


def _flag(dom, sect, tag: str) -> None:
    """A one-line section flag (`w:titlePg`): set it without breeding a duplicate."""
    if docx_child(sect, tag) is None:
        sect.appendChild(docx_element(dom, f'<{tag}/>'))
        docx_children_sort(sect, SECTPR_ORDER)


def _reference(dir: str, dom, sect, kind: str, type_: str, part: str) -> None:
    """The section's link to a header part: the old one of the same type is removed, the new one goes per schema."""
    tag = f'w:{kind}Reference'
    for old in docx_children(sect, tag):
        if old.getAttribute('w:type') == type_:
            sect.removeChild(old)
    sect.insertBefore(docx_element(dom, f'<{tag} w:type="{type_}" r:id="{_link(dir, kind, part)}"/>'),
                      sect.firstChild)
    docx_children_sort(sect, SECTPR_ORDER)


def _linked_part(dir: str, sect, kind: str, type_: str) -> str | None:
    """The part the section already links to with this type: otherwise a repeated call would breed files."""
    rid = next((r.getAttribute('r:id') for r in docx_children(sect, f'w:{kind}Reference')
                if r.getAttribute('w:type') == type_), None)
    target = docx_rels_map(docx_part(dir, DOCX_RELS)).get(rid)
    return f'word/{target.rsplit("/", 1)[-1]}' if target else None


def _fit_distance(sect, kind: str) -> None:
    """The header distance is no more than half the margin: deeper and the number lands in the text."""
    mar = docx_child(sect, 'w:pgMar')
    if mar is None:
        return
    margin, side = (('w:top', 'w:header') if kind == 'header' else ('w:bottom', 'w:footer'))
    limit = docx_attr_num(mar, margin) // 2
    if limit and docx_attr_num(mar, side) > limit:
        mar.setAttribute(side, str(limit))


def _part_xml(kind: str, jc: str, font: str, size_pt: float, empty: bool = False) -> str:
    """The header part XML: an empty paragraph or a paragraph with a PAGE field, aligned to the side."""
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
    """The first free header part name: word/header3.xml if 1 and 2 are taken."""
    taken = {int(m.group(1)) for p in Path(dir, 'word').glob(f'{kind}*.xml')
             if (m := re.fullmatch(rf'{kind}(\d+)\.xml', p.name))}
    index = next(i for i in range(1, 1000) if i not in taken)
    return f'word/{kind}{index}.xml'


def _link(dir: str, kind: str, part: str) -> str:
    """The package relationship to a header part: an existing one by target is reused, else the next rId."""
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
    """The part override in [Content_Types].xml: without it the package counts as corrupt on open."""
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
    ap = ToolArgumentParser(description='docx_: the .docx page — margins, size, page numbers.')
    sub = ap.add_subparsers(dest='cmd', required=True)
    num = sub.add_parser('number', help='the page number in the header')
    num.add_argument('docx', help='.docx input')
    num.add_argument('--out', required=True, help='where to put the fixed .docx')
    num.add_argument('--position', choices=sorted(DOCX_POSITIONS), default='bottom-right')
    num.add_argument('--from-section', type=int, default=1, help='the section number to start numbering from')
    num.add_argument('--start', type=int, default=None, help='the number on the first page of the sections')
    num.add_argument('--hide-first', action='store_true', help='do not show the number on the first page')
    setup = sub.add_parser('setup', help='page size and margins')
    setup.add_argument('docx', help='.docx input')
    setup.add_argument('--out', required=True, help='where to put the fixed .docx')
    setup.add_argument('--size', choices=sorted(DOCX_PAGE_SIZES), default='A4')
    setup.add_argument('--margins', default='20,15,20,25', help='top,right,bottom,left in mm')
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
