"""
Fonts: a passport, symbol coverage, master-vs-subset compare, type
size fitting by ink.

Search: font passport symbol coverage, compare fonts is it the same font, subset vs master font diff, fit font size by ink.
Documentation: font_tooling

The module is sharpened for the main question of font forensics — "is it the
same font?". A direct table comparison lies: print engines re-encode CFF into
glyf and change unitsPerEm, so outlines are compared normalized by upem
(`font_compare`), and when the formats differ — by a raster of the same text
along the baseline (`font_text_diff`). The metric side of assembly: the ink
box of a line (`font_text_ink`) and the largest fitting size
(`font_fit_size`). Details and rakes — `font_tooling.md`.
"""
import re
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

SUBSET_RE = re.compile(r"^[A-Z]{6}\+")


def font_info(path: str | bytes) -> dict:
    """
    A font passport: format, unitsPerEm, glyph count, hhea ascents, names,
    the subset sign (the `ABCDEF+` prefix in the PostScript name), the count
    of cmap-covered symbols.

    Search: font passport, font format and metrics, how many glyphs in a font, is it a subset font

    Takes a path, bytes, or a binary stream: a subset extracted from a PDF
    (`pdf_fonts_extract`) arrives as bytes, and nobody is obliged to put it on
    disk for one call. A stream reads to the end — a repeated call needs a new
    stream or bytes.

    The metrics (`ascender`/`descender`) are in upem units: they can be
    compared with each other only after dividing by upem, a re-encoded subset
    has them many times bigger with the same glyph drawing.
    """
    from fontTools.ttLib import TTFont

    t = TTFont(_stream(path))
    name = t["name"]

    def _n(name_id: int) -> str:
        # getDebugName is the only honest way: the name table has no .get,
        # and it is multilingual (checked live on a story).
        return name.getDebugName(name_id) or ""

    postscript = _n(6)
    return {
        "format": _format(t),
        "upem": t["head"].unitsPerEm,
        "num_glyphs": t["maxp"].numGlyphs,
        "ascender": t["hhea"].ascent,
        "descender": t["hhea"].descent,
        "family": _n(1),
        "subfamily": _n(2),
        "postscript": postscript,
        "subset_prefix": bool(SUBSET_RE.match(postscript)),
        "chars": len(t.getBestCmap() or {}),
    }


def font_baseline_top(path: str | bytes, size_pt: float) -> float:
    """
    The offset from the top of a `line-height: 1em` line to the baseline, points.

    Search: baseline offset in points, where the baseline sits in a line, seat html text on a baseline

    Chrome/WebView places text not by the glyph top: the line content
    (ascender − descender) differs from 1em, the difference is split by
    half-leading, and the baseline goes to `asc + (1 − asc + desc)/2` =
    `(1 + asc + desc)/2` em from the line top (descender signed, usually
    negative). This is the only way to seat HTML text by hand into the baseline
    Skia took in the source document: the offset in template pixels is this
    function's answer.

    The USE_TYPO_METRICS flag (bit 0x80 in OS/2.fsSelection) switches the
    engine to sTypoAscender/sTypoDescender: official fonts have hhea ascents
    deliberately inflated, and without the flag the text sits below the actual line.
    """
    from fontTools.ttLib import TTFont

    t = TTFont(_stream(path))
    upem = t["head"].unitsPerEm
    os2 = t.get("OS/2")
    if os2 is not None and (os2.fsSelection & 0x80):
        asc, desc = os2.sTypoAscender, os2.sTypoDescender
    else:
        asc, desc = t["hhea"].ascent, t["hhea"].descent
    return size_pt * (1 + asc / upem + desc / upem) / 2


