"""
Video as material: frames on a schedule and faces out of them.

Search: video frames on a schedule, faces out of video, ffmpeg frame strip timecodes, who is on screen.

Video is not watched whole: what is needed is the minute where a person turned
around, or the answer to "is there a face here at all". `video_frames` cuts a
strip of frames with timecodes via ffmpeg (frame N is second `(N-1)·every`),
`video_faces` walks the strip with a detector and lays out the best crops:
"who is on screen and in what quality" shows in one picture, not a scan.

The detector is YuNet (ONNX inside OpenCV, a ~230 KB model downloaded once
into the cache `~/.cache/clacoto/models`, and what an old home cache already
holds is only read): it catches a small face of a 370p source steadily, where
Haar cascades give one-two hits; insightface (`ai_face`) is not needed here —
there it is matching against an anchor, here it is only "find and cut".

Crop quality is face area × sharpness (Laplacian variance on gray): a small
but soapy face loses to a middling one in focus. The crop is a square around
the face box with a margin for forehead and chin, brought to 256 px;
source 640×360 ⇒ big crops are upscales, that is fine for looking, but for
face search only what the source itself is good for.

Related: `ai_face` (embedding matching, whose face), `image_sheet` (a file
grid), `adb_rec` (phone screen recording, the same ffmpeg parsing there).
"""

import argparse
import json
import shutil
import subprocess
import urllib.request
from pathlib import Path
from clacoto.cli_.cli_argparse import ToolArgumentParser

VIDEO_FRAMES_DIR = ''  # where frames go by default; '' — next to the video
VIDEO_FACES_SIZE = 256  # the crop side; upscaling a small face more is self-deceit
VIDEO_FACES_SCORE = 0.6  # the YuNet detector threshold; lower is half garbage
VIDEO_FACES_MARGIN = 0.55  # the box margin as a share of the face side (forehead+neck)

YUNET_URL = ('https://github.com/opencv/opencv_zoo/raw/main/models/'
             'face_detection_yunet/face_detection_yunet_2023mar.onnx')
YUNET_PATH = Path.home() / '.cache' / 'clacoto' / 'models' / 'yunet2023.onnx'
# The old home model cache: if a model is already downloaded there, no second
# copy — it is read from there, and new things download only into the layer cache.
YUNET_PATH_OLD = Path.home() / '.dsh' / 'models' / 'yunet2023.onnx'


def video_duration(video) -> float:
    """Video seconds via ffprobe; 0.0 — ffmpeg does not see the file at all.

    Search: video length in seconds via ffprobe, how long is this video, zero when ffmpeg cannot read the file
    """
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                        '-of', 'default=nw=1:nk=1', str(video)],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def video_frames(video, every_sec: float = 2.0, out: str = '', width: int = 0) -> list:
    """Frames every `every_sec` seconds: `[{path, sec}]`, sorted by time.

    Search: frames every few seconds of video, stills from a video with timestamps, sample the video into pictures

    `out` — a directory; empty — `<video>.frames/` next to the file. `width` —
    bring the width to it (height proportionally): not needed for looking, for
    the detector and sheets — less garbage on disk. Frame N lies at second
    `(N-1)·every_sec` — that is exactly `sec`.
    """
    video = Path(video)
    if shutil.which('ffmpeg') is None:
        return []

    out_dir = Path(out or video.with_suffix(video.suffix + '.frames'))
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob('f_*.jpg'):
        stale.unlink()

    vf = f'fps={1 / every_sec}' + (f',scale={width}:-1' if width else '')
    r = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
                        '-i', str(video), '-vf', vf, str(out_dir / 'f_%04d.jpg')],
                       capture_output=True, text=True)
    if r.returncode:
        return []

    return [{'path': str(p), 'sec': i * every_sec}
            for i, p in enumerate(sorted(out_dir.glob('f_*.jpg')))]


def video_faces(video, out: str = '', every_sec: float = 2.0, top: int = 12,
                min_side: int = 40) -> list:
    """The best faces of the video: `[{path, sec, score, side, sheet}]` by falling quality.

    Search: best faces from a video, face per second with score and sheet, extract faces out of a recording

    Crops are `<out>/crop_NNN.jpg` (numbered by quality), the sheet is
    `<out>/faces_sheet.jpg`; `sheet` on the first entry. `min_side` cuts off
    pixel-faces (smaller — cannot be recognized, only blurred statistics).
    Duplicates of the same turn (IoU > 0.6 between neighboring frames) do not
    breed dozens of near-identical crops: one best per turn.
    """
    import cv2  # local: without opencv the module still imports, but faces says in words

    out_dir = Path(out or str(Path(video).with_suffix(video.suffix + '.faces')))
    out_dir.mkdir(parents=True, exist_ok=True)
    found = []
    for fr in video_frames(video, every_sec, str(out_dir / 'frames'), width=640):
        img = cv2.imread(fr['path'])
        for face in _yunet_faces(cv2, img):
            side = int(max(face[2:4]) * (1 + VIDEO_FACES_MARGIN))
            crop, sharp = _face_crop(cv2, img, face, side)
            if crop is None or max(face[2:4]) < min_side:
                continue
            found.append({'sec': fr['sec'], 'box': (int(face[0]), int(face[1]), side),
                          'score': max(face[2:4]) * sharp, 'img': img, 'crop': crop})

    found = _drop_same_turns(found)
    found.sort(key=lambda f: -f['score'])

    from clacoto.image_.image_sheet import image_sheet

    crops, paths = [], []
    for i, f in enumerate(found[:top]):
        p = out_dir / f'crop_{i:03d}.jpg'
        cv2.imwrite(str(p), cv2.resize(f['crop'], (VIDEO_FACES_SIZE, VIDEO_FACES_SIZE),
                                       interpolation=cv2.INTER_CUBIC))
        crops.append((f['sec'], f['score'], f['box']))
        paths.append(str(p))

    sheet = ''
    if paths:
        sheet = image_sheet(paths, str(out_dir / 'faces_sheet.jpg'), cols=6)['out']

    return [{'path': p, 'sec': c[0], 'score': round(c[1]), 'box': c[2],
             'sheet': sheet if i == 0 else ''} for i, (p, c) in enumerate(zip(paths, crops))]


