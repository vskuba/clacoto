# video_ — a video as material: frames and faces

> A video is split into frames on a schedule, faces are found in them, and a sheet shows the result at a glance.

Search: video frames on a schedule, faces out of a video, ffmpeg frame strip with timecodes, who appears in a video

Watching a video whole is impossible, and the question "who is here and at which second" is
usual. The module answers it without a model: ffmpeg slices, YuNet searches faces,
a sheet shows everything at once.

## 1. Purpose

Split a video into frames on a schedule, find faces and show a sheet.

## 2. Commands

```bash
python3 -m clacoto_tools.video.video duration video.mp4
python3 -m clacoto_tools.video.video frames video.mp4 --every 2 --width 640
```

## 3. How it works

Watching a video whole is impossible, and the question "who is here and at which second" is
usual. The module answers it without a model: ffmpeg slices, YuNet searches faces,
a sheet shows everything at once.

### 3.1 How it is built

* `video_frames` — `ffmpeg -vf fps=1/every`: frame N lies at second
  `(N-1)·every`, that is the `sec` field; the default directory is `<video>.frames/`
  next to the file, old frames are overwritten (a repeated run must not
  mix new ones with old ones);
* `video_faces` — a detector's pass over the slicing (`width=640` — enough for the detector,
  enough for the sheet, the disk does not swell); a crop — a square of the box with a padding
  of `.55` of the side (the forehead and the chin), the center is raised by 10% — a face in a frame
  sits a bit below the geometric center;
* the estimate `score = the face side × the Laplace variance` — a large blur loses
  to a medium one in focus; the repeats of a turn (an IoU > 0.6 of frames spaced no
  more than 2.5 s apart) collapse into the best one.

The detector — a YuNet from OpenCV (`cv2.FaceDetectorYN`), the `yunet2023.onnx` model is downloaded from the
opencv_zoo at the first call and put into a cache (the path is held by the `YUNET_PATH` constant). An old
copy at `~/.dsh/models/yunet2023.onnx` is read before downloading. For
matching "whose face is this" it is not a replacement for `ai_face` (there are insightface embeddings
there) — here it is only "to find and cut out", but without gigabyte weights.

### 3.2 The API

| Function | What it does |
|---------|-----------|
| `video_duration(video)` | seconds through ffprobe (0.0 — ffmpeg does not see the file) |
| `video_frames(video, every_sec, out, width)` | frames `[{path, sec}]` |
| `video_faces(video, out, every_sec, top, min_side)` | the best faces `[{path, sec, score, box, sheet}]` + `faces_sheet.jpg` |

### 3.3 The CLI

```bash
python3 -m clacoto_tools.video.video duration video.mp4
python3 -m clacoto_tools.video.video frames video.mp4 --every 2 --width 640
python3 -m clacoto_tools.video.video faces video.mp4 --top 12 --out faces/
```

## 4. Known problems

* an `every_sec` under a second on a long video — tens of thousands of frames drive
  the detector for minutes; for "catch any face" 2 s is a working compromise,
  for "some face large" — 5 s;
* crops from a 360p source are an upscale: to make out one can, into a face search
  such is not carried (the engines are fairer at ≥512 px);
* ffmpeg is searched in the PATH; without it a `video_frames` returns an empty list,
  not an error — an empty answer of the sheet after a "successful" run usually
  means exactly this.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          cd9f7de6
video         571e4ed4
-->
