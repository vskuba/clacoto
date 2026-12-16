"""
.docx is edited with the standard library: zip + minidom, no lxml, no python-docx.

Search: edit docx without Word, unpack pack the Word package, read write document.xml parts, docx passport sections margins.

A Word document is a zip of XML parts, so "fix a finished paper" means unpacking the
package, touching up `word/document.xml`, and packing it back. Word does the same by
hand, only by hand it is slower and unrepeatable.

What lives here is the package itself: safe unpacking and packing, reading and writing
parts, the body DOM, link parsing and a document passport (sections, margins,
numbering). Paragraph formatting — `docx_paragraph`, page and page numbers —
`docx_page`, table-of-contents lines via render — `docx_toc`, tables — `docx_table`.

```bash
PYTHONPATH=. python -m docx_.docx_ info работа.docx          # passport in words
PYTHONPATH=. python -m docx_.docx_ info работа.docx --json   # the same, machine-wise
```

⚠ This file has no heavy dependencies at all; the PDF from `.docx` is printed by
LibreOffice (`docx_toc_render`) — without it that call fails loudly, not silently.
"""
import json
import os
import re
import stat
import sys
import zipfile
import xml.dom.minidom as minidom
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

from clacoto.cli_.cli_argparse import ToolArgumentParser

DOCX_MAIN = 'word/document.xml'
DOCX_RELS = 'word/_rels/document.xml.rels'
DOCX_TYPES = '[Content_Types].xml'
DOCX_TWIPS_PER_MM = 1440 / 25.4         # 56.69: that many twips in one millimeter
DOCX_NS = {                             # the prefixes docx_element knows about
    'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
    'm': 'http://schemas.openxmlformats.org/officeDocument/2006/math',
    'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
    'wp': 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing',
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    'pic': 'http://schemas.openxmlformats.org/drawingml/2006/picture',
    'v': 'urn:schemas-microsoft-com:vml',
}
_HF_RE = re.compile(r'word/(header|footer)\d+\.xml$')
_FIELD_RE = re.compile(r'<w:instrText[^>]*>([^<]*)</w:instrText>|w:instr="([^"]*)"')


def docx_unpack(src: str, dest_dir: str) -> str:
    """Unpack a .docx into a directory to edit the XML as text — the entry of any "foreign" paper.

    Search: unpack a docx to edit the xml as text, open a word package on disk, unzip the document for surgery

    Args:
        src: a path to the .docx.
        dest_dir: the destination directory, created if absent.

    Returns:
        dest_dir — so the call reads as one line.

    ⚠ Names are checked before writing: an absolute path, `..` in any hop, and a symlink
    inside the archive — this is zip-slip, the unpacker must refuse, not write into `/home`.
    """
    Path(dest_dir).mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(src) as z:
        for info in z.infolist():
            name = _member(info)
            target = os.path.join(dest_dir, name)
            if info.is_dir():
                Path(target).mkdir(parents=True, exist_ok=True)
                continue
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src_fh, open(target, 'wb') as dst_fh:
                dst_fh.write(src_fh.read())
    return dest_dir


def docx_pack(src_dir: str, out_path: str) -> str:
    """Pack the directory back into a .docx — a package Word, LibreOffice and pandoc read.

    Search: pack the directory back into a docx, zip a word package that word reads, save the edited package

    Args:
        src_dir: the unpacked and already fixed package.
        out_path: where to write the .docx; the directory must exist.

    Returns:
        out_path.

    ⚠ No directory entries are bred, `[Content_Types].xml` goes the first line of the
    archive: `ZipFile.write` over a directory walk adds both, and some readers trip on
    such a package. Edits inside files are still lossless-compressed — deflate.
    """
    names = sorted(_relative_files(src_dir), key=lambda n: (n != DOCX_TYPES, n))
    with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED) as z:
        for name in names:
            z.write(os.path.join(src_dir, name), name)
    return out_path


def docx_load(dir: str):
    """Read the document body (`word/document.xml`) as a minidom DOM — the entry of any edit.

    Search: read the document body as a dom, load word document xml, parse the body of a docx
    """
    return minidom.parse(os.path.join(dir, DOCX_MAIN))


def docx_save(dom, dir: str) -> None:
    """Write the body DOM back into the package; called once at the end of an edit, not in a loop.

    Search: write the body dom back into the package, save the docx after editing once, flush document edits to disk
    """
    with open(os.path.join(dir, DOCX_MAIN), 'wb') as fh:
        fh.write(dom.toxml(encoding='UTF-8'))


def docx_part(dir: str, name: str) -> str:
    """A package part as text (`word/footer1.xml`, `[Content_Types].xml`); no file — an empty string.

    Search: a package part as text, read a footer or content types xml, get a docx part by name
    """
    path = os.path.join(dir, name)
    return Path(path).read_text(encoding='utf-8') if os.path.exists(path) else ''


def docx_part_put(dir: str, name: str, text: str) -> str:
    """Write a package part (creating the `word/…` directory at the first header); returns the path.

    Search: write a package part creating directories, put a header or footer xml into the package, save a docx part as text
    """
    path = os.path.join(dir, name)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding='utf-8')
    return path


