"""
Абзац и прогони готового .docx: свойства — в порядке схемы, текст — сквозь прогони.

Оформление в Word-абзаце живёт в двух местах: `w:pPr` (сам абзац) и `w:rPr` (каждый
прогон). Порядок детей в обоих задан схемой, и правка наивным minidom об этом не знает:
добавленный «куда попало» `w:jc` открывает файл отказом. Поэтому здесь любая правка
кончается пересборкой детей по `PPR_ORDER`/`RPR_ORDER`, а не ручным `appendChild`.

Вторая засада — текст, нарезанный на прогони: слово «температура» после spell-check
может лежать в трёх `w:t`, и обычная строковая замена по абзацу его не видит.
`docx_paragraph_replace` собирает текст абзаца в одну строку, а правку возвращает в первый
прогон — оформление остаётся там, где было.

```python
from docx_.docx_ import docx_load, docx_save, docx_text, docx_body_blocks
from docx_.docx_paragraph import docx_paragraph_set, docx_paragraph_runs, docx_paragraph_replace

docx_paragraph_set(p, jc='<w:jc w:val="center"/>', pageBreakBefore=None)
docx_paragraph_runs(p, bold=True, caps=True)
docx_paragraph_replace(p, 'дозволяє', 'дає змогу')
```
"""
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

from docx_.docx_ import docx_children, docx_children_sort, docx_element

DOCX_DEFAULT_FONT = 'Times New Roman'
# Порядок детей w:pPr (CT_PPr): правка, не уложившаяся в него, — «файл повреждён» в Word.
PPR_ORDER = ['w:pStyle', 'w:keepNext', 'w:keepLines', 'w:pageBreakBefore', 'w:framePr',
             'w:widowControl', 'w:numPr', 'w:suppressLineNumbers', 'w:pBdr', 'w:shd', 'w:tabs',
             'w:suppressAutoHyphens', 'w:kinsoku', 'w:wordWrap', 'w:overflowPunct', 'w:topLinePunct',
             'w:autoSpaceDE', 'w:autoSpaceDN', 'w:bidi', 'w:adjustRightInd', 'w:snapToGrid',
             'w:spacing', 'w:ind', 'w:contextualSpacing', 'w:mirrorIndents', 'w:suppressOverlap',
             'w:jc', 'w:textDirection', 'w:textAlignment', 'w:textboxTightWrap', 'w:outlineLvl',
             'w:divId', 'w:cnfStyle', 'w:rPr', 'w:sectPr', 'w:pPrChange']
# Порядок детей w:rPr (CT_RPr) — тот же фокус на уровне прогона.
RPR_ORDER = ['w:rStyle', 'w:rFonts', 'w:b', 'w:bCs', 'w:i', 'w:iCs', 'w:caps', 'w:smallCaps',
             'w:strike', 'w:dstrike', 'w:outline', 'w:shadow', 'w:emboss', 'w:imprint', 'w:noProof',
             'w:snapToGrid', 'w:vanish', 'w:webHidden', 'w:color', 'w:spacing', 'w:w', 'w:kern',
             'w:position', 'w:sz', 'w:szCs', 'w:highlight', 'w:u', 'w:effect', 'w:bdr', 'w:shd',
             'w:fitText', 'w:vertAlign', 'w:rtl', 'w:cs', 'w:em', 'w:lang', 'w:eastAsianLayout',
             'w:specVanish', 'w:oMath', 'w:rPrChange']


def docx_paragraph_set(p, **props) -> list:
    """Поставить или снять свойства абзаца, пересобрав `pPr` по порядку схемы.

    Ключ — имя элемента без `w:`, значение — XML-строка узла либо None (снять):

        docx_paragraph_set(p, spacing='<w:spacing w:line="360" w:lineRule="auto"/>',
                     ind='<w:ind w:firstLine="709"/>', jc='<w:jc w:val="both"/>', numPr=None)

    Args:
        p: элемент `w:p`.
        **props: что поставить; неизвестный ключ всё равно уедет в конец `pPr`.

    Returns:
        Имена свойств, которые не поставились (сейчас одно — `pageBreakBefore`).

    ⚠ Свойства кладутся по `PPR_ORDER`: Word на перепутанном порядке (`w:jc` раньше
    `w:ind`) открывает документ сообщением о повреждении, LibreOffice при этом молчит —
    проверяют именно Word.
    ⚠ `pageBreakBefore` на первом абзаце после разрыва секции не ставится и возвращается
    в списке отказа: секция уже начала новую страницу, и Word добавляет пустую, которой
    LibreOffice не показывает.
    """
    dom = p.ownerDocument
    pr = _para_ppr(p)
    skipped = []
    for key, xml in props.items():
        tag = 'w:' + key
        if tag == 'w:pageBreakBefore' and xml is not None and _after_section_break(p):
            skipped.append(key)
            continue
        for old in docx_children(pr, tag):
            pr.removeChild(old)
        if xml is not None:
            pr.appendChild(docx_element(dom, xml))
    docx_children_sort(pr, PPR_ORDER)
    return skipped