def font_coverage(path: str | bytes, text: str) -> list[str]:
    """
    Symbols of `text` missing from the cmap table, in order of appearance.

    Search: missing symbols in a font, glyph coverage of a text, does the font cover these characters

    A check for multilingual text: a symbol missing in cmap is not "will draw
    crooked" but a hole/fallback into a foreign font; a subset built for one
    paragraph may hide its holes from the eye.
    """
    from fontTools.ttLib import TTFont

    cmap = TTFont(_stream(path)).getBestCmap() or {}
    missing = []
    for ch in text:
        if ord(ch) not in cmap and ch not in missing:
            missing.append(ch)
    return missing


def font_compare(path_a: str | bytes, path_b: str | bytes) -> dict:
    """
    A compare of two fonts: the glyph set (without `.notdef`) and the match of
    common glyphs' outlines, normalized by each font's unitsPerEm.

    Search: compare two fonts, are these the same font, glyph outline compare

    Normalization is the function's essence: a PDF subset often carries the
    same outlines scaled along with the upem change (512 -> 2048, coordinates
    x4); without dividing by upem the compare would show everything different.

    Formats (`formats`) of different libraries draw curves differently
    (glyf — quadratic, CFF — cubic): with different formats the
    `outlines_differ` field is unreadable, the dispute is settled by
    `font_text_diff` over raster.
    """
    from fontTools.pens.recordingPen import RecordingPen
    from fontTools.ttLib import TTFont

    a, b = TTFont(_stream(path_a)), TTFont(_stream(path_b))
    upem_a, upem_b = a["head"].unitsPerEm, b["head"].unitsPerEm
    names_a = set(a.getGlyphOrder()) - {".notdef"}
    names_b = set(b.getGlyphOrder()) - {".notdef"}
    common = sorted(names_a & names_b)

    differ = []
    for name in common:
        pa, pb = RecordingPen(), RecordingPen()
        a.getGlyphSet()[name].draw(pa)
        b.getGlyphSet()[name].draw(pb)
        if _norm(pa.value, upem_a) != _norm(pb.value, upem_b):
            differ.append(name)

    return {
        "count_a": len(names_a), "count_b": len(names_b),
        "only_a": sorted(names_a - names_b), "only_b": sorted(names_b - names_a),
        "common": len(common), "outlines_differ": differ,
        "upems": [upem_a, upem_b], "formats": [_format(a), _format(b)],
    }


