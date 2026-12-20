"""Tests for `adb_`: assembling the command, parsing adb output, turning refusals into clear errors — offline.

`subprocess.run` is a stand-in: what is alive here is the parsing of `devices`, `wm size`, the device
passport and the error texts. The CLI is a smoke run through `runpy` on the same stand-in
subprocess, without adb and without a device.
"""
import json
import runpy
import subprocess
import sys
import warnings
from types import SimpleNamespace

import pytest

import clacoto_tools.adb_.adb_ as adb_mod
from clacoto_tools.adb_.adb_ import (ADB_INFO_MARK, ADB_INFO_SHELL, _adb_cmd, _density, _prop,
                       _sizes, adb_capture, adb_capture_save, adb_device_info,
                       adb_devices, adb_run, adb_run_bytes, adb_screen_size)


# ————— assembling the command —————

def test_cmd_without_serial_is_bare_adb():
    assert _adb_cmd('') == ['adb']


def test_cmd_with_serial_adds_dash_s():
    assert _adb_cmd('R58M12ABC') == ['adb', '-s', 'R58M12ABC']


# ————— adb_run: success and turning refusals —————

def test_run_returns_stdout_on_zero(monkeypatch):
    seen = _patch_run(monkeypatch, stdout='ok\n')
    assert adb_run('shell', 'getprop', 'x') == 'ok\n'
    assert seen['cmd'] == ['adb', 'shell', 'getprop', 'x']


def test_run_with_serial_prepends_dash_s(monkeypatch):
    seen = _patch_run(monkeypatch)
    adb_run('shell', 'wm', 'size', serial='ABC123')
    assert seen['cmd'] == ['adb', '-s', 'ABC123', 'shell', 'wm', 'size']


def test_run_error_prefers_stderr(monkeypatch):
    """adb writes the reason sometimes to stderr and sometimes to stdout — the error must carry the text."""
    _patch_run(monkeypatch, rc=1, stderr='error: device offline')
    with pytest.raises(RuntimeError, match='device offline'):
        adb_run('shell', 'input', 'tap', '1', '2')


def test_run_error_falls_back_to_stdout(monkeypatch):
    _patch_run(monkeypatch, rc=1, stdout='adb: device not found')
    with pytest.raises(RuntimeError, match='device not found'):
        adb_run('shell', 'ls')


def test_run_truncates_error_text(monkeypatch):
    _patch_run(monkeypatch, rc=1, stderr='x' * 500)
    with pytest.raises(RuntimeError) as err:
        adb_run('shell', 'ls')
    assert len(str(err.value)) < 300


def test_run_missing_binary_explains_path(monkeypatch):
    """adb is not installed — a hint about android-tools, not a bare FileNotFoundError."""
    _patch_run(monkeypatch, raises=FileNotFoundError())
    with pytest.raises(RuntimeError, match='adb not found in PATH'):
        adb_run('devices')


def test_run_timeout_explains(monkeypatch):
    _patch_run(monkeypatch, raises=subprocess.TimeoutExpired('adb shell logcat', 5))
    with pytest.raises(RuntimeError, match='did not answer within 5 s'):
        adb_run('shell', 'logcat', timeout=5)


# ————— adb_run_bytes —————

def test_run_bytes_returns_stdout_on_zero(monkeypatch):
    _patch_run(monkeypatch, out=b'\x89PNG bytes')
    assert adb_run_bytes('exec-out', 'screencap', '-p') == b'\x89PNG bytes'


def test_run_bytes_error_survives_undecodable_stderr(monkeypatch):
    """Binary mode: stderr can be garbage — decoding without falling over."""
    _patch_run(monkeypatch, rc=1, out=b'', err=b'\xff\xfe boom')
    with pytest.raises(RuntimeError, match='boom'):
        adb_run_bytes('exec-out', 'tar')


# ————— device list —————

def test_devices_skips_header_and_dead_rows(monkeypatch):
    """From `adb devices` the device-state rows are taken: the header, offline, unauthorized — miss."""
    _patch_run(monkeypatch, stdout=(
        'List of devices attached\n'
        'R58M123\tdevice\n'
        'EMULATOR\tdevice offline\n'
        'ZZ9\tunauthorized\n'
        '\n'))
    assert adb_devices() == ['R58M123']


def test_devices_empty_when_none_attached(monkeypatch):
    _patch_run(monkeypatch, stdout='List of devices attached\n\n')
    assert adb_devices() == []


# ————— screen capture —————

def test_screencap_rejects_non_png(monkeypatch):
    """adb returned a non-PNG (a sleeping screen, escaping) — a clear error, not a broken frame."""
    monkeypatch.setattr(adb_mod, 'adb_run_bytes', lambda *a, **k: b'deadbeef')
    with pytest.raises(RuntimeError, match='does not look like a PNG'):
        adb_mod._screencap_png('')


def test_screencap_accepts_png_magic(monkeypatch):
    monkeypatch.setattr(adb_mod, 'adb_run_bytes', lambda *a, **k: b'\x89PNG\r\n\x1a\n rest')
    assert adb_mod._screencap_png('').startswith(b'\x89PNG')


def test_capture_normalizes_through_lazy_vision_import(monkeypatch):
    """`adb_capture` runs the PNG through ai_vision_normalize — the import is lazy and the max_side parameter arrives."""
    calls = []
    monkeypatch.setattr(adb_mod, 'adb_run_bytes', lambda *a, **k: b'\x89PNG png')

    def normalize(payload, max_side=0):
        calls.append((payload, max_side))
        return b'JPEG'
    # ai_vision itself is heavy (it drags the provider registry) — only the needed function goes into the stand-in
    monkeypatch.setitem(sys.modules, 'clacoto_tools.ai_.vision.ai_vision',
                        SimpleNamespace(ai_vision_normalize=normalize))
    assert adb_capture(max_side=1024) == b'JPEG'
    assert calls == [(b'\x89PNG png', 1024)]


