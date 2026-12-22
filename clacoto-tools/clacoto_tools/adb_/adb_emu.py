"""
The emulator: bring up an AVD, keep it from sleeping, switch it off.

Search: android emulator lifecycle, bring up an avd and keep it awake, start and stop the emulator
Documentation: adb_emulator

When there is no physical phone, the device is brought up here: `adb_emu_up()`
launches the AVD headless and waits for a real boot (`sys.boot_completed`), not
only the transport — `adb wait-for-device` returns long before the screen is
usable.

The second thing this module is for: the emulator falls asleep and dims the
brightness at any inconvenient moment, and the following shots come out
darkened or black — the check takes a broken frame for a real one.
`adb_emu_ready()` turns off sleep and lifts the keyguard; the care that the
screen lights up at all should not lie on everyone who takes a screen.

`adb_emu_up` and `adb_emu_kill` outlive the calling process: the emulator
starts in its own session, and `adb emu kill` switches it off itself.
"""
import argparse
import os
import subprocess
import tempfile
import time

from clacoto_tools.adb_.adb_ import ADB_TIMEOUT, adb_devices, adb_run
from clacoto_tools.adb_.adb_input import adb_input_wake

# Waiting for the AVD boot, seconds. A cold start on a weak machine takes
# full minutes; waiting longer is no longer a boot, but a hang.
ADB_EMU_BOOT_TIMEOUT = 240.0

# Pause between `adb devices` and `sys.boot_completed` polls, seconds.
ADB_EMU_POLL = 2.0

# How long we wait for the device to disappear after `emu kill`, seconds.
ADB_EMU_KILL_TIMEOUT = 30.0

# Headless launch flags: no window, sound, or boot animation — the emulator is
# needed as a device for checks, not as a showcase; swiftshader draws the GPU
# in software, so the frame is the same on any machine.
ADB_EMU_HEADLESS_ARGS = ['-no-window', '-no-audio', '-no-boot-anim',
                         '-gpu', 'swiftshader_indirect']

# Where to look for the emulator binary besides PATH: the standard Android SDK places.
ADB_EMU_SDKS = ('ANDROID_HOME', 'ANDROID_SDK_ROOT')


def adb_emu_up(name: str, headless: bool = True,
               timeout: float = ADB_EMU_BOOT_TIMEOUT) -> dict:
    """
    Launch the AVD and wait for a real boot (not only the transport).

    Search: launch an avd and wait for real boot, start the emulator until booted, bring up the android emulator

    An already running emulator with this name is not a second instance but the same one:
    the function returns its serial.

    Args:
        name: the AVD name (`avdmanager list avd`).
        headless: without window, sound, and animation — this is how checks are taken.
        timeout: seconds waiting for the boot.

    Returns:
        {'serial': the serial, 'started': whether we launched it, 'log': the path to the log}.

    Raises:
        RuntimeError: the emulator binary was not found or the AVD did not start.
        TimeoutError: the boot did not finish within timeout.
    """
    serial = _emu_serial(name)
    started = False
    log_path = os.path.join(tempfile.gettempdir(), f'adb_emu_{name}.log')

    if not serial:
        before = set(_emu_serials())
        binary = _emu_binary()
        args = [binary, '-avd', name] + (ADB_EMU_HEADLESS_ARGS if headless else ['-no-audio'])
        with open(log_path, 'ab') as log:
            # start_new_session: the emulator must not die together with the one
            # who brought it up, and must not pick up its terminal's signals.
            subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT,
                             start_new_session=True)
        started = True
        deadline = time.monotonic() + timeout
        while not serial:
            if time.monotonic() > deadline:
                raise TimeoutError(f'{name}: the emulator did not appear in adb within {timeout} s, log {log_path}')
            fresh = [s for s in _emu_serials() if s not in before]
            if fresh:
                serial = fresh[0]
            else:
                time.sleep(ADB_EMU_POLL)

    _wait_boot(serial, timeout)
    return {'serial': serial, 'started': started, 'log': log_path}


def adb_emu_ready(serial: str = '') -> None:
    """
    Wake the screen, turn off sleep, and lift the keyguard.

    Search: wake the screen and lift the keyguard, keep the emulator awake, disable sleep on the emulator

    For long shoots and runs: a screen that fell asleep between shots gives a
    darkened frame, and the check takes a broken shot for a real one.
    `svc power stayon` keeps the screen on, `wm dismiss-keyguard` lifts what
    did close anyway.

    Args:
        serial: the device; empty — the only connected one.
    """
    adb_input_wake(serial=serial)
    adb_run('shell', 'svc', 'power', 'stayon', 'true', serial=serial)
    adb_run('shell', 'wm', 'dismiss-keyguard', serial=serial)


