"""Tests for `adb_state`: the screen fingerprint, the waiting for rest, and the parsing of changes — offline.

The device is not touched: the screen map and the foreground application are stand-ins
(the map is in the real `adb_ui_text` format, so the parsing of the labels is checked on it),
the measurement file lives in `tmp_path`, the time comes from stand-in clocks. What is checked
is what the module exists for: how «did not stir» differs from «moved», and when a measurement
has the right to call the screen frozen.
"""
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import clacoto_tools.adb_.adb_state as state_mod
from clacoto_tools.adb_.adb_state import (ADB_STATE_SETTLE_STEP, ADB_STATE_SETTLE_TIMEOUT, adb_state_diff,
                            adb_state_diff_text, adb_state_last, adb_state_read, adb_state_save,
                            adb_state_settle)

REPO = Path(__file__).resolve().parents[2]
APP = {'package': 'com.example.gov', 'activity': '.MainActivity'}


# ————— the screen measurement —————

def test_adb_state_read_labels_are_without_coordinates(monkeypatch):
    """The map labels are cleaned of coordinates: the screen shift is seen separately, not in every line."""
    _fake_screen(monkeypatch, [_map('Profile', 'Settings')])
    state = adb_state_read(serial='S1')
    assert state['labels'] == ['Profile tap', 'Settings tap']
    assert state['package'] == 'com.example.gov' and state['activity'] == '.MainActivity'
    assert state['settled'] is True


def test_adb_state_read_header_line_is_not_a_label(monkeypatch):
    """The first line of the map is the application, in the labels it is extra: otherwise the screen makeup is inflated."""
    _fake_screen(monkeypatch, [_map('Profile')])
    assert 'MainActivity' not in ' '.join(adb_state_read()['labels'])


def test_adb_state_read_of_empty_screen_is_a_state(monkeypatch):
    """A screen without labels (Canvas, WebView) — there is a state, it is just empty."""
    _fake_screen(monkeypatch, [''])
    state = adb_state_read()
    assert state['map'] == '' and state['labels'] == [] and state['fingerprint']


def test_adb_state_read_fingerprint_follows_the_app(monkeypatch):
    """The map is the same for two empty screens of different programs — the fingerprint must tell them apart."""
    _fake_screen(monkeypatch, [''], app={'package': 'com.a', 'activity': '.A'})
    first = adb_state_read()['fingerprint']
    _fake_screen(monkeypatch, [''], app={'package': 'com.b', 'activity': '.B'})
    second = adb_state_read()['fingerprint']
    assert first != second and len(first) == 12


def test_adb_state_read_fingerprint_moves_with_every_coordinate(monkeypatch):
    """The same labels at other points — another fingerprint: a scroll must not be called rest."""
    _fake_screen(monkeypatch, [_map('Profile', coords=[(540, 400)])])
    here = adb_state_read()['fingerprint']
    _fake_screen(monkeypatch, [_map('Profile', coords=[(540, 900)])])
    assert adb_state_read()['fingerprint'] != here


def test_adb_state_read_passes_dump_failure_through(monkeypatch):
    """The dump failed (an animation, a protected window) — the reason goes out, not an empty measurement."""
    monkeypatch.setattr(state_mod, 'adb_ui_nodes', _raise_dump)
    with pytest.raises(RuntimeError, match='the window does not give a dump'):
        adb_state_read()


# ————— the waiting for rest —————

def test_adb_state_settle_needs_two_identical_measurements(monkeypatch):
    """Rest is two measurements with one fingerprint: one means nothing, the screen could have been animating."""
    _fake_screen(monkeypatch, [_map('Profile'), _map('Profile')])
    clock = _clock(monkeypatch)
    state = adb_state_settle()
    assert state['settled'] is True and clock.slept == [ADB_STATE_SETTLE_STEP]


def test_adb_state_settle_waits_out_the_animation(monkeypatch):
    """While the screen is redrawing, a measurement is not rest: it waits as many steps as needed."""
    _fake_screen(monkeypatch, [_map('Profile'), _map('Profile', 'Search'), _map('Profile', 'Search')])
    clock = _clock(monkeypatch)
    assert adb_state_settle(timeout=30)['settled'] is True
    assert clock.slept == [ADB_STATE_SETTLE_STEP] * 2


