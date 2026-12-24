"""Tests for `clacoto_tools.video.video`: frame cutting, crop geometry, turn duplicates, output — offline.

ffmpeg/ffprobe are faked (`subprocess.run`, `shutil.which`), the YuNet model is a
file in `tmp_path`, the detector is a double: what is checked is our own logic
(frame timings, the filter line, duplicate cutting, sorting by quality,
paths/sheet, CLI parsing), not live video. Real cv2 only draws synthetic frames
and computes crops — CPU, no disk but `tmp_path`.
"""
import subprocess
from pathlib import Path

import numpy as np
import pytest

import clacoto_tools.video.video as video
from clacoto_tools.video.video import (_drop_same_turns, _face_crop, _iou, _yunet_faces,
                           video_duration, video_faces, video_frames, video_main)


# ————— ffprobe: duration —————

def test_duration_parses_probe_seconds(monkeypatch):
    """Seconds from ffprobe stdout; the request is built from the file."""
    seen = {}

    def run(cmd, **kw):
        seen['cmd'] = cmd
        return subprocess.CompletedProcess(cmd, 0, stdout='123.456\n', stderr='')

    monkeypatch.setattr(video.subprocess, 'run', run)
    assert video_duration('a/b.mp4') == 123.456
    assert seen['cmd'][0] == 'ffprobe' and str(seen['cmd'][-1]) == 'a/b.mp4'


def test_duration_unreadable_is_zero(monkeypatch):
    """Empty output and `N/A` — ffmpeg does not see the file: 0.0, not an exception."""
    for stdout in ('', 'N/A'):
        monkeypatch.setattr(video.subprocess, 'run',
                            lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout=stdout, stderr=''))
        assert video_duration('broken.mp4') == 0.0, stdout


# ————— ffmpeg: cutting frames —————


def test_frames_without_ffmpeg_returns_empty(monkeypatch):
    """No ffmpeg binary — an empty list, we launch nothing."""
    monkeypatch.setattr(video.shutil, 'which', lambda name: None)
    monkeypatch.setattr(video.subprocess, 'run',
                        lambda *a, **k: pytest.fail('ffmpeg called but absent'))
    assert video_frames('v.mp4') == []


def test_frames_ffmpeg_error_returns_empty(monkeypatch, tmp_path):
    """ffmpeg returned a nonzero code — no frames, an empty list."""
    video_file = tmp_path / 'v.mp4'
    video_file.write_bytes(b'')
    _fake_ffmpeg(monkeypatch, [_touch], rc=1)
    assert video_frames(video_file) == []


def test_frames_sec_maps_frame_number_to_time(monkeypatch, tmp_path):
    """Frame N lies at second (N-1)·every; the list is sorted by name (time too)."""
    video_file = tmp_path / 'v.mp4'
    video_file.write_bytes(b'')
    _fake_ffmpeg(monkeypatch, [_touch, _touch, _touch])
    got = video_frames(video_file, every_sec=2.0, out=str(tmp_path / 'f'))
    assert [r['sec'] for r in got] == [0.0, 2.0, 4.0]
    assert [Path(r['path']).name for r in got] == ['f_0001.jpg', 'f_0002.jpg', 'f_0003.jpg']
    assert all(Path(r['path']).is_file() for r in got)


def test_frames_every_builds_fps_filter(monkeypatch, tmp_path):
    """The cutting step lives in the `fps=1/every` filter: 0.5 s → 2 frames/s, 4 s → 0.25."""
    video_file = tmp_path / 'v.mp4'
    video_file.write_bytes(b'')
    for every, fps in ((0.5, 'fps=2.0'), (4.0, 'fps=0.25')):
        calls = _fake_ffmpeg(monkeypatch, [_touch])
        video_frames(video_file, every_sec=every, out=str(tmp_path / f'f{every}'))
        assert calls[-1][calls[-1].index('-vf') + 1] == fps


def test_frames_width_scales_render(monkeypatch, tmp_path):
    """`width` adds `scale=W:-1`, without it the filter is cleaner."""
    video_file = tmp_path / 'v.mp4'
    video_file.write_bytes(b'')
    calls = _fake_ffmpeg(monkeypatch, [_touch])
    video_frames(video_file, out=str(tmp_path / 'a'), width=640)
    assert calls[-1][calls[-1].index('-vf') + 1] == 'fps=0.5,scale=640:-1'
    video_frames(video_file, out=str(tmp_path / 'b'))
    assert calls[-1][calls[-1].index('-vf') + 1] == 'fps=0.5'


