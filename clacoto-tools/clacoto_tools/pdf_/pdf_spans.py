"""
PDF text spans: words with coordinates, no between-letter garbage.

Search: pdf text with coordinates, words of a pdf page with positions, extract_text gives spaced out letters
Documentation: pdf_tooling

`pypdf.extract_text` inserts a space between every letter — "СКУБА" is
unsearchable in such output. Here `pypdfium2`'s per-character boxes are glued back
into words: a new span on a font, size or baseline change, on a gap over 0.3 of the
size, and on a real space character — so the space becomes a border, not noise
inside the line.

`pypdfium2` coordinates are native PDF, origin at the bottom left, and the text
object matrix carries both the baseline (`f`) and the scale (`d`): the size from
`get_font_size()` can be pre-scale (35 printing at 17.5), so the live size is the
product. Outward it gives the top left corner — like `pdf_whiteout`, so one does
not convert into the layout later.
"""
import argparse
import json

MM_PER_PT = 25.4 / 72.0

# The gap between glyphs after which a new span starts, in fractions of the size.
# Kerning and letter cracks are smaller; line spacing — larger (the between-word gap
# in Td setting has no space character at all).
PDF_SPANS_GAP_FACTOR = 0.3

# The baseline match tolerance, points: glyphs of one line differ by no more than
# an odd ascender, different lines — by the leading.
PDF_SPANS_BASELINE_TOL = 0.5


def pdf_spans_get(path: str, page: int = 0) -> list:
    """
    The page spans: `[{'text','x_mm','y_mm','size_pt','font'}]`.

    Search: page spans with text and coordinates, words with x and y in millimeters, where does this word sit on the pdf page

    Args:
        path: the PDF file.
        page: the page number from zero.

    Returns:
        A list of word spans in reading order; `x_mm`, `y_mm` — the word's top
        left corner in millimeters, `size_pt` — the size already with the text
        scale accounted for, `font` — the font's base name (a subset's carries
        the `ABCDEF+` prefix).
    """
    import pypdfium2 as pdfium  # lazily: the pdf_ core lives without wheels

    doc = pdfium.PdfDocument(path)
    try:
        pdf_page = doc[page]
        height_pt = pdf_page.get_size()[1]
        textpage = pdf_page.get_textpage()
        spans = []
        current = None
        for i in range(textpage.count_chars()):
            ch = textpage.get_text_range(i, 1)
            if not ch or ch.isspace():
                current = None
                continue
            box = textpage.get_charbox(i, i + 1)      # (left, bottom, right, top)
            obj = textpage.get_textobj(i)
            matrix = obj.get_matrix()
            size = obj.get_font_size() * matrix.d     # pre-scale and in scale
            font = obj.get_font().get_base_name()
            if _starts_span(current, font, size, matrix.f, box):
                current = {"text": "", "x_mm": box[0] * MM_PER_PT,
                           "y_mm": (height_pt - box[3]) * MM_PER_PT,
                           "size_pt": size, "font": font, "_baseline": matrix.f,
                           "_right": box[0]}
                spans.append(current)
            current["text"] += ch
            current["_right"] = box[2]
        for s in spans:
            s.pop("_baseline", None)
            s.pop("_right", None)
        return [s for s in spans if s["text"]]
    finally:
        doc.close()


def _starts_span(current, font: float, size: float, baseline: float, box) -> bool:
    """Whether this character starts a new span (otherwise it appends to the current one)."""
    if current is None:
        return True
    if font != current["font"] or abs(size - current["size_pt"]) > 0.01:
        return True
    if abs(baseline - current["_baseline"]) > PDF_SPANS_BASELINE_TOL:
        return True
    return box[0] - current["_right"] > abs(size) * PDF_SPANS_GAP_FACTOR


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='PDF text spans: words with coordinates.')
    parser.add_argument('command', choices=['get'])
    parser.add_argument('path', help='the PDF file')
    parser.add_argument('--page', type=int, default=0, help='the page from zero')
    ns = parser.parse_args()
    for span in pdf_spans_get(ns.path, page=ns.page):
        print(json.dumps(span, ensure_ascii=False))
