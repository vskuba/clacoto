"""
PDF: an inspection, render, compare against a reference, whiteout of windows, HTML printing.

Search: PDF inspection render compare, page size and embedded fonts, whiteout of windows, print HTML to PDF.
Documentation: pdf_tooling

The module is built around the operations that make up the forensics of a generated
PDF: what page size is actually recorded (not always A4!), which fonts are embedded,
what reads as text and what baked into raster, and how the rendered copy differs from
the reference.

Units: all coordinates are PDF points (1/72 inch). The MediaBox from `pdf_info` is
raw PDF coordinates (origin at the bottom left); the windows passed into the whiteout
and compare functions are the opposite, origin at the top left, the conversion
happens inside the functions.
"""
import json
import os
import re
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

SUBSET_RE = re.compile(r"^[A-Z]{6}\+")
# Extensions by the embedded stream format — as the font tools, an extension plugin, understand them.
FONT_EXTENSIONS = {"TrueType": ".ttf", "OpenType": ".otf", "CFF": ".cff", "Type1": ".pfb"}


def pdf_info(path: str) -> dict:
    """
    A brief document passport: pages, MediaBox (pt, per page), fonts, the
    text-layer size.

    Search: pdf document passport, how many pages and what fonts, media box sizes of a pdf

    `text_chars == 0` — there is no text layer, everything baked into raster;
    `subset` — the font is a subset (the `ABCDEF+` prefix), comparing it with
    the master by outlines is pointless, see the font pages of the patterns extension.
    """
    from pypdf import PdfReader

    reader = PdfReader(path)
    fonts: list[dict] = []
    seen: set[tuple] = set()
    for page in reader.pages:
        resources = page.get("/Resources")
        font_dict = resources.get("/Font") if resources else None
        if not font_dict:
            continue
        for _key, ref in font_dict.items():
            obj = ref.get_object()
            base = str(obj.get("/BaseFont", "")).lstrip("/")
            subtype = str(obj.get("/Subtype", "")).lstrip("/")
            embedded = _font_stream(_descriptor(obj)) is not None
            marker = (base, subtype)
            if marker not in seen:
                seen.add(marker)
                fonts.append({
                    "basefont": base,
                    "subtype": subtype,
                    "embedded": bool(embedded),
                    "subset": bool(SUBSET_RE.match(base)),
                })

    text_chars = sum(len(page.extract_text() or "") for page in reader.pages)
    return {
        "version": reader.pdf_header.replace("%PDF-", ""),
        "pages": len(reader.pages),
        "size_bytes": os.path.getsize(path),
        "mediabox": [[float(v) for v in box] for box in
                     (page.mediabox for page in reader.pages)],
        "fonts": fonts,
        "text_chars": text_chars,
    }


def pdf_fonts_extract(path: str, out_dir: str | None = None) -> list[dict]:
    """
    Extract the embedded fonts: `{"basefont","format","subset","bytes","file"}`.

    Search: extract embedded fonts from a PDF, font subset bytes of a document.

    The bytes reach the font tools (an extension plugin) alive — they take both a path and bytes. This
    is how a PDF subset is checked against the master file without creating
    temporaries. With `out_dir` each font is written as a file
    (`.ttf`/`.otf`/`.cff`/`.pfb`), `file` holds the path; without it `file` is
    None. Formats: TrueType (FontFile2), OpenType/CFF (FontFile3), Type1
    (FontFile); non-embedded fonts (the same Helvetica from the set) do not make
    the list.
    """
    from pypdf import PdfReader

    reader = PdfReader(path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)  # a fresh directory is the CLI norm, no hands needed
    out: list[dict] = []
    seen: set[tuple] = set()
    for page in reader.pages:
        resources = page.get("/Resources")
        font_dict = resources.get("/Font") if resources else None
        if not font_dict:
            continue
        for _key, ref in font_dict.items():
            obj = ref.get_object()
            base = str(obj.get("/BaseFont", "")).lstrip("/")
            found = _font_stream(_descriptor(obj))
            if not found:
                continue
            stream, fmt = found
            marker = (base, fmt)
            if marker in seen:  # one typeface lives on every page — do not repeat
                continue
            seen.add(marker)
            # The key exists but there is no stream (a dict without `stream`) — a
            # formal embedding with empty bytes: we do not invent content.
            data = stream.get_data() if hasattr(stream, "get_data") else b""
            item = {"basefont": base, "format": fmt,
                    "subset": bool(SUBSET_RE.match(base)), "bytes": data, "file": None}
            if out_dir:
                target = os.path.join(out_dir, base.replace("/", "_") + FONT_EXTENSIONS[fmt])
                with open(target, "wb") as fh:
                    fh.write(data)
                item["file"] = target
            out.append(item)
    return out


