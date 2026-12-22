"""
The «Зберегти» button in the system save dialog — documentsui.

Search: press save in the system save dialog, handle the documentsui save button, confirm a file save on android
Documentation: adb_doc

PDF printing from a WebView (`createPrintDocumentAdapter`) finishes not in our
window but in the system «Save as PDF» choice: CDP does not reach there (it is
not our page), vision gives approximate coordinates, and a tap on the dialog
background cancels it — only uiautomator nodes and clicks strictly on the
clickable ones remain. The output file is found not by «wait a second and
believe» but by the shift of a directory snapshot: the dialog may have worked,
and it may not have opened at all.
"""
import argparse
import time

from clacoto_tools.adb_.adb_ import adb_run
from clacoto_tools.adb_.adb_app import adb_app_current
from clacoto_tools.adb_.adb_input import adb_input_tap
from clacoto_tools.adb_.adb_ui import adb_ui_nodes

# The save dialog is DocumentsUI. In GApps and in bare AOSP the same interface
# is named with the `com.google.` prefix and without it, so the focus is
# recognized by the `documentsui` substring, and the constant is the canonical
# name for messages.
ADB_DOC_PACKAGE = 'com.google.android.documentsui'

# The full waiting budget, seconds: offscreen PDF printing on an emulator
# takes several seconds, plus a couple for the dialog rendering and the file write.
ADB_DOC_TIMEOUT = 40.0

# Pause between dialog polls, seconds; the uiautomator dump itself costs ~half a second.
ADB_DOC_STEP = 0.5

# The save button, lowercase: in the UA locale «Зберегти», in EN — «Save».
_ADB_DOC_SAVE_TEXTS = ('зберегти', 'save')

# The overwrite confirmation: «Замінити» / «Replace». The exported file name carries a
# timestamp, so normally there is no dialog; we handle it so that a rerun in
# the same second does not hang.
_ADB_DOC_REPLACE_TEXTS = ('замінити', 'заменить', 'replace')


def adb_doc_save(save_dir: str = 'Download', serial: str = '',
                 timeout: float = ADB_DOC_TIMEOUT) -> str:
    """
    Wait for the save dialog, press «Зберегти» and wait for the file.

    Search: wait for the save dialog and press save, confirm the documentsui save, wait for the saved file

    The order in which each step checks itself: the documents focus was picked
    up by documentsui (is it not our screen after all?), the «Зберегти» button
    was found among the nodes, the file appeared or was updated in the
    directory. There is no «really save?» prompt on purpose: the caller has
    already pressed «Завантажити PDF», and a silent refusal here costs more
    than an extra confirmation.

    Args:
        save_dir: the directory on the device; without `/` — under `/sdcard/`.
        serial: the device; empty — the only connected one.
        timeout: seconds for the whole cycle (dialog + button + file).

    Returns:
        The path of the saved file on the device (`/sdcard/Download/report_….pdf`).

    Raises:
        RuntimeError: the dialog did not appear or the «Зберегти» button is not
            on it — the message lists the clickable screen labels.
        TimeoutError: the file still did not appear; the likely causes are
            another save place in the dialog or the printing fell in the
            application itself.
    """
    path = save_dir if save_dir.startswith('/') else f'/sdcard/{save_dir}'
    deadline = time.monotonic() + timeout
    before = _stat_snapshot(path, serial)
    _wait_documentsui(deadline, serial)
    button = _wait_button(deadline, serial, _ADB_DOC_SAVE_TEXTS, '«Зберегти» was not waited for')
    adb_input_tap(*button['tap'], serial=serial)
    name = _wait_file(before, path, deadline, serial)
    return f'{path}/{name}'


def _wait_documentsui(deadline: float, serial: str) -> None:
    """Wait until documentsui takes the focus — the sign that the dialog opened."""
    while True:
        package = adb_app_current(serial=serial).get('package', '')
        if 'documentsui' in package:
            return
        if time.monotonic() > deadline:
            raise RuntimeError(
                f'{ADB_DOC_PACKAGE} did not take the focus (now: {package or "nobody"}) — '
                f'is the save dialog open?')
        time.sleep(ADB_DOC_STEP)


