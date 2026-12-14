"""Tests for `adb_emu`: finding the AVD among the devices, waiting for the boot, the emulator binary — offline.

Neither `emulator` nor `adb` is called: `adb devices` and `adb run` hand out pre-written
answers, launching the binary is substituted, time walks by `sleep`. The decisions are
checked: which serial counts as your own AVD, whether the emulator counts as booted, where
to put the log and what to do if the device did not disappear after `emu kill`.
"""
import os
from types import SimpleNamespace

import pytest

import clacoto.adb_.adb_emu as emu_mod
from clacoto.adb_.adb_emu import (ADB_EMU_HEADLESS_ARGS, adb_emu_kill, adb_emu_ready, adb_emu_sleep,
                          adb_emu_up)


# ————— which serial counts as an emulator —————

def test_adb_emu_serials_keeps_only_emulators(monkeypatch):
    """A physical phone is not an emulator, even if it hangs around in `adb devices`."""
    _fake_devices(monkeypatch, [['emulator-5554', 'RZ8T12ME', 'emulator-5556']])
    assert emu_mod._emu_serials() == ['emulator-5554', 'emulator-5556']


def test_adb_emu_serial_takes_avd_name_from_first_line(monkeypatch):
    """The console answers «name\\r\\nOK» — the first line is compared, not the answer whole."""
    _fake_devices(monkeypatch, [['emulator-5554', 'emulator-5556']])
    calls = _fake_run(monkeypatch, {('emu', 'avd', 'name'):
                                    _by_serial({'emulator-5554': 'other_avd\r\nOK',
                                                'emulator-5556': 'reserve_avd\r\nOK'})})
    assert emu_mod._emu_serial('reserve_avd') == 'emulator-5556'
    assert [args for args, _ in calls] == [('emu', 'avd', 'name')] * 2


def test_adb_emu_serial_of_other_name_is_empty(monkeypatch):
    """Another AVD is running, but not this one: no serial — and another emulator will be started."""
    _fake_devices(monkeypatch, [['emulator-5554']])
    _fake_run(monkeypatch, {('emu', 'avd', 'name'): 'pixel_api\r\nOK'})
    assert emu_mod._emu_serial('reserve_avd') == ''


def test_adb_emu_serial_without_name_asks_nothing(monkeypatch):
    """No name — not one `adb emu avd name`: polling all devices decides nothing."""
    _fake_devices(monkeypatch, [['emulator-5554']])
    calls = _fake_run(monkeypatch, {('emu', 'avd', 'name'): 'reserve_avd\r\nOK'})
    assert emu_mod._emu_serial('') == '' and calls == []


# ————— the launch —————

def test_adb_emu_up_reuses_running_avd(monkeypatch, tmp_path):
    """An already-running AVD — not a second instance: the serial is given as is, the binary was not touched."""
    _clock(monkeypatch)
    _tempdir(monkeypatch, tmp_path)
    _fake_devices(monkeypatch, [['emulator-5554']])
    _fake_run(monkeypatch, {('emu', 'avd', 'name'): 'reserve_avd\r\nOK',
                             ('shell', 'getprop', 'sys.boot_completed'): '1'})
    sub = _fake_subprocess(monkeypatch, which='')
    log = os.path.join(str(tmp_path), 'adb_emu_reserve_avd.log')
    assert adb_emu_up('reserve_avd') == {'serial': 'emulator-5554', 'started': False, 'log': log}
    assert sub.popen_calls == []


def test_adb_emu_up_waits_for_boot_not_for_transport(monkeypatch, tmp_path):
    """`adb devices` shows the emulator before it finishes booting: we wait for `sys.boot_completed`."""
    _clock(monkeypatch)
    _tempdir(monkeypatch, tmp_path)
    _fake_devices(monkeypatch, [['emulator-5554']])
    _fake_run(monkeypatch, {('emu', 'avd', 'name'): 'reserve_avd\r\nOK',
                            ('shell', 'getprop', 'sys.boot_completed'): _next(['0', '0', '1'])})
    assert adb_emu_up('reserve_avd', timeout=60)['serial'] == 'emulator-5554'


def test_adb_emu_up_boot_timeout_names_serial_and_limit(monkeypatch, tmp_path):
    """The transport is there, the boot is not — `TimeoutError`, not work on a black screen."""
    _clock(monkeypatch)
    _tempdir(monkeypatch, tmp_path)
    _fake_devices(monkeypatch, [['emulator-5554']])
    _fake_run(monkeypatch, {('emu', 'avd', 'name'): 'reserve_avd\r\nOK',
                            ('shell', 'getprop', 'sys.boot_completed'): '0'})
    with pytest.raises(TimeoutError, match='emulator-5554'):
        adb_emu_up('reserve_avd', timeout=5)