def pdf_text(path: str, page: int | None = None) -> str:
    """
    The document's text layer (or one `page`). An empty string means the text
    baked into raster.

    Search: "does the document have text or is it a scan baked into raster".
    """
    from pypdf import PdfReader

    reader = PdfReader(path)
    if page is None:
        # Non-empty pages glued by newlines: two empty pages give "" and not
        # "\n" (checked by a test).
        return "\n".join(t for t in (p.extract_text() or "" for p in reader.pages) if t)
    return reader.pages[page].extract_text() or ""


def pdf_render(path: str, out_dir: str, dpi: int = 150, page: int | None = None) -> list[str]:
    """
    Render the pages into PNG (`page-0.png`, …) and return the list of files.

    Search: render pdf pages to png, picture of a pdf page at given dpi, pages of a document as images

    The renderer is pypdfium2: a binary wheel, so the render is identical on the
    developer machine and in the container, with no dependency on poppler.
    """
    import pypdfium2 as pdfium

    out_paths = []
    # The document always closes: left unclosed it hangs until garbage collection,
    # and on a batch run pypdfium2 complains "objects are still open".
    with pdfium.PdfDocument(path) as doc:
        os.makedirs(out_dir, exist_ok=True)  # the caller may name a fresh path — the CLI does
        indices = range(len(doc)) if page is None else [page]
        for i in indices:
            bmp = doc[i].render(scale=dpi / 72.0)
            try:
                # Closing the document closes pages in cascade but not the bitmaps —
                # a bitmap has its own buffer. And `to_pil()` lays the picture over that
                # buffer, so pixels are copied (`convert`) before the release.
                img = bmp.to_pil().convert("RGB")
            finally:
                bmp.close()
            target = os.path.join(out_dir, f"page-{i}.png")
            img.save(target)
            out_paths.append(target)
    return out_paths


