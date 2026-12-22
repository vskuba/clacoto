"""`file_kind` tests: the real format by the first bytes and the extension lie — offline.

Files are assembled by bytes into `tmp_path`: the head names the format, the label is not trusted.
Separately — the text family (its extension is never corrected).
"""
import pytest

from clacoto_tools.file_.file_kind import file_kind

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 24
JPG = b'\xff\xd8\xff\xe0' + b'\x00' * 24
GIF = b'GIF89a' + b'\x00' * 24
BMP = b'BM' + b'\x00' * 28
TIF_LE = b'II*\x00' + b'\x00' * 24
TIF_BE = b'MM\x00*' + b'\x00' * 24
ZIP = b'PK\x03\x04' + b'\x00' * 24
WEBP = b'RIFF\x10\x00\x00\x00WEBPVP8 '
WAVE = b'RIFF\x10\x00\x00\x00WAVEfmt '
MP4 = b'\x00\x00\x00\x18ftypmvis' + b'\x00' * 16
MOV = b'\x00\x00\x00\x14ftypqt  ' + b'\x00' * 16
PDF = b'%PDF-1.7' + b'\x00' * 24


# ————— the label lies: the format is named by the bytes —————

def test_file_kind_jpeg_named_png_says_jpg_and_suggests(tmp_path):
    """The frame from the docstring: placed as .png, but inside is a JPEG — the right path with .jpg."""
    path = _put(tmp_path, '1525.png', JPG)
    got = file_kind(path)
    assert got['kind'] == 'jpg' and got['mime'] == 'image/jpeg'
    assert got['ok'] is False and got['ext'] == '.png'
    assert got['suggest'] == str(tmp_path / '1525.jpg')


def test_file_kind_honest_files_pass(tmp_path):
    """An honest «label — head» pair: ok True, nothing to correct."""
    for name, body in [('a.png', PNG), ('b.jpg', JPG), ('c.gif', GIF), ('d.bmp', BMP),
                       ('e.tif', TIF_LE), ('f.tif', TIF_BE), ('g.zip', ZIP),
                       ('h.webp', WEBP), ('i.mp4', MP4), ('j.pdf', PDF)]:
        got = file_kind(_put(tmp_path, name, body))
        assert got['ok'] is True and got['suggest'] == '', name


def test_file_kind_uppercase_extension_is_not_a_lie(tmp_path):
    """.JPG — the same jpg: the extension is compared without case."""
    assert file_kind(_put(tmp_path, 'A.JPG', JPG))['ok'] is True


def test_file_kind_honest_jpeg_extension_is_not_flagged(tmp_path):
    """.jpeg — a lawful JPEG extension, one must check against both, not one."""
    got = file_kind(_put(tmp_path, 'photo.jpeg', JPG))
    assert got['ok'] is True and got['suggest'] == ''


def test_file_kind_quicktime_brand_is_mov_not_mp4(tmp_path):
    """A `.mov` with the QuickTime `ftypqt  ` brand is honest; a `.mp4` label would be corrected."""
    got = file_kind(_put(tmp_path, 'clip.mov', MOV))
    assert got['kind'] == 'mov' and got['mime'] == 'video/quicktime'
    assert got['ok'] is True and got['suggest'] == ''
    wrong = file_kind(_put(tmp_path, 'clip.mp4', MOV))
    assert wrong['kind'] == 'mov' and wrong['ok'] is False
    assert wrong['suggest'] == str(tmp_path / 'clip.mov')


def test_file_kind_mp4_named_avi_suggests_mp4(tmp_path):
    """The format is named by the ftyp box, whatever the label is signed."""
    path = _put(tmp_path, 'clip.avi', MP4)
    got = file_kind(path)
    assert got['kind'] == 'mp4' and got['mime'] == 'video/mp4'
    assert got['suggest'] == str(tmp_path / 'clip.mp4')