def test_adb_state_settle_reports_moving_screen_without_lying(monkeypatch):
    """The screen did not freeze (a video, an indicator) — `settled: False`, not an error: taken on the fly."""
    _fake_screen(monkeypatch, [_map('Frame', coords=[(540, y)]) for y in range(400, 2800, 100)])
    clock = _clock(monkeypatch)
    state = adb_state_settle()
    assert state['settled'] is False
    waited = clock.now - 1_000.0
    assert ADB_STATE_SETTLE_TIMEOUT <= waited < ADB_STATE_SETTLE_TIMEOUT + ADB_STATE_SETTLE_STEP


def test_adb_state_settle_ignores_dumps_lost_on_animation(monkeypatch):
    """A dump in the middle of an animation — «not yet frozen», not a failure: the rest is counted after it."""
    _fake_screen(monkeypatch, [_map('Profile'), _map('Profile')])
    monkeypatch.setattr(state_mod, 'adb_ui_nodes', _first_dump_fails())
    _clock(monkeypatch)
    assert adb_state_settle()['settled'] is True


def test_adb_state_settle_without_a_single_dump_says_so(monkeypatch):
    """Not one measurement succeeded — this is an error, «an empty screen» here is indistinguishable from blindness."""
    monkeypatch.setattr(state_mod, 'adb_ui_nodes', _raise_dump)
    _clock(monkeypatch)
    with pytest.raises(RuntimeError, match='did not give itself to measurement'):
        adb_state_settle()


def test_adb_state_diff_calls_unchanged_screen_a_miss(monkeypatch):
    """The fingerprints are equal — the screen did not stir: this is what a miss near the button looks like."""
    before = _state(_map('Profile', 'Settings'))
    diff = adb_state_diff(before, before)
    assert diff['same'] is True and diff['moved'] is False
    assert 'the screen did not change' in adb_state_diff_text(diff)


def test_adb_state_diff_names_what_appeared_and_gone(monkeypatch):
    """What appeared and what disappeared — by the labels, not by the feeling «something changed»."""
    diff = adb_state_diff(_state(_map('Profile', 'Settings')), _state(_map('Profile', 'Search')))
    assert diff['appeared'] == ['Search tap'] and diff['gone'] == ['Settings tap']
    assert adb_state_diff_text(diff).splitlines() == \
        ['appeared: Search tap', 'gone: Settings tap']


def test_adb_state_diff_calls_same_labels_new_places_a_shift(monkeypatch):
    """The labels are the same, the coordinates are different — the content moved: this is what the end of a list looks like."""
    diff = adb_state_diff(_state(_map('Profile', 'Settings', coords=[(540, 400), (540, 700)])),
                         _state(_map('Profile', 'Settings', coords=[(540, 900), (540, 1200)])))
    assert diff['moved'] is True and not diff['appeared'] and not diff['gone']
    assert 'the content moved' in adb_state_diff_text(diff)


def test_adb_state_diff_sees_the_app_change(monkeypatch):
    """The application changed — this is a separate fact, not «appeared/gone»."""
    diff = adb_state_diff(_state(_map('Profile')), _state(_map('Profile'), {'package': 'com.bank',
                                                                            'activity': '.Home'}))
    assert diff['app_changed'] is True
    assert diff['from'] == 'com.example.gov/.MainActivity'
    assert adb_state_diff_text(diff).startswith(
        'application: com.example.gov/.MainActivity → com.bank/.Home')


def test_adb_state_diff_counts_repeated_labels_as_items(monkeypatch):
    """Two identical lines, one became one — this is a disappearance: a set would not count it."""
    diff = adb_state_diff(_state(_map('Item', 'Item')), _state(_map('Item')))
    assert diff['gone'] == ['Item tap'] and diff['appeared'] == []


@pytest.mark.parametrize('before, expected', [
    ({}, False),          # nothing to compare with — nothing «changed»
    (None, False),
])
def test_adb_state_diff_without_previous_measurement(before, expected):
    """The first measurement in a session: `same` and `moved` are not invented, the comparison text is empty."""
    diff = adb_state_diff(before, _state(_map('Profile')))
    assert diff['same'] is expected and diff['moved'] is expected
    assert diff['appeared'] == ['Profile tap'], 'everything new is «appeared», not «changed»'
    assert adb_state_diff_text(adb_state_diff(before, _state(''))) == ''


def test_adb_state_app_of_off_screen_is_empty(monkeypatch):
    """There is no focus (the screen is off, a lock) — the application is an empty string, not `/`."""
    assert state_mod._app_of({'package': '', 'activity': ''}) == ''
    assert state_mod._app_of({}) == ''


# ————— the memory between processes —————