def font_render_text(path: str | bytes, text: str, out_png: str, size: int = 64) -> str:
    """
    A raster of the string `text` by the font `path` (file, bytes or stream): black
    on white, the baseline at 2/3 of the canvas height (`anchor="ls"`).

    Search: render text to png, draw a string with a font, font sample image

    The baseline is no trinket: different fonts have their own ascents, and
    without aligning to it a metrics difference looks like a glyph difference
    over the whole picture.
    """
    import os

    from PIL import Image, ImageDraw, ImageFont

    os.makedirs(os.path.dirname(os.path.abspath(out_png)) or ".", exist_ok=True)
    font = ImageFont.truetype(_stream(path), size)
    canvas = Image.new("L", (max(size * 2, size * len(text) * 2), size * 3), 255)
    ImageDraw.Draw(canvas).text((size // 2, size * 2), text, font=font, fill=0, anchor="ls")
    canvas.convert("RGB").save(out_png)
    return out_png


def font_text_ink(path: str | bytes, text: str, size: int = 64) -> dict:
    """
    The ink box of a line at the given size, relative to the baseline.

    Search: ink box of a line, text bounding box by ink, how wide is the text drawn

    Font metrics (hhea/OS2) describe the em box, not what actually drew:
    capitals are checked against the phone by ink, caption indents too.
    Hence the raster: the line is drawn on a black canvas with a margin
    (oversized glyphs must not be cut by the edge), the bounds of non-empty
    pixels are taken — antialiasing counts as ink, as it counts in a
    screenshot. `font.getbbox` does not fit: it returns the box by the advance
    metric, not the ink (checked on synthetics: 0..advance instead of the
    0.1..0.9 outline).

    y is negative above the baseline (ascent = -y0), x — from the line's left
    edge. An empty string and a string without ink (spaces) — ValueError.
    """
    from PIL import Image, ImageDraw, ImageFont

    if not text:
        raise ValueError('an empty line — there is no ink to measure')
    font = ImageFont.truetype(_stream(path), size)
    ox, oy = size, size * 2          # the line's left edge, the baseline
    canvas = Image.new("L", (size * (len(text) + 2), size * 4), 0)
    ImageDraw.Draw(canvas).text((ox, oy), text, font=font, fill=255, anchor="ls")
    bbox = canvas.getbbox()
    if bbox is None:
        raise ValueError(f'text {text!r} left no ink (spaces only?)')
    x0, y0, x1, y1 = bbox
    return {"x0": x0 - ox, "y0": y0 - oy, "x1": x1 - ox, "y1": y1 - oy,
            "w": x1 - x0, "h": y1 - y0, "ascent": oy - y0, "size": size}


def font_fit_size(path: str | bytes, text: str, target_w: int,
                  min_size: int = 1, max_size: int = 2000) -> int:
    """
    The largest size at which the line's ink does not grow past `target_w` pixels.

    Search: fit font size to a width, largest size that fits, text size by target width

    A headline is fitted to a phone column: the target width is known from the
    `image_scan` window of the original, the size is picked for it. A binary
    search over the ink width (`font_text_ink`) — it is non-decreasing by size;
    raster width, that is with hinting, ±1 px at the edges is the norm.
    """
    def ink_w(size):
        return font_text_ink(path, text, size)["w"]

    if ink_w(min_size) > target_w:
        raise ValueError(f'even size {min_size} leaves {ink_w(min_size)} px — '
                         f'the target {target_w} px is unreachable')
    lo, hi = min_size, max_size
    if ink_w(hi) <= target_w:
        return hi
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if ink_w(mid) <= target_w:
            lo = mid
        else:
            hi = mid
    return lo


def font_text_diff(path_a: str | bytes, path_b: str | bytes, text: str, size: int = 64,
                   out_dir: str | None = None) -> dict:
    """
    The "is it the same drawing?" dispute by raster: the same string drawn
    by both fonts along a shared baseline, and per-pixel statistics.

    Search: raster compare of two fonts, is the drawing the same, per pixel font difference

    Applies when outlines are not directly comparable (different formats, or
    one of the files is a PDF subset). The decision threshold: fractions of a
    percent — rasterizer rounding; percents and more — the shapes diverged.
    `out_dir` — to put `a.png`, `b.png`, `diff.png` for the eye check.
    """
    import os
    import tempfile

    from PIL import Image, ImageChops

    with tempfile.TemporaryDirectory() as d:
        pa = font_render_text(path_a, text, f"{d}/a.png", size=size)
        pb = font_render_text(path_b, text, f"{d}/b.png", size=size)
        ia, ib = Image.open(pa), Image.open(pb)
        if ia.size != ib.size:
            ib = ib.resize(ia.size)
        result = _image_stats(ia, ib)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            heat = ImageChops.difference(ia.convert("RGB"), ib.convert("RGB")).convert("L").convert("RGB")
            for src, name in ((pa, "a.png"), (pb, "b.png")):
                Image.open(src).save(f"{out_dir}/{name}")
            heat.save(f"{out_dir}/diff.png")
            result["images"] = {"a": f"{out_dir}/a.png", "b": f"{out_dir}/b.png", "diff": f"{out_dir}/diff.png"}
        else:
            result["images"] = None
    return result


def main() -> None:
    """CLI: `python -m font_.font_ info|coverage|compare|render|ink|fit|textdiff|baseline-top …`.

    Search: font cli, check a font from the command line, font tool commands
    """
    import argparse
    import json

    parser = ToolArgumentParser(prog="python -m font_.font_")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("info"); p.add_argument("font")
    p = sub.add_parser("coverage"); p.add_argument("font"); p.add_argument("text")
    p = sub.add_parser("compare"); p.add_argument("a"); p.add_argument("b")
    p = sub.add_parser("render"); p.add_argument("font"); p.add_argument("text"); p.add_argument("out_png"); p.add_argument("--size", type=int, default=64)
    p = sub.add_parser("ink"); p.add_argument("font"); p.add_argument("text"); p.add_argument("--size", type=int, default=64)
    p = sub.add_parser("fit"); p.add_argument("font"); p.add_argument("text"); p.add_argument("--target-w", type=int, required=True); p.add_argument("--max-size", type=int, default=2000)
    p = sub.add_parser("textdiff"); p.add_argument("a"); p.add_argument("b"); p.add_argument("text"); p.add_argument("--size", type=int, default=64); p.add_argument("--out-dir")
    p = sub.add_parser("baseline-top"); p.add_argument("font"); p.add_argument("size_pt", type=float)

    a = parser.parse_args()
    if a.cmd == "info":
        print(json.dumps(font_info(a.font), ensure_ascii=False, indent=1))
    elif a.cmd == "coverage":
        print("\n".join(font_coverage(a.font, a.text)) or "— all covered")
    elif a.cmd == "compare":
        print(json.dumps(font_compare(a.a, a.b), ensure_ascii=False, indent=1))
    elif a.cmd == "render":
        print(font_render_text(a.font, a.text, a.out_png, size=a.size))
    elif a.cmd == "ink":
        print(json.dumps(font_text_ink(a.font, a.text, size=a.size), ensure_ascii=False))
    elif a.cmd == "fit":
        # A whole number, not JSON: the value is pasted into CSS/template.
        print(font_fit_size(a.font, a.text, a.target_w, max_size=a.max_size))
    elif a.cmd == "textdiff":
        print(json.dumps(font_text_diff(a.a, a.b, a.text, size=a.size, out_dir=a.out_dir), ensure_ascii=False, indent=1))
    elif a.cmd == "baseline-top":
        # A floating number, not JSON: the value is pasted into CSS/template.
        print(f"{font_baseline_top(a.font, a.size_pt):.3f}")



def _stream(source):
    """Wraps bytes into a stream: PIL cannot digest raw bytes, fontTools can,
    and the functions share one input type (path / bytes / stream)."""
    import io

    return io.BytesIO(source) if isinstance(source, bytes) else source


def _format(tt) -> str:
    return "CFF" if "CFF " in tt else "TrueType"


def _norm(value, upem: int):
    """Normalization of pen records to upem units: coordinates /upem, the rest as is."""
    def walk(obj):
        if isinstance(obj, tuple):
            return tuple(walk(v) for v in obj)
        if isinstance(obj, (int, float)):
            return round(obj / upem, 4)
        return obj
    return [(op, walk(args)) for op, args in value]


def _image_stats(img_a, img_b) -> dict:
    """Raster difference statistics: max over channels, mean over L, the share of pixels above a threshold.

    The copy of the statistics from `pdf_` is deliberate: modules must not know
    each other, and a shared file for two calls is more coupling than savings.
    """
    from PIL import ImageChops

    diff = ImageChops.difference(img_a.convert("RGB"), img_b.convert("RGB"))
    max_diff = max(diff.getchannel(c).getextrema()[1] for c in ("R", "G", "B"))
    gray = diff.convert("L")
    hist = gray.histogram()
    total = sum(hist)
    mean_abs = sum(v * n for v, n in enumerate(hist)) / total
    threshold = 24
    pct = 100.0 * sum(hist[threshold + 1:]) / total
    return {"max_diff": max_diff, "mean_abs": round(mean_abs, 3),
            "pct_pixels": {"threshold": threshold, "pct": round(pct, 3)}}

if __name__ == "__main__":
    main()
