"""
Строки оглавления в .docx по-настоящему напечатанным страницам: правка → PDF → числа → правка.

Номер страницы в `.docx` не записан ни где: его считает тот, кто печатает. Поэтому
«проставить реальные страницы в оглавление» — это цикл: напечатать документ LibreOffice-ом,
в текстовом слое PDF найти каждый заголовок, вписать найденное в строки оглавления,
перепечатать и сверить. Два прохода обычно хватает; больше — если правка сдвинула вёрстку.

Поиск страницы по заголовку общий с `pdf_.pdf_toc.pdf_toc_find_pages`: та же страница
оглавления, где собраны все заголовки разом, исключается, и берётся первая встреча.

```bash
PYTHONPATH=. python -m docx_.docx_toc fill работа.docx --out filled.docx \\
    --toc-after 3 --headings '^(РОЗДІЛ [0-9]+|[0-9]+(\\.[0-9]+)*\\s)' --subs '^[0-9]+\\.[0-9]+' \\
    --first-title 'СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ' --first-number 25
```
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

from docx_.docx_ import (docx_attr_num, docx_body_blocks, docx_child, docx_element, docx_load,
                         docx_pack, docx_save, docx_text, docx_unpack)
from docx_.docx_paragraph import docx_paragraph_insert_after
from tool_.tool_cli import ToolArgumentParser

DOCX_TOC_ROUNDS = 2          # проходов «печать → сверка»; третий — страховка
DOCX_TOC_SIZE_PT = 14        # кегль строк оглавления — как основной текст работы
DOCX_TOC_LINE = 360          # полуторный интервал (240 — одиночный)
DOCX_TOC_SUB_INDENT = 284    # отступ строки подзаголовка, twips
DOCX_SOFFICE_TIMEOUT = 600   # секунд на печать документа; висящий soffice жрёт цикл
_DENSE = re.compile(r'\s+')
_END_DIGIT = re.compile(r'\d\s*$')
_TAIL = re.compile(r'[.…·]{2}\s*\d*\s*$')


def docx_toc_render(docx_path: str, out_dir: str | None = None) -> str:
    """Напечатать .docx в PDF LibreOffice-ом — иначе настоящих номеров страниц не увидеть.

    Args:
        docx_path: что печатать.
        out_dir: куда положить PDF; по умолчанию временный каталог.

    Returns:
        Путь к получившемуся PDF.

    Raises:
        FileNotFoundError: `soffice`/`libreoffice` в PATH нет — молча возвращать пустоту нельзя.
        RuntimeError: процесс завершился успешно, а PDF не появился.

    ⚠ Word и LibreOffice считают страницы по-разному: цифры из этого PDF — правда для
    LibreOffice, и Word может показать на одну страницу больше. Ответ на вопрос «сколько
    страниц» принимает тот, чьим Word печатается финальная версия.
    """
    soffice = shutil.which('soffice') or shutil.which('libreoffice')
    if soffice is None:
        raise FileNotFoundError('LibreOffice не найден в PATH (soffice) — печатать .docx нечем')
    out = out_dir or tempfile.mkdtemp(prefix='docx_toc_')
    Path(out).mkdir(parents=True, exist_ok=True)
    subprocess.run([soffice, '--headless', '--convert-to', 'pdf', '--outdir', out, docx_path],
                   check=True, capture_output=True, timeout=DOCX_SOFFICE_TIMEOUT)
    pdf = Path(out, Path(docx_path).stem + '.pdf')
    if not pdf.exists():
        raise RuntimeError(f'{Path(soffice).name} завершился без ошибки, а {pdf.name} не появился')
    return str(pdf)


def docx_toc_pages(pdf_path: str, titles: list, first_numbered_title: str | None = None,
                   first_number: int = 1) -> dict:
    """По какой напечатанной странице стоит каждый заголовок, с поправкой на счётчик страниц.

    Args:
        pdf_path: PDF, напечатанный `docx_toc_render`-ом.
        titles: заголовки в порядке документа; ищутся по тексту страницы без пробелов.
        first_numbered_title: заголовок, на котором обязан стоять `first_number`, — например
            «СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ» с 25-й: нумерация в работе началась не с первой страницы.
        first_number: какое число должно достаться этой странице.

    Returns:
        {'pages': {заголовок: '25' или None}, 'offset': смещение, 'shifted': [заголовки,
        чьи страницы идут не по порядку]}

    ⚠ Без `first_numbered_title` смещение считается нулём: страница PDF — это не номер на
    бумаге, и в работе с титульным листом все разъедутся на единицу.
    """
    from pdf_.pdf_toc import pdf_toc_find_pages

    hits = pdf_toc_find_pages(pdf_path, titles)
    offset = 0
    if first_numbered_title is not None:
        raw = hits.get(first_numbered_title)
        if raw is None:
            raise ValueError(f'заголовок {first_numbered_title!r} в PDF не нашёлся — '
                             f'смещение номера страницы определить нечем')
        offset = first_number - raw
    shifted = [t for i, t in enumerate(titles) if i and hits[t] and hits[titles[i - 1]]
               and hits[t] < hits[titles[i - 1]]]
    return {'pages': {t: (str(p + offset) if p else None) for t, p in hits.items()},
            'offset': offset, 'shifted': shifted}


def docx_toc_headings(dom, heading_re: str, sub_re: str | None = None) -> list:
    """Что должно попасть в оглавление: заголовки тела по regular expression, в порядке документа.

    Args:
        heading_re: большой заголовок (уровень 0) — ищется по тексту абзаца целиком, без регистра.
        sub_re: подзаголовок (уровень 1); проверяется, если большой не опознан.

    Returns:
        [{'text', 'level', 'index'}] — text сжат до одинарных пробелов, index — номер блока тела.

    ⚠ Строки самого оглавления из списка выбрасываются: «ВСТУП……… 3» начинается с того же
    слова, что заголовок, и без фильтра попалось бы в оглавление дважды. Строкой считается
    абзац, у которого после текста строка точек (номер может быть уже стёрт) либо
    табуляция и число. Одинаковый текст оставляется один раз — берётся последнее вхождение,
    то есть сам заголовок, а не его упоминание в оглавлениеі.
    ⚠ Абзацы внутри таблиц не считаются: их текст — данные, а не структура документа.
    """
    big, sub = re.compile(heading_re, re.I), re.compile(sub_re, re.I) if sub_re else None
    found: dict[str, dict] = {}
    for i, block in enumerate(docx_body_blocks(dom)):
        if block.tagName != 'w:p' or _toc_line(block):
            continue
        text = ' '.join(docx_text(block).split())
        level = 0 if text and big.search(text) else 1 if sub and text and sub.search(text) else None
        if level is not None:
            found.setdefault(text, {}).update({'text': text, 'level': level, 'index': i})
    return list(found.values())


def docx_toc_text_width(dom) -> int:
    """Ширина полосы текста в twips по последней секции — туда ставится правая табуляция строк."""
    sect = dom.getElementsByTagName('w:sectPr')[-1]
    pg, mar = docx_child(sect, 'w:pgSz'), docx_child(sect, 'w:pgMar')
    return docx_attr_num(pg, 'w:w') - docx_attr_num(mar, 'w:left') - docx_attr_num(mar, 'w:right')


def docx_toc_write(dom, entries: list, text_width_twips: int, after, remove: tuple = ()) -> int:
    """Вставить в документ строки оглавления «заголовок …. номер» — с точками до правого поля.

    Args:
        dom: документ, в который идут строки.
        entries: [{'text', 'page', 'level'}] — level 0 жирным, level 1 с отступом.
        text_width_twips: до какого места дотягиваются точки (см. `docx_toc_text_width`).
        after: якорь — элемент, сразу после которого встанут строки (обычно абзац «ЗМІСТ»).
        remove: абзацы, которые надо убрать перед вставкой (старые строки оглавления).

    Returns:
        Сколько абзацев вставлено.

    ⚠ Якорь — обычно абзац «ЗМІСТ»: строки встают сразу за ним, заголовок при этом не
    дублируется; если взять якорем абзац после оглавления, строки уедут в конец чужого раздела.
    ⚠ Номера не нашлись — в строке встанет `?` вместо пустоты: пустое место в оглавлениеах
    читают как «так и задумано», вопросительный знак замечают.
    ⚠ Точки делает правая табуляция с `w:leader="dot"`, а не строка точек в тексте: на
    переносе заголовка такая строка рвётся и съезжает на новую строку.
    """
    for node in remove:
        node.parentNode.removeChild(node)
    lines = [docx_element(dom, _line_xml(entry, text_width_twips)) for entry in entries]
    docx_paragraph_insert_after(after, lines)
    return len(lines)


def docx_toc_fill(docx_path: str, out_path: str, toc_after: int, heading_re: str,
                  sub_re: str | None = None, first_numbered_title: str | None = None,
                  first_number: int = 1, rounds: int = DOCX_TOC_ROUNDS,
                  workdir: str | None = None) -> dict:
    """Заполнить оглавление настоящими номерами страниц: печать, искать, вписывать — пока не сойдётся.

    Args:
        docx_path: работа с пустыми (или устаревшими) строками оглавления.
        out_path: куда положить готовый .docx.
        toc_after: номер блока тела, после которого лежат строки оглавления (0 — первый блок);
            это якорь вставки и граница старых строк.
        heading_re, sub_re: заголовки для `docx_toc_headings`.
        first_numbered_title, first_number: смещение нумерации (см. `docx_toc_pages`).
        rounds: сколько раз напечатать и сверить; 2 хватает заведомо сходящемуся документу.
        workdir: где печатать и распаковывать; по умолчанию временный каталог.

    Returns:
        {'pages', 'offset', 'shifted', 'rounds', 'converged', 'pdf', 'out'}

    ⚠ Строки оглавления при каждой итерации снимаются и ставятся заново — всё, что стоит
    между якорем и первым заголовком и не содержит разрыва секции, будет удалено.
    ⚠ `converged=False` означает, что за `rounds` правка вёрстку не успокоила: цифры
    вписаны последние из найденных, но подтверждение не совпало — увеличьте `rounds`.
    """
    work = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix='docx_toc_'))
    if rounds < 1:  # иначе цикл пустой, сверки нет — на выходе недосмотренный документ
        raise ValueError(f'rounds={rounds}: нужен хотя бы один проход печать→сверка')
    pack = work / 'pkg'
    docx_unpack(docx_path, str(pack))
    dom = docx_load(str(pack))
    blocks = docx_body_blocks(dom)
    if not 0 <= toc_after < len(blocks):
        raise ValueError(f'блока тела {toc_after} нет, в теле их {len(blocks)}')
    anchor = blocks[toc_after]
    titles = docx_toc_headings(dom, heading_re, sub_re)
    if not titles:
        raise ValueError(f'по выражению {heading_re!r} в теле не нашлось ни одного заголовка')
    width, written, last, converged, pdf = docx_toc_text_width(dom), {}, {}, False, ''
    for round_no in range(1, rounds + 1):
        printed = work / f'pass{round_no}.docx'
        docx_pack(str(pack), str(printed))
        pdf = docx_toc_render(str(printed), str(work))
        last = docx_toc_pages(pdf, [t['text'] for t in titles], first_numbered_title, first_number)
        if last['pages'] == written:
            converged = True
            break
        entries = [{**t, 'page': last['pages'][t['text']]} for t in titles]
        docx_toc_write(dom, entries, width, after=anchor, remove=_stale_lines(anchor, titles[0]['text']))
        docx_save(dom, str(pack))
        written = last['pages']
    docx_pack(str(pack), out_path)
    return {**last, 'rounds': round_no, 'converged': converged, 'pdf': pdf, 'out': out_path}


def _line_xml(entry: dict, text_width_twips: int) -> str:
    """XML строки оглавления: текст, правая табуляция с точками, номер страницы в конце."""
    bold = '<w:b/><w:bCs/>' if not entry.get('level') else ''
    indent = '0' if not entry.get('level') else str(DOCX_TOC_SUB_INDENT)
    rpr = (f'<w:rPr>{bold}<w:sz w:val="{round(DOCX_TOC_SIZE_PT * 2)}"/>'
           f'<w:szCs w:val="{round(DOCX_TOC_SIZE_PT * 2)}"/></w:rPr>')
    page = entry.get('page') or '?'
    return (f'<w:p><w:pPr><w:tabs><w:tab w:val="right" w:leader="dot" '
            f'w:pos="{text_width_twips}"/></w:tabs>'
            f'<w:spacing w:before="0" w:after="0" w:line="{DOCX_TOC_LINE}" w:lineRule="auto"/>'
            f'<w:ind w:left="{indent}" w:right="567" w:hanging="0"/><w:jc w:val="left"/></w:pPr>'
            f'<w:r>{rpr}<w:t xml:space="preserve">{_esc(entry["text"])}</w:t></w:r>'
            f'<w:r>{rpr}<w:tab/></w:r><w:r>{rpr}<w:t>{page}</w:t></w:r></w:p>')


def _stale_lines(anchor, first_title: str) -> list:
    """Старые строки оглавления: абзацы от якоря до первого заголовка, разрывы секций не трогает.

    Первый заголовок ищется среди абзацев, не похожих на строку оглавления: «ВСТУП…… 2»
    начинается с того же слова и остановил бы поиск на первой же строке.
    """
    want = _dense(first_title)
    out, node = [], anchor.nextSibling
    while node is not None:
        if node.nodeType == node.ELEMENT_NODE and node.tagName == 'w:p':
            if not _toc_line(node) and _dense(docx_text(node)).startswith(want):
                return out
            if not node.getElementsByTagName('w:sectPr'):
                out.append(node)
        node = node.nextSibling
    return out


def _toc_line(p) -> bool:
    """Строка оглавления: после текста идёт строка точек (с номером или без) либо табуляция и номер."""
    text = docx_text(p)
    if _TAIL.search(text):
        return True
    return bool(p.getElementsByTagName('w:tab')) and bool(_END_DIGIT.search(text))


def _dense(text: str) -> str:
    """Текст без пробелов — тем же смыслом, что поиск в `pdf_toc_find_pages`."""
    return _DENSE.sub('', text)


def _esc(text: str) -> str:
    """Экранировать &, < и > в тексте строки оглавления."""
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


if __name__ == '__main__':
    ap = ToolArgumentParser(description='docx_: оглавление по напечатанным страницам (нужен LibreOffice).')
    sub = ap.add_subparsers(dest='cmd', required=True)
    fill = sub.add_parser('fill', help='проставить в строки оглавления настоящие номера страниц')
    fill.add_argument('docx', help='.docx вход')
    fill.add_argument('--out', required=True, help='куда положить готовый .docx')
    fill.add_argument('--toc-after', type=int, required=True,
                      help='номер блока тела, после которого строки оглавления')
    fill.add_argument('--headings', required=True, help='regular expression большого заголовка')
    fill.add_argument('--subs', default=None, help='regular expression подзаголовка')
    fill.add_argument('--first-title', default=None, help='заголовок со смещением нумерации')
    fill.add_argument('--first-number', type=int, default=1, help='какой номер у --first-title')
    fill.add_argument('--rounds', type=int, default=DOCX_TOC_ROUNDS)
    ns = ap.parse_args()
    result = docx_toc_fill(ns.docx, ns.out, ns.toc_after, ns.headings, ns.subs,
                           ns.first_title, ns.first_number, ns.rounds)
    for title, page in result['pages'].items():
        print(f'{page or "?":>4}  {title}')
    print(f"раундов {result['rounds']}, сошлось: {result['converged']}, "
          f"сдвиг {result['offset']}, pdf: {result['pdf']}")
