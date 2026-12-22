"""
The phone screen as a video recording: `screenrecord` with an action in the
middle of the recording and the finished mp4 broken into frames.

Search: record the phone screen as video, screenrecord with an action in the middle, mp4 broken into frames
Documentation: adb_rec

A screenshot catches a single moment, while the transitions between pages (a
tap on a tab, the keyboard rising, a popup appearing) live in the movement: to
see what flashes between the frames, an mp4 and its frames are needed.

Two rakes, both stepped on silently:

- the mp4 of `screenrecord` is finished only by `SIGINT` or by the exhaustion
  of `--time-limit`; pulling the file earlier — is to get a broken container
  that ffmpeg will not open. Therefore the time ceiling is always set, and
  `adb pull` goes only after the adb process finished itself;
- the recording does not start instantly: a tap given in the same second falls
  into the silence before the first recorded frame. Hence the exposure of
  `ADB_REC_START_DELAY`.

`adb_rec_frames` breaks the finished mp4 down with `ffmpeg` — a system
dependency (like poppler for the PDF generator): it cannot be installed as a
pip wheel, its absence is a separate error, not a silent refusal. The same
ffmpeg makes the overview grid `adb_rec_sheet` (the whole recording is read by
one image) and the paired comparison of recordings `adb_rec_compare` (the
original against the clone at the same moments).
"""
import argparse
import os
import shutil
import subprocess
import tempfile
import time

from clacoto_tools.adb_.adb_ import adb_run
from clacoto_tools.adb_.adb_file import adb_file_pull

# The `--time-limit` ceiling at screenrecord, seconds; the device writes no more.
ADB_REC_LIMIT = 180

# The pause before the action, seconds: screenrecord does not start writing
# instantly, an action before the first frame — an action outside the frame.
ADB_REC_START_DELAY = 1.0

# How many seconds beyond the ceiling we wait for the recording to finish; a own move — an error.
ADB_REC_TAIL = 10.0

# A recording shorter than this length **and** finished earlier than the deadline — is not a recording: this
# is how HyperOS silently breaks screenrecord at ~0.3 s after a USB reconnection
# (there is no permissions dialog on the screen, adb rights are not involved). A
# short mp4 by itself proves nothing: a static screen gives rare frames and
# a small metadata duration even with a sound recording (on the emulator
# a 2-second static file reads as 0.7 s) — therefore the decision is taken by
# the pair «duration + how long the process actually lived».
ADB_REC_MIN_KEEP = 1.0

# The overview grid: frames once per ADB_REC_SHEET_FPS seconds, in columns of
# ADB_REC_SHEET_COLS, the frame width ADB_REC_SHEET_WIDTH px. The widths are enough
# to read the screen title, and the whole two-minute recording stays on one sheet.
ADB_REC_SHEET_FPS = 2
ADB_REC_SHEET_COLS = 5
ADB_REC_SHEET_WIDTH = 270

# The row ceiling of the overview grid: above — the image is tens of thousands of pixels,
# such is not overviewable, therefore the grid thins a long recording by fps itself.
ADB_REC_SHEET_MAX_ROWS = 40