def test_adb_state_remembers_measurement_between_processes(monkeypatch, tmp_path):
    """Every shell command is its own process: the measurement is passed on only through the file."""
    _tempdir(monkeypatch, tmp_path)
    state = _state(_map('Profile'))
    saved = adb_state_save(state, serial='emulator-5554')
    assert saved == str(tmp_path / 'adb_state_emulator-5554.json')
    assert adb_state_last(serial='emulator-5554') == state


def test_adb_state_files_of_two_devices_do_not_collide(monkeypatch, tmp_path):
    """Every device has its own file: otherwise one device's measurement is compared with another's screen."""
    _tempdir(monkeypatch, tmp_path)
    adb_state_save(_state(_map('Profile')), serial='AAA')
    assert adb_state_last(serial='BBB') == {}


@pytest.mark.parametrize('serial, name', [
    ('', 'default'),
    ('emulator-5554\t-x', 'emulator-5554_-x'),     # a tab does not fit into a file name
    ('10.0.0.1:5555', '10.0.0.1_5555'),
])
def test_adb_state_filename_survives_any_serial(serial, name, monkeypatch, tmp_path):
    """The serial lands in the file name cleaned: an arbitrary address does not create a file in the wrong place."""
    _tempdir(monkeypatch, tmp_path)
    assert Path(adb_state_save(_state(_map()), serial=serial)).name == f'adb_state_{name}.json'


def test_adb_state_last_of_broken_file_is_no_measurement(monkeypatch, tmp_path):
    """The measurement file is spoiled or missing — an empty dict: the first measurement, not a crash."""
    _tempdir(monkeypatch, tmp_path)
    (tmp_path / 'adb_state_default.json').write_text('{broken', encoding='utf-8')
    assert adb_state_last() == {}


# ————— CLI —————

def test_adb_state_cli_last_without_measurements_says_so(tmp_path):
    """The first run — «there were no measurements yet» and code 0, the comparison is not invented."""
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.adb_.adb_state', 'last'], cwd=str(REPO),
                          env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO), 'TMPDIR': str(tmp_path)},
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0 and 'there were no measurements yet' in proc.stdout


# ————— the comparison of two measurements —————

def _state(map_text: str, app: dict = APP) -> dict:
    """A measurement as `adb_state_read` would return it: the fingerprint is counted for real."""
    state = {'time': 0.0, 'package': app['package'], 'activity': app['activity'],
             'map': map_text, 'labels': [state_mod._line_label(line)
                                         for line in map_text.splitlines()[1:]], 'settled': True}
    state['fingerprint'] = state_mod._fingerprint(state)
    return state


# ————— stand-ins —————


class _Clock:
    """The test clock: `sleep` moves the hand and records itself — by it the number of steps is seen."""

    def __init__(self):
        self.now = 1_000.0
        self.slept: list = []

    def monotonic(self):
        return self.now

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def _clock(monkeypatch) -> _Clock:
    clock = _Clock()
    monkeypatch.setattr(state_mod, 'time', clock)
    return clock


def _tempdir(monkeypatch, tmp_path):
    """`tempfile.gettempdir()` — into `tmp_path`: `gettempdir` is cached for the whole process."""
    monkeypatch.setattr(state_mod, 'tempfile', SimpleNamespace(gettempdir=lambda: str(tmp_path)))


def _map(*labels, coords=(), app='com.example.gov/.MainActivity') -> str:
    """The screen map in the `adb_ui_text` format: the first line is the application, then the targets."""
    lines = [app]
    for i, label in enumerate(labels):
        x, y = coords[i] if i < len(coords) else (540, 400 + 100 * i)
        lines.append('[{:>4},{:>4}] {:<40} {}'.format(x, y, label, 'tap'))
    return '\n'.join(lines)


def _fake_screen(monkeypatch, maps: list, app: dict = None) -> None:
    """The screen by the list of maps: every measurement takes the next one, the last one repeats."""
    picked: list = []

    def text(serial='', nodes=None):
        value = maps[min(len(picked), len(maps) - 1)]
        picked.append(1)
        return value

    monkeypatch.setattr(state_mod, 'adb_ui_text', text)
    monkeypatch.setattr(state_mod, 'adb_ui_nodes', lambda serial='', **kwargs: [{}])
    monkeypatch.setattr(state_mod, 'adb_app_current', lambda serial='', **kwargs: dict(app or APP))


def _raise_dump(serial='', **kwargs):
    raise RuntimeError('the window does not give a dump')


def _first_dump_fails():
    """The first dump fails on an animation, then — in order."""
    attempts = []

    def nodes(serial='', **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError('the dump is empty — the screen is animating')
        return [{}]

    return nodes