def test_adb_emu_up_cold_start_launches_headless_and_waits_for_device(monkeypatch, tmp_path):
    """Your own device is missing — the emulator starts in its own session, the serial is waited for among the new ones."""
    _clock(monkeypatch)
    _tempdir(monkeypatch, tmp_path)
    _fake_devices(monkeypatch, [[], [], ['emulator-5554']])
    _fake_run(monkeypatch, {('shell', 'getprop', 'sys.boot_completed'): '1'})
    sub = _fake_subprocess(monkeypatch, which='/opt/emulator')
    monkeypatch.setattr(emu_mod, '_emu_binary', lambda: '/opt/emulator')
    result = adb_emu_up('reserve_avd', timeout=30)
    (args, kwargs), = sub.popen_calls
    assert args == ['/opt/emulator', '-avd', 'reserve_avd', *ADB_EMU_HEADLESS_ARGS]
    assert kwargs['start_new_session'] is True, 'the emulator must outlive the calling process'
    assert result['serial'] == 'emulator-5554' and result['started'] is True
    assert os.path.isfile(result['log']), 'the launch log is written, otherwise there is nothing to explain the crash with'


def test_adb_emu_up_window_keeps_audio_flag_only(monkeypatch, tmp_path):
    """`headless=False` drops the window flags, `-no-audio` remains: sound is not needed in CI."""
    _clock(monkeypatch)
    _tempdir(monkeypatch, tmp_path)
    _fake_devices(monkeypatch, [[], [], ['emulator-5554']])
    _fake_run(monkeypatch, {('shell', 'getprop', 'sys.boot_completed'): '1'})
    monkeypatch.setattr(emu_mod, '_emu_binary', lambda: '/opt/emulator')
    sub = _fake_subprocess(monkeypatch, which='')
    adb_emu_up('reserve_avd', headless=False, timeout=30)
    assert sub.popen_calls[0][0] == ['/opt/emulator', '-avd', 'reserve_avd', '-no-audio']


def test_adb_emu_up_timeout_points_to_the_log(monkeypatch, tmp_path):
    """The device never came up — the error names the wait ceiling and the path to the launch log."""
    _clock(monkeypatch)
    _tempdir(monkeypatch, tmp_path)
    _fake_devices(monkeypatch, [[]])
    _fake_run(monkeypatch, {})
    monkeypatch.setattr(emu_mod, '_emu_binary', lambda: '/opt/emulator')
    _fake_subprocess(monkeypatch, which='')
    with pytest.raises(TimeoutError) as err:
        adb_emu_up('reserve_avd', timeout=5)
    assert '5 s' in str(err.value) and str(tmp_path / 'adb_emu_reserve_avd.log') in str(err.value)


# ————— the shutdown —————

def test_adb_emu_kill_of_stopped_emulator_says_so(monkeypatch):
    """Nothing to switch off — `RuntimeError` with the AVD name, not a silent «done»."""
    _clock(monkeypatch)
    _fake_devices(monkeypatch, [[]])
    calls = _fake_run(monkeypatch, {})
    with pytest.raises(RuntimeError, match='reserve_avd'):
        adb_emu_kill(name='reserve_avd')
    assert calls == [], 'if there is no emulator, there is nowhere for `adb emu kill` to go'


def test_adb_emu_kill_waits_for_device_to_disappear(monkeypatch):
    """`emu kill` is asynchronous: the shutdown counts as the disappearance from `adb devices`."""
    _clock(monkeypatch)
    _fake_devices(monkeypatch, [['emulator-5554'], []])
    calls = _fake_run(monkeypatch, {})
    adb_emu_kill(serial='emulator-5554')
    assert calls == [(('emu', 'kill'), 'emulator-5554')]


def test_adb_emu_kill_timeout_when_emulator_stays(monkeypatch):
    """The device did not give up — `TimeoutError` with the serial, not a hanging run."""
    _clock(monkeypatch)
    _fake_devices(monkeypatch, [['emulator-5554']])
    _fake_run(monkeypatch, {})
    with pytest.raises(TimeoutError, match='emulator-5554'):
        adb_emu_kill(serial='emulator-5554')


def test_adb_emu_kill_finds_serial_by_avd_name(monkeypatch):
    """A name instead of a serial: first the search by `avd name`, then the shutdown of the found one."""
    _clock(monkeypatch)
    _fake_devices(monkeypatch, [['emulator-5554', 'emulator-5556'], ['emulator-5554']])
    calls = _fake_run(monkeypatch, {('emu', 'avd', 'name'):
                                    _by_serial({'emulator-5554': 'other\r\nOK',
                                                'emulator-5556': 'reserve_avd\r\nOK'})})
    adb_emu_kill(name='reserve_avd')
    assert (('emu', 'kill'), 'emulator-5556') in calls


# ————— the screen sleep —————

