"""Tests for `adb_rec`: the order of the ffmpeg keys, parsing the recordings into frames, the sheet and the pair — without ffmpeg and adb.

Neither `ffmpeg` nor `adb` is run: `subprocess` in the module is replaced (ffmpeg writes real
PNGs into `tmp_path`, ffprobe answers with a printed duration), `shutil.which` and
`tempfile.mkdtemp` are stand-ins too, `adb_file_pull` puts the file locally. What is checked
is what only the eye would check otherwise: the exact `-ss` after `-i`, the frame names with
the time, the sheet geometry and the «the recording broke» decision by the pair
«how long the process lived + how much it recorded».
"""
import shutil as real_shutil
import subprocess as real_subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

import clacoto_tools.adb_.adb_rec as rec_mod
from clacoto_tools.adb_.adb_rec import (ADB_REC_LIMIT, ADB_REC_START_DELAY, adb_rec_compare, adb_rec_frames,
                          adb_rec_record, adb_rec_sheet)

FRAME_SIZE = (540, 960)
CELL_W, CELL_H = 270, 480
GAP = 8


# ————— parsing the mp4 into frames —————

def test_adb_rec_frames_seeks_after_input_for_exact_frames(monkeypatch, tmp_path):
    """`-ss` stands after `-i`: screenrecord has key frames once a second, a fast
    seek before `-i` would pull the frame to a neighbour, and the «moment of the tap» would come wrong."""
    mp4 = _fake_video(tmp_path)
    sub = _fake_sub(monkeypatch)
    paths = adb_rec_frames(str(mp4), str(tmp_path / 'f'), times=[0.5, '1.25'])
    assert [Path(p).name for p in paths] == ['f0.50.png', 'f1.25.png']
    for cmd, mark in zip(sub.ffmpeg_cmds, ('0.500', '1.250')):
        assert cmd[:5] == ['/usr/bin/ffmpeg', '-loglevel', 'error', '-i', str(mp4)]
        assert cmd[5:7] == ['-ss', mark] and '-frames:v' in cmd


def test_adb_rec_frames_by_fps_names_them_in_order(monkeypatch, tmp_path):
    """The rate instead of the moments — the template `f-%04d.png`, the list sorted by time."""
    mp4 = _fake_video(tmp_path)
    sub = _fake_sub(monkeypatch, frames=3)
    paths = adb_rec_frames(str(mp4), str(tmp_path / 'f'), fps=2)
    assert [Path(p).name for p in paths] == ['f-0001.png', 'f-0002.png', 'f-0003.png']
    assert sub.ffmpeg_cmds[0][5:7] == ['-vf', 'fps=2']


def test_adb_rec_frames_without_times_or_fps_refuses(monkeypatch, tmp_path):
    """Neither the moments nor the rate — a refusal, not a silently empty frames directory."""
    mp4 = _fake_video(tmp_path)
    _fake_sub(monkeypatch)
    with pytest.raises(ValueError, match='times'):
        adb_rec_frames(str(mp4), str(tmp_path / 'f'))


def test_adb_rec_frames_missing_video_named(monkeypatch, tmp_path):
    """The recording file is missing — `FileNotFoundError` with the path, ffmpeg is not touched."""
    sub = _fake_sub(monkeypatch)
    with pytest.raises(FileNotFoundError, match='nope.mp4'):
        adb_rec_frames(str(tmp_path / 'nope.mp4'), str(tmp_path / 'f'), times=[1.0])
    assert sub.ffmpeg_cmds == []


def test_adb_rec_frames_broken_container_passes_ffmpeg_reason(monkeypatch, tmp_path):
    """A broken container — the error carries the stderr tail from ffmpeg, not «something went wrong»."""
    mp4 = _fake_video(tmp_path)
    _fake_sub(monkeypatch, ok=False, err='Invalid data found when processing input')
    with pytest.raises(RuntimeError, match='Invalid data'):
        adb_rec_frames(str(mp4), str(tmp_path / 'f'), times=[1.0])


def test_adb_rec_frames_without_ffmpeg_names_the_system_package(monkeypatch, tmp_path):
    """ffmpeg is a system package: the absence is named by an error, not a quiet empty list."""
    mp4 = _fake_video(tmp_path)
    _fake_sub(monkeypatch)
    _fake_which(monkeypatch, ffmpeg=None)
    with pytest.raises(FileNotFoundError, match='ffmpeg is not found'):
        adb_rec_frames(str(mp4), str(tmp_path / 'f'), times=[1.0])


# ————— the duration —————

