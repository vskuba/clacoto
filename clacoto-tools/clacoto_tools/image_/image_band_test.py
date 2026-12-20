"""Locator bands: where the wanted color plate lies in the frame.

The scan here is real — rows are walked pixel by pixel — so the tests measure
the scanner's arithmetic, not mock calls: the band borders, the share of
matching points, the stitching of adjacent rows, the `pad` extension and the
clamps at the frame edge. The frame is assembled in memory (`PIL.Image.new`),
crop files go only to `tmp_path`: tests do not write to disk.
"""

from PIL import Image

from clacoto_tools.image_.image_band import image_band_crop, image_band_find

BEIGE = (240, 234, 216)
OTHER = (250, 250, 250)

WIDE, TALL = 80, 40


def test_band_row_matches_by_color():
    """A row of the wanted color is a band, foreign neighbouring rows do not join it."""
    assert image_band_find(_canvas([5, 6, 7, 8, 20, 21, 22, 23]), BEIGE) == [(5, 8), (20, 23)]


def test_band_wrong_color_finds_nothing():
    """Another reference — an empty list: the band is sought by color, not by contrast."""
    assert image_band_find(_canvas([5, 6, 7, 8]), (10, 20, 30)) == []


def test_band_tolerance_absorbs_near_colors():
    """A color within `tol` is the same plate: JPEG dithers around it by units."""
    im = _canvas([5, 6, 7, 8], color=(244, 231, 213))
    assert image_band_find(im, BEIGE, tol=(6, 6, 6)) == [(5, 8)]
    assert image_band_find(im, BEIGE, tol=(0, 0, 0)) == []


def test_band_ratio_decides_whether_row_is_band():
    """The matching-point share decides: half a row — is it a band or not anymore."""
    im = Image.new('RGB', (WIDE, TALL), OTHER)
    for y in (10, 11, 12, 13):
        for x in range(WIDE // 2):
            im.putpixel((x, y), BEIGE)
    assert image_band_find(im, BEIGE, ratio=0.5) == [(10, 13)]
    assert image_band_find(im, BEIGE, ratio=0.9) == []


def test_band_y_step_merges_gap_within_two_steps():
    """Neighbouring rows one sampler step apart — one band."""
    assert image_band_find(_canvas([5, 7]), BEIGE, min_height=1) == [(5, 7)]


def test_band_y_step_splits_distant_rows():
    """A hole bigger than two steps — two bands, not one stretched."""
    assert image_band_find(_canvas([5, 6, 9, 10]), BEIGE) == [(5, 6), (9, 10)]


def test_band_coarse_y_step_blurs_boundary_by_step():
    """The `y_step` stride draws no nonexistent borders: skipped rows join the band."""
    assert image_band_find(_canvas([5, 6, 9, 10]), BEIGE, y_step=2) == [(6, 10)]


def test_band_min_height_drops_noise_rows():
    """A single noise row is cut off, with `min_height=1` it is visible."""
    rows = [3, 30, 31, 32, 33, 34]
    assert image_band_find(_canvas(rows), BEIGE) == [(30, 34)]
    assert image_band_find(_canvas(rows), BEIGE, min_height=1) == [(3, 3), (30, 34)]


def test_band_pad_widens_and_clamps_to_frame():
    """`pad` extends the band and does not leave the frame: the bottom plate is clipped."""
    assert image_band_find(_canvas([5, 6, 7, 8, 20, 21, 22, 23]), BEIGE, pad=3) == [(2, 11), (17, 26)]
    assert image_band_find(_canvas([37, 38, 39]), BEIGE, pad=5) == [(32, TALL - 1)]


def test_band_path_and_image_answer_same(tmp_path):
    """A path and an opened image — one answer: `src` is accepted either way."""
    im = _canvas([12, 13, 14])
    path = tmp_path / 'frame.png'
    im.save(str(path))
    assert image_band_find(str(path), BEIGE) == image_band_find(im, BEIGE) == [(12, 14)]


def test_band_crop_writes_numbered_files(tmp_path):
    """Each band is a numbered file; the crop equals the band in height and the frame in width."""
    out = tmp_path / 'b'
    got = image_band_crop(_canvas([5, 6, 7, 8, 20, 21, 22, 23]), str(out),
                          color=BEIGE)
    assert got['ok'] is True
    assert got['bands'] == [(5, 8), (20, 23)]
    assert [str(p) for p in got['files']] == [f'{out}_01.png', f'{out}_02.png']
    for path, (_, last) in zip(got['files'], got['bands']):
        crop = Image.open(path)
        assert crop.size == (WIDE, 4)
        assert crop.getpixel((0, 0)) == crop.getpixel((WIDE - 1, 3)) == BEIGE


def test_band_crop_pad_grows_files(tmp_path):
    """A crop with `pad` is wider than the band by `2 * pad` — exactly what the scanner returned."""
    got = image_band_crop(_canvas([20, 21, 22, 23]), str(tmp_path / 'p'),
                          color=BEIGE, pad=3)
    assert got['bands'] == [(17, 26)]
    assert Image.open(got['files'][0]).size == (WIDE, 10)


def test_band_crop_without_bands_reports_not_ok(tmp_path):
    """No bands at all — `ok: False` and no files: a silently empty list is no answer here."""
    got = image_band_crop(_canvas([5, 6]), str(tmp_path / 'none'), color=(1, 2, 3))
    assert got == {'ok': False, 'bands': [], 'files': []}
    assert list(tmp_path.iterdir()) == []


def test_band_crop_format_and_ext_name_files(tmp_path):
    """`fmt` sets the format and extension, `ext` overrides the extension."""
    jpeg = image_band_crop(_canvas([5, 6, 7, 8]), str(tmp_path / 'j'), fmt='jpeg',
                           color=BEIGE)
    assert jpeg['files'][0].endswith('_01.jpeg')
    png = image_band_crop(_canvas([5, 6, 7, 8]), str(tmp_path / 'k'), fmt='jpeg',
                          ext='jpg', color=BEIGE)
    assert png['files'][0].endswith('_01.jpg')


def _canvas(rows=(), wide=WIDE, tall=TALL, color=BEIGE, ground=OTHER):
    """A `wide`x`tall` frame where the `rows` rows are filled with `color`, the rest is `ground`."""
    im = Image.new('RGB', (wide, tall), ground)
    for y in rows:
        for x in range(wide):
            im.putpixel((x, y), color)
    return im