def test_frames_default_dir_named_after_video(monkeypatch, tmp_path):
    """Without `out` frames go to `<video>.frames/` next to the file, the directory is made itself."""
    video_file = tmp_path / 'movie.mp4'
    video_file.write_bytes(b'')
    _fake_ffmpeg(monkeypatch, [_touch])
    got = video_frames(video_file)
    assert len(got) == 1
    assert Path(got[0]['path']).parent == tmp_path / 'movie.mp4.frames'
    assert (tmp_path / 'movie.mp4.frames').is_dir()


def test_frames_stale_renders_removed(monkeypatch, tmp_path):
    """The past cut does not mix with the new one: old `f_*.jpg` are erased before the launch."""
    video_file = tmp_path / 'v.mp4'
    video_file.write_bytes(b'')
    out = tmp_path / 'f'
    (out).mkdir(parents=True)
    (out / 'f_9999.jpg').write_bytes(b'stale')
    _fake_ffmpeg(monkeypatch, [_touch, _touch])
    got = video_frames(video_file, out=str(out))
    assert not (out / 'f_9999.jpg').exists()
    assert len(got) == 2 and 'f_9999' not in repr(got)


# ————— geometry: IoU and crops —————

def test_iou_identical_disjoint_and_partial():
    """Identical boxes — 1, non-overlapping — 0, half coverage — a third."""
    assert _iou((10, 10, 50), (10, 10, 50)) == 1.0
    assert _iou((0, 0, 10), (10, 0, 10)) == 0.0        # edges touching — not an overlap
    assert _iou((0, 0, 10), (100, 100, 10)) == 0.0
    assert _iou((0, 0, 10), (5, 0, 10)) == pytest.approx(50 / 150)


def test_iou_degenerate_boxes_no_crash():
    """A zero box side — 0.0, not a division by zero."""
    assert _iou((0, 0, 0), (0, 0, 0)) == 0.0
    assert _iou((0, 0, 0), (5, 5, 10)) == 0.0


def test_same_turn_dup_keeps_higher_score():
    """The same turn in a neighboring frame — only the best-quality frame stays."""
    a, b = _found(0.0, (10, 10, 90), 50), _found(2.0, (10, 10, 90), 80)
    assert _drop_same_turns([a, b]) == [b]


def test_same_turn_lower_duplicate_after_best_dropped():
    """A worse duplicate after the best — quiet: the best is not replaced."""
    a, b = _found(0.0, (10, 10, 90), 80), _found(2.0, (10, 10, 90), 50)
    assert _drop_same_turns([a, b]) == [a]


def test_same_turn_equal_score_keeps_first():
    """An equal score — no swap: the first stays (strict comparison)."""
    a, b = _found(0.0, (10, 10, 90), 70), _found(2.0, (10, 10, 90), 70)
    assert _drop_same_turns([a, b]) == [a]


def test_other_turn_or_far_frame_kept_whole():
    """Another turn (low IoU) or a far frame — not a duplicate, both stay."""
    near_turn = _found(0.0, (0, 0, 100), 50)
    other_place = _found(2.0, (60, 0, 100), 50)       # IoU = 4000/16000 < 0.6
    far_same_place = _found(4.0, (0, 0, 100), 50)     # past the 2.5 s window
    kept = _drop_same_turns([near_turn, other_place, far_same_place])
    assert kept == [near_turn, other_place, far_same_place]


def test_crop_centered_square_shifted_up():
    """The crop is a square around the face, the center shifted up by 10% of the side (forehead+chin)."""
    img = _textured()
    crop, sharp = _face_crop(cv2, img, (100, 100, 20, 20), 44)
    # cx=110, cy=int(110-4.4)=105 ⇒ the window y 83..127, x 88..132
    assert crop is not None and crop.shape == (44, 44, 3)
    assert np.array_equal(crop, img[83:127, 88:132])
    assert sharp > 0


def test_crop_clipped_at_frame_edge(monkeypatch, tmp_path):
    """A face at the frame corner — what there is, no refusal: the crop is cut at the edge."""
    img = _textured()
    crop, sharp = _face_crop(cv2, img, (0, 0, 20, 20), 44)
    # cx=10, cy=5 ⇒ y 0..27, x 0..32 — the square stayed in, but trimmed
    assert crop is not None and crop.shape == (27, 32, 3)


def test_crop_outside_frame_is_none():
    """Past the frame or the sliver is under 16 px — None and zero sharpness."""
    img = _textured()
    assert _face_crop(cv2, img, (5000, 5000, 20, 20), 44) == (None, 0.0)
    assert _face_crop(cv2, img, (197, 197, 20, 20), 44) == (None, 0.0)  # a 15 px sliver