def docx_paragraph_runs(p, bold=None, italic=None, caps=False) -> int:
    """Оформить все прогони абзаца разом — заголовок, полужирный, капслок — и уложить `rPr` по схеме.

    Args:
        bold, italic: True — включить, False — снять, None — не трогать.
        caps: поднять буквы самого текста, а не тегом `w:caps`.

    Returns:
        Сколько прогонов получили правку.

    ⚠ `caps` поднимает буквы в тексте, а не рисует их атрибутом: `w:caps` Word и
    LibreOffice разводят по-разному, и из-за одной строки вёрстка расходится на
    полстраницы — а сверять номера страниц приходится именно по рендеру.
    ⚠ Прогони берутся со вложенностями (гиперссылка, сноска); `w:rPr` самого абзаца —
    знак конца строки — не трогается.
    """
    touched = 0
    for run in p.getElementsByTagName('w:r'):
        pr = _run_rpr(run)
        for tag, on in (('w:b', bold), ('w:bCs', bold), ('w:i', italic), ('w:iCs', italic)):
            if on is None:
                continue
            for old in docx_children(pr, tag):
                pr.removeChild(old)
            if on:
                pr.appendChild(pr.ownerDocument.createElement(tag))
        if caps:
            for t in run.getElementsByTagName('w:t'):
                if t.firstChild:
                    t.firstChild.data = t.firstChild.data.upper()
        docx_children_sort(pr, RPR_ORDER)
        touched += 1
    return touched


def docx_paragraph_replace(p, old: str, new: str) -> int:
    """Заменить текст в абзаце, даже когда он нарезан на прогони: оформление держится на первом.

    Ищут словами: «поправить формулировку в готовом docx не трогая оформление».
    Возвращает число замен — сверяют с ожидаемым, молча промахнувшаяся замена хуже
    падения.

    Args:
        p: элемент `w:p`.
        old: что ищется по склеенному тексту абзаца (регистр важен).
        new: чем заменяется; разметка не разбирается.

    ⚠ Замена ложится в прогон, где начался `old`, и доедает хвосты у следующих: если
    фрагмент стоял на границе форматирований, средний прогон остаётся без своей части
    текста, но со своим `rPr` для остатка.
    ⚠ Пробелы сохраняются: всем затронутым `w:t` подставляется `xml:space="preserve"`,
    иначе Word съест ведущие и хвостовые пробелы при следующем открытии.
    """
    if not old:
        raise ValueError('пустой old — замена зашла бы в бесконечный цикл')
    nodes = [t.firstChild for t in p.getElementsByTagName('w:t') if t.firstChild is not None]
    done, pos = 0, 0
    while nodes:
        full = ''.join(n.data for n in nodes)
        at = full.find(old, pos)
        if at < 0:
            return done
        _splice(nodes, at, at + len(old), new)
        for n in nodes:
            n.parentNode.setAttribute('xml:space', 'preserve')
        pos = at + len(new)
        done += 1


def docx_paragraph_new(dom, text: str, bold: bool = False, size_pt: float = 14,
                  align: str | None = None, font: str = DOCX_DEFAULT_FONT):
    """Собрать абзац с нуля в документ dom — вставить новый текст в чужую работу.

    Args:
        text: содержимое; спецсимволы экранируются, разметка не разбирается.
        bold: полужирный.
        size_pt: кегль в пунктах (14 пт — это `w:sz val=28`, половинами пункта).
        align: 'left' | 'center' | 'right' | 'both'; None — как в стиле.
        font: гарнитура в ascii/hAnsi/cs.

    ⚠ Элемент живёт в `dom`, но в дерево не вставлен — куда ставить, решает
    `docx_paragraph_insert_after` или `insertBefore`.
    """
    rpr = (f'<w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}"/>'
           f'{"<w:b/><w:bCs/>" if bold else ""}<w:sz w:val="{round(size_pt * 2)}"/>'
           f'<w:szCs w:val="{round(size_pt * 2)}"/></w:rPr>')
    ppr = f'<w:pPr><w:jc w:val="{align}"/></w:pPr>' if align else ''
    return docx_element(dom, f'<w:p>{ppr}<w:r>{rpr}'
                        f'<w:t xml:space="preserve">{_esc(text)}</w:t></w:r></w:p>')


def docx_paragraph_insert_after(anchor, nodes: list) -> list:
    """Вставить блоки сразу за якорем, сохранив порядок списка (полезно после заголовка)."""
    ref = anchor.nextSibling
    for node in nodes:
        anchor.parentNode.insertBefore(node, ref)
    return nodes


def _para_ppr(p):
    """w:pPr абзаца, создаётся первым ребёнком — иначе схема его не признаёт."""
    found = docx_children(p, 'w:pPr')
    if found:
        return found[0]
    node = p.ownerDocument.createElement('w:pPr')
    p.insertBefore(node, p.firstChild)
    return node


def _run_rpr(run):
    """w:rPr прогона, создаётся первым ребёнком — после него идут w:t и прочее содержимое."""
    found = docx_children(run, 'w:rPr')
    if found:
        return found[0]
    node = run.ownerDocument.createElement('w:rPr')
    run.insertBefore(node, run.firstChild)
    return node


def _after_section_break(p) -> bool:
    """Стоит абзац сразу за разрывом секции: предыдущий абзац содержит w:sectPr."""
    prev = p.previousSibling
    while prev is not None and prev.nodeType != prev.ELEMENT_NODE:
        prev = prev.previousSibling
    return prev is not None and prev.tagName == 'w:p' and bool(prev.getElementsByTagName('w:sectPr'))


def _splice(nodes, start: int, end: int, new: str) -> None:
    """Врезать `new` в склейку текстовых узлов на месте [start, end): начало — в первый узел."""
    pos, hit = 0, False
    for node in nodes:
        text = node.data
        a, b = pos, pos + len(text)
        if not hit and a <= start < b:
            node.data = text[:start - a] + new + (text[end - a:] if end <= b else '')
            hit = True
        elif hit and a < end:
            node.data = text[min(b, end) - a:]
        pos = b


def _esc(text: str) -> str:
    """Экранировать &, < и > в тексте, который вставляется XML-строкой фрагмента."""
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