def docx_rels_map(xml: str) -> dict:
    """Links `r:id -> target` from a `.rels` file; the target is relative to the part, not the package root.

    Search: relationship id to target map, read the rels file targets, where does this r id point
    """
    return {m.group(1): m.group(2)
            for m in re.finditer(r'<Relationship\b[^>]*\bId="([^"]+)"[^>]*\bTarget="([^"]+)"', xml)}


def docx_children(node, tag: str | None = None) -> list:
    """The node's child elements (text and comments pass by), optionally only with the `tag`.

    Search: child elements of a node, direct children skipping text and comments, children of a tag under a node

    No node — an empty list, not an exception: the chain
    `docx_children(docx_child(a, 'w:tblGrid'), 'w:gridCol')` must answer "there is no such
    thing"; parsing a foreign package must not fall over on nothing.
    """
    if node is None:
        return []
    return [c for c in node.childNodes if c.nodeType == c.ELEMENT_NODE
            and (tag is None or c.tagName == tag)]


def docx_element(dom, xml: str):
    """Build an element from an XML string and stitch it onto the document dom — one place for all edits.

    Search: build an element from an xml string, stitch new xml into the document dom, parse a fragment for insertion

    ⚠ minidom carries along only the element's own name declarations: a declaration on the
    "wrapper" under which the fragment is parsed is lost at `importNode`. Prefixes absent
    from the target document's root (`a:`, `pic:`, `wp:` in a typical `document.xml`) are
    declared on the element itself — otherwise the next parse answers "unbound prefix",
    and the Broken XML is found only in Word.
    """
    declared = ' '.join(f'xmlns:{p}="{u}"' for p, u in DOCX_NS.items())
    node = dom.importNode(minidom.parseString(f'<x {declared}>{xml}</x>').documentElement.firstChild, True)
    known = set(dom.documentElement.attributes.keys())
    used = {t.tagName.split(':')[0] for t in node.getElementsByTagName('*') if ':' in t.tagName}
    if ':' in node.tagName:
        used.add(node.tagName.split(':')[0])
    for prefix in sorted(used - {d.split(':')[1] for d in known if d.startswith('xmlns:')}):
        node.setAttribute(f'xmlns:{prefix}', DOCX_NS[prefix])
    return node


def docx_children_sort(node, order: list) -> list:
    """Rearrange the node's children by the `order` schema; unknowns move to the end, the order of equals holds.

    Search: reorder children by schema order, fix the order of elements in a node, unknown children to the end
    """
    have = docx_children(node)
    rank = {tag: i for i, tag in enumerate(order)}
    for child in have:
        node.removeChild(child)
    for _, child in sorted(enumerate(have), key=lambda pair: (rank.get(pair[1].tagName, len(order)), pair[0])):
        node.appendChild(child)
    return docx_children(node)


def docx_child(node, tag: str):
    """The first child element with the `tag` or None — "does the section have w:pgMar".

    Search: first child with the tag, does the node contain this element, find one child element by tag

    No node — answers None: the chain `docx_child(docx_child(a, 'w:pPr'), 'w:jc')` must
    answer "there is no such thing", not fall over parsing a foreign package.
    """
    found = docx_children(node, tag)
    return found[0] if found else None


def docx_attr_num(node, name: str) -> int:
    """The element's numeric attribute as zero when absent: minidom's `getAttribute` gives an empty string.

    Search: numeric attribute with zero default, read an int xml attribute safely, missing number attribute as zero
    """
    if node is None:
        return 0
    raw = node.getAttribute(name)
    return int(raw) if raw.lstrip('-').isdigit() else 0


def docx_body_blocks(dom) -> list:
    """Body blocks in order — top-level w:p and w:tbl only, none nested in tables.

    Search: top-level paragraphs and tables in order, body blocks not nested in tables, walk the document structure
    """
    return [c for c in docx_children(dom.getElementsByTagName('w:body')[0])
            if c.tagName in ('w:p', 'w:tbl')]


def docx_text(node) -> str:
    """What the node says in words: text from w:t and from m:t of formulas, fields as their result.

    Search: what the node says in words, extract text from w t and math and fields, readable text of a docx node
    """
    out = []
    for child in node.childNodes:
        if child.nodeType != child.ELEMENT_NODE:
            continue
        if child.tagName in ('w:t', 'm:t'):
            out.append(child.firstChild.data if child.firstChild else '')
        else:
            out.append(docx_text(child))
    return ''.join(out)


