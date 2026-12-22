"""`file_check` tests: placeholders, stumps and the extension swap — from bytes into tmp_path.

There are no live files: the file heads are assembled by hand, the expected hash is computed
right here with `hashlib`. The checking file touches the size and the hash for real —
exactly the way the docstring promises. The CLI — a smoke: the return code = the number of NOT-INTACT files.
"""
import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

from clacoto_tools.file_.file_check import file_check

REPO = Path(__file__).resolve().parents[2]

# heads of honest files: the same constants as in the magic table, plus a tail
HEADS = {'png': b'\x89PNG\r\n\x1a\n', 'jpg': b'\xff\xd8\xff\xe0',
         'gif': b'GIF89a', 'pdf': b'%PDF-1.7', 'zip': b'PK\x03\x04',
         'gz': b'\x1f\x8b\x08\x00', 'webp': b'RIFF\x10\x00\x00\x00WEBP'}


# ————— the absence and the placeholder —————

def test_file_check_missing_path_reports_no_file(tmp_path):
    """Neither a file, but a folder: `intact` False, zero size, «no file»."""
    folder = tmp_path / 'folder'
    folder.mkdir()
    for target in (tmp_path / 'ghost.png', folder):
        got = file_check(str(target))
        assert got == {'intact': False, 'bytes': 0, 'why': 'no file'}, target


def test_file_check_empty_file_is_placeholder(tmp_path):
    """A zero size — «placeholder»: that very stump from the lora story."""
    got = file_check(str(_put(tmp_path, 'face.png', b'')))
    assert got['intact'] is False and got['bytes'] == 0
    assert got['why'] == 'placeholder'


# ————— the head against the extension —————

def test_file_check_honest_files_are_intact(tmp_path):
    """Any extension from the table with an honest head passes silently."""
    for ext, head in HEADS.items():
        got = file_check(str(_put(tmp_path, f'ok.{ext}', (head + b'0' * 32)[:32])))
        assert got['intact'] is True and got['why'] == '', ext


def test_file_check_extension_case_is_ignored(tmp_path):
    """An uppercase extension — the same extension, not «not in the list»."""
    got = file_check(str(_put(tmp_path, 'IMG.PNG', b'\x89PNG\r\n\x1a\n' + b'0' * 16)))
    assert got['intact'] is True, got


def test_file_check_jpg_body_named_png_is_lie(tmp_path):
    """A JPEG inside .png: the head is not jpg/png — the content is not what the system thinks."""
    got = file_check(str(_put(tmp_path, 'lie.png', b'\xff\xd8\xff\xe0' + b'0' * 16)))
    assert got['intact'] is False and got['why'] == 'head is not png'
    assert got['bytes'] == 20


def test_file_check_webp_needs_marker_past_riff(tmp_path):
    """RIFF can be WAV: without the WEBP mark at the ninth byte the file is not webp."""
    got = file_check(str(_put(tmp_path, 'a.webp', b'RIFF\x10\x00\x00\x00WAVEfmt' + b'0' * 8)))
    assert got['intact'] is False and got['why'] == 'head is not webp'


def test_file_check_unknown_extension_passes_on_head(tmp_path):
    """No extension in the table — we do not invent a head: the file is intact."""
    got = file_check(str(_put(tmp_path, 'dump.bin', b'\x01\x02\x03\x04' * 4)))
    assert got['intact'] is True and got['why'] == ''


# ————— safetensors: the header length —————

def test_file_check_safetensors_whole_is_intact(tmp_path):
    """The 8-byte JSON length + the JSON itself + the weight — the file is exactly as it promises."""
    header = b'{"meta": {"v": 1}}'
    body = struct.pack('<Q', len(header)) + header + b'\x00' * 100
    got = file_check(str(_put(tmp_path, 'lora.safetensors', body)))
    assert got['intact'] is True and got['bytes'] == len(body), got


def test_file_check_safetensors_exact_without_payload_is_intact(tmp_path):
    """The boundary «not shorter than promised»: exactly 8 + the header length — still intact."""
    header = b'{}'
    body = struct.pack('<Q', len(header)) + header
    assert file_check(str(_put(tmp_path, 'm.safetensors', body)))['intact'] is True


