"""
The page's XObjects with their places: where a picture is truly drawn.

Search: where a picture is truly drawn on a pdf page, pdf images with their real rectangles, xobject places after transforms
Documentation: pdf_tooling

Naive stream parsing (a `/Im\\d+ Do` regex) knows nothing of `cm`: a picture
stretched by the `50 0 0 30 100 200 cm` matrix, the regex sees as a 1x1 pt square at
coordinate zero — the sizes and the place lie. Here the stream is walked by
operators honestly: a `q/Q` stack, `cm` pre-multiplied onto the current matrix, and
`/name Do` resolved through the page `Resources` with inheritance honored.

Outward — a rectangle from the top left corner in millimeters (like
`pdf_whiteout` and `pdf_spans_get`) and the matrix itself: a rotation shows in it
more honestly than in the bounding rectangle of a turned picture.
"""
import argparse
import json
import re

PDF_XOBJECT_MM_PER_PT = 25.4 / 72.0

# PDF content tokens: `<<` and `>>` are standalone delimiters (Word prints
# `<</MCID 51 >>BDC` without a space, and a naive `\S+` glues `>>BDC` into one
# word, losing the BDC operator); strings and arrays go as separate pieces, the
# rest — spaceless words; the name `/Im1` does not merge with the next one.
_PDF_XOBJECT_TOKENS = re.compile(
    r"(<<|>>|\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]+>|\[[^\]]*]|\S+)")


def pdf_xobject_get(path: str, page: int = 0) -> list:
    """
    The page's pictures with their actual rectangles.

    Search: page pictures with actual rectangles, images of a pdf page after cm transforms, real position of a picture in a pdf

    Args:
        path: the PDF file.
        page: the page number from zero.

    Returns:
        A list `[{'name','rect_mm': [x,y,w,h],'width_px','height_px',
        'transform': [a,b,c,d,e,f]}]` in draw order; `rect_mm` — from the page's
        top left corner, `width_px`/`height_px` — the source's pixels, `transform`
        — the matrix the picture landed on the page with (the unit square of `/Do`
        is multiplied by it). A turned picture gives a bounding rectangle of four
        corners; the honest view is in the matrix.
    """
    from pypdf import PdfReader  # lazily: the pdf_ core lives without wheels

    reader = PdfReader(path)
    page_obj = reader.pages[page]
    height_pt = float(page_obj.mediabox.height)
    xobjects = _resources_xobjects(page_obj)

    contents = page_obj.get_contents()
    data = contents.get_data() if contents is not None else b""

    results = []
    ctm = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
    stack = []
    operands = []
    for token in _PDF_XOBJECT_TOKENS.findall(data.decode('latin-1', 'replace')):
        if _is_operator(token):
            ctm, stack = _apply(token, operands, ctm, stack, xobjects, results, height_pt)
            operands = []
        else:
            operands.append(token)
    return results


def _resources_xobjects(page_obj) -> dict:
    """The page XObjects keyed without the slash (like the `Do` operand); `Resources` inherits from the parent, references are resolved."""
    resources = page_obj.get("/Resources")
    if resources is None:
        return {}
    raw = resources.get("/XObject")
    if raw is None:
        return {}
    if hasattr(raw, "get_object"):
        raw = raw.get_object()
    return {str(k).lstrip('/'): v.get_object() if hasattr(v, "get_object") else v
            for k, v in raw.items()}


def _is_operator(token: str) -> bool:
    """An operator is a bare word: numbers, names `/x`, strings `(...)` are not."""
    return bool(re.fullmatch(r"[A-Za-z'\"*]+", token))


def _mat_mul(m: list, c: list) -> list:
    """The PDF matrix product: a point as a row vector, `m` applies first."""
    a1, b1, c1, d1, e1, f1 = m
    a2, b2, c2, d2, e2, f2 = c
    return [a1 * a2 + b1 * c2, a1 * b2 + b1 * d2,
            c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
            e1 * a2 + f1 * c2 + e2, e1 * b2 + f1 * d2 + f2]


def _apply(token: str, operands: list, ctm: list, stack: list, xobjects: dict,
           results: list, height_pt: float) -> tuple:
    """One operator over the walk state; returns `(ctm, stack)`."""
    if token == 'q':
        return ctm, stack + [list(ctm)]
    if token == 'Q':
        return (stack[-1] if stack else [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]), stack[:-1]
    if token == 'cm' and len(operands) == 6:
        return _mat_mul([float(v) for v in operands], ctm), stack
    if token == 'Do' and operands:
        image = xobjects.get(operands[0].lstrip('/'))
        if image is not None and str(image.get("/Subtype", "")) == "/Image":
            results.append({
                "name": operands[0].lstrip('/'),
                "rect_mm": _rect_mm(ctm, height_pt),
                "width_px": int(image.get("/Width", 0)),
                "height_px": int(image.get("/Height", 0)),
                "transform": [round(v, 6) for v in ctm],
            })
    return ctm, stack


def _rect_mm(ctm: list, height_pt: float) -> list:
    """The bounding rectangle of the unit square after the CTM, mm from the top."""
    xs, ys = [], []
    for (ux, uy) in ((0, 0), (0, 1), (1, 0), (1, 1)):
        a, b, c, d, e, f = ctm
        xs.append(a * ux + c * uy + e)
        ys.append(b * ux + d * uy + f)
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    return [x0 * PDF_XOBJECT_MM_PER_PT, (height_pt - y1) * PDF_XOBJECT_MM_PER_PT,
            (x1 - x0) * PDF_XOBJECT_MM_PER_PT, (y1 - y0) * PDF_XOBJECT_MM_PER_PT]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='the page XObjects with their places on the sheet.')
    parser.add_argument('command', choices=['list'])
    parser.add_argument('path', help='the PDF file')
    parser.add_argument('--page', type=int, default=0, help='the page from zero')
    ns = parser.parse_args()
    for x in pdf_xobject_get(ns.path, page=ns.page):
        print(json.dumps(x, ensure_ascii=False))