def test_adb_emu_ready_wakes_then_disables_sleep(monkeypatch):
    """The order matters: wake, then forbid sleep, then raise the keyguard."""
    woken = []
    monkeypatch.setattr(emu_mod, 'adb_input_wake', lambda serial='': woken.append(serial))
    calls = _fake_run(monkeypatch, {})
    adb_emu_ready(serial='S1')
    assert woken == ['S1']
    assert [args for args, _ in calls] == [('shell', 'svc', 'power', 'stayon', 'true'),
                                           ('shell', 'wm', 'dismiss-keyguard')]


def test_adb_emu_sleep_returns_power_to_the_system(monkeypatch):
    """After the checks the sleep is returned: a leftover `stayon true` drains the battery."""
    calls = _fake_run(monkeypatch, {})
    adb_emu_sleep()
    assert [args for args, _ in calls] == [('shell', 'svc', 'power', 'stayon', 'false')]


# ————— where to look for the binary —————

def test_adb_emu_binary_from_path_wins(monkeypatch):
    """`which` found the binary — the SDK variables are not read at all."""
    monkeypatch.setenv('ANDROID_HOME', '/nonexistent-sdk')
    sub = _fake_subprocess(monkeypatch, which='/opt/emulator/emulator\n')
    assert emu_mod._emu_binary() == '/opt/emulator/emulator'


def test_adb_emu_binary_falls_back_to_android_home(monkeypatch, tmp_path):
    """No binary in PATH — `ANDROID_HOME/emulator/emulator` is taken, if it is executable."""
    binary = tmp_path / 'sdk' / 'emulator' / 'emulator'
    binary.parent.mkdir(parents=True)
    binary.write_text('#!/bin/sh\n')
    binary.chmod(0o755)
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('ANDROID_HOME', str(tmp_path / 'sdk'))
    monkeypatch.delenv('ANDROID_SDK_ROOT', raising=False)
    _fake_subprocess(monkeypatch, which='', rc=1)
    assert emu_mod._emu_binary() == str(binary)


def test_adb_emu_binary_missing_lists_places_checked(monkeypatch, tmp_path):
    """No binary anywhere — the error lists where exactly it looked."""
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.delenv('ANDROID_HOME', raising=False)
    monkeypatch.delenv('ANDROID_SDK_ROOT', raising=False)
    _fake_subprocess(monkeypatch, which='', rc=1)
    with pytest.raises(RuntimeError, match='ANDROID_HOME'):
        emu_mod._emu_binary()


# ————— stand-ins —————


class _Clock:
    """The test clock: `sleep` moves the hand, `monotonic` shows it."""

    def __init__(self, start: float = 1_000.0):
        self.now = start

    def monotonic(self) -> float:
        return self.now

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class _Sub:
    """The stand-in `subprocess`: the `which` answer and the record of `Popen` calls."""

    STDOUT = -1

    def __init__(self, stdout: str = '', rc: int = 0):
        self.stdout, self.rc, self.popen_calls = stdout, rc, []

    def run(self, args, **kwargs):
        return SimpleNamespace(returncode=self.rc, stdout=self.stdout)

    def Popen(self, args, **kwargs):
        self.popen_calls.append((list(args), kwargs))
        return None


def _clock(monkeypatch):
    monkeypatch.setattr(emu_mod, 'time', _Clock())


def _tempdir(monkeypatch, tmp_path):
    """`tempfile.gettempdir()` — into `tmp_path`: `gettempdir` is cached for the whole process."""
    monkeypatch.setattr(emu_mod, 'tempfile', SimpleNamespace(gettempdir=lambda: str(tmp_path)))


def _fake_devices(monkeypatch, states: list):
    """`adb devices`: the device list one per poll, the last one repeats."""
    asked = []

    def devices():
        state = states[min(len(asked), len(states) - 1)]
        asked.append(1)
        return list(state)

    monkeypatch.setattr(emu_mod, 'adb_devices', devices)
    return asked


def _fake_run(monkeypatch, table: dict) -> list:
    """The adb answers by the command start; returns the call journal `((args, serial), ...)`."""
    calls: list = []

    def run(*args, serial: str = '', **kwargs):
        calls.append((args, serial))
        for prefix, value in table.items():
            if args[:len(prefix)] == prefix:
                return value(*args, serial=serial) if callable(value) else value
        return ''

    monkeypatch.setattr(emu_mod, 'adb_run', run)
    return calls


def _by_serial(mapping: dict):
    """The answer by the call serial — every emulator has its own AVD name."""
    return lambda *args, serial='': mapping.get(serial, '')


def _next(values: list):
    """The answers in turn, the last one repeats — so the script does not depend on the number of polls."""
    seen = []

    def answer(*args, **kwargs):
        value = values[min(len(seen), len(values) - 1)]
        seen.append(1)
        return value

    return answer


def _fake_subprocess(monkeypatch, which: str = '', rc: int = 0) -> _Sub:
    sub = _Sub(which, rc)
    monkeypatch.setattr(emu_mod, 'subprocess', sub)
    return sub