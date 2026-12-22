"""
SVG to a PNG of an exact size: rasterizing with ImageMagick plus supersampling.

Search: svg to png of exact size, rasterize with supersampling, render an svg to a transparent png
Documentation: image_svg

SVG rasterizers are fussy not about sameness of the result but about details:
some draw glyph counters — the holes of letters B, R, A — to the wrong side of
the stroke, and the letter grows over. ImageMagick prints counters correctly
and is already installed when cairosvg/rsvg/inkscape never were; it is the
single thread from vector (e.g. pathData extracted by `apk_.apk_` from someone
else's APK) into the raster that `image_.image_scan` measures.

A curve cannot be drawn straight into a small grid: points land between pixels
and the edge goes stair-steppy. So the raster is taken `supersample` times
larger and shrunk with LANCZOS — the output size is exact and the edge smooth.
"""
import argparse
import os
import re
import shutil
import subprocess
import tempfile

# The svg root tag: attributes may span several lines — DOTALL.
IMAGE_SVG_ROOT_RE = re.compile(r'<svg\b[^>]*>', re.DOTALL)

# The root's width/height: stripped before setting our own size.
IMAGE_SVG_SIDE_RE = re.compile(r'\s(?:width|height)\s*=\s*"[^"]*"')

# Numeric width/height (no %, em, etc.) — viewBox is synthesized from them.
IMAGE_SVG_NUM_RE = re.compile(r'\b(width|height)\s*=\s*"(\d+(?:\.\d+)?)"')


def image_svg_render(svg, out: str = '', size=512, supersample: int = 3) -> str:
    """Raster an SVG (a file or a markup string) into a transparent PNG of a given size.

    Search: raster an svg into a transparent png, svg file or markup to png of given size, render svg at exact size

    The size is set as an attribute on the svg root, so all content scales: if
    the markup has no viewBox, it is synthesized from the original's numeric
    width/height. The background is transparent (`-background none`), alpha
    survives to the output PNG: the icon shows on both light and dark.

    Args:
        svg: a path to .svg or the markup itself (starts with `<`).
        out: where to put the png; empty — next to the source as `same .png`,
            for a markup string — `/tmp/image_svg.png`.
        size: the output PNG's side (or `(w, h)` pair) in pixels.
        supersample: how many times larger to rasterize before the LANCZOS
            shrink; 1 = no supersampling (stair-steppy edge).

    Returns:
        The path of the written png.

    Raises:
        FileNotFoundError: ImageMagick is not installed or the source file is missing.
        ValueError: markup without viewBox and without numeric sizes — nothing
            to scale the content with.
    """
    from PIL import Image      # heavy stack — lazily, like in the other modules

    if isinstance(size, (tuple, list)):
        w, h = (int(v) for v in size)
    else:
        w = h = int(size)
    if not out:
        out = (os.path.splitext(svg)[0] + '.png' if _is_file(svg)
               else '/tmp/image_svg.png')
    text = open(svg, encoding='utf-8').read() if _is_file(svg) else str(svg)

    ss = max(1, int(supersample))
    tmp_dir = tempfile.mkdtemp(prefix='image_svg-')
    try:
        big = _with_size(text, w * ss, h * ss)
        src = os.path.join(tmp_dir, 'in.svg')
        raster = os.path.join(tmp_dir, 'big.png')
        with open(src, 'w', encoding='utf-8') as f:
            f.write(big)
        done = subprocess.run([_magick(), '-background', 'none', src, raster],
                              capture_output=True, text=True, timeout=120)
        if done.returncode != 0 or not os.path.exists(raster):
            raise RuntimeError(f'ImageMagick did not rasterize the svg: '
                               f'{(done.stderr or done.stdout).strip()[-300:]}')
        os.makedirs(os.path.dirname(os.path.abspath(out)) or '.', exist_ok=True)
        Image.open(raster).convert('RGBA').resize((w, h), Image.LANCZOS).save(out)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return out


def _magick() -> str:
    """
    ImageMagick: v7 `magick`, else v6 `convert`; a foreign namesake is not it.

    `convert` is a name partly owned by the ext2fs utility on some systems
    (usually outside PATH, not always), so the version is checked for the word
    ImageMagick rather than the binary being found. v7 is preferred: v6's
    internal MSVG renderer draws paths worse unless built with librsvg.
    """
    for name in ('magick', 'convert'):
        path = shutil.which(name)
        if not path:
            continue
        done = subprocess.run([path, '-version'], capture_output=True,
                              text=True, timeout=30)
        if 'ImageMagick' in done.stdout:
            return path
    raise FileNotFoundError(
        'ImageMagick (magick or convert) not found in PATH — without it svg cannot '
        'become a raster; pip does not wheel it in, it is a system package')


def _with_size(text: str, w: int, h: int) -> str:
    """
    Markup with root width/height = w/h pixels; viewBox is put in order.

    No viewBox — it is synthesized from the original's numeric width/height:
    without it a size attribute only enlarges the canvas, content stays in the
    corner. If the source has no viewBox and percent sizes — there is nothing
    to scale from, that is a ValueError, not a silent puddle in the frame's corner.
    """
    root = IMAGE_SVG_ROOT_RE.search(text)
    if not root:
        raise ValueError('the markup has no root <svg> tag')
    tag = root.group(0)
    if 'viewBox' not in tag:
        nums = dict(IMAGE_SVG_NUM_RE.findall(tag))
        if not {'width', 'height'} <= set(nums):
            raise ValueError('svg without viewBox and without numeric width/height — '
                             'nothing to scale the content with')
        tag = tag[:4] + f' viewBox="0 0 {nums["width"]} {nums["height"]}"' + tag[4:]
    tag = IMAGE_SVG_SIDE_RE.sub('', tag)
    tag = tag[:4] + f' width="{w}" height="{h}"' + tag[4:]
    return text[:root.start()] + tag + text[root.end():]


def _is_file(svg) -> bool:
    """Whether the argument looks like an existing file path, not a markup string."""
    return isinstance(svg, str) and not svg.lstrip().startswith('<') \
        and os.path.isfile(svg)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='SVG to a PNG of an exact size: ImageMagick + supersampling, '
                    'transparent background.')
    ap.add_argument('svg', help='a path to .svg')
    ap.add_argument('-o', '--out', default='', help='where to put the png '
                    '(empty — next to the source)')
    ap.add_argument('--size', type=int, default=512, help='the png side, px')
    ap.add_argument('--supersample', type=int, default=3,
                    help='raster enlargement before the LANCZOS shrink')
    ns = ap.parse_args()
    try:
        print(image_svg_render(ns.svg, out=ns.out, size=ns.size,
                               supersample=ns.supersample))
    except (RuntimeError, FileNotFoundError, ValueError) as err:
        raise SystemExit(f'error: {err}')
