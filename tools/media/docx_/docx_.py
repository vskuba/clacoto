"""
.docx правится стандартной библиотекой: zip + minidom, без lxml и python-docx.

Word-документ — это zip с XML-частями, поэтому «поправить готовую работу» означает
распаковать пакет, подправить `word/document.xml` и собрать обратно. Так же это делают
руками в Word, только руками выходит медленнее и неповторимо.

Здесь лежит пакет как таковой: безопасная распаковка и сборка, чтение и запись частей,
DOM тела, разбор ссылок и паспорт документа (секции, поля, нумерация). Оформление
абзацев — `docx_paragraph`, страница и номера страниц — `docx_page`, строки содержания по
рендеру — `docx_toc`, таблицы — `docx_table`.

```bash
PYTHONPATH=. python -m docx_.docx_ info работа.docx          # паспорт словами
PYTHONPATH=. python -m docx_.docx_ info работа.docx --json   # он же машинно
```

⚠ Тяжёлых зависимостей в этом файле нет вовсе; PDF из `.docx` печатает LibreOffice
(`docx_toc_render`) — без него тот вызов падает явно, а не молча.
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
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

from tool_.tool_cli import ToolArgumentParser

DOCX_MAIN = 'word/document.xml'
DOCX_RELS = 'word/_rels/document.xml.rels'
DOCX_TYPES = '[Content_Types].xml'
DOCX_TWIPS_PER_MM = 1440 / 25.4         # 56.69: столько twips в одном миллиметре
DOCX_NS = {                             # префиксы, о которых знает docx_element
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
    """Распаковать .docx в каталог, чтобы править XML текстом, — вход любой «чужой» работы.

    Args:
        src: путь к .docx.
        dest_dir: каталог назначения, создаётся при отсутствии.

    Returns:
        dest_dir — чтобы вызов читался одной строкой.

    ⚠ Имена проверяются до записи: абсолютный путь, `..` в любом колене и симлинк внутри
    архива — это zip-slip, распаковщик обязан отказать, а не писать в `/home`.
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
    """Собрать каталог обратно в .docx — пакет, который читают Word, LibreOffice и pandoc.

    Args:
        src_dir: распакованный и уже поправленный пакет.
        out_path: куда писать .docx; каталог обязан существовать.

    Returns:
        out_path.

    ⚠ Записей каталогов не плодится, `[Content_Types].xml` идёт первой строкой архива:
    `ZipFile.write` по обходу каталога добавляет и то, и другое, и часть читалок на таком
    пакете спотыкается. Правка внутри файлов при этом не сжимается потерями — deflate.
    """
    names = sorted(_relative_files(src_dir), key=lambda n: (n != DOCX_TYPES, n))
    with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED) as z:
        for name in names:
            z.write(os.path.join(src_dir, name), name)
    return out_path


def docx_load(dir: str):
    """Прочитать тело документа (`word/document.xml`) DOM-ом minidom — точка входа любой правки."""
    return minidom.parse(os.path.join(dir, DOCX_MAIN))


def docx_save(dom, dir: str) -> None:
    """Записать DOM тела обратно в пакет; вызывается один раз в конце правки, не в цикле."""
    with open(os.path.join(dir, DOCX_MAIN), 'wb') as fh:
        fh.write(dom.toxml(encoding='UTF-8'))


def docx_part(dir: str, name: str) -> str:
    """Часть пакета текстом (`word/footer1.xml`, `[Content_Types].xml`); нет файла — пустая строка."""
    path = os.path.join(dir, name)
    return Path(path).read_text(encoding='utf-8') if os.path.exists(path) else ''


def docx_part_put(dir: str, name: str, text: str) -> str:
    """Записать часть пакета (создавая каталог `word/…` при первом колонтитуле); возвращает путь."""
    path = os.path.join(dir, name)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding='utf-8')
    return path


def docx_rels_map(xml: str) -> dict:
    """Ссылки `r:id -> цель` из `.rels`-файла; цель относительна части, а не корня пакета."""
    return {m.group(1): m.group(2)
            for m in re.finditer(r'<Relationship\b[^>]*\bId="([^"]+)"[^>]*\bTarget="([^"]+)"', xml)}


def docx_children(node, tag: str | None = None) -> list:
    """Дочерние элементы узла (текст и комментарии мимо), при желании — только с тегом `tag`.

    Узла нет — пустой список, а не исключение: цепочка `docx_children(docx_child(a, 'w:tblGrid'),
    'w:gridCol')` обязана отвечать «этого нет», разбор чужого пакета на пустом месте не падает.
    """
    if node is None:
        return []
    return [c for c in node.childNodes if c.nodeType == c.ELEMENT_NODE
            and (tag is None or c.tagName == tag)]