# ————— the YuNet detector: the model and parsing rows —————


def test_yunet_reuses_cached_model(monkeypatch, tmp_path):
    """The model on disk — no download, detector rows come back as they are."""
    p = _model_at(monkeypatch, tmp_path)
    monkeypatch.setattr(video.urllib.request, 'urlretrieve',
                        lambda *a, **k: pytest.fail('model re-downloaded'))
    cv2f = _FakeCv2([[1.0, 2.0, 30.0, 30.0, 0.9]])
    rows = _yunet_faces(cv2f, _textured(60))
    assert rows == [[1.0, 2.0, 30.0, 30.0, 0.9]]
    assert cv2f.dets[0].sizes == [(60, 60)]  # the frame size is passed to the detector


def test_yunet_downloads_model_when_absent(monkeypatch, tmp_path):
    """No model — we download once into the model cache directory (here — into tmp), creating it."""
    got = {}
    p = _model_at(monkeypatch, tmp_path, name='fresh.onnx', exists=False)

    def fake_retrieve(url, dst):
        got['url'] = url
        Path(dst).write_bytes(b'onnx')

    monkeypatch.setattr(video.urllib.request, 'urlretrieve', fake_retrieve)
    _yunet_faces(_FakeCv2([]), _textured(60))
    assert got['url'] == video.YUNET_URL and p.is_file()


def test_yunet_falls_back_to_old_cache(monkeypatch, tmp_path):
    """The model is already downloaded into the old home cache — we bypass downloading: the detector reads it."""
    monkeypatch.setattr(video, 'YUNET_PATH', tmp_path / 'cache' / 'yunet2023.onnx')
    old = tmp_path / 'old-cache' / 'yunet2023.onnx'
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_bytes(b'onnx')
    monkeypatch.setattr(video, 'YUNET_PATH_OLD', old)
    monkeypatch.setattr(video.urllib.request, 'urlretrieve',
                        lambda *a, **k: pytest.fail('re-downloaded despite old cache'))
    cv2f = _FakeCv2([])
    _yunet_faces(cv2f, _textured(60))
    assert cv2f.models == [str(old)]


def test_yunet_model_dirs_from_home(tmp_path, monkeypatch):
    """The model cache is `~/.cache/clacoto/models`, the old home cache — read only."""
    import importlib
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))     # Path.home() in case of a windows host
    try:
        fresh = importlib.reload(video)
        assert fresh.YUNET_PATH == tmp_path / '.cache' / 'clacoto' / 'models' / 'yunet2023.onnx'
        assert fresh.YUNET_PATH_OLD == tmp_path / '.dsh' / 'models' / 'yunet2023.onnx'
    finally:
        monkeypatch.undo()
        importlib.reload(video)


def test_yunet_no_faces_is_empty(monkeypatch, tmp_path):
    """The detector returned None instead of rows — an empty list, not TypeError."""
    _model_at(monkeypatch, tmp_path)
    monkeypatch.setattr(video.urllib.request, 'urlretrieve', lambda *a: pytest.fail('download'))
    assert _yunet_faces(_FakeCv2(None), _textured(60)) == []


# ————— video_faces: the whole path on synthetics —————


def test_faces_dedupes_and_ranks_best(monkeypatch, tmp_path):
    """A duplicate turn from a neighbor frame collapses into the best, sorted by quality, the sheet on the first."""
    out = tmp_path / 'faces'
    vfile = _faces_env(
        monkeypatch, tmp_path,
        patches_per_frame=[[(100, 100, 60)], [], [(400, 90, 70)], [(300, 200, 20)]],
        rows_per_frame=[[(100, 100, 60, 60, 0.9)], [(100, 100, 60, 60, 0.9)],
                        [(400, 90, 70, 70, 0.9)], [(300, 200, 20, 20, 0.9)]])
    rows = video_faces(vfile, str(out), 2.0)

    # frame 1 — the same box but blurred: a duplicate, the sharp frame 0 stays; a small face (20 px) — out
    assert {r['sec'] for r in rows} == {0.0, 4.0}
    assert all(r['score'] > 0 for r in rows)
    assert [r['score'] for r in rows] == sorted([r['score'] for r in rows], reverse=True)
    for i, r in enumerate(rows):
        assert Path(r['path']) == out / f'crop_{i:03d}.jpg' and Path(r['path']).is_file()
        assert cv2.imread(r['path']).shape == (video.VIDEO_FACES_SIZE, video.VIDEO_FACES_SIZE, 3)
    assert rows[0]['sheet'] == str(out / 'faces_sheet.jpg')
    assert rows[1]['sheet'] == '' and (out / 'faces_sheet.jpg').is_file()