def pdf_diff(path_a: str, path_b: str, dpi: int = 150, out_dir: str | None = None,
             regions: list[dict] | None = None) -> dict:
    """
    Compare two PDFs pixel by pixel at the same raster density.

    Search: compare two pdfs pixel by pixel, did the document layout move, max diff between two printouts

    The statistics cover all common pages whole (`max_diff`, `mean_abs`,
    `pct_pixels`); `regions` is a list of windows
    `{"name","x","y","w","h","page"?}` in pixels of the given density (pages
    numbered from zero, the default window on the first one), each with its own
    statistics and a `page` field in the answer. `out_dir` — to write
    `side-by-side.png` (A | B | a difference heatmap).

    `max_diff` up to ~30 — the copies match within rasterization; single 200+ at
    glyph edges is engines' antialiasing, not an error (see `clacoto-tools/docs/tool/pdf_tooling.md`, §3.5).
    """
    import tempfile

    from PIL import Image, ImageChops

    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
        files_a = pdf_render(path_a, d1, dpi=dpi)
        files_b = pdf_render(path_b, d2, dpi=dpi)
        result = {
            "pages_a": len(files_a), "pages_b": len(files_b),
            "pages_match": len(files_a) == len(files_b),
        }
        if not files_a or not files_b:
            raise ValueError("one of the documents rendered empty")
        # The pictures are read into memory right away: `Image.open` is lazy and
        # holds the file open, and there are as many pages as in the document —
        # on a big PDF that hits the descriptor limit.
        imgs_a = [_image_load(f) for f in files_a]
        # Sizes may drift a pixel between engines — the candidate is fitted
        # to the reference grid.
        imgs_b = []
        for i in range(min(len(files_a), len(files_b))):
            ib = _image_load(files_b[i])
            if ib.size != imgs_a[i].size:
                ib = ib.resize(imgs_a[i].size)
            imgs_b.append(ib)
        n = min(len(imgs_a), len(imgs_b))
        combined = [_stats(imgs_a[i], imgs_b[i]) for i in range(n)]
        result["max_diff"] = max(c["max_diff"] for c in combined)
        result["mean_abs"] = round(sum(c["mean_abs"] for c in combined) / n, 3)
        result["pct_pixels"] = {
            "threshold": combined[0]["pct_pixels"]["threshold"],
            "pct": round(sum(c["pct_pixels"]["pct"] for c in combined) / n, 3),
        }

        if regions:
            result["regions"] = []
            for reg in regions:
                idx = reg.get("page", 0)
                if idx < 0 or idx >= min(len(imgs_a), len(imgs_b)):
                    raise ValueError(f"page {idx} is outside the document "
                                     f"(there are {min(len(imgs_a), len(imgs_b))})")
                box = (reg["x"], reg["y"], reg["x"] + reg["w"], reg["y"] + reg["h"])
                s = _stats(imgs_a[idx].crop(box), imgs_b[idx].crop(box))
                result["regions"].append({"name": reg.get("name", ""), "page": idx, **s})
        else:
            result["regions"] = []

        if out_dir:
            # A | B | heatmap — three panels side by side, heat is the difference L-channel.
            w = imgs_a[0].width * 3
            strip = Image.new("RGB", (w, imgs_a[0].height), "white")
            strip.paste(imgs_a[0], (0, 0))
            strip.paste(imgs_b[0], (imgs_a[0].width, 0))
            heat = ImageChops.difference(imgs_a[0].convert("RGB"),
                                         imgs_b[0].convert("RGB")).convert("L").convert("RGB")
            strip.paste(heat, (imgs_a[0].width * 2, 0))
            target = os.path.join(out_dir, "side-by-side.png")
            strip.save(target)
            result["side_by_side"] = target
        else:
            result["side_by_side"] = None
    return result


def pdf_diff_multi(path_a: str, path_b: str, windows: dict, dpi: int = 150) -> dict:
    """
    A document compare over several zones in one pass.

    Search: compare a document over several zones, diff statistics for several regions at once, one pass multi window pdf compare

    A wrapper over `pdf_diff`: the document renders once and the statistics are
    computed over the whole sheet and each zone — handy to check the edit touched
    nothing around.

    Args:
        path_a: the reference.
        path_b: the candidate.
        windows: `{'name': (x, y, w, h)}` or `{'name': (x, y, w, h, page)}`
            in `dpi` pixels, coordinates from the page's top left corner.
        dpi: the raster density.

    Returns:
        `{'full': {'max_diff','mean_abs','pct_pixels','pages_match'},
        'windows': {'name': {'max_diff','mean_abs','pct_pixels','page'}}}`.
    """
    regions = []
    for name, window in windows.items():
        if len(window) < 4:
            raise ValueError(f"window '{name}': (x, y, w, h[, page]) is needed, got {tuple(window)}")
        regions.append({"name": name, "x": window[0], "y": window[1],
                        "w": window[2], "h": window[3],
                        "page": window[4] if len(window) > 4 else 0})
    result = pdf_diff(path_a, path_b, dpi=dpi, regions=regions)
    full = {k: result[k] for k in ("max_diff", "mean_abs", "pct_pixels", "pages_match")}
    return {"full": full,
            "windows": {r["name"]: {k: v for k, v in r.items() if k != "name"}
                        for r in result["regions"]}}