def docx_element(dom, xml: str):
    """Собрать элемент из XML-строки и пришить к документу dom — из одного места про все правки.

    ⚠ minidom уносит за собой только объявления имён самого элемента: объявление на
    «обёртке», под которой разбирается фрагмент, при `importNode` теряется. Префиксы,
    каких нет на корне целевого документа (`a:`, `pic:`, `wp:` в типичном
    `document.xml`), доразмечаются на самом элементе — иначе следующий разбор отвечает
    «unbound prefix», и Broken XML находится только в Word.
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
    """Переставить детей узла по порядку схемы `order`; неизвестные уезжают в конец, порядок равных цел."""
    have = docx_children(node)
    rank = {tag: i for i, tag in enumerate(order)}
    for child in have:
        node.removeChild(child)
    for _, child in sorted(enumerate(have), key=lambda pair: (rank.get(pair[1].tagName, len(order)), pair[0])):
        node.appendChild(child)
    return docx_children(node)


def docx_child(node, tag: str):
    """Первый дочерний элемент с тегом `tag` или None — «есть ли в секции w:pgMar».

    Узла нет — отвечает None: цепочка `docx_child(docx_child(a, 'w:pPr'), 'w:jc')` обязана
    отвечать «этого нет», а не падать на разборе чужого пакета.
    """
    found = docx_children(node, tag)
    return found[0] if found else None


def docx_attr_num(node, name: str) -> int:
    """Числовой атрибут элемента нулём, если атрибута нет: minidom на `getAttribute` даёт пустую строку."""
    if node is None:
        return 0
    raw = node.getAttribute(name)
    return int(raw) if raw.lstrip('-').isdigit() else 0


def docx_body_blocks(dom) -> list:
    """Блоки тела по порядку — только w:p и w:tbl верхнего уровня, без вложенных в таблицы."""
    return [c for c in docx_children(dom.getElementsByTagName('w:body')[0])
            if c.tagName in ('w:p', 'w:tbl')]


def docx_text(node) -> str:
    """Что написано в узле словами: текст из w:t и из m:t формул, поля — как их результат."""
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
    """Паспорт .docx: какие секции, поля и размер страницы, есть ли номера страниц, сколько чего.

    Ищут словами: «какие поля у работы», «сколько секций и абзацев», «проставлены ли
    номера страниц». Рендера нет — число напечатанных страниц видно только из
    `docx_toc_render`.

    Returns:
        {'sections': [{'index', 'size_twips', 'size_mm', 'margins_mm', 'header',
        'footer', 'start', 'title_pg'}], 'section_count', 'paragraphs', 'tables',
        'images', 'headers', 'footers', 'page_numbers', 'parts'}

    ⚠ Атрибута `pgMar` нет — в паспорте 0: это унаследованное из стилей значение, а не
    настоящее поле страницы.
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
    """Имя элемента архива, проверенное на zip-slip: без абсолютных путей, `..` и ссылок."""
    name = info.filename.replace('\\', '/')
    if os.path.isabs(name) or re.match(r'^[A-Za-z]:', name) or any(p == '..' for p in name.split('/')):
        raise ValueError(f'вредное имя в архиве: {info.filename!r}')
    if stat.S_ISLNK(info.external_attr >> 16):
        raise ValueError(f'архив хочет завести симлинк: {info.filename!r}')
    return name


def _relative_files(root: str) -> list:
    """Файлы каталога относительными путями, с обратными слешами как в пакете."""
    base = Path(root)
    return [p.relative_to(base).as_posix() for p in base.rglob('*') if p.is_file()]


def _section_info(sect, index: int, rels: dict) -> dict:
    """Описание одной секции для `docx_info`: размер, поля, ссылки колонтитулов, старт нумерации."""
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
    """Колонтитулы секции в одну строку: «default:footer1.xml, first:footer2.xml» или «нет»."""
    return ', '.join(f'{key}:{part}' for key, part in (refs or {}).items()) or 'нет'


def _mm(twips: float) -> float:
    return round(twips / DOCX_TWIPS_PER_MM, 1)


def _references(sect, tag: str, rels: dict) -> dict:
    """Колонтитулы секции: {'default': 'footer1.xml', 'first': …, 'even': …}, пустые — None."""
    out = {}
    for ref in docx_children(sect, tag):
        target = rels.get(ref.getAttribute('r:id'))
        out[ref.getAttribute('w:type')] = target.split('/')[-1] if target else None
    return out


def _has_page_field(xml: str) -> bool:
    """Есть ли в части поле номера страницы: PAGE в коде поля, NUMPAGES не считается."""
    return any(re.search(r'\bPAGE\b', (m.group(1) or m.group(2) or '')) for m in _FIELD_RE.finditer(xml))


if __name__ == '__main__':
    ap = ToolArgumentParser(description='docx_: паспорт .docx без LibreOffice и python-docx.')
    ap.add_argument('command', choices=['info'], help='info — секции, поля, нумерация')
    ap.add_argument('file', help='.docx')
    ap.add_argument('--json', action='store_true', help='машинный вывод')
    ns = ap.parse_args()
    data = docx_info(ns.file)
    if ns.json:
        print(json.dumps(data, ensure_ascii=False, indent=1))
    else:
        print(f'{ns.file}: частей {data["parts"]}, секций {data["section_count"]}, '
              f'абзацев {data["paragraphs"]}, таблиц {data["tables"]}, картинок {data["images"]}')
        for sec in data['sections']:
            size = '×'.join(f'{v:.0f}' for v in sec['size_mm'])
            mar = '/'.join(f'{sec["margins_mm"][k]:.0f}' for k in ('top', 'right', 'bottom', 'left'))
            print(f'  секция {sec["index"]}: {size} мм, поля {mar}, колонтитулы '
                  f'{_refs_text(sec["header"])}/{_refs_text(sec["footer"])}, '
                  f'номер {"с " + str(sec["start"]) if sec["start"] else "наследует"}')
        print('номера страниц:', 'есть' if data['page_numbers'] else 'нет',
              '| колонтитулы:', ', '.join(data['headers'] + data['footers']) or 'нет')