def test_capture_save_writes_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(adb_mod, 'adb_capture', lambda serial='': b'JPEG')
    path = tmp_path / 'shot.jpg'
    assert adb_capture_save(str(path)) == str(path)
    assert path.read_bytes() == b'JPEG'


# ————— parsing wm size / wm density / getprop —————

def test_sizes_takes_physical_when_no_override():
    assert _sizes('Physical size: 1080x2400\n') == (1080, 2400)


def test_sizes_prefers_override():
    """With scaling enabled the Override acts — it is named last."""
    out = 'Physical size: 1080x2400\nOverride size: 720x1600\n'
    assert _sizes(out) == (720, 1600)


def test_sizes_unparsable_raises():
    with pytest.raises(RuntimeError, match='wm size'):
        _sizes('Unable to parse command')


def test_density_prefers_override():
    assert _density('Physical density: 440\nOverride density: 420') == 420


def test_density_unparsable_raises():
    with pytest.raises(RuntimeError, match='wm density'):
        _density('nope')


def test_prop_trims_and_maps_missing():
    """A non-existent getprop property answers '?' — folded to an empty string."""
    assert _prop('  Pixel 7 \n') == 'Pixel 7'
    assert _prop('?') == ''
    assert _prop(' ?\r\n') == ''


def test_screen_size_parses_wm_size(monkeypatch):
    monkeypatch.setattr(adb_mod, 'adb_run',
                        lambda *a, **k: 'Physical size: 1080x2340\n')
    assert adb_screen_size() == (1080, 2340)


def test_device_info_is_one_command(monkeypatch):
    seen = []
    monkeypatch.setattr(adb_mod, 'adb_run',
                        lambda *a, **k: seen.append(a) or _info_output())
    info = adb_device_info()
    assert len(seen) == 1 and seen[0][:2] == ('shell', ADB_INFO_SHELL)
    assert info == {'model': 'Pixel 7', 'android': '14', 'sdk': '34',
                    'width': 1080, 'height': 2400, 'density': 420}


def test_device_info_missing_prop_becomes_empty(monkeypatch):
    """getprop '?' — an empty string in the passport, not '?' and not a fall."""
    monkeypatch.setattr(adb_mod, 'adb_run', lambda *a, **k: _info_output(android='?'))
    assert adb_device_info()['android'] == ''


def test_device_info_override_size_wins(monkeypatch):
    monkeypatch.setattr(
        adb_mod, 'adb_run',
        lambda *a, **k: _info_output(size='Physical size: 1080x2400\nOverride size: 720x1280'))
    info = adb_device_info()
    assert (info['width'], info['height']) == (720, 1280)


def test_device_info_garbage_raises(monkeypatch):
    monkeypatch.setattr(adb_mod, 'adb_run', lambda *a, **k: 'error: device offline')
    with pytest.raises(RuntimeError, match='was not parsed'):
        adb_device_info()


def test_device_info_bad_size_raises(monkeypatch):
    monkeypatch.setattr(adb_mod, 'adb_run', lambda *a, **k: _info_output(size='oops'))
    with pytest.raises(RuntimeError, match='wm size'):
        adb_device_info()


def test_cli_devices_lists_only_live_serials(monkeypatch, capsys):
    _patch_run(monkeypatch, stdout='List of devices attached\nABC\tdevice\nDEF\toffline\n')
    _cli(monkeypatch, ['devices'])
    out = capsys.readouterr().out
    assert out.strip() == 'ABC'


def test_cli_info_json_is_machine_readable(monkeypatch, capsys):
    _patch_run(monkeypatch, stdout=_info_output())
    _cli(monkeypatch, ['info', '--json'])
    info = json.loads(capsys.readouterr().out)
    assert info['model'] == 'Pixel 7' and info['width'] == 1080 and info['density'] == 420


def test_cli_failure_exits_with_error_text(monkeypatch):
    _patch_run(monkeypatch, rc=1, stderr='error: no devices/emulators found')
    with pytest.raises(SystemExit, match='no devices'):
        _cli(monkeypatch, ['devices'])


# ————— device passport —————

def _info_output(model='Pixel 7', android='14', sdk='34',
                 size='Physical size: 1080x2400', density='Physical density: 420'):
    return ADB_INFO_MARK.join((model, android, sdk, size + '\n', density))


# ————— CLI —————

def _cli(monkeypatch, argv):
    """Run the module CLI through runpy: exactly like the launch `python -m adb_.adb_ …`."""
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.adb_.adb_'] + argv)
    with warnings.catch_warnings():
        # runpy complains about the already-imported module — the rebuild does not disturb us
        warnings.simplefilter('ignore', RuntimeWarning)
        runpy.run_module('clacoto_tools.adb_.adb_', run_name='__main__')


# ————— stand-ins —————

def _patch_run(monkeypatch, rc=0, stdout='', stderr='', out=None, err='', raises=None):
    """A replacement `subprocess.run`: remembers the command, answers or throws the given one.

    text=True (`adb_run`) — stdout/stderr are strings; text=False (`adb_run_bytes`) — bytes.
    """
    seen = {'cmd': None}

    def fake_run(cmd, capture_output=True, timeout=None, text=True):
        if raises:
            raise raises
        seen['cmd'] = list(cmd)
        if text:
            return subprocess.CompletedProcess(cmd, rc, stdout=stdout, stderr=stderr)
        return subprocess.CompletedProcess(
            cmd, rc,
            stdout=out if out is not None else stdout.encode(),
            stderr=err if err else stderr.encode())
    monkeypatch.setattr(subprocess, 'run', fake_run)
    return seen