"""
An APK on the machine: what is inside, how a foreign interface is built, how to pull a resource out.

Search: what is inside an apk, read binary manifest and themes, pull resource out of apk, someone else's apk without a phone
Documentation: apk_inspect

`unzip -l` on an APK makes a list, and on that its useful work ends:
the manifest, themes, and drawables live in binary AXML — a textual `grep` over them finds
nothing and silently returns emptiness, which looks like «the attribute is not there».
The real reader is `aapt2 dump` from the Android SDK: `apk_dump` shows
the resource table (themes, attribute values), `apk_xml` unfolds one
compiled XML into a readable tree, `apk_pathdata` pulls `pathData` and the fill colors out of a vector icon
— `image_.image_svg` draws them later.

An application is first pulled off the device (`adb_.adb_app.adb_app_pull_apk`) or
a downloaded file is taken: someone else's APK can be looked at entirely without a phone.
"""
import argparse
import fnmatch
import glob
import json
import os
import shutil
import subprocess
import zipfile

# The build-tools umbrella: the concrete version in the SDK changes, always search for the freshest.
APK_BUILD_TOOLS_GLOB = 'build-tools/*/aapt2'

# The aapt2 strings a resource-table record starts with; they follow a match in apk_dump
# so a value does not arrive without the resource name.
APK_ENTRY_MARKS = ('resource ', 'package ', 'type ')


def apk_entries(apk: str, pattern: str = '', base_only: bool = False) -> list:
    """
    The APK entry names (zip paths).

    Search: list files inside an apk, apk entry names by mask, zip paths of resources and assets

    Args:
        apk: the path to the APK on the machine.
        pattern: an fnmatch filter (`res/drawable*/ic_launcher*`, `assets/*`);
            empty — all entries.
        base_only: only `res/` and `assets/` without the APK's root junk
            (META-INF, classes*.dex, resources.arsc).

    Returns:
        The sorted list of entry paths.

    Raises:
        FileNotFoundError: the file is not there or is not a zip.
        ValueError: the file is there but does not open as a zip.
    """
    with _zip(apk) as zf:
        names = zf.namelist()
    if pattern:
        names = [n for n in names if fnmatch.fnmatch(n, pattern)]
    if base_only:
        names = [n for n in names if n.startswith(('res/', 'assets/'))]
    return sorted(names)


def apk_dump(apk: str, grep: str = '', config: str = 'default') -> list:
    """
    The APK resource table line by line: names, ids, values by configuration.

    Search: apk resource table dump, which resource an attribute points to, apk theme and style values by configuration

    Here the themes and system-level attributes are visible (`windowSplashScreenAnimatedIcon`,
    `windowLightStatusBar`): which resource is assigned to an attribute, what a style is built from.
    Matches are returned together with the `resource/type/package` lines
    they live under — a value without a resource name is useless.

    Args:
        apk: the path to the APK.
        grep: a substring (case-insensitive); empty — all the dump lines.
        config: which configuration of the value lines to keep; 'default' — without
            language/density suffixes, '' — all (for filters like
            'xxhdpi' or 'ua').

    Returns:
        The list of dump lines.

    Raises:
        RuntimeError: aapt2 is not installed or did not open the APK.
    """
    lines = _aapt2_dump(apk)
    if not grep:
        return lines
    low = grep.lower()
    out, header = [], ''
    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith(APK_ENTRY_MARKS):
            header = line
            if low in line.lower() and _config_ok(line, config):
                out.append(line)
                header = ''          # the name itself matched — the header is already said
        elif low in line.lower() and _config_ok(line, config):
            if header:
                out.append(header)
                header = ''
            out.append(line)
    return out


def apk_xml(apk: str, entry: str) -> str:
    """
    One compiled APK XML (the manifest, a layout, a drawable) in readable form.

    Search: read compiled manifest from an apk, decode binary axml xml, apk layout as readable tree, grep over apk found nothing

    This is the answer to «grep over the APK found nothing»: AXML is binary, and the absence
    of a string in the zip output does not mean the attribute is not there. The tree is given as aapt2
    prints it: elements `E:`, attributes `A:` with full urn names.

    Args:
        apk: the path to the APK.
        entry: the entry path inside the APK (`AndroidManifest.xml`,
            `res/drawable/ic_logo.xml`); it can be given without `res/` — it will be guessed,
            if there is exactly one candidate.

    Returns:
        The tree text.

    Raises:
        RuntimeError: aapt2 is not installed or did not parse the file.
        ValueError: the entry is not in the APK — similar names are in the message.
    """
    with _zip(apk) as zf:
        names = zf.namelist()
    if entry not in names:
        cands = [n for n in names
                 if fnmatch.fnmatch(n, f'res/*/{os.path.basename(entry)}')
                 or fnmatch.fnmatch(n, entry)]
        if len(cands) != 1:
            near = ', '.join(cands[:5]) if cands else 'no similar ones'
            raise ValueError(f'the entry «{entry}» is not in {os.path.basename(apk)}; {near}')
        entry = cands[0]
    return _aapt2_run(['dump', 'xmltree', '--file', entry, apk])