def pdf_whiteout(path: str, out_png: str, boxes: list[dict], dpi: int = 300, page: int = 0) -> str:
    """
    Render a page and white out the `boxes` — the frame dynamic data is
    overlaid on top of.

    Search: white out a box on a pdf page, hide dynamic data in a document frame, blank part of a pdf page before comparing

    The coordinates are points with the origin at the top left (HTML style),
    converted to pixels by the `dpi / 72` factor. The default density is 300:
    the frame prints as a background picture, the text over it must hold its edge.
    """
    import tempfile

    from PIL import Image, ImageDraw

    with tempfile.TemporaryDirectory() as d:
        src = pdf_render(path, d, dpi=dpi, page=page)[0]
        img = Image.open(src).convert("RGB")
        draw = ImageDraw.Draw(img)
        k = dpi / 72.0
        for b in boxes:
            draw.rectangle(
                [b["x"] * k, b["y"] * k, (b["x"] + b["w"]) * k, (b["y"] + b["h"]) * k],
                fill="white",
            )
        img.save(out_png)
    return out_png


def pdf_chrome() -> str | None:
    """The path to the headless-Chrome binary (the first found), None if there is none.

    Search: path to the headless chrome binary, which chrome can print pdfs, is there a chrome for html to pdf

    The search is shared with `web_` (`web_shot_browser`): PATH, then the playwright cache.
    ⚠⚠ There is deliberately no search of our own here — it looked only in PATH, and in
    the application container, where the browser is installed by `playwright install
    chromium-headless-shell`, printing answered "chrome not found" with a living browser.
    The two halves of one question must not diverge.
    """
    from clacoto_tools.web_.web_shot import web_shot_browser

    try:
        return web_shot_browser()
    except FileNotFoundError:
        return None


def pdf_crop(src: str, box_mm, out_png: str, dpi: int = 150, page: int = 0,
             scale: float = 1.0) -> str:
    """
    Cut a window in millimeters out of a PDF page or a raster file and save a PNG.

    Search: cut a window in millimeters out of a pdf page, crop a pdf region to png, mm origin window from a printed page

    Millimeters — origin at the top left, like `pdf_whiteout`: when checking a
    generated document the margin windows come from the layout exactly in mm, and
    a manual mm→px conversion each time is a source of error. For raster (a
    screenshot frame, a rendered page) `dpi` describes the file itself — the same
    window lands in the same spot of the layout. `scale` — magnification for the
    inspection: the glyph edge shows at 3-4x.
    """
    from PIL import Image

    if src.lower().endswith(".pdf"):
        import pypdfium2 as pdfium

        with pdfium.PdfDocument(src) as doc:
            bmp = doc[page].render(scale=dpi / 72.0)
            try:
                img = bmp.to_pil().convert("RGB")
            finally:
                bmp.close()
    else:
        img = Image.open(src).convert("RGB")
    k = dpi / 25.4
    img = img.crop(tuple(round(v * k) for v in box_mm))
    if scale != 1.0:
        img = img.resize((round(img.width * scale), round(img.height * scale)),
                         Image.LANCZOS)
    img.save(out_png)
    return out_png


def pdf_print_html(html_path: str, out_pdf: str, chrome: str | None = None, timeout_s: int = 30) -> None:
    """
    Print an HTML page into a PDF with the same engine (Skia) the browser prints
    with: the document is vector, the page size is set by CSS `@page`.
    A page reading `localStorage` needs `pdf_print_seeded` — on file:// storage of
    another origin is unavailable.

    Search: print an html page into a pdf, html to vector pdf with the browser engine, pdf from a page with css page size

    Throws RuntimeError if the file did not appear (the page did not render).
    """
    import shutil
    import tempfile

    binary = chrome or pdf_chrome()
    if not binary or not os.path.exists(binary):
        raise RuntimeError("chrome not found: install google-chrome or pass chrome=")
    profile = tempfile.mkdtemp(prefix="pdfprint-")
    try:
        proc = _chrome_print("file://" + os.path.abspath(html_path), out_pdf, binary,
                             profile, 15000, timeout_s)
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    _chrome_fail(out_pdf, proc)