def adb_emu_sleep(serial: str = '') -> None:
    """
    Return power management to the system (undo `stayon`).

    Search: return power management to the system, undo stayon on the emulator, let the emulator sleep again

    Sleep turned off on a live device is a screen left unattended and drained;
    after the checks it is returned.

    Args:
        serial: the device; empty — the only connected one.
    """
    adb_run('shell', 'svc', 'power', 'stayon', 'false', serial=serial)


def adb_emu_kill(name: str = '', serial: str = '') -> None:
    """
    Switch the emulator off and wait until it disappears from `adb devices`.

    Search: switch off the emulator and wait, kill the avd until it disappears, shut down the emulator

    Args:
        name: the AVD name — the emulator will be found among the ones running on it.
        serial: the serial; if set, the search by name is not needed.

    Raises:
        RuntimeError: the given emulator was not found among the devices.
    """
    if not serial:
        serial = _emu_serial(name)
        if not serial:
            raise RuntimeError(f'the emulator {name or "?"} is not running')
    adb_run('emu', 'kill', serial=serial, timeout=ADB_TIMEOUT)
    deadline = time.monotonic() + ADB_EMU_KILL_TIMEOUT
    while serial in adb_devices():
        if time.monotonic() > deadline:
            raise TimeoutError(f'{serial}: did not disappear from adb within {ADB_EMU_KILL_TIMEOUT} s')
        time.sleep(ADB_EMU_POLL)


def _emu_binary() -> str:
    """The path to the emulator binary: PATH, then the standard SDK directories."""
    found = subprocess.run(['which', 'emulator'], capture_output=True, text=True)
    if found.returncode == 0 and found.stdout.strip():
        return found.stdout.strip()
    homes = [os.environ[key] for key in ADB_EMU_SDKS if os.environ.get(key)]
    homes.append(os.path.expanduser('~/Android/Sdk'))
    for home in homes:
        candidate = os.path.join(home, 'emulator', 'emulator')
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise RuntimeError('the emulator was not found (PATH, ANDROID_HOME, ANDROID_SDK_ROOT, ~/Android/Sdk)')


def _emu_serials() -> list[str]:
    """The serials of all emulators among the connected devices."""
    return [s for s in adb_devices() if s.startswith('emulator-')]


def _emu_serial(name: str) -> str:
    """The serial of the emulator with this AVD name; empty — not running."""
    if not name:
        return ''
    for serial in _emu_serials():
        # the console answers «name\r\nOK» — comparing with the whole line will not do
        answer = adb_run('emu', 'avd', 'name', serial=serial).split('\n')
        if answer and answer[0].strip() == name:
            return serial
    return ''


def _wait_boot(serial: str, timeout: float) -> None:
    """Wait for `sys.boot_completed == 1`; the adb transport is not yet a boot."""
    deadline = time.monotonic() + timeout
    while adb_run('shell', 'getprop', 'sys.boot_completed', serial=serial).strip() != '1':
        if time.monotonic() > deadline:
            raise TimeoutError(f'{serial}: the boot did not finish within {timeout} s')
        time.sleep(ADB_EMU_POLL)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='The emulator lifecycle: launch, screen sleep, shutdown.',
        epilog="up shop_avd | ready | sleep | kill shop_avd")
    parser.add_argument('command', choices=['up', 'ready', 'sleep', 'kill'])
    parser.add_argument('avd', nargs='?', default='', help='the AVD name')
    parser.add_argument('--serial', default='', help='the emulator serial')
    parser.add_argument('--window', action='store_true', help='with a window (headless by default)')
    ns = parser.parse_args()

    try:
        if ns.command == 'up':
            if not ns.avd:
                raise SystemExit('specify the AVD name')
            print(adb_emu_up(ns.avd, headless=not ns.window))
        elif ns.command == 'ready':
            adb_emu_ready(serial=ns.serial)
        elif ns.command == 'sleep':
            adb_emu_sleep(serial=ns.serial)
        else:
            adb_emu_kill(name=ns.avd, serial=ns.serial)
    except (RuntimeError, TimeoutError) as err:
        raise SystemExit(f'error: {err}')