@pytest.mark.parametrize('answer, expected', [
    ('9.750000\n', 9.75),
    ('N/A\n8.5\n', 8.5),          # moov without a total duration — the number is searched further
])
def test_adb_ffprobe_duration_takes_the_first_number(answer, expected, monkeypatch):
    """The emulator writes a container without a total duration — the duration is taken from the stream."""
    _fake_sub(monkeypatch, duration=answer)
    assert rec_mod._ffprobe_duration('a.mp4') == expected


def test_adb_ffprobe_duration_without_numbers_says_so(monkeypatch):
    """Not a single number — `RuntimeError` about the file, not `ValueError` from the parsing."""
    _fake_sub(monkeypatch, duration='N/A\n')
    with pytest.raises(RuntimeError, match='did not name the duration'):
        rec_mod._ffprobe_duration('a.mp4')


# ————— the screen recording —————

def test_adb_rec_record_acts_after_the_first_frame(monkeypatch, tmp_path):
    """A tap in the same second as the start falls into the silence before the first frame — hence the delay."""
    out = tmp_path / 'rec.mp4'
    journal = _record(monkeypatch, tmp_path, seconds=10)[0]
    adb_rec_record(out=str(out), during='input tap 540 2200', seconds=10, serial='S1')
    assert [e for e in journal if e[0] == 'adb'] == \
        [('adb', 'input tap 540 2200', ADB_REC_START_DELAY)]


def test_adb_rec_record_pulls_only_after_the_recorder_exits(monkeypatch, tmp_path):
    """The mp4 is finished at the process exit: `pull` too early — a broken container."""
    out = tmp_path / 'rec.mp4'
    journal = _record(monkeypatch, tmp_path, seconds=4, lived=4.0)[0]
    assert adb_rec_record(out=str(out), seconds=4) == \
        {'file': str(out), 'bytes': 2048, 'seconds': 4, 'recorded': 9.75}
    assert [event[0] for event in journal] == ['popen', 'wait', 'pull', 'rm']


def test_adb_rec_record_removes_the_recording_of_failed_attempt(monkeypatch, tmp_path):
    """The file on the device is removed both on success and on refusal: /sdcard is not clogged with series."""
    out = tmp_path / 'rec.mp4'
    journal = _record(monkeypatch, tmp_path, seconds=10, lived=0.2, duration='0.2\n')[0]
    with pytest.raises(RuntimeError, match='screenrecord lived'):
        adb_rec_record(out=str(out), seconds=10)
    assert journal[-1][0] == 'rm' and journal[-1][1].startswith('/sdcard/adb_rec-')


def test_adb_rec_record_trims_length_to_device_ceiling(monkeypatch, tmp_path):
    """The device does not record more than `ADB_REC_LIMIT` — the ceiling is named in the arguments."""
    out = tmp_path / 'rec.mp4'
    journal = _record(monkeypatch, tmp_path, seconds=ADB_REC_LIMIT, lived=170)[0]
    result = adb_rec_record(out=str(out), seconds=10_000)
    assert '--time-limit' in journal[0][1] and '180' in journal[0][1]
    assert result['seconds'] == ADB_REC_LIMIT
    assert adb_rec_record(out=str(out), seconds=0)['seconds'] == 1


def test_adb_rec_record_cut_short_names_the_fallback(monkeypatch, tmp_path):
    """HyperOS after a USB reconnection breaks the recording silently — a frame fallback is needed."""
    out = tmp_path / 'rec.mp4'
    _record(monkeypatch, tmp_path, seconds=10, lived=0.0, duration='0.3\n')
    with pytest.raises(RuntimeError, match='adb_burst') as err:
        adb_rec_record(out=str(out), seconds=10)
    assert 'lived 1.0 s of 10 s' in str(err.value) and 'recorded 0.3 s' in str(err.value)


def test_adb_rec_record_static_screen_short_file_is_not_a_cut(monkeypatch, tmp_path):
    """A static screen gives a short duration with a live recording — the decision is by the pair of signs."""
    out = tmp_path / 'rec.mp4'
    _record(monkeypatch, tmp_path, seconds=10, lived=6.0, duration='0.7\n')
    assert adb_rec_record(out=str(out), seconds=10)['recorded'] == 0.7


def test_adb_rec_record_hanged_recorder_points_at_the_limit(monkeypatch, tmp_path):
    """The screen did not stop being written within the term with a margin — the process is killed, the guilt is named."""
    out = tmp_path / 'rec.mp4'
    procs = _record(monkeypatch, tmp_path, seconds=10, hang=True)[2]
    with pytest.raises(RuntimeError, match='did not stop being written for 20 s'):
        adb_rec_record(out=str(out), seconds=10)
    assert procs[0].killed is True


def test_adb_rec_record_without_ffprobe_reports_file_without_length(monkeypatch, tmp_path):
    """Without ffprobe the length is unavailable — it is `None`, but it does not cancel the recording itself."""
    out = tmp_path / 'rec.mp4'
    _record(monkeypatch, tmp_path, seconds=5, ffprobe=False)
    assert adb_rec_record(out=str(out), seconds=5)['recorded'] is None


