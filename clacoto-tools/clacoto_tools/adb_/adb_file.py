"""
Files on the device: put, take, look at the directory.

Search: files on the android device, push pull and list device files, transfer files to and from the phone
Documentation: adb_file

Manual session work — `adb push`, `adb pull`, `adb shell ls -t` with the
output parsed on the knee. Here the same is shorter: `latest` answers the
question «which file is fresh» (did the PDF download and what is it called —
the name is generated on the device), and `ls` gives ready rows with the size
and time values.

The `ls` time is only precise to the minute, it is a toybox limitation; when
seconds are needed (to tell a download from an old file of the same name),
the snapshot is taken with `stat` — as in `adb_doc`.
"""
import argparse
import fnmatch
import json
import os
import re

from clacoto_tools.adb_.adb_ import adb_run

ADB_FILE_TIMEOUT = 60.0

# toybox `ls -l`: permissions, link count, owner, group, size, date
# [time], name — to the end of the line (names sometimes carry spaces).
_ADB_FILE_LS_LINE = re.compile(
    r"^(\S)\S*\s+\d+\s+\S+\s+\S+\s+(\d+)\s+(\d{4}-\d{2}-\d{2})(?:\s+(\d{2}:\d{2}))?\s+(.+)$")


def adb_file_push(local_path: str, remote_path: str, serial: str = '',
                  timeout: float = ADB_FILE_TIMEOUT) -> str:
    """
    Put a file from the machine onto the device.

    Search: put a file onto the device, push a file to the phone, upload a file to android

    Args:
        local_path: the file on the host.
        remote_path: the full path on the device (the directory must exist).
        serial: the device; empty — the only connected one.
        timeout: seconds for the transfer.

    Returns:
        `remote_path` — so the call can be cut into a chain.

    Raises:
        ValueError: the local file does not exist.
        RuntimeError: adb let us down.
    """
    if not os.path.exists(local_path):
        raise ValueError(f"the file {local_path} is not on the machine")
    adb_run('push', local_path, remote_path, serial=serial, timeout=timeout)
    return remote_path


def adb_file_pull(remote_path: str, local_dir: str = '.', serial: str = '',
                  timeout: float = ADB_FILE_TIMEOUT) -> str:
    """
    Take a file from the device into a directory on the machine.

    Search: take a file off the device, pull a file from the phone, download a device file

    Args:
        remote_path: the full path on the device.
        local_dir: the directory on the host, created if it is not there.
        serial: the device; empty — the only connected one.
        timeout: seconds for the transfer.

    Returns:
        The path of the downloaded file on the host.

    Raises:
        RuntimeError: adb let us down or the file did not appear on the host.
    """
    os.makedirs(local_dir, exist_ok=True)
    target = os.path.join(local_dir, os.path.basename(remote_path))
    adb_run('pull', remote_path, local_dir, serial=serial, timeout=timeout)
    if not os.path.exists(target):
        raise RuntimeError(f"adb pull {remote_path}: {target} did not appear")
    return target


def adb_file_ls(remote_dir: str, pattern: str = '', serial: str = '') -> list:
    """
    The directory listing on the device.

    Search: list a directory on the device, ls the phone folder, what files are in this device directory

    Args:
        remote_dir: the directory on the device.
        pattern: a shell-style name filter (`*.pdf`); empty — all.
        serial: the device; empty — the only connected one.

    Returns:
        `[{'name','size','mtime','dir'}]`; `mtime` is a
        `YYYY-MM-DD HH:MM` string (or a single date for old files) — minutes, not
        seconds, this is the ceiling of toybox `ls`.

    Raises:
        RuntimeError: the directory is not on the device.
    """
    out = adb_run('shell', f'ls -l {remote_dir}', serial=serial)
    if 'No such file' in out or 'access' in out and 'ls:' in out:
        raise RuntimeError(f"the directory {remote_dir} is not on the device")
    rows = [r for r in (_ls_line(line) for line in out.splitlines()) if r]
    if pattern:
        rows = [r for r in rows if fnmatch.fnmatch(r['name'], pattern)]
    return rows


def adb_file_latest(remote_dir: str, pattern: str = '*', serial: str = '') -> dict:
    """
    The freshest file in the directory — the answer to «did it download and what is it called».

    Search: freshest file in a device directory, did it download and what is it called, newest file on the phone

    Args:
        remote_dir: the directory on the device.
        pattern: a name filter (`*.pdf`); by default any file.
        serial: the device; empty — the only connected one.

    Returns:
        The row from `adb_file_ls` of the newest file.

    Raises:
        RuntimeError: the directory is not there or it has no files under the filter.
    """
    files = [r for r in adb_file_ls(remote_dir, pattern, serial=serial) if not r['dir']]
    if not files:
        raise RuntimeError(f"there are no files under {pattern!r} in {remote_dir}")
    return max(files, key=lambda r: r['mtime'])


def _ls_line(line: str) -> dict:
    """A toybox `ls -l` row into a dict; `total` and other noise — None."""
    match = _ADB_FILE_LS_LINE.match(line.rstrip('\r'))
    if not match:
        return None
    kind, size, date, clock, name = match.groups()
    return {"name": name, "size": int(size),
            "mtime": f"{date} {clock}" if clock else date,
            "dir": kind == 'd'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Files on an Android device.')
    parser.add_argument('command', choices=['push', 'pull', 'ls', 'latest'])
    parser.add_argument('src', help='push: the file on the machine; pull/ls/latest: the path on the device')
    parser.add_argument('dst', nargs='?', default='', help='push: the path on the device; pull: the directory on the machine')
    parser.add_argument('--pattern', default='', help='the name filter for ls/latest')
    parser.add_argument('--serial', default='', help='the device; by default the only one')
    ns = parser.parse_args()
    try:
        if ns.command == 'push':
            print(adb_file_push(ns.src, ns.dst, serial=ns.serial))
        elif ns.command == 'pull':
            print(adb_file_pull(ns.src, ns.dst or '.', serial=ns.serial))
        elif ns.command == 'ls':
            print(json.dumps(adb_file_ls(ns.src, ns.pattern, serial=ns.serial),
                             ensure_ascii=False, indent=1))
        else:
            print(json.dumps(adb_file_latest(ns.src, ns.pattern, serial=ns.serial),
                             ensure_ascii=False))
    except (RuntimeError, ValueError) as err:
        raise SystemExit(f"error: {err}")