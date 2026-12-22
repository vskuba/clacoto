"""Tests for `adb_doc`: the DocumentsUI save dialog — focus, button, waiting for the file (without a device).

Time is substituted with a clock that walks by `sleep`, not by the wall: the wait loops run
through dozens of iterations instantly. The directory on the device is the output of `stat`,
its substitutes are snapshots, so the real decision «did the file appear and finish writing»
is checked, not the fact of a mock call.
"""
import pytest

import clacoto_tools.adb_.adb_doc as doc_mod
from clacoto_tools.adb_.adb_doc import adb_doc_save


# ————— the directory snapshot —————

def test_adb_doc_stat_snapshot_reads_name_size_and_mtime(monkeypatch):
    """The file stamp is `(size, mtime)` from `stat`; the name is taken from the path, the path is dropped."""
    _fake_run(monkeypatch, '/sdcard/Download/report_1.pdf|1700000000|1234')
    assert doc_mod._stat_snapshot('/sdcard/Download', '') == {'report_1.pdf': (1234, 1700000000)}


def test_adb_doc_stat_snapshot_skips_glob_noise(monkeypatch):
    """The noise of an unexpanded glob — an empty snapshot, not a nonexistent file named from the error."""
    _fake_run(monkeypatch, "stat: '/sdcard/Download/*': No such file or directory")
    assert doc_mod._stat_snapshot('/sdcard/Download', '') == {}


def test_adb_doc_stat_snapshot_treats_dead_catalog_as_empty(monkeypatch):
    """The directory is unavailable — an empty snapshot: the loop learns about a missing directory, not this parse."""
    def boom(*args, **kwargs):
        raise RuntimeError('adb shell stat')
    monkeypatch.setattr(doc_mod, 'adb_run', boom)
    assert doc_mod._stat_snapshot('/sdcard/Download', '') == {}


def test_adb_doc_file_diff_names_new_or_updated_file():
    """A fresh or updated file is named; an unchanged directory — an empty string."""
    before = {'a.pdf': (10, 100), 'b.pdf': (20, 200)}
    assert doc_mod._file_diff(before, {**before, 'c.pdf': (5, 300)}) == 'c.pdf'
    assert doc_mod._file_diff(before, {**before, 'a.pdf': (11, 100)}) == 'a.pdf'
    assert doc_mod._file_diff(before, {**before, 'b.pdf': (20, 201)}) == 'b.pdf'
    assert doc_mod._file_diff(before, dict(before)) == ''


# ————— the button —————

@pytest.mark.parametrize('text', ['Зберегти', 'Save', 'ЗБЕРЕГТИ', 'Сохранить (Зберегти)'])
def test_adb_doc_pick_button_matches_label_any_locale(text):
    """The button is searched by substring without case: the UA locale and EN are equal."""
    assert doc_mod._pick_button([_node(text, tap=(1, 2))], doc_mod._ADB_DOC_SAVE_TEXTS) == \
        {'text': text, 'clickable': True, 'tap': (1, 2)}


def test_adb_doc_pick_button_skips_non_clickable_and_other_text():
    """A non-clickable «Save» label — a heading, not a button: a tap on it cancels the dialog."""
    nodes = [_node('Save to PDF', clickable=False), _node('Cancel')]
    assert doc_mod._pick_button(nodes, doc_mod._ADB_DOC_SAVE_TEXTS) == {}


# ————— the save path —————

@pytest.mark.parametrize('save_dir, expected', [
    ('Download', '/sdcard/Download'),        # without `/` — under `/sdcard/`
    ('/sdcard/Documents', '/sdcard/Documents'),  # absolute — as is
])
def test_adb_doc_save_dir_normalized_once(save_dir, expected, monkeypatch):
    """The directory is normalized once: `stat` and the output path name the same place."""
    _clock(monkeypatch)
    seen = _fake_catalog(monkeypatch, [{}, {'report_1.pdf': (100, 5)}])
    _fake_focus(monkeypatch, 'com.google.android.documentsui')
    _fake_nodes(monkeypatch, [_node('Зберегти', tap=(880, 2100))])
    taps = _fake_tap(monkeypatch)
    assert adb_doc_save(save_dir=save_dir, timeout=4) == f'{expected}/report_1.pdf'
    assert set(seen) == {expected}


# ————— the whole cycle —————

def test_adb_doc_save_waits_for_the_file_to_finish_writing(monkeypatch):
    """The file is given only when the stamp matched two polls and the size is nonzero.

    A write through MediaStore starts with a zero-size hole: given at once, it
    arrives as a truncated PDF — this is the case the test catches.
    """
    _clock(monkeypatch)
    old = {'report.pdf': (10, 100)}
    _fake_catalog(monkeypatch, [old, old,
                                {**old, 'report_1.pdf': (0, 200)},
                                {**old, 'report_1.pdf': (0, 200)},
                                {**old, 'report_1.pdf': (5000, 200)},
                                {**old, 'report_1.pdf': (5000, 200)}])
    _fake_focus(monkeypatch, 'com.google.android.documentsui')
    _fake_nodes(monkeypatch, [_node('Зберегти', tap=(880, 2100))])
    taps = _fake_tap(monkeypatch)
    assert adb_doc_save(timeout=30) == '/sdcard/Download/report_1.pdf'
    assert taps == [(880, 2100)]