def test_file_check_safetensors_truncated_is_stump(tmp_path):
    """A half-downloaded header — a «stump» with both numbers in the explanation."""
    header = b'{"meta": {"layers": 999}}'
    whole = struct.pack('<Q', len(header)) + header + b'\x00' * 100
    got = file_check(str(_put(tmp_path, 'half.safetensors', whole[:20])))
    assert got['intact'] is False and got['why'].startswith('stump')
    assert f'expects {8 + len(header)}' in got['why'] and 'the file is 20' in got['why']


def test_file_check_safetensors_rubbish_head_is_stump(tmp_path):
    """Even of the right size, but without `{` at the ninth byte — a stump, and a file <8 bytes too."""
    body = struct.pack('<Q', 16) + b'not-json-at-all' + b'0' * 8
    assert file_check(str(_put(tmp_path, 'r.safetensors', body)))['why'].startswith('stump')
    assert file_check(str(_put(tmp_path, 's.safetensors', b'1234')))['why'].startswith('stump')


# ————— mp4/mov: the first box —————

def test_file_check_mp4_checks_box_type_not_bytes(tmp_path):
    """ISO-BMFF: after 4 length bytes the box type waits; junk instead of it — a swap."""
    ok = b'\x00\x00\x00\x18' + b'ftyp' + b'isom' + b'0' * 16
    junk = b'\x00\x00\x00\x18' + b'junk' + b'isom' + b'0' * 16
    assert file_check(str(_put(tmp_path, 'a.mp4', ok)))['intact'] is True
    assert file_check(str(_put(tmp_path, 'b.mov', b'\x00\x00\x00\x08moov' + b'0' * 16)))['intact'] is True
    got = file_check(str(_put(tmp_path, 'c.mp4', junk)))
    assert got['intact'] is False and got['why'] == 'head is not mp4'


# ————— the size and the hash —————

def test_file_check_size_mismatch_names_both_numbers(tmp_path):
    """Expected 10, got 5 — both numbers in `why`; a true size is silent."""
    p = str(_put(tmp_path, 'f.bin', b'12345'))
    assert file_check(p, size=len(b'12345'))['intact'] is True
    got = file_check(p, size=10)
    assert got['intact'] is False and got['why'] == 'size 5 ≠ expected 10'


def test_file_check_hash_match_and_mismatch(tmp_path):
    """The hash is checked as a stream and only when set; a mismatch is named."""
    content = b'weights-' * 300_000          # more than a chunk: the path through the while
    p = str(_put(tmp_path, 'w.bin', content))
    good = hashlib.sha256(content).hexdigest()
    assert file_check(p, sha256=good)['intact'] is True
    assert file_check(p, sha256='0' * 64)['why'] == 'hash does not match'


def test_file_check_first_finding_wins(tmp_path):
    """The size and the hash both missed — the first finding is named, not both at once."""
    p = str(_put(tmp_path, 'f.bin', b'12345'))
    assert file_check(p, size=10, sha256='0' * 64)['why'].startswith('size')


# ————— the CLI —————

def test_file_check_cli_exit_code_counts_broken(tmp_path):
    """The return code — the number of NOT-INTACT files: two broken of three give 2, the lines are marked."""
    good = _put(tmp_path, 'a.jpg', b'\xff\xd8\xff\xe0' + b'0' * 16)
    bad = _put(tmp_path, 'b.png', b'')
    proc = subprocess.run(
        [sys.executable, '-m', 'clacoto_tools.file_.file_check', str(good), str(bad),
         str(tmp_path / 'missing.gif')],
        cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)}, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 2, proc.stderr
    assert proc.stdout.count('NOT INTACT') == 2 and 'intact ' in proc.stdout


def test_file_check_cli_json_rows_have_shape(tmp_path):
    """`--json`: a list of rows with path/intact/bytes/why — machine parsing."""
    p = _put(tmp_path, 'z.txt', b'plain body')
    proc = subprocess.run(
        [sys.executable, '-m', 'clacoto_tools.file_.file_check', str(p), '--size', '99', '--json'],
        cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)}, capture_output=True, text=True, timeout=60)
    [row] = json.loads(proc.stdout)
    assert proc.returncode == 1
    assert row['path'] == str(p) and row['intact'] is False and row['bytes'] == 10
    assert row['why'].startswith('size')


def _put(tmp_path, name, body):
    p = tmp_path / name
    p.write_bytes(body)
    return p