def _wait_button(deadline: float, serial: str, texts: tuple, what: str) -> dict:
    """Wait for a clickable button with the needed label; give up — with diagnostics."""
    while True:
        nodes = adb_ui_nodes(serial=serial)
        button = _pick_button(nodes, texts)
        if button:
            return button
        if time.monotonic() > deadline:
            seen = ', '.join(n['text'] for n in nodes if n['clickable'] and n['text'][:1].isalpha())
            raise RuntimeError(f'{what}: only «{seen or "nothing"}» is clickable on the screen')
        time.sleep(ADB_DOC_STEP)


def _wait_file(before: dict, path: str, deadline: float, serial: str) -> str:
    """
    Wait for a new or updated file in the directory, confirming the overwrite along the way.

    The «Замінити?» prompt arrives with a seconds delay and only on a name
    collision, so it is checked in the same loop as the file: a separate check
    right after the tap would either miss the prompt or hang instead of waiting.

    The file is given only when its stamp matches two polls in a row: the write
    through MediaStore starts with a zero-size hole, and the taken-at-once
    file turns out truncated — caught by a live run on the size check.
    """
    name, stamp = '', ()
    while True:
        snapshot = _stat_snapshot(path, serial)
        if not name:
            name = _file_diff(before, snapshot)
        entry = snapshot.get(name, ())
        if not entry:
            name, stamp = '', ()  # the write disappeared — wait again, with a clean stamp
        elif entry == stamp and entry[0] > 0:
            return name
        stamp = entry
        if not name:
            replace = _pick_button(adb_ui_nodes(serial=serial), _ADB_DOC_REPLACE_TEXTS)
            if replace:
                adb_input_tap(*replace['tap'], serial=serial)
        if time.monotonic() > deadline:
            raise TimeoutError(
                f'the file in {path} did not appear or did not finish writing ({name or "never appeared"}) — '
                f'maybe the dialog chose another place or the PDF printing fell in the application')
        time.sleep(ADB_DOC_STEP)


def _pick_button(nodes: list, texts: tuple) -> dict:
    """The first clickable button with a label from `texts` (case-insensitive); none — {}."""
    for node in nodes:
        if node['clickable'] and any(t in node['text'].lower() for t in texts):
            return node
    return {}


def _file_diff(before: dict, after: dict) -> str:
    """The file name that was absent or was updated; empty — the directory is the same."""
    for name, stamp in after.items():
        if before.get(name) != stamp:
            return name
    return ''


def _stat_snapshot(path: str, serial: str) -> dict:
    """
    A snapshot of the directory `{name: (size, mtime)}` via `stat` on the device.

    `ls -l` does not fit here: its date is precise to the minute, and a save in
    the same seconds as the old snapshot would stay «unchanged».
    An unexpanded glob (the directory is empty) the device-Shell gives as an error — this
    is an empty snapshot, not a fall. The directory without spaces: glob does not carry quotes.
    """
    try:
        out = adb_run('shell', f'stat -c "%n|%Y|%s" {path}/* 2>&1', serial=serial)
    except RuntimeError:
        return {}
    snapshot = {}
    for line in out.splitlines():
        parts = line.strip().split('|')  # %n|%Y|%s: name, mtime, size
        if len(parts) != 3 or not (parts[1].isdigit() and parts[2].isdigit()):
            continue  # the «stat: … No such file or directory» noise
        snapshot[parts[0].rsplit('/', 1)[-1]] = (int(parts[2]), int(parts[1]))
    return snapshot


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='The system save dialog: press «Зберегти» and wait for the file.')
    parser.add_argument('command', choices=['save'])
    parser.add_argument('--dir', default='Download', help='the directory on the device (without / — under /sdcard/)')
    parser.add_argument('--serial', default='', help='the device')
    parser.add_argument('--timeout', type=float, default=ADB_DOC_TIMEOUT, help='the seconds for the whole cycle')
    ns = parser.parse_args()

    try:
        print(adb_doc_save(save_dir=ns.dir, serial=ns.serial, timeout=ns.timeout))
    except (RuntimeError, TimeoutError) as err:
        raise SystemExit(f'error: {err}')