def docx_info(path: str) -> dict:
    """A .docx passport: which sections, margins and page size, whether page numbers exist, how much of what.

    Search: "what margins does the paper have", "how many sections and paragraphs",
    "are page numbers set". There is no render — the count of printed pages shows only from
    `docx_toc_render`.

    Returns:
        {'sections': [{'index', 'size_twips', 'size_mm', 'margins_mm', 'header',
        'footer', 'start', 'title_pg'}], 'section_count', 'paragraphs', 'tables',
        'images', 'headers', 'footers', 'page_numbers', 'parts'}

    ⚠ No `pgMar` attribute — the passport shows 0: that is a value inherited from styles,
    not an actual page margin.
    """
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        dom = minidom.parseString(z.read(DOCX_MAIN))
        rels = docx_rels_map(z.read(DOCX_RELS).decode('utf-8') if DOCX_RELS in names else '')
        parts = {n: z.read(n).decode('utf-8', 'replace') for n in names if _HF_RE.match(n)}
    sections = [_section_info(sect, i, rels) for i, sect in
                enumerate(dom.getElementsByTagName('w:sectPr'), 1)]
    return {'sections': sections, 'section_count': len(sections),
            'paragraphs': len(dom.getElementsByTagName('w:p')),
            'tables': len(dom.getElementsByTagName('w:tbl')),
            'images': len([n for n in names if n.startswith('word/media/')]),
            'headers': sorted(n.split('/')[-1] for n in parts if '/header' in n),
            'footers': sorted(n.split('/')[-1] for n in parts if '/footer' in n),
            'page_numbers': any(_has_page_field(t) for t in parts.values()),
            'parts': len(names)}


def _member(info) -> str:
    """The archive entry name, checked for zip-slip: no absolute paths, `..`, or links."""
    name = info.filename.replace('\\', '/')
    if os.path.isabs(name) or re.match(r'^[A-Za-z]:', name) or any(p == '..' for p in name.split('/')):
        raise ValueError(f'harmful name in the archive: {info.filename!r}')
    if stat.S_ISLNK(info.external_attr >> 16):
        raise ValueError(f'the archive wants to create a symlink: {info.filename!r}')
    return name


def _relative_files(root: str) -> list:
    """The directory's files as relative paths, with backslashes as in the package."""
    base = Path(root)
    return [p.relative_to(base).as_posix() for p in base.rglob('*') if p.is_file()]


def _section_info(sect, index: int, rels: dict) -> dict:
    """One section's description for `docx_info`: size, margins, header references, numbering start."""
    pg, mar = docx_child(sect, 'w:pgSz'), docx_child(sect, 'w:pgMar')
    return {'index': index,
            'size_twips': [docx_attr_num(pg, 'w:w'), docx_attr_num(pg, 'w:h')],
            'size_mm': [_mm(docx_attr_num(pg, 'w:w')), _mm(docx_attr_num(pg, 'w:h'))],
            'margins_mm': {side: _mm(docx_attr_num(mar, 'w:' + side))
                           for side in ('top', 'right', 'bottom', 'left', 'header', 'footer')},
            'header': _references(sect, 'w:headerReference', rels) or None,
            'footer': _references(sect, 'w:footerReference', rels) or None,
            'start': docx_attr_num(docx_child(sect, 'w:pgNumType'), 'w:start') or None,
            'title_pg': bool(docx_child(sect, 'w:titlePg'))}


def _refs_text(refs) -> str:
    """The section's headers as one line: "default:footer1.xml, first:footer2.xml" or "none"."""
    return ', '.join(f'{key}:{part}' for key, part in (refs or {}).items()) or 'none'


def _mm(twips: float) -> float:
    return round(twips / DOCX_TWIPS_PER_MM, 1)


def _references(sect, tag: str, rels: dict) -> dict:
    """The section's headers: {'default': 'footer1.xml', 'first': …, 'even': …}, empty — None."""
    out = {}
    for ref in docx_children(sect, tag):
        target = rels.get(ref.getAttribute('r:id'))
        out[ref.getAttribute('w:type')] = target.split('/')[-1] if target else None
    return out


def _has_page_field(xml: str) -> bool:
    """Whether the part has a page-number field: PAGE in the field code, NUMPAGES does not count."""
    return any(re.search(r'\bPAGE\b', (m.group(1) or m.group(2) or '')) for m in _FIELD_RE.finditer(xml))


if __name__ == '__main__':
    ap = ToolArgumentParser(description='docx_: a .docx passport without LibreOffice and python-docx.')
    ap.add_argument('command', choices=['info'], help='info — sections, margins, numbering')
    ap.add_argument('file', help='.docx')
    ap.add_argument('--json', action='store_true', help='machine output')
    ns = ap.parse_args()
    data = docx_info(ns.file)
    if ns.json:
        print(json.dumps(data, ensure_ascii=False, indent=1))
    else:
        print(f'{ns.file}: {data["parts"]} parts, {data["section_count"]} sections, '
              f'{data["paragraphs"]} paragraphs, {data["tables"]} tables, {data["images"]} images')
        for sec in data['sections']:
            size = '×'.join(f'{v:.0f}' for v in sec['size_mm'])
            mar = '/'.join(f'{sec["margins_mm"][k]:.0f}' for k in ('top', 'right', 'bottom', 'left'))
            print(f'  section {sec["index"]}: {size} mm, margins {mar}, headers '
                  f'{_refs_text(sec["header"])}/{_refs_text(sec["footer"])}, '
                  f'number {"from " + str(sec["start"]) if sec["start"] else "inherited"}')
        print('page numbers:', 'yes' if data['page_numbers'] else 'no',
              '| headers:', ', '.join(data['headers'] + data['footers']) or 'none')