def adb_rec_record(out: str = '/tmp/adb_rec.mp4', during: str = '',
                   seconds: int = 10, serial: str = '') -> dict:
    """
    Record the device screen as mp4 and pull it onto the machine.

    Search: record the device screen to mp4, screenrecord and pull the video, capture a screen recording

    Args:
        out: where to put the mp4.
        during: one shell string on the device, performed in the middle of the recording
            (after the `ADB_REC_START_DELAY` exposure), for example `input tap 540 2200`
            or `am start -n com.example.gov/.MainActivity`.
        seconds: the recording duration, from 1 to `ADB_REC_LIMIT`.
        serial: the device; empty — the only connected one.

    Returns:
        {'file', 'bytes', 'seconds', 'recorded'} — `recorded` is the actual
        length in seconds by ffprobe (None if ffprobe is not in PATH); a short
        recording is an error, not a quietly shortened file.

    Raises:
        RuntimeError: adb/the device let us down, the recording did not finish, the file
            did not come or less than `ADB_REC_MIN_KEEP` s was recorded (a device
            limitation); the recording and the temporary file on the device are switched off/
            deleted in any case.
    """
    seconds = max(1, min(int(seconds), ADB_REC_LIMIT))
    remote = f'/sdcard/adb_rec-{int(time.time())}.mp4'
    started = time.monotonic()
    proc = subprocess.Popen(
        ['adb'] + (['-s', serial] if serial else []) +
        ['shell', 'screenrecord', '--time-limit', str(seconds), remote],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(ADB_REC_START_DELAY)
        if during:
            adb_run('shell', during, serial=serial, timeout=seconds + 5)
        try:
            proc.wait(timeout=seconds + ADB_REC_TAIL)
        except subprocess.TimeoutExpired:
            raise RuntimeError(
                f'the screen did not stop being written for {seconds + ADB_REC_TAIL:g} s; '
                f'if the device limits the recording (HyperOS after a USB reconnection), '
                f'the fallback is a series of frames: python -m adb_.adb_burst launch PACKAGE')
        pulled = adb_file_pull(remote, os.path.dirname(os.path.abspath(out)) or '.', serial=serial)
        os.replace(pulled, out)
        lived = time.monotonic() - started
        recorded = None
        try:
            recorded = _ffprobe_duration(out)
        except FileNotFoundError:
            pass  # without ffprobe the length is unavailable: this does not cancel the recording itself
        # An early exit of the process is the only honest sign of a break:
        # a static screen gives a short metadata duration even with a
        # sound recording (the emulator of 2 s writes 0.7), HyperOS on a break
        # takes away both the process and the file.
        if lived < seconds * 0.5 and (recorded is None or recorded < ADB_REC_MIN_KEEP):
            raise RuntimeError(
                f'screenrecord lived {lived:.1f} s of {seconds} s and recorded '
                f'{recorded:.1f} s: this is how HyperOS silently breaks the recording after '
                f'a USB reconnection (there is no permissions dialog, replugging is '
                f'pointless). The fallback is a series of frames: python -m adb_.adb_burst '
                f'launch PACKAGE, see clacoto-tools/docs/tool/adb_device.md')
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        adb_run('shell', 'rm', '-f', remote, serial=serial, timeout=10)
    return {'file': out, 'bytes': os.path.getsize(out), 'seconds': seconds,
            'recorded': round(recorded, 2) if recorded is not None else None}


def adb_rec_frames(mp4: str, out_dir: str = '/tmp/adb_rec_frames',
                   times=(), fps: float = 0) -> list:
    """
    Break the mp4 into PNG frames; return the list of paths.

    Search: break an mp4 into png frames, extract frames from a recording, video to frame list

    The frame at the given time is found by exact search (`-ss` after `-i`): screenrecord
    has key frames ~once a second, a fast search before `-i` would pull the frame to the
    nearest key one and the «tap moment» would arrive neighbouring.

    Args:
        mp4: the recording file (ffmpeg checks the freshness itself, a broken container — its
            non-zero exit).
        out_dir: the directory for the frames, created.
        times: the moments in seconds (numbers or strings «0.5»), a frame for each;
            the names `f0.50.png` — the time in the name, so as not to re-pair with the events.
        fps: if times is empty — take every 1/fps seconds, the names `f-%04d.png`.

    Raises:
        FileNotFoundError: ffmpeg is not installed or the mp4 is not there.
        ValueError: neither times nor fps is set.
    """
    ffmpeg = _ffmpeg_bin()
    if not os.path.isfile(mp4):
        raise FileNotFoundError(f'the recording is not found: {mp4}')
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    if times:
        for t in times:
            t = float(t)
            path = os.path.join(out_dir, f'f{t:.2f}.png')
            _ffmpeg(ffmpeg, ['-ss', f'{t:.3f}', '-frames:v', '1', path], mp4)
            paths.append(path)
    elif fps:
        pattern = os.path.join(out_dir, 'f-%04d.png')
        _ffmpeg(ffmpeg, ['-vf', f'fps={float(fps):g}', pattern], mp4)
        paths = sorted(os.path.join(out_dir, f) for f in os.listdir(out_dir)
                       if f.startswith('f-'))
    else:
        raise ValueError('times (the moments) or fps (the rate) are needed')
    return paths


def adb_rec_sheet(mp4: str, out: str = '/tmp/adb_rec_sheet.png',
                  fps: float = ADB_REC_SHEET_FPS, cols: int = ADB_REC_SHEET_COLS,
                  width: int = ADB_REC_SHEET_WIDTH) -> str:
    """
    The overview grid of frames: the whole recording is read by one image.

    Search: overview grid of recording frames, read the whole recording in one image, contact sheet of a video

    A dozen of single frames, opened one by one, lose the sequence;
    the grid shows the movement timeline in one glance — where the transition began,
    what flashed between the states. The frames are selected by the `fps` filter in one
    decoding and glued by Pillow: the ffmpeg `tile` has no
    reset of an incomplete row, and the tail of the recording — the most interesting — would be lost
    silently. Every cell is signed with the time on a chip, the incomplete last
    row is finished with black.

    Args:
        mp4: the recording file.
        out: where to put the png.
        fps: the frame rate of the grid; rows above the sensible ceiling automatically
            thin the fps — the sheet must stay overviewable.
        cols: the columns in the grid.
        width: the frame width in the grid, px.

    Returns:
        The path of the written png.

    Raises:
        FileNotFoundError: ffmpeg/ffprobe are not installed or the mp4 is not there.
        RuntimeError: ffmpeg did not pull out a single frame.
    """
    from PIL import Image        # the heavy stack — lazily, it is needed only for the gluing
    ffmpeg = _ffmpeg_bin()
    if not os.path.isfile(mp4):
        raise FileNotFoundError(f'the recording is not found: {mp4}')
    duration = _ffprobe_duration(mp4)
    if duration * fps / cols > ADB_REC_SHEET_MAX_ROWS:
        fps = ADB_REC_SHEET_MAX_ROWS * cols / duration
    os.makedirs(os.path.dirname(os.path.abspath(out)) or '.', exist_ok=True)
    tmp = tempfile.mkdtemp(prefix='adb_rec_sheet-')
    try:
        pattern = os.path.join(tmp, 'f-%04d.png')
        # A long recording is not decoded for a second: the ceiling is generous, otherwise the sheet
        # would fall by timeout exactly on those recordings for which it is needed.
        _ffmpeg(ffmpeg, ['-vf', f'fps={fps:g},scale={int(width)}:-1:flags=lanczos',
                         pattern], mp4, timeout=300)
        frames = sorted(os.path.join(tmp, f) for f in os.listdir(tmp))
        if not frames:
            raise RuntimeError(f'ffmpeg did not pull out frames from {mp4}')
        cells = [_rec_cell(p, width) for p in frames]
        grid, chips = [], []
        for i in range(0, len(cells), cols):
            chunk = cells[i:i + cols]
            grid.append(chunk + [Image.new('RGB', (cells[0].width, chunk[0].height))
                                 for _ in range(cols - len(chunk))])
            chips.append([f't={j / fps:g}' if j < len(cells) else ''
                          for j in range(i, i + cols)])
        return _grid_png(grid, chips, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def adb_rec_compare(mp4_a: str, mp4_b: str, times,
                    out: str = '/tmp/adb_rec_compare.png',
                    labels=('A', 'B'), cell_width: int = ADB_REC_SHEET_WIDTH) -> str:
    """
    Two recordings side by side at the same moments: the comparison of the original and the clone.

    Search: two recordings side by side at the same moments, compare original and clone video, side by side recordings

    The frames are taken by exact search (`adb_rec_frames`) from both files at the same
    times and glued in pairs: the row is a moment, the columns are the recordings,
    every cell is signed with the label and the time. This is the final check «the clone
    opens as the original»: the recordings must be compared with the recordings — the screen,
    recorded by screenrecord, is darker than the source hexes, and a direct comparison
    of the recording with the mock gives a false difference.

    Args:
        mp4_a, mp4_b: the recording files.
        times: the moments in seconds, the shared timeline of both recordings (counted from
            the recording start of each file).
        out: where to put the png.
        labels: the column labels (Cyrillic is kept if the system has
            DejaVu; the font is picked privately).
        cell_width: the cell width, px.

    Returns:
        The path of the written png.

    Raises:
        FileNotFoundError: ffmpeg is not installed, the recording files are not there.
        ValueError: times is empty.
        RuntimeError: ffmpeg did not pull out a frame.
    """
    times = [float(t) for t in times]
    if not times:
        raise ValueError('times are needed: the moments, shared for both recordings')
    for path in (mp4_a, mp4_b):
        if not os.path.isfile(path):
            raise FileNotFoundError(f'the recording is not found: {path}')
    tmp = tempfile.mkdtemp(prefix='adb_rec_compare-')
    try:
        frames_a = adb_rec_frames(mp4_a, os.path.join(tmp, 'a'), times=times)
        frames_b = adb_rec_frames(mp4_b, os.path.join(tmp, 'b'), times=times)
        lab = (list(labels) + ['A', 'B'])[:2]
        grid = [[_rec_cell(pa, cell_width), _rec_cell(pb, cell_width)]
                for pa, pb in zip(frames_a, frames_b)]
        chips = [[f'{lab[0]} t={t:g}', f'{lab[1]} t={t:g}'] for t in times]
        # Chips of different colours: the eye assembles the pairs before the text is read.
        out = _grid_png(grid, chips, out,
                        chip_colors=((176, 42, 42), (38, 110, 52)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def _ffmpeg(ffmpeg: str, after_i: list, mp4: str, timeout: int = 60) -> None:
    """ffmpeg for one output; the exact `-ss` stands after `-i`, therefore it is in after_i."""
    cmd = [ffmpeg, '-loglevel', 'error', '-i', mp4] + after_i
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if done.returncode != 0:
        raise RuntimeError(f'ffmpeg {mp4}: {done.stderr.strip()[-200:]}')


def _ffmpeg_bin() -> str:
    """ffmpeg from PATH — a system dependency whose absence is named directly."""
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise FileNotFoundError('ffmpeg is not found in PATH — this is a system package, '
                                'there will be no frames from the mp4 without it')
    return ffmpeg


def _ffprobe_duration(mp4: str) -> float:
    """
    The recording duration, seconds; ffprobe comes with ffmpeg.

    It takes the first number from format=duration, and if the container does not carry it
    (the emulator writes moov without a general duration — ffprobe answers `N/A` with a
    sound file) — from the stream durations.
    """
    probe = shutil.which('ffprobe')
    if not probe:
        raise FileNotFoundError('ffprobe is not found in PATH — it comes with ffmpeg, '
                                'without it the grid is not marked by rows')
    done = subprocess.run([probe, '-v', 'error', '-show_entries',
                           'format=duration:stream=duration',
                           '-of', 'default=nk=1:nw=1', mp4],
                          capture_output=True, text=True, timeout=30)
    for word in done.stdout.split():
        try:
            return float(word)
        except ValueError:
            continue
    raise RuntimeError(f'ffprobe did not name the duration of {mp4}') from None


def _rec_cell(path: str, width: int):
    """The cell of the comparison grid: the frame, squeezed to the width width keeping the proportions."""
    from PIL import Image        # the heavy stack — lazily, it is needed only for the gluing
    im = Image.open(path).convert('RGB')
    h = max(1, round(im.height * width / im.width))
    return im.resize((width, h), Image.LANCZOS)


def _grid_png(grid, chips, out: str,
              chip_colors=((90, 90, 90),)) -> str:
    """
    Glue the cell rows into a sheet; above each cell — the chip chips[row][col].

    An empty chip string is not drawn: the cell stays bare. The chip lies
    on top of the frame, not as a separate row, — the sheet stays a multiple of the frames both in
    height and in width.
    """
    from PIL import Image, ImageDraw     # lazily, as above
    gap = 8
    cw = grid[0][0].width
    canvas = Image.new('RGB', (cw * len(grid[0]) + gap * (len(grid[0]) + 1),
                               sum(max(c.height for c in r) + gap for r in grid) + gap),
                       (24, 24, 24))
    draw = ImageDraw.Draw(canvas)
    font = _label_font()
    y = gap
    for row, row_chips in zip(grid, chips):
        for col, (cell, chip) in enumerate(zip(row, row_chips)):
            x = gap + col * (cw + gap)
            canvas.paste(cell, (x, y))
            if chip:
                w = int(draw.textlength(chip, font=font)) + 12
                draw.rectangle((x, y, x + w, y + 26),
                               fill=chip_colors[col % len(chip_colors)])
                draw.text((x + 6, y + 4), chip, fill=(255, 255, 255), font=font)
        y += max(c.height for c in row) + gap
    os.makedirs(os.path.dirname(os.path.abspath(out)) or '.', exist_ok=True)
    canvas.save(out)
    return out


def _label_font(size: int = 15):
    """
    The font of the labels with Cyrillic: DejaVu from the system, otherwise the built-in raster one.

    The built-in Pillow font (Aileron) has no Cyrillic and draws empty squares instead of it
    — the «original» label turns into a ripple, therefore DejaVu, which stands practically
    everywhere, is tried first.
    """
    from PIL import ImageFont
    for path in ('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
                 '/usr/share/fonts/dejavu/DejaVuSans.ttf',
                 '/usr/share/fonts/TTF/DejaVuSans.ttf'):
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size)      # Pillow >= 10.1
    except TypeError:
        return ImageFont.load_default()


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='The device video screen: recording with an action in the middle, breaking '
                    'the mp4 into frames, the overview grid, the paired check of two recordings.')
    ap.add_argument('command', choices=['record', 'frames', 'sheet', 'compare'])
    ap.add_argument('mp4', nargs='?', default='/tmp/adb_rec.mp4',
                    help='the recording file (where to write for record)')
    ap.add_argument('mp4_b', nargs='?', default='',
                    help='the second recording for compare')
    ap.add_argument('--serial', default='', help='the device; by default the only one')
    ap.add_argument('--seconds', type=int, default=10, help='the recording duration, up to 180')
    ap.add_argument('--during', default='', help='the shell string on the device in the middle of the recording')
    ap.add_argument('--out-dir', default='/tmp/adb_rec_frames', help='the frames directory')
    ap.add_argument('--out', default='', help='the sheet for sheet/compare '
                    '(empty — the default name)')
    ap.add_argument('--times', default='', help='the moments separated by commas: 0.5,1.25')
    ap.add_argument('--fps', type=float, default=0,
                    help='the frame rate (frames — if times is empty; sheet)')
    ap.add_argument('--cols', type=int, default=ADB_REC_SHEET_COLS, help='the columns in sheet')
    ap.add_argument('--cell-width', type=int, default=ADB_REC_SHEET_WIDTH,
                    help='the cell width in sheet/compare, px')
    ap.add_argument('--labels', default='A,B', help='the column labels of compare')
    ns = ap.parse_args()
    times = [t for t in ns.times.split(',') if t]
    try:
        if ns.command == 'record':
            res = adb_rec_record(out=ns.mp4, during=ns.during,
                                 seconds=ns.seconds, serial=ns.serial)
            print(f"{res['file']} ({res['bytes']} bytes, {res['seconds']} s)")
        elif ns.command == 'sheet':
            print(adb_rec_sheet(ns.mp4, out=ns.out or '/tmp/adb_rec_sheet.png',
                                fps=ns.fps or ADB_REC_SHEET_FPS,
                                cols=ns.cols, width=ns.cell_width))
        elif ns.command == 'compare':
            if not ns.mp4_b:
                raise SystemExit('compare requires a second recording: compare a.mp4 b.mp4')
            labels = tuple(s.strip() for s in ns.labels.split(','))
            print(adb_rec_compare(ns.mp4, ns.mp4_b, times,
                                  out=ns.out or '/tmp/adb_rec_compare.png',
                                  labels=labels, cell_width=ns.cell_width))
        else:
            for path in adb_rec_frames(ns.mp4, out_dir=ns.out_dir,
                                       times=times, fps=ns.fps):
                print(path)
    except (RuntimeError, FileNotFoundError, ValueError) as err:
        raise SystemExit(f'error: {err}')