def apk_pathdata(apk: str, entry: str) -> list:
    """
    The vector paths of a drawable icon: `pathData` and the fills of each `<path>`.

    Search: vector icon pathData from an apk, drawable fills of each path, move apk icon into svg

    This is how an original icon moves into SVG without hand-rewriting the curves:
    pathData is the same viewBox coordinates, and fillColor gives the tone. The order is
    the documentary one, the first list element is drawn under the rest.

    Args:
        apk: the path to the APK.
        entry: the path to the vector XML (`res/drawable/ic_logo.xml`).

    Returns:
        `[{'tag', 'attrs': {name without urn, ...}}]` only for the elements with
        pathData; the attribute name is shortened (`android:pathData` → `pathData`).

    Raises:
        RuntimeError / ValueError: as in `apk_xml`.
    """
    blocks = _elements(apk_xml(apk, entry))
    paths = []
    for block in blocks:
        attrs = _attrs(block)
        if 'pathData' in attrs:
            paths.append({'tag': _tag(block), 'attrs': attrs})
    return paths


def apk_extract(apk: str, entry: str, out_dir: str = '/tmp/apk_extract',
                png: bool = False) -> str:
    """
    Pull an APK entry to disk; webp becomes png on demand.

    Search: pull a file out of an apk, extract apk entry to disk, convert webp resource to png

    webp is needed exactly as png: `image_.image_scan` measures it later and `adb_rec_compare` glues
    it, but not every tool reads webp in a row.

    Args:
        apk: the path to the APK.
        entry: the entry path (`res/mipmap-xxxhdpi-v4/ic_launcher.webp`).
        out_dir: the directory on the machine, is created.
        png: convert the webp to png next to it (the output suffix changes).

    Returns:
        The path of the extracted file.

    Raises:
        RuntimeError: the entry is not in the APK.
    """
    with _zip(apk) as zf:
        if entry not in zf.namelist():
            raise RuntimeError(f'the entry «{entry}» is not in {os.path.basename(apk)}')
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, os.path.basename(entry))
        with open(out, 'wb') as f:
            f.write(zf.read(entry))
    if png and entry.endswith('.webp'):
        from PIL import Image      # the heavy stack — lazily, as in the rest of the modules
        png_out = out[:-len('.webp')] + '.png'
        Image.open(out).convert('RGBA').save(png_out)
        return png_out
    return out


def _aapt2() -> str:
    """
    aapt2 from PATH or the freshest build-tools in the SDK; absence — a separate error.

    It is usually not in PATH: it is part of the Android SDK, not the system. The SDK is looked for in
    `ANDROID_HOME` (it is not exported by default), then in `~/Android/Sdk`,
    as in projects with Cordova; the SDK may hold several build-tools versions —
    the last is taken by number, not alphabetically (36.0.0 sorts ahead of 9.x under str.sort).
    """
    found = shutil.which('aapt2')
    if found:
        return found
    roots = [os.environ.get('ANDROID_HOME') or '',
             os.path.expanduser('~/Android/Sdk')]
    candidates = []
    for root in roots:
        if not root:
            continue
        for path in glob.glob(os.path.join(root, APK_BUILD_TOOLS_GLOB)):
            ver = path.split(os.sep)[-2]
            key = tuple(int(p) for p in ver.split('.') if p.isdigit())
            candidates.append((key, path))
    if not candidates:
        raise FileNotFoundError(
            'aapt2 not found: it lies in the Android SDK build-tools '
            '(ANDROID_HOME or ~/Android/Sdk), without it an APK cannot be read')
    return max(candidates)[1]


def _aapt2_run(args: list) -> str:
    """aapt2 with output; a nonzero exit — a RuntimeError with the stderr tail."""
    proc = subprocess.run([_aapt2()] + args, capture_output=True, text=True,
                          timeout=120)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip()[-300:]
        raise RuntimeError(f'aapt2 {" ".join(args[:3])}: {tail}')
    return proc.stdout