def test_faces_top_limits_crops(monkeypatch, tmp_path):
    """`top` — the ceiling of crop count; extra faces do not reach the sheet."""
    out = tmp_path / 'faces'
    vfile = _faces_env(
        monkeypatch, tmp_path,
        patches_per_frame=[[(100, 100, 60)], [], [(400, 90, 70)]],
        rows_per_frame=[[(100, 100, 60, 60, 0.9)], [(100, 100, 60, 60, 0.9)],
                        [(400, 90, 70, 70, 0.9)]])
    rows = video_faces(vfile, str(out), 2.0, top=1)
    assert len(rows) == 1 and (out / 'crop_000.jpg').is_file()
    assert not (out / 'crop_001.jpg').exists()


def test_faces_none_found_no_sheet(monkeypatch, tmp_path):
    """Not a single face — an empty list and no sheets at all."""
    out = tmp_path / 'faces'
    vfile = _faces_env(monkeypatch, tmp_path,
                       patches_per_frame=[[], []], rows_per_frame=[None, None])
    assert video_faces(vfile, str(out), 2.0) == []
    assert not (out / 'faces_sheet.jpg').exists()


def test_faces_default_dir_next_to_video(monkeypatch, tmp_path):
    """Without `out` crops and the sheet live in `<video>.faces/` next to the video."""
    vfile = _faces_env(monkeypatch, tmp_path,
                       patches_per_frame=[[(100, 100, 60)]],
                       rows_per_frame=[[(100, 100, 60, 60, 0.9)]])
    [row] = video_faces(vfile, '', 2.0)
    out = tmp_path / 'v.mp4.faces'
    assert Path(row['path']).parent == out and out.is_dir()
    assert row['sheet'] == str(out / 'faces_sheet.jpg')


def test_faces_min_side_cuts_small_faces(monkeypatch, tmp_path):
    """`min_side` cuts off even decent-looking faces: 80 px asked — 60/70 px are out."""
    out = tmp_path / 'faces'
    vfile = _faces_env(
        monkeypatch, tmp_path,
        patches_per_frame=[[(100, 100, 60)], [(400, 90, 70)]],
        rows_per_frame=[[(100, 100, 60, 60, 0.9)], [(400, 90, 70, 70, 0.9)]])
    assert video_faces(vfile, str(out), 2.0, min_side=80) == []


# ————— CLI —————

def test_cli_duration_prints_seconds(monkeypatch, capsys):
    monkeypatch.setattr(video, 'video_duration', lambda v: 42.5)
    assert video_main(['duration', 'x.mp4']) == 0
    assert capsys.readouterr().out.strip() == '42.5'


def test_cli_frames_maps_flags_and_lists_rows(monkeypatch, capsys):
    seen = {}

    def fake(video_, every, out, width):
        seen['args'] = (video_, every, out, width)
        return [{'path': 'p1.jpg', 'sec': 0.0}, {'path': 'p2.jpg', 'sec': 2.0}]

    monkeypatch.setattr(video, 'video_frames', fake)
    video_main(['frames', 'v.mp4', '--every', '1.5', '--out', 'o', '--width', '640'])
    assert seen['args'] == ('v.mp4', 1.5, 'o', 640)
    out = capsys.readouterr().out
    assert out.splitlines() == ['    0.0 p1.jpg', '    2.0 p2.jpg']


def test_cli_frames_without_frames_says_so(monkeypatch, capsys):
    monkeypatch.setattr(video, 'video_frames', lambda *a: [])
    video_main(['frames', 'v.mp4'])
    assert capsys.readouterr().out.strip() == 'no frames'


def test_cli_faces_prints_rows_and_sheet_once(monkeypatch, capsys):
    rows = [{'path': 'c0.jpg', 'sec': 2.0, 'score': 940, 'box': (1, 2, 93), 'sheet': 'sheet.jpg'},
            {'path': 'c1.jpg', 'sec': 4.0, 'score': 500, 'box': (3, 4, 99), 'sheet': ''}]
    monkeypatch.setattr(video, 'video_faces', lambda *a: rows)
    video_main(['faces', 'v.mp4', '--top', '2', '--min', '50'])
    out = capsys.readouterr().out
    assert 'score    940  c0.jpg' in out and 'score    500  c1.jpg' in out
    assert out.count('sheet:') == 1 and 'sheet: sheet.jpg' in out


def test_cli_faces_no_faces(monkeypatch, capsys):
    monkeypatch.setattr(video, 'video_faces', lambda *a: [])
    video_main(['faces', 'v.mp4'])
    out = capsys.readouterr().out
    assert out.strip() == 'no faces found' and 'sheet:' not in out


