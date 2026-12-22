"""
The device log: logcat in pieces, not a stream.

Search: device logcat in pieces, read the android log and crashes, logcat tail and crash buffer
Documentation: adb_log

The screen says the application «does not work», the log says why. Here it is
taken by the tail and with filters, not a river into the terminal: `-d` is in
every command, because logcat without it never finishes and hangs the caller
until the timeout.

The full device buffer is tens of thousands of lines of general system noise.
Reading it whole is pointless: a filter by application (`package`) and by
level (`level`) leaves what has to do with the matter.
"""
import argparse

from clacoto_tools.adb_.adb_ import adb_run

# How many lines we take by default: a tail that is still read by the eye and
# by the model whole. The cause of a failure lies in the last lines; for more — grow `lines`.
ADB_LOG_LINES = 200

# logcat levels from detailed to heavy — in the order of the filter `*:<letter>`.
ADB_LOG_LEVELS = ('V', 'D', 'I', 'W', 'E', 'F')


def adb_log_read(serial: str = '', package: str = '', lines: int = ADB_LOG_LINES,
                 level: str = '', tag: str = '') -> str:
    """
    The tail of the device log.

    Search: tail of the device log, read recent logcat, last lines of the android log

    Args:
        serial: the device; empty — the only connected one.
        package: keep only the lines of this application; it requires the application
            to be running — see `Raises`.
        lines: how many last lines to return.
        level: the minimal level — `V`, `D`, `I`, `W`, `E`, `F`; empty — all.
        tag: keep only this logcat tag (`ActivityManager`, the name of your own mark).

    Returns:
        The log lines in the `-v time` format; an empty string — nothing fell
        under the filter.

    Raises:
        ValueError: the level is not from `ADB_LOG_LEVELS`.
        RuntimeError: the application is named but not running — there is nothing
            to filter by: logcat picks lines by process number, and it is not there.
    """
    args = ['logcat', '-d', '-v', 'time', '-t', str(int(lines))]
    if package:
        args += [f'--pid={adb_log_pid(package, serial=serial)}']
    if tag:
        # Your own mark passes, everything else is muted: without the `*:S` tail the filter by
        # tag selects nothing — it only adds the tag to the general stream.
        args += [f'{tag}:{_level_check(level) if level else "V"}', '*:S']
    elif level:
        args += [f'*:{_level_check(level)}']
    return adb_run('shell', *args, serial=serial)


def adb_log_crash(serial: str = '', lines: int = ADB_LOG_LINES) -> str:
    """
    The crash buffer: exception traces and process deaths.

    Search: crash buffer exception traces, read app crashes and process deaths, logcat crash buffer

    A separate device buffer, not a filtered general one, — only what made the
    application close lies in it. Empty — there were no crashes (the buffer lives until
    the reboot), and this is the fastest answer to «did it fall or just close».

    Args:
        serial: the device; empty — the only connected one.
        lines: how many last lines to return.
    """
    return adb_run('shell', 'logcat', '-d', '-b', 'crash', '-v', 'time',
                   '-t', str(int(lines)), serial=serial)


def adb_log_clear(serial: str = '') -> None:
    """
    Clear the log buffers.

    Search: clear the log buffers, wipe logcat, reset the device log

    It is placed **before** the checked action: after it only what caused the action
    itself remains in the log — otherwise the cause is sought among thousands of
    unrelated lines.

    Args:
        serial: the device; empty — the only connected one.
    """
    adb_run('shell', 'logcat', '-c', '-b', 'all', serial=serial)


def adb_log_pid(package: str, serial: str = '') -> int:
    """
    The process number of the application.

    Search: process id of an application, pid of the app on the device, find the app process number

    Args:
        package: the package name.
        serial: the device; empty — the only connected one.

    Returns:
        The process number.

    Raises:
        RuntimeError: the application is not running.
    """
    out = adb_run('shell', 'pidof', '-s', package, serial=serial).strip()
    if not out.isdigit():
        raise RuntimeError(f'«{package}» is not running — there is no process number, '
                           f'there is nothing to filter the log by')
    return int(out)


def _level_check(level: str) -> str:
    """The level in the form the logcat filter expects."""
    mark = level.strip().upper()[:1]
    if mark not in ADB_LOG_LEVELS:
        raise ValueError(f'level «{level}»: one of {", ".join(ADB_LOG_LEVELS)} is expected')
    return mark


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='The device log: tail, crashes, clearing.',
        epilog='read --package com.example --level E | crash | clear')
    parser.add_argument('command', choices=['read', 'crash', 'clear', 'pid'])
    parser.add_argument('--serial', default='', help='the device; by default the only one')
    parser.add_argument('--package', default='', help='the package name: only its lines')
    parser.add_argument('--lines', type=int, default=ADB_LOG_LINES, help='how many last lines')
    parser.add_argument('--level', default='', help='the minimal level: V D I W E F')
    parser.add_argument('--tag', default='', help='only this logcat tag')
    ns = parser.parse_args()

    try:
        if ns.command == 'read':
            print(adb_log_read(serial=ns.serial, package=ns.package, lines=ns.lines,
                               level=ns.level, tag=ns.tag).rstrip() or 'nothing fell under the filter')
        elif ns.command == 'crash':
            print(adb_log_crash(serial=ns.serial, lines=ns.lines).rstrip() or 'no crashes in the buffer')
        elif ns.command == 'pid':
            print(adb_log_pid(ns.package, serial=ns.serial))
        else:
            adb_log_clear(serial=ns.serial)
    except (RuntimeError, ValueError) as err:
        raise SystemExit(f'error: {err}')