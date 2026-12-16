"""
The paragraph and the runs of a finished .docx: properties in schema order, text across runs.

Search: paragraph and runs of a finished docx, properties in schema order, text spread across runs

Formatting in a Word paragraph lives in two places: `w:pPr` (the paragraph itself) and
`w:rPr` (each run). The order of children in both is fixed by the schema, and an edit
with naive minidom does not know it: a `w:jc` added "anywhere" opens the file with an
error. Hence here every edit ends with rebuilding children per `PPR_ORDER`/`RPR_ORDER`,
not a manual `appendChild`.

The second trap is text sliced into runs: after a spell-check the word "temperature"
can lie in three `w:t`, and a plain string replace over the paragraph does not see it.
`docx_paragraph_replace` collects the paragraph text into one line and returns the edit
into the first run — formatting stays where it was.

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
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

from clacoto.docx_.docx_ import docx_children, docx_children_sort, docx_element

DOCX_DEFAULT_FONT = 'Times New Roman'
# The order of w:pPr children (CT_PPr): an edit that misses it is "file corrupted" in Word.
PPR_ORDER = ['w:pStyle', 'w:keepNext', 'w:keepLines', 'w:pageBreakBefore', 'w:framePr',
             'w:widowControl', 'w:numPr', 'w:suppressLineNumbers', 'w:pBdr', 'w:shd', 'w:tabs',
             'w:suppressAutoHyphens', 'w:kinsoku', 'w:wordWrap', 'w:overflowPunct', 'w:topLinePunct',
             'w:autoSpaceDE', 'w:autoSpaceDN', 'w:bidi', 'w:adjustRightInd', 'w:snapToGrid',
             'w:spacing', 'w:ind', 'w:contextualSpacing', 'w:mirrorIndents', 'w:suppressOverlap',
             'w:jc', 'w:textDirection', 'w:textAlignment', 'w:textboxTightWrap', 'w:outlineLvl',
             'w:divId', 'w:cnfStyle', 'w:rPr', 'w:sectPr', 'w:pPrChange']
# The order of w:rPr children (CT_RPr) — the same trick at the run level.
RPR_ORDER = ['w:rStyle', 'w:rFonts', 'w:b', 'w:bCs', 'w:i', 'w:iCs', 'w:caps', 'w:smallCaps',
             'w:strike', 'w:dstrike', 'w:outline', 'w:shadow', 'w:emboss', 'w:imprint', 'w:noProof',
             'w:snapToGrid', 'w:vanish', 'w:webHidden', 'w:color', 'w:spacing', 'w:w', 'w:kern',
             'w:position', 'w:sz', 'w:szCs', 'w:highlight', 'w:u', 'w:effect', 'w:bdr', 'w:shd',
             'w:fitText', 'w:vertAlign', 'w:rtl', 'w:cs', 'w:em', 'w:lang', 'w:eastAsianLayout',
             'w:specVanish', 'w:oMath', 'w:rPrChange']


def docx_paragraph_set(p, **props) -> list:
    """Set or clear paragraph properties, rebuilding `pPr` in schema order.

    Search: set or clear paragraph properties, rebuild pPr in schema order, alignment and spacing of a paragraph

    The key is the element name without `w:`, the value — an XML string of the node or None (clear):

        docx_paragraph_set(p, spacing='<w:spacing w:line="360" w:lineRule="auto"/>',
                     ind='<w:ind w:firstLine="709"/>', jc='<w:jc w:val="both"/>', numPr=None)

    Args:
        p: the `w:p` element.
        **props: what to set; an unknown key still moves to the end of `pPr`.

    Returns:
        The names of properties that did not set (now one — `pageBreakBefore`).

    ⚠ Properties are placed per `PPR_ORDER`: on a mixed order (`w:jc` before `w:ind`)
    Word opens the document with a corruption message, LibreOffice stays silent —
    it is Word that is checked.
    ⚠ `pageBreakBefore` on the first paragraph after a section break is not set and is
    returned in the refusal list: the section already started a new page, and Word adds
    an empty one LibreOffice does not show.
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
    """Format all runs of a paragraph at once — heading, bold, caps — and lay `rPr` per schema.

    Search: format all runs of a paragraph at once, make runs bold or heading style, rPr of every run in schema order

    Args:
        bold, italic: True — turn on, False — clear, None — leave alone.
        caps: raise the letters of the text itself, not with the `w:caps` tag.

    Returns:
        How many runs got the edit.

    ⚠ `caps` raises the letters in the text, it does not draw them by an attribute:
    Word and LibreOffice render `w:caps` differently, and one line can throw the layout
    by half a page — and page numbers are checked exactly by the render.
    ⚠ Runs are taken with nestings (hyperlink, footnote); the paragraph's own `w:rPr` —
    the end-of-line mark — is left alone.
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
    """Replace text in a paragraph even when it is sliced into runs: formatting holds on the first.

    Search: "fix wording in a finished docx without touching formatting".
    Returns the number of replacements — compare with the expected one; a replacement
    that missed in silence is worse than a crash.

    Args:
        p: the `w:p` element.
        old: what is searched in the glued paragraph text (case matters).
        new: what replaces it; markup is not parsed.

    ⚠ The replacement lands in the run where `old` began and eats the tails of the
    next ones: if the fragment stood on a formatting border, the middle run keeps its
    `rPr` but loses its part of the text.
    ⚠ Spaces are kept: every touched `w:t` gets `xml:space="preserve"`, otherwise Word
    eats the leading and trailing spaces at the next open.
    """
    if not old:
        raise ValueError('empty old — the replacement would loop forever')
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
    """Build a paragraph from scratch in the document dom — insert new text into a foreign paper.

    Search: build a new paragraph in the document, insert new text into a foreign docx, fresh paragraph in dom

    Args:
        text: the content; special chars are escaped, markup is not parsed.
        bold: boldface.
        size_pt: the size in points (14 pt is `w:sz val=28`, half points).
        align: 'left' | 'center' | 'right' | 'both'; None — as in the style.
        font: the typeface into ascii/hAnsi/cs.

    ⚠ The element lives in `dom` but is not inserted into the tree —
    `docx_paragraph_insert_after` or `insertBefore` decides where to put it.
    """
    rpr = (f'<w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}"/>'
           f'{"<w:b/><w:bCs/>" if bold else ""}<w:sz w:val="{round(size_pt * 2)}"/>'
           f'<w:szCs w:val="{round(size_pt * 2)}"/></w:rPr>')
    ppr = f'<w:pPr><w:jc w:val="{align}"/></w:pPr>' if align else ''
    return docx_element(dom, f'<w:p>{ppr}<w:r>{rpr}'
                        f'<w:t xml:space="preserve">{_esc(text)}</w:t></w:r></w:p>')


def docx_paragraph_insert_after(anchor, nodes: list) -> list:
    """Insert blocks right after the anchor, keeping the list order (handy after a heading).

    Search: insert blocks right after the anchor, add paragraphs after a heading, keep list order when inserting blocks
    """
    ref = anchor.nextSibling
    for node in nodes:
        anchor.parentNode.insertBefore(node, ref)
    return nodes


def _para_ppr(p):
    """The paragraph's w:pPr, created as the first child — otherwise the schema will not admit it."""
    found = docx_children(p, 'w:pPr')
    if found:
        return found[0]
    node = p.ownerDocument.createElement('w:pPr')
    p.insertBefore(node, p.firstChild)
    return node


def _run_rpr(run):
    """The run's w:rPr, created as the first child — after it go w:t and the rest of the content."""
    found = docx_children(run, 'w:rPr')
    if found:
        return found[0]
    node = run.ownerDocument.createElement('w:rPr')
    run.insertBefore(node, run.firstChild)
    return node


def _after_section_break(p) -> bool:
    """Whether the paragraph stands right after a section break: the previous paragraph holds w:sectPr."""
    prev = p.previousSibling
    while prev is not None and prev.nodeType != prev.ELEMENT_NODE:
        prev = prev.previousSibling
    return prev is not None and prev.tagName == 'w:p' and bool(prev.getElementsByTagName('w:sectPr'))


def _splice(nodes, start: int, end: int, new: str) -> None:
    """Cut `new` into the splice of text nodes at [start, end): the beginning goes into the first node."""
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
    """Escape &, < and > in the text inserted as the XML string of a fragment."""
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