def pdf_seed_page(html_name: str, storage: dict) -> str:
    """
    The seed page: writes `storage` into `localStorage` and navigates to `html_name`.

    Search: seed localstorage and navigate, page that fills browser storage, localstorage seed page

    Returns an ASCII string: everything non-ASCII goes into `\\uXXXX` — a page
    served as a stream without a file can easily get a wrong charset, and Chrome
    by heuristic will pick windows-1252, putting mojibake into storage (checked
    on Cyrillic document data). Values are serialized with `json.dumps`: dict/list
    arrive as JSON, `str` is stored as is (a string is a legitimate localStorage
    value). The `<`/`>` brackets in literals are escaped: the `</script>`
    sequence would close the block inside the page itself.
    """
    def _js(value) -> str:
        return json.dumps(value).replace("<", "\\u003c").replace(">", "\\u003e")

    lines = []
    for key, value in storage.items():
        payload = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        lines.append(f"localStorage.setItem({_js(key)}, {_js(payload)});")
    return ('<!doctype html><meta charset="utf-8"><script>'
            + "\n".join(lines)
            + f"\nlocation.href = {_js(html_name)};"
            + "</script>")


def pdf_print_seeded(html_path: str, out_pdf: str, storage: dict,
                     chrome: str | None = None, timeout_s: int = 60) -> None:
    """
    Print a page with `storage` seeded into the page's `localStorage`.

    Search: print a page that reads localstorage, html to pdf with seeded storage, two pass print for a page with saved state

    Two passes and http are a necessity, not overinsurance: localStorage belongs
    to an origin, a page on `file://` does not see it at all. The page directory
    is served on 127.0.0.1 at an ephemeral port; the first Chrome run opens the
    seed page (a virtual handler, no files written into a foreign directory), it
    writes storage and moves to the target; the second run prints the target.
    Both runs share one temporary profile — localStorage lives in it, without a
    shared profile the seeding is lost.
    """
    import shutil
    import tempfile
    import threading
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import quote

    binary = chrome or pdf_chrome()
    if not binary or not os.path.exists(binary):
        raise RuntimeError("chrome not found: install google-chrome or pass chrome=")
    name = os.path.basename(os.path.abspath(html_path))
    seed = pdf_seed_page(name, storage)

    class _SeedHandler(SimpleHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/__pdf_seed__.html":
                raw = seed.encode("ascii")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            else:
                super().do_GET()

        def log_message(self, *args):
            pass  # silence: the log is for the caller, not a request counter

    directory = os.path.dirname(os.path.abspath(html_path))
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_SeedHandler, directory=directory))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/"
    profile = tempfile.mkdtemp(prefix="pdfseed-")
    try:
        proc = _chrome_print(base + "__pdf_seed__.html", None, binary, profile, 8000, timeout_s)
        proc = _chrome_print(base + quote(name), out_pdf, binary, profile, 15000, timeout_s)
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(profile, ignore_errors=True)
    _chrome_fail(out_pdf, proc)