# ————— the overview sheet —————

def test_adb_rec_sheet_lays_cells_and_pads_the_last_row(monkeypatch, tmp_path):
    """The short row is padded with black: ffmpeg's `tile` lost the tail of the recording silently."""
    mp4 = _fake_video(tmp_path)
    _fake_sheet(monkeypatch, tmp_path, frames=6, duration='12.0\n')
    out = tmp_path / 'sheet.png'
    assert adb_rec_sheet(str(mp4), out=str(out), fps=2, cols=5) == str(out)
    sheet = Image.open(out)
    assert sheet.size == (CELL_W * 5 + GAP * 6, (CELL_H + GAP) * 2 + GAP)
    assert sheet.getpixel((8 + 100, 8 + CELL_H + GAP + 400)) == (120, 60, 200)
    assert sheet.getpixel((8 + 4 * (CELL_W + GAP) + 100, 8 + CELL_H + GAP + 400)) == (0, 0, 0)


def test_adb_rec_sheet_thins_fps_to_stay_readable(monkeypatch, tmp_path):
    """More rows than the ceiling — the rate is cut by the sheet itself: the sheet must be overviewable."""
    mp4 = _fake_video(tmp_path)
    sub = _fake_sheet(monkeypatch, tmp_path, frames=4, duration='200.0\n')
    adb_rec_sheet(str(mp4), out=str(tmp_path / 's.png'), fps=2, cols=5)
    assert sub.ffmpeg_cmds[0][5:7] == ['-vf', 'fps=1,scale=270:-1:flags=lanczos']


def test_adb_rec_sheet_without_frames_says_so(monkeypatch, tmp_path):
    """ffmpeg did not pull out a single frame — this is an error, not an empty png."""
    mp4 = _fake_video(tmp_path)
    _fake_sheet(monkeypatch, tmp_path, frames=0)
    with pytest.raises(RuntimeError, match='did not pull out frames'):
        adb_rec_sheet(str(mp4), out=str(tmp_path / 's.png'))


# ————— the paired comparison —————

def test_adb_rec_compare_pairs_rows_by_time(monkeypatch, tmp_path):
    """A row is a moment, the columns are the recordings: the original and the clone are read at the same times."""
    mp4_a, mp4_b = _fake_video(tmp_path, 'a.mp4'), _fake_video(tmp_path, 'b.mp4')
    _fake_sub(monkeypatch)
    out = tmp_path / 'cmp.png'
    assert adb_rec_compare(str(mp4_a), str(mp4_b), [0.5, 1.5], out=str(out)) == str(out)
    assert Image.open(out).size == (CELL_W * 2 + GAP * 3, (CELL_H + GAP) * 2 + GAP)


def test_adb_rec_compare_without_times_refuses(monkeypatch, tmp_path):
    """There is no shared timeline — there is nothing to compare, they will not be compared."""
    mp4_a, mp4_b = _fake_video(tmp_path, 'a.mp4'), _fake_video(tmp_path, 'b.mp4')
    _fake_sub(monkeypatch)
    with pytest.raises(ValueError, match='times'):
        adb_rec_compare(str(mp4_a), str(mp4_b), [])


def test_adb_rec_compare_names_the_missing_recording(monkeypatch, tmp_path):
    """One of the recordings is missing — the error carries the path of exactly the missing one, not both in a row."""
    mp4_a = _fake_video(tmp_path, 'a.mp4')
    _fake_sub(monkeypatch)
    with pytest.raises(FileNotFoundError, match='b.mp4'):
        adb_rec_compare(str(mp4_a), str(tmp_path / 'b.mp4'), [1.0])


# ————— stand-ins —————


class _Done:
    """The `subprocess.run` answer: the return code and what ffmpeg/ffprobe would have printed."""

    def __init__(self, returncode=0, stdout='', stderr=''):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


class _Clock:
    """The test clock: `sleep` moves the hand, `time` and `monotonic` show it."""

    def __init__(self):
        self.now = 1_000.0

    def monotonic(self):
        return self.now

    def time(self):
        return int(self.now)

    def sleep(self, seconds):
        self.now += seconds


class _Proc:
    """`adb shell screenrecord`: lives `lived` seconds or does not finish at all."""

    def __init__(self, clock, args, journal, lived=0.0, hang=False):
        self.clock, self.args, self.journal = clock, args, journal
        self.lived, self.hang, self.killed = lived, hang, False

    def wait(self, timeout=0):
        if self.hang and not self.killed:
            # hung: the first `wait` times out, after `kill` the process finishes
            raise real_subprocess.TimeoutExpired(cmd=self.args, timeout=timeout)
        self.journal.append(('wait',))
        self.clock.sleep(self.lived)

    def poll(self):
        return None if self.hang else 0

    def kill(self):
        self.killed = True