def _aapt2_dump(apk: str) -> list:
    return _aapt2_run(['dump', 'resources', apk]).splitlines()


def _config_ok(line: str, config: str) -> bool:
    """The dump line belongs to the wanted configuration (`config=''` — any)."""
    if not config:
        return True
    low = line.lower()
    i = low.find('config=')
    if i < 0:
        return True     # a line without a configuration — a resource name, not a value
    return config.lower() in low[i:]


def _zip(apk: str) -> zipfile.ZipFile:
    """Open the APK as a zip; «the file is not there» and «not a zip» — different errors."""
    if not os.path.isfile(apk):
        raise FileNotFoundError(f'APK not found: {apk}')
    try:
        return zipfile.ZipFile(apk)
    except zipfile.BadZipFile:
        raise ValueError(f'{apk} is not an APK (the zip did not open)') from None


def _elements(xml: str) -> list:
    """Split the xmltree output into element blocks, starting with their `E:` line."""
    blocks, cur = [], None
    for line in xml.splitlines():
        if line.lstrip().startswith('E: '):
            if cur is not None:
                blocks.append(cur)
            cur = [line]
        elif cur is not None:
            cur.append(line)
    if cur is not None:
        blocks.append(cur)
    return blocks


def _tag(block: list) -> str:
    """The element name from the line `E: path (line=12)`."""
    head = block[0].lstrip()[3:]
    return head.split(' ', 1)[0].split('(')[0]


def _attrs(block: list) -> dict:
    """
    The element's attributes from the xmltree block: name without urn, value whole.

    aapt2 prints string values twice: `"…" (Raw: "…")` — the copy after
    `(Raw:` is cut off, otherwise it is glued to pathData and that one breaks in half
    already on short values. For long strings aapt2 moves the value onto the
    next line: until the quote is closed, the lines are glued on.
    """
    attrs, key = {}, None
    for line in block[1:]:
        s = line.strip()
        if s.startswith('A: '):
            name, _, value = s[3:].partition('=')
            name = name.split('(')[0].split(':')[-1]
            attrs[name] = _cut_raw(value)
            key = name if _open_quote(attrs[name]) else None
        elif key is not None and s.startswith('(Raw:'):
            key = None                       # the quote is closed, the copy is not needed
        elif key is not None and s:
            attrs[key] = attrs[key] + ' ' + _cut_raw(s)
            key = key if _open_quote(attrs[key]) else None
        else:
            key = None
    return {k: _attr_value(v) for k, v in attrs.items()}


def _cut_raw(value: str) -> str:
    """Cut the aapt2 copy ` (Raw: …)` that follows the value."""
    cut = value.find(' (Raw: ')
    return (value if cut < 0 else value[:cut]).rstrip()


def _open_quote(value: str) -> bool:
    """The quote is open and not closed — the long value continues on the line below."""
    return value.count('"') % 2 == 1


def _attr_value(value: str) -> str:
    """The attribute value: the edge quotes off."""
    value = value.strip()
    if value.startswith('"') and value.endswith('"') and len(value) > 1:
        value = value[1:-1]
    return value


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='APK without a phone: the entry list, the resource table, '
                    'binary XML, vector pathData, file extraction.')
    ap.add_argument('command', choices=['entries', 'dump', 'xml', 'pathdata', 'extract'])
    ap.add_argument('apk', help='the path to the APK on the machine')
    ap.add_argument('arg', nargs='?', default='',
                    help='pattern for entries, substring for dump, '
                         'entry path for xml/pathdata/extract')
    ap.add_argument('--config', default='default',
                    help="the value-line configuration in dump: 'default', '' (all), 'xxhdpi', 'ua'")
    ap.add_argument('--out-dir', default='/tmp/apk_extract', help='where to extract to')
    ap.add_argument('--png', action='store_true', help='make the webp a png on extraction')
    ns = ap.parse_args()
    try:
        if ns.command == 'entries':
            print('\n'.join(apk_entries(ns.apk, ns.arg)))
        elif ns.command == 'dump':
            print('\n'.join(apk_dump(ns.apk, ns.arg, config=ns.config)))
        elif ns.command == 'xml':
            print(apk_xml(ns.apk, ns.arg))
        elif ns.command == 'pathdata':
            print(json.dumps(apk_pathdata(ns.apk, ns.arg), ensure_ascii=False, indent=1))
        else:
            print(apk_extract(ns.apk, ns.arg, out_dir=ns.out_dir, png=ns.png))
    except (RuntimeError, FileNotFoundError, ValueError) as err:
        raise SystemExit(f'error: {err}')