def test_file_kind_riff_without_webp_is_binary(tmp_path):
    """RIFF without WEBP — not webp: WAV is not in the registry, octet-stream remains, ok."""
    got = file_kind(_put(tmp_path, 'sound.webp', WAVE))
    assert got['kind'] == 'binary' and got['mime'] == 'application/octet-stream'
    assert got['ok'] is True and got['suggest'] == ''


def test_file_kind_apk_shares_zip_kind(tmp_path):
    """apk and zip — one format by the module contract: kind zip, the label is corrected to .zip."""
    got = file_kind(_put(tmp_path, 'app.apk', ZIP))
    assert got['kind'] == 'zip' and got['ok'] is False
    assert got['suggest'] == str(tmp_path / 'app.zip')


def test_file_kind_no_extension_binary_gets_suggestion(tmp_path):
    """A file without a label — not «ok by default»: the suggested extension is invented."""
    path = _put(tmp_path, 'photo', JPG)
    got = file_kind(path)
    assert got['ok'] is False and got['ext'] == ''
    assert got['suggest'] == path + '.jpg'


def test_file_kind_empty_file_is_binary_but_ok(tmp_path):
    """A placeholder is named by nothing: kind binary, there is nothing to argue with the label about."""
    got = file_kind(_put(tmp_path, 'e.png', b''))
    assert got['kind'] == 'binary' and got['ok'] is True and got['suggest'] == ''


# ————— the text family: the extension is never corrected —————

def test_file_kind_text_family_never_corrected(tmp_path):
    """.txt/.json/.html read equal: ok True and empty suggest, even with a .png label."""
    cases = [('x.png', b'hello, world\nsecond line\n', 'txt', 'text/plain'),
             ('y.png', b'{"a": 1}', 'json', 'application/json'),
             ('z.bin', b'[1, 2, 3]', 'json', 'application/json'),
             ('w.png', b'<!DOCTYPE html><p>hi</p>', 'html', 'text/html')]
    for name, body, kind, mime in cases:
        got = file_kind(_put(tmp_path, name, body))
        assert (got['kind'], got['ok'], got['suggest'], got['mime']) == \
            (kind, True, '', mime), name


def test_file_kind_bom_does_not_hide_json(tmp_path):
    """The BOM is cut before parsing: a JSON in UTF-8 with a mark — is still json."""
    got = file_kind(_put(tmp_path, 'b.bin', b'\xef\xbb\xbf{"a": 1}'))
    assert got['kind'] == 'json' and got['ok'] is True


def test_file_kind_svg_is_txt_but_xml_is_html(tmp_path):
    """Markup without a doctype — the text share; `<?xml` and `<html` — the html share."""
    assert file_kind(_put(tmp_path, 's.bin', b'<svg xmlns="x"><rect/></svg>'))['kind'] == 'txt'
    assert file_kind(_put(tmp_path, 'v.bin', b'<?xml version="1.0"?><a/>'))['kind'] == 'html'


def test_file_kind_printable_first_line_is_txt(tmp_path):
    """No signature, but the first line is printable — this is text, not binary."""
    got = file_kind(_put(tmp_path, 'data.csv', b'name\tsize\r\na,1\x00\x01\x02'))
    assert got['kind'] == 'txt' and got['ok'] is True


def test_file_kind_unrecognized_bytes_are_binary(tmp_path):
    """Rubbish bytes: neither text, nor a format — octet-stream without a label correction."""
    got = file_kind(_put(tmp_path, 'q.bin', b'\x00\x01\x02\xff\xfe\x00\x9c'))
    assert got['kind'] == 'binary' and got['mime'] == 'application/octet-stream'


def test_file_kind_missing_file_raises(tmp_path):
    """The file is not there — FileNotFoundError, not a silent binary."""
    with pytest.raises(FileNotFoundError):
        file_kind(str(tmp_path / 'ghost.png'))


def _put(tmp_path, name, body):
    p = tmp_path / name
    p.write_bytes(body)
    return str(p)