def main() -> None:
    """CLI: `python -m pdf_.pdf_ info|text|render|diff|whiteout|print|extract|crop …`.

    Search: pdf tool from the command line, pdf info render diff crop as cli, run the pdf module commands
    """
    import argparse
    import json
    import sys

    parser = ToolArgumentParser(prog="python -m pdf_.pdf_")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("info"); p.add_argument("pdf")
    p = sub.add_parser("text"); p.add_argument("pdf"); p.add_argument("--page", type=int)
    p = sub.add_parser("render"); p.add_argument("pdf"); p.add_argument("out_dir"); p.add_argument("--dpi", type=int, default=150)
    p = sub.add_parser("diff"); p.add_argument("a"); p.add_argument("b"); p.add_argument("--dpi", type=int, default=150); p.add_argument("--out-dir")
    p = sub.add_parser("diff-multi"); p.add_argument("a"); p.add_argument("b"); p.add_argument("--dpi", type=int, default=150)
    p.add_argument("--window", action="append", required=True, metavar="NAME=x,y,w,h[,page]",
                   help="a zone in --dpi pixels, repeat for several zones")
    p = sub.add_parser("whiteout"); p.add_argument("pdf"); p.add_argument("out_png"); p.add_argument("--box", action="append", required=True, help="x,y,w,h in points, origin at the top left"); p.add_argument("--dpi", type=int, default=300)
    p = sub.add_parser("print"); p.add_argument("html"); p.add_argument("out_pdf")
    p.add_argument("--seed", action="append", metavar="KEY=JSON",
                   help="the localStorage value KEY (JSON or @file); with --seed printing goes through an http serve in two passes")
    p = sub.add_parser("extract"); p.add_argument("pdf"); p.add_argument("--out-dir")
    p = sub.add_parser("crop"); p.add_argument("src"); p.add_argument("box", help="x0,y0,x1,y1 in mm, origin at the top left"); p.add_argument("out_png"); p.add_argument("--dpi", type=int, default=150); p.add_argument("--page", type=int, default=0); p.add_argument("--scale", type=float, default=1.0)

    a = parser.parse_args()
    if a.cmd == "info":
        print(json.dumps(pdf_info(a.pdf), ensure_ascii=False, indent=1))
    elif a.cmd == "text":
        sys.stdout.write(pdf_text(a.pdf, a.page))
    elif a.cmd == "render":
        print("\n".join(pdf_render(a.pdf, a.out_dir, dpi=a.dpi)))
    elif a.cmd == "diff":
        print(json.dumps(pdf_diff(a.a, a.b, dpi=a.dpi, out_dir=a.out_dir), ensure_ascii=False, indent=1))
    elif a.cmd == "diff-multi":
        windows = {}
        for spec in a.window:
            name, _, coords = spec.partition("=")
            windows[name] = tuple(float(v) if "." in v else int(v) for v in coords.split(","))
        print(json.dumps(pdf_diff_multi(a.a, a.b, windows, dpi=a.dpi), ensure_ascii=False, indent=1))
    elif a.cmd == "whiteout":
        boxes = []
        for s in a.box:
            x, y, w, h = (float(v) for v in s.split(","))
            boxes.append({"x": x, "y": y, "w": w, "h": h})
        print(pdf_whiteout(a.pdf, a.out_png, boxes, dpi=a.dpi))
    elif a.cmd == "print":
        if a.seed:
            # Parse before launching chrome: a JSON error must show at once,
            # not after waiting out a render that never happens.
            storage = {}
            for spec in a.seed:
                key, sep, raw = spec.partition("=")
                if not sep:
                    raise SystemExit(f"--seed {spec!r}: expecting KEY=JSON")
                if raw.startswith("@"):
                    raw = open(raw[1:], encoding="utf-8").read()
                try:
                    storage[key] = json.loads(raw)
                except ValueError as err:
                    raise SystemExit(f"--seed {key}: the value is not JSON ({err})")
            pdf_print_seeded(a.html, a.out_pdf, storage)
        else:
            pdf_print_html(a.html, a.out_pdf)
        print(a.out_pdf)
    elif a.cmd == "extract":
        entries = pdf_fonts_extract(a.pdf, out_dir=a.out_dir)
        # Printing bytes into JSON is pointless: a summary with the size, the file is already on disk.
        print(json.dumps([{k: v for k, v in e.items() if k != "bytes"} | {"size": len(e["bytes"])}
                          for e in entries], ensure_ascii=False, indent=1))
    elif a.cmd == "crop":
        x0, y0, x1, y1 = (float(v) for v in a.box.split(","))
        print(pdf_crop(a.src, (x0, y0, x1, y1), a.out_png, dpi=a.dpi, page=a.page, scale=a.scale))


def _chrome_print(url: str, out_pdf: str | None, binary: str, profile: str,
                  vtb_ms: int, timeout_s: int):
    """One headless Chrome run: address → PDF (or just warming the page up).

    The flags were measured on a live task: `--no-sandbox --disable-dev-shm-usage` —
    otherwise it dies in a container; a separate `--user-data-dir` — several runs
    do not catch "profile is locked"; `--no-pdf-header-footer` — otherwise the date
    and URL get stamped; `--virtual-time-budget` — to wait for web fonts and JS
    markup, otherwise the PDF comes out with stand-in fonts.
    """
    import subprocess

    cmd = [
        binary, "--headless=new", "--no-sandbox", "--disable-dev-shm-usage",
        "--disable-gpu", f"--user-data-dir={profile}", "--no-pdf-header-footer",
        f"--virtual-time-budget={vtb_ms}",
    ]
    if out_pdf:
        cmd.append(f"--print-to-pdf={out_pdf}")
    return subprocess.run(cmd + [url], check=False, capture_output=True, timeout=timeout_s)


def _chrome_fail(out_pdf: str, proc) -> None:
    """The common print failure: the reason lives in the engine stderr; without the tail a failure is guesswork."""
    if not os.path.exists(out_pdf) or os.path.getsize(out_pdf) < 1024:
        tail = proc.stderr.decode(errors="replace").strip()[-300:]
        raise RuntimeError(f"chrome did not write {out_pdf}" + (f": {tail}" if tail else ""))


def _descriptor(font_obj):
    """The font's FontDescriptor, unfolding a composite Type0 to its descendant.

    For Type0 the descriptor sits with the descendant (/DescendantFonts[0]), not
    in the font object itself: without the unfold an embedded font would always
    look external.
    """
    desc = font_obj.get("/FontDescriptor")
    if desc is None and str(font_obj.get("/Subtype", "")) == "/Type0":
        kids = font_obj.get("/DescendantFonts") or []
        if kids:
            desc = kids[0].get_object().get("/FontDescriptor")
    return desc.get_object() if desc is not None else None


def _font_stream(desc):
    """The embedded font stream and its format; None if the font is not embedded.

    FontFile3 is a multi-role key: the stream subtype tells a pure CFF from a full
    OpenType. A stream of zero length is still an embedding (the formal sign is the
    key), the bytes are just empty.
    """
    for key, fmt in (("/FontFile2", "TrueType"), ("/FontFile3", None), ("/FontFile", "Type1")):
        if desc is not None and key in desc:
            stream = desc[key].get_object()
            if key == "/FontFile3":
                fmt = "OpenType" if str(stream.get("/Subtype", "")) == "/OpenType" else "CFF"
            return stream, fmt
    return None


def _image_load(path: str):
    """
    Read a picture in full and let the file go.

    `Image.open` returns a lazy object holding the descriptor until the first
    pixel access; the copy inside `with` unhooks the picture from the file,
    keeping the mode and data.
    """
    from PIL import Image

    with Image.open(path) as img:
        return img.copy()


def _stats(img_a, img_b) -> dict:
    """Pixel statistics of the difference: max over channels, mean over L, the share of pixels above the threshold."""
    from PIL import ImageChops

    diff = ImageChops.difference(img_a.convert("RGB"), img_b.convert("RGB"))
    max_diff = max(diff.getchannel(c).getextrema()[1] for c in ("R", "G", "B"))
    gray = diff.convert("L")
    hist = gray.histogram()
    total = sum(hist)
    mean_abs = sum(v * n for v, n in enumerate(hist)) / total
    threshold = 24  # below is rasterization noise, not a difference
    pct = 100.0 * sum(hist[threshold + 1:]) / total
    return {"max_diff": max_diff, "mean_abs": round(mean_abs, 3),
            "pct_pixels": {"threshold": threshold, "pct": round(pct, 3)}}

if __name__ == "__main__":
    main()