def test_adb_doc_save_confirms_overwrite_dialog(monkeypatch):
    """A name collision: «Замінити» is confirmed in the same loop, the file arrives after."""
    _clock(monkeypatch)
    _fake_catalog(monkeypatch, [{}, {}, {'report_1.pdf': (0, 5)}, {'report_1.pdf': (70, 5)},
                                {'report_1.pdf': (70, 5)}])
    _fake_focus(monkeypatch, 'com.google.android.documentsui')
    _fake_nodes(monkeypatch, [_node('Зберегти', tap=(880, 2100)),
                              _node('Замінити', tap=(540, 1200))])
    taps = _fake_tap(monkeypatch)
    assert adb_doc_save(timeout=30) == '/sdcard/Download/report_1.pdf'
    assert taps == [(880, 2100), (540, 1200)]


def test_adb_doc_save_names_package_that_kept_the_focus(monkeypatch):
    """The dialog did not open — the package holding the screen is named, not a silent timeout."""
    _clock(monkeypatch)
    _fake_catalog(monkeypatch, [{}])
    _fake_focus(monkeypatch, 'com.example.gov')
    _fake_nodes(monkeypatch, [])
    _fake_tap(monkeypatch)
    with pytest.raises(RuntimeError) as err:
        adb_doc_save(timeout=2)
    assert 'did not take the focus' in str(err.value) and 'com.example.gov' in str(err.value)


def test_adb_doc_save_without_button_lists_clickable_labels(monkeypatch):
    """There is no button — the diagnostics list what is clickable, and by that the screen is checked."""
    _clock(monkeypatch)
    _fake_catalog(monkeypatch, [{}])
    _fake_focus(monkeypatch, 'com.google.android.documentsui')
    _fake_nodes(monkeypatch, [_node('OK'), _node('Internal storage', clickable=False)])
    _fake_tap(monkeypatch)
    with pytest.raises(RuntimeError) as err:
        adb_doc_save(timeout=2)
    assert '«Зберегти» was not waited for' in str(err.value) and 'OK' in str(err.value)
    assert 'Internal' not in str(err.value)


def test_adb_doc_save_reports_file_that_never_came(monkeypatch):
    """The dialog worked, the file is missing — this is a `TimeoutError` with the directory, not an empty path."""
    _clock(monkeypatch)
    _fake_catalog(monkeypatch, [{'report.pdf': (10, 100)}])
    _fake_focus(monkeypatch, 'com.google.android.documentsui')
    _fake_nodes(monkeypatch, [_node('Зберегти', tap=(880, 2100))])
    _fake_tap(monkeypatch)
    with pytest.raises(TimeoutError, match='/sdcard/Download'):
        adb_doc_save(timeout=2)


def test_adb_doc_save_returns_early_file_of_stable_size(monkeypatch):
    """A file already finished by the first poll does not wait for extra pauses: the stamp matched — the answer is there."""
    _clock(monkeypatch)
    _fake_catalog(monkeypatch, [{}, {'report_9.pdf': (400, 5)}])
    _fake_focus(monkeypatch, 'com.google.android.documentsui')
    _fake_nodes(monkeypatch, [_node('Save', tap=(10, 20))])
    _fake_tap(monkeypatch)
    assert adb_doc_save(timeout=30) == '/sdcard/Download/report_9.pdf'


# ————— stand-ins —————


class _Clock:
    """The test clock: `sleep` moves the hand, `monotonic` shows it."""

    def __init__(self, start: float = 1_000.0):
        self.now = start

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _clock(monkeypatch):
    monkeypatch.setattr(doc_mod, 'time', _Clock())


def _node(text: str, tap=(0, 0), clickable: bool = True) -> dict:
    return {'text': text, 'clickable': clickable, 'tap': tap}


def _fake_run(monkeypatch, out: str):
    monkeypatch.setattr(doc_mod, 'adb_run', lambda *args, **kwargs: out)


def _fake_catalog(monkeypatch, snapshots: list) -> list:
    """The directory on the device: `{name: (size, mtime)}` per `stat` poll snapshot.

    The last snapshot repeats — so the cycle lives out its deadline if the file
    never appeared. The list of directories actually polled is returned.
    """
    asked = []

    def run(*args, **kwargs):
        command = args[-1]
        path = next(token for token in command.split() if token.endswith('/*'))[:-2]
        asked.append(path)
        state = snapshots[min(len(asked) - 1, len(snapshots) - 1)]
        if not state:
            return f"stat: '{path}/*': No such file or directory"
        return '\n'.join(f'{path}/{name}|{stamp[1]}|{stamp[0]}' for name, stamp in state.items())

    monkeypatch.setattr(doc_mod, 'adb_run', run)
    return asked


def _fake_focus(monkeypatch, package: str):
    monkeypatch.setattr(doc_mod, 'adb_app_current', lambda serial='': {'package': package})


def _fake_nodes(monkeypatch, nodes: list):
    monkeypatch.setattr(doc_mod, 'adb_ui_nodes', lambda serial='': list(nodes))


def _fake_tap(monkeypatch) -> list:
    taps: list = []
    monkeypatch.setattr(doc_mod, 'adb_input_tap',
                        lambda x, y, serial='': taps.append((x, y)))
    return taps