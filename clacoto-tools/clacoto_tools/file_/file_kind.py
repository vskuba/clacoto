"""The real file format by the first bytes: the extension can lie, the signature cannot.

Search: real file format by first bytes, the extension lies the signature does not, png named file holding a jpeg
Documentation: file_check

A run frame lies in `data/.../shot/…/1525.png`, and inside it a JPEG: `read_image`
rejects such a thing, PIL demands a true name, and a checking eye sees «the file does not
open» where the picture is whole. The extension — is a label, put there by whoever
wrote the file, and it goes stale after a codec change; the start of a file cannot be wrong.

`file_check` answers «is the file intact» and checks the head against the expected
extension; this module — is the reverse question: «what is this if the label is worth nothing»,
and it shows the right name. The magic table is one for both — `FILE_CHECK_MAGIC`.
"""
import argparse
import os

from clacoto_tools.file_.file_check import FILE_CHECK_MAGIC

# The `file_check` registry turned around «head → format»: there the head is looked up by
# extension, here the head names the format. `apk` and `zip` — one magic, the format too
# is one; `webp` — is RIFF, and RIFF can be WAV too, so it is removed from the table and
# checked separately, by the `WEBP` mark at the ninth byte.
_EXT_BY_MAGIC: dict[bytes, str] = {}
for _ext, _magic in FILE_CHECK_MAGIC.items():
    if _ext != 'webp':
        _EXT_BY_MAGIC.setdefault(_magic, 'zip' if _ext == 'apk' else _ext)

# One format wrapped in two labels: `.jpeg` — the same JPEG, and `FILE_CHECK_MAGIC`
# counts them equal, so a label lie does not count. `apk` does not go here:
# by the module contract it is another label, and it is fixed to `.zip`.
_ALIASES = {'jpg': ('.jpg', '.jpeg')}

# Three formats that `file_check` lacks are here: their label also has to be
# guessable, and there is nothing to ask about them — the head is silent, only the signature.
_KINDS = tuple((magic, ext, ext) for magic, ext in _EXT_BY_MAGIC.items()) + (
    (b'BM', 'bmp', 'bmp'),
    (b'II*\x00', 'tif', 'tif'),
    (b'MM\x00*', 'tif', 'tif'),
)

_MIME = {'jpg': 'image/jpeg', 'png': 'image/png', 'gif': 'image/gif',
         'webp': 'image/webp', 'pdf': 'application/pdf', 'gz': 'application/gzip',
         'zip': 'application/zip', 'bmp': 'image/bmp', 'tif': 'image/tiff',
         'mp4': 'video/mp4', 'mov': 'video/quicktime', 'txt': 'text/plain',
         'html': 'text/html',
         'json': 'application/json'}


def file_kind(path: str) -> dict:
    """What this file actually is and whether the extension lies.

    Search: what this file actually is, format detected from magic bytes, does the extension lie about the file

    Args:
        path: the file on disk.

    Returns:
        {'path', 'kind', 'mime', 'ext', 'ok', 'suggest'}: `suggest` — the path with
        the right extension, if the current one lies (empty — it does not lie). For text
        the extension is not corrected: .txt/.md/.html read equal, there is nothing to argue about.

    Raises:
        FileNotFoundError: the file is not there.
    """
    with open(path, 'rb') as fh:
        head = fh.read(64)
    ext = os.path.splitext(path)[1].lower()
    kind = _sniff(head)
    if kind in ('txt', 'html', 'json'):
        return {'path': path, 'kind': kind, 'mime': _MIME[kind], 'ext': ext,
                'ok': True, 'suggest': ''}
    if not kind:
        return {'path': path, 'kind': 'binary', 'mime': 'application/octet-stream',
                'ext': ext, 'ok': True, 'suggest': ''}
    right = '.' + kind
    ok = ext in _ALIASES.get(kind, (right,))
    return {'path': path, 'kind': kind, 'mime': _MIME[kind], 'ext': ext, 'ok': ok,
            'suggest': '' if ok else (path[:-len(ext)] if ext else path) + right}


def _sniff(head: bytes) -> str:
    if head.startswith(b'RIFF') and head[8:12] == b'WEBP':
        return 'webp'
    if head[4:8] == b'ftyp':
        return 'mov' if head[8:12] in (b'qt  ', b'mqt ') else 'mp4'
    for magic, kind, _ in _KINDS:
        if head.startswith(magic):
            return kind
    body = head[3:] if head.startswith(b'\xef\xbb\xbf') else head
    probe = body.lstrip()
    if probe.startswith((b'<', b'{', b'[')) or _looks_text(head):
        if probe.startswith(b'{') or probe.startswith(b'['):
            return 'json'
        if probe[:5].lower() in (b'<!doc', b'<html', b'<?xml'):
            return 'html'
        if probe.startswith(b'<'):
            return 'txt'          # svg and other markup — into the text share
        return 'txt'
    return ''


def _looks_text(head: bytes) -> bool:
    first = head.split(b'\n', 1)[0]
    allowed = bytes(range(0x20, 0x7F)) + b'\t\r'
    return bool(first) and all(byte in allowed for byte in first[:48])


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='The real file format by the signature; the extension lie — as the ok field.')
    ap.add_argument('paths', nargs='+')
    ns = ap.parse_args()
    broken = 0
    for one in ns.paths:
        got = file_kind(one)
        mark = '' if got['ok'] else f"   !=  put {got['suggest']}"
        print(f"{one}: {got['kind']} ({got['mime']}){mark}")
        broken += not got['ok']
    raise SystemExit(1 if broken else 0)