"""Is the file intact: not a placeholder, not a stump, the head matches the extension.

Search: is the file intact not a placeholder, empty file passed the existence check, file head matches its extension
Documentation: file_check

Marina's fiasco began with a stump: the trainer left `marina_face.safetensors` at 0
bytes, the worker checked `is_file()` — and an empty file showed up as a trained lora.
`is_file()` answers «the file is there», not «the file is whole»; here is the second
question in one call: is it non-empty, does the magic head match the extension, do the
weight and the hash — match the expectation.

What exactly is caught:
* a placeholder (0 bytes) — that very stump;
* a stump sideways: for `.safetensors` the first 8 bytes are the JSON header length, and
  the file is shorter than the header promises — half downloaded;
* an extension swap: a jpg with a PNG head — the content is not what the system thinks.
"""
import argparse
import hashlib
import struct

# the magic head by extension; not in the list — only size/hash is checked
FILE_CHECK_MAGIC = {'jpg': b'\xff\xd8\xff', 'jpeg': b'\xff\xd8\xff',
                    'png': b'\x89PNG', 'gif': b'GIF8', 'webp': b'RIFF',
                    'pdf': b'%PDF-', 'gz': b'\x1f\x8b', 'zip': b'PK\x03\x04',
                    'apk': b'PK\x03\x04'}

# How many head bytes we read. Sixteen is enough for everyone: the longest magic
# (`RIFF` + 4 length bytes + `WEBP`) and the ISO-BMFF box of mp4/mov, where the type
# sits after four length bytes and therefore does not fit into the magic table.
FILE_CHECK_HEAD = 16

# The piece of streaming read for the hash check: a weight file can be near ten
# gigabytes, and `read_bytes()` on it would kill the process (a measurement: a 420 MB
# file — 415 MB RSS). A megabyte — the compromise between the syscall count and memory.
FILE_CHECK_CHUNK = 1 << 20


def file_check(path: str, size: int = 0, sha256: str = '') -> dict:
    """Is the file intact: non-empty, the head matches the extension, the bytes match the expected.

    Search: check the file is intact, non-empty with matching magic bytes, zero byte artifact caught

    Args:
        path: the path to the file.
        size: the expected size (0 — do not check).
        sha256: the expected content hash (empty — do not check).

    Returns:
        {'intact': bool, 'bytes': int, 'why': str}: `why` — the first finding
        ('no file', 'placeholder', 'stump: …', 'head is not …', 'size …',
        'hash does not match'); empty when the file is intact.

    ⚠ The file is **not read** entirely into memory: the size is taken by `stat`, the head —
    by the first 16 bytes, the hash is counted as a stream. Otherwise the weight check breaks
    on the same thing its user would break on: a 420-megabyte file raised the process
    RSS from 14 to 415 MB, and loras come bigger too.

    ⚠ The hash — the only thing that reads the whole file, and only when `sha256` is set.
    """
    from pathlib import Path
    p = Path(path)
    if not p.is_file():
        return {'intact': False, 'bytes': 0, 'why': 'no file'}
    n = p.stat().st_size
    with open(p, 'rb') as fh:
        head = fh.read(FILE_CHECK_HEAD)
    ext = p.suffix.lower().lstrip('.')
    why = ''
    if n == 0:
        why = 'placeholder'
    elif ext == 'safetensors':
        length = struct.unpack('<Q', head[:8])[0] if n >= 8 else 0
        if n < 8 or not length or head[8:9] != b'{' or n < 8 + length:
            why = f'stump: the header expects {8 + length} bytes, the file is {n}'
    elif ext in ('mp4', 'mov'):
        # ISO-BMFF: 4 bytes of the box length, then the type. The first box is almost always
        # `ftyp`; checking the 4 length bytes themselves is pointless — they can be anything.
        if head[4:8] not in (b'ftyp', b'moov', b'mdat', b'free', b'skip'):
            why = f'head is not {ext}'
    else:
        magic = FILE_CHECK_MAGIC.get(ext, b'')
        if magic and not head.startswith(magic):
            why = f'head is not {ext}'
        elif ext == 'webp' and head[8:12] != b'WEBP':
            why = 'head is not webp'
    if not why and size and n != size:
        why = f'size {n} ≠ expected {size}'
    if not why and sha256 and _sha256(p) != sha256:
        why = 'hash does not match'
    return {'intact': not why, 'bytes': n, 'why': why}


# ── implementation details ──

def _sha256(path) -> str:
    """The file hash as a stream: the only place that reads it entirely."""
    digest = hashlib.sha256()
    with open(path, 'rb') as fh:
        while chunk := fh.read(FILE_CHECK_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Is the file intact: a placeholder, a stump, an extension swap, '
                    'the size and the hash against the expected ones.')
    ap.add_argument('files', nargs='+', help='the files (the shell expands glob)')
    ap.add_argument('--size', type=int, default=0, help='the expected size')
    ap.add_argument('--sha', default='', help='the expected sha256')
    ap.add_argument('--json', action='store_true',
                    help='the machine output instead of the human one')
    ns = ap.parse_args()
    # The return code — the number of NOT-INTACT files: `file_check x && further`
    # is read by the code, not by parsing a «NOT INTACT» line from the output.
    broken = 0
    rows = []
    for f in ns.files:
        r = file_check(f, ns.size, ns.sha)
        broken += 0 if r['intact'] else 1
        rows.append({'path': f, **r})
        if not ns.json:
            print(f'{"intact" if r["intact"] else "NOT INTACT"} {f}: {r["bytes"]} bytes '
                  f'{r["why"]}'.rstrip())
    if ns.json:
        import json
        print(json.dumps(rows, ensure_ascii=False))
    # The ceiling 125: a process return code lives in a byte, and exactly 256
    # not-intact files would give «success». The exact number — in the output, the code has enough «some».
    raise SystemExit(min(broken, 125))