def test_cli_defaults_passed_through(monkeypatch):
    """The argparse defaults are the functions' own: every 2.0, top 12, min 40."""
    seen = {}

    def record(key):
        def fake(*a):
            seen[key] = a
            return []
        return fake

    monkeypatch.setattr(video, 'video_frames', record('f'))
    monkeypatch.setattr(video, 'video_faces', record('g'))
    video_main(['frames', 'v.mp4'])
    video_main(['faces', 'v.mp4'])
    assert seen['f'] == ('v.mp4', 2.0, '', 0)
    assert seen['g'] == ('v.mp4', '', 2.0, 12, 40)


def test_cli_without_subcommand_exits():
    with pytest.raises(SystemExit):
        video_main([])


# ————— private helpers —————

def _fake_ffmpeg(monkeypatch, files, rc=0):
    """An ffmpeg double: writes files by the `f_%04d.jpg` pattern from the command arguments."""
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        for i in range(1, len(files) + 1):
            files[i - 1](Path(cmd[-1] % i))
        return subprocess.CompletedProcess(cmd, rc, stdout='', stderr='')

    monkeypatch.setattr(video.subprocess, 'run', run)
    monkeypatch.setattr(video.shutil, 'which', lambda name: '/usr/bin/ffmpeg')
    return calls


def _touch(p):
    p.write_bytes(b'x')


def _found(sec, box, score):
    return {'sec': sec, 'box': box, 'score': score}


def _textured(size=200):
    """A frame with texture (slanted stripes): the Laplacian filter gives nonzero sharpness."""
    g = (np.indices((size, size)).sum(axis=0) * 3 % 200).astype('uint8')
    return np.dstack([g] * 3)


class _FakeDet:
    def __init__(self, rows):
        self.rows = rows
        self.sizes = []

    def setInputSize(self, size):
        self.sizes.append(size)

    def detect(self, img):
        return 0, self.rows


class _FakeCv2:
    """Only the detector factory; the rest of cv2 is not called in `_yunet_faces`."""

    def __init__(self, rows):
        self.dets = []
        self.models = []
        self._rows = rows

    def FaceDetectorYN_create(self, *a, **k):
        det = _FakeDet(self._rows)
        self.dets.append(det)
        self.models.append(a[0] if a else '')
        return det


def _model_at(monkeypatch, tmp_path, name='yunet2023.onnx', exists=True):
    p = tmp_path / 'models' / name
    if exists:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b'onnx')
    monkeypatch.setattr(video, 'YUNET_PATH', p)
    # the old home cache — into a nonexistent tmp: tests must not see the
    # live machine's model where a layer-cache download is expected
    monkeypatch.setattr(video, 'YUNET_PATH_OLD', tmp_path / 'no-old-cache' / 'm.onnx')
    return p


def _img(patches=(), shape=(360, 640)):
    """A frame blank: a linear gradient + optional checker patches (a face "in focus")."""
    h, w = shape
    yy = np.tile(np.linspace(0, 255, h).astype('uint8')[:, None], (1, w))
    img = np.dstack([yy[..., None]] * 3).copy()
    for x, y, s in patches:
        tile = (np.indices((s, s)).sum(axis=0) // 10 % 2 * 200).astype('uint8')
        img[y:y + s, x:x + s] = tile[..., None]
    return img


def _faces_env(monkeypatch, tmp_path, patches_per_frame, rows_per_frame):
    """A video fake: frames are written by the ffmpeg double, faces come from the YuNet double."""
    video_file = tmp_path / 'v.mp4'
    video_file.write_bytes(b'')
    frames = [_img(p) for p in patches_per_frame]
    _fake_ffmpeg(monkeypatch, [lambda p, im=fr: cv2.imwrite(str(p), im) for fr in frames])
    _model_at(monkeypatch, tmp_path)
    monkeypatch.setattr(video.urllib.request, 'urlretrieve', lambda *a: pytest.fail('download'))
    it = iter(rows_per_frame)
    monkeypatch.setattr(cv2, 'FaceDetectorYN_create', lambda *a, **k: _FakeDet(next(it)))
    return video_file


@pytest.fixture(autouse=True, scope='module')
def _cv2():
    """cv2 at run time, not at collection: every xdist worker collects every file, and a
    collection-time importorskip loads opencv into all workers at once. With
    `--dist loadfile` only the worker that owns this file pays; no cv2 — the tests skip.
    """
    global cv2
    cv2 = pytest.importorskip('cv2')
    yield