def video_main(argv: list[str] | None = None) -> int:
    """CLI: python -m video.video duration|frames|faces — the video through ffmpeg.

    Search: video tool from the command line, extract frames and faces as cli, video length check from the shell
    """
    parser = ToolArgumentParser(description='video → frames and faces')
    sub = parser.add_subparsers(dest='command', required=True)

    dur = sub.add_parser('duration', help='the video seconds')
    dur.add_argument('video')

    frames = sub.add_parser('frames', help='frames on a schedule')
    frames.add_argument('video')
    frames.add_argument('--every', type=float, default=2.0, help='seconds between frames')
    frames.add_argument('--out', default='', help='the frames directory')
    frames.add_argument('--width', type=int, default=0, help='bring the width to')

    faces = sub.add_parser('faces', help='the best faces + a sheet')
    faces.add_argument('video')
    faces.add_argument('--every', type=float, default=2.0)
    faces.add_argument('--out', default='')
    faces.add_argument('--top', type=int, default=12)
    faces.add_argument('--min', type=int, default=40, help='the minimum face side')

    args = parser.parse_args(argv)
    if args.command == 'duration':
        print(video_duration(args.video))
    elif args.command == 'frames':
        rows = video_frames(args.video, args.every, args.out, args.width)
        print('\n'.join(f"{r['sec']:7.1f} {r['path']}" for r in rows) or 'no frames')
    else:
        rows = video_faces(args.video, args.out, args.every, args.top, args.min)
        if not rows:
            print('no faces found')
        for r in rows:
            print(f"{r['sec']:7.1f}s  score {r['score']:6d}  {r['path']}")
        if rows:
            print(f"sheet: {rows[0]['sheet']}")

    return 0



def _yunet_model():
    """The YuNet model file: the layer cache, the old home cache, or the first download into the layer cache."""
    if not YUNET_PATH.is_file() and YUNET_PATH_OLD.is_file():
        return YUNET_PATH_OLD                      # downloaded long ago — no second copy
    if not YUNET_PATH.is_file():
        YUNET_PATH.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(YUNET_URL, YUNET_PATH)
    return YUNET_PATH


def _yunet_faces(cv2, img):
    """All faces of the frame: YuNet's `x, y, w, h, conf` rows."""
    det = cv2.FaceDetectorYN_create(str(_yunet_model()), '', (0, 0), VIDEO_FACES_SCORE)
    det.setInputSize((img.shape[1], img.shape[0]))
    _, rows = det.detect(img)

    return rows if rows is not None else []


def _face_crop(cv2, img, face, side):
    """A square around the face with a margin; past the frame edge — what there is, and None if empty."""
    cx = int(face[0] + face[2] / 2)
    cy = int(face[1] + face[3] / 2 - side * 0.1)  # the face sits a bit below the center
    h, w = img.shape[:2]
    x0, y0 = max(cx - side // 2, 0), max(cy - side // 2, 0)
    crop = img[y0:min(cy + side // 2, h), x0:min(cx + side // 2, w)]
    if crop.size == 0 or min(crop.shape[:2]) < 16:
        return None, 0.0

    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    return crop, float(cv2.Laplacian(gray, cv2.CV_32F).var())


def _drop_same_turns(found, iou=0.6):
    """Neighboring frames with the same turn — the best by score stays."""
    kept = []
    for f in found:
        dup = next((k for k in kept if abs(k['sec'] - f['sec']) <= 2.5
                    and _iou(k['box'], f['box']) > iou), None)
        if dup and dup['score'] < f['score']:
            kept[kept.index(dup)] = f
        elif not dup:
            kept.append(f)

    return kept


def _iou(a, b) -> float:
    ax, ay, aw = a
    bx, by, bw = b
    ix = max(min(ax + aw, bx + bw) - max(ax, bx), 0)
    iy = max(min(ay + aw, by + bw) - max(ay, by), 0)
    inter = ix * iy

    return inter / (aw * aw + bw * bw - inter or 1)


if __name__ == '__main__':
    raise SystemExit(video_main())