class _Sub:
    """The `subprocess` of the adb_rec module for parsing a ready mp4: ffmpeg writes the frames into `tmp_path`."""

    def __init__(self, frames=1, duration='9.75\n', ok=True, err=''):
        self.ffmpeg_cmds = []
        self.frames, self.duration, self.ok, self.err = frames, duration, ok, err

    def run(self, cmd, **kwargs):
        if str(cmd[0]).endswith('ffprobe'):
            return _Done(0, self.duration, '')
        self.ffmpeg_cmds.append(cmd)
        if not self.ok:
            return _Done(1, '', self.err)
        _write_frames(cmd[-1], self.frames)
        return _Done(0, '', '')


def _fake_sub(monkeypatch, **kwargs) -> _Sub:
    sub = _Sub(**kwargs)
    monkeypatch.setattr(rec_mod, 'subprocess', SimpleNamespace(
        run=sub.run, Popen=None, DEVNULL=None, TimeoutExpired=real_subprocess.TimeoutExpired))
    _fake_which(monkeypatch)
    return sub


def _fake_which(monkeypatch, ffmpeg='/usr/bin/ffmpeg', ffprobe='/usr/bin/ffprobe'):
    """The presence of ffmpeg/ffprobe in PATH — configurable: the absence is a scenario too."""
    table = {'ffmpeg': ffmpeg, 'ffprobe': ffprobe}
    monkeypatch.setattr(rec_mod, 'shutil', SimpleNamespace(
        which=lambda name: table.get(name), rmtree=real_shutil.rmtree))


def _fake_video(tmp_path, name='a.mp4') -> Path:
    mp4 = tmp_path / name
    mp4.write_bytes(b'\x00\x00\x00\x18ftypmp42')
    return mp4


def _write_frames(target, frames=1):
    """The ffmpeg output: one PNG or a row of `f-%04d.png` — as in the module's real calls."""
    if '%04d' in target:
        for i in range(1, frames + 1):
            _write_frame(target % i)
    else:
        _write_frame(target)


def _write_frame(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', FRAME_SIZE, (120, 60, 200)).save(path)


def _fake_sheet(monkeypatch, tmp_path, frames=1, duration='12.0\n') -> _Sub:
    """The sheet: ffmpeg writes `frames` frames into a temporary directory, ffprobe is called for the duration."""
    sub = _Sub(frames=frames, duration=duration)
    monkeypatch.setattr(rec_mod, 'subprocess', SimpleNamespace(
        run=sub.run, Popen=None, DEVNULL=None, TimeoutExpired=real_subprocess.TimeoutExpired))
    _fake_which(monkeypatch)

    def mkdtemp(prefix='', **kwargs):
        path = tmp_path / (prefix.strip('-') or 'tmp')
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    monkeypatch.setattr(rec_mod, 'tempfile', SimpleNamespace(mkdtemp=mkdtemp))
    return sub


def _record(monkeypatch, tmp_path, seconds=10, lived=9.5, hang=False, ffprobe=True,
            duration='9.75\n') -> tuple:
    """A recording without adb: the clock, a process for `lived` seconds, `adb_file_pull` and the event journal."""
    clock = _Clock()
    journal: list = []
    procs: list = []
    monkeypatch.setattr(rec_mod, 'time', clock)

    def popen(args, **kwargs):
        proc = _Proc(clock, args, journal, lived=lived, hang=hang)
        procs.append(proc)
        journal.append(('popen', args))
        return proc

    def probe(cmd, **kwargs):
        return _Done(0, duration if ffprobe else '', '')

    monkeypatch.setattr(rec_mod, 'subprocess', SimpleNamespace(
        run=probe, Popen=popen, DEVNULL=None, TimeoutExpired=real_subprocess.TimeoutExpired))
    _fake_which(monkeypatch, ffprobe='/usr/bin/ffprobe' if ffprobe else None)

    def pull(remote, local_dir, **kwargs):
        journal.append(('pull', remote))
        landed = Path(local_dir) / Path(remote).name
        landed.write_bytes(b'x' * 2048)
        return str(landed)

    monkeypatch.setattr(rec_mod, 'adb_file_pull', pull)

    def adb(*args, serial='', **kwargs):
        if args[:3] == ('shell', 'rm', '-f'):
            journal.append(('rm', args[3]))
        else:
            journal.append(('adb', args[1], clock.now - 1_000.0))
        return ''

    monkeypatch.setattr(rec_mod, 'adb_run', adb)
    return journal, clock, procs