# adb_doc — press Save in the Android system save dialog

> A WebView “Save as PDF” finishes in the system `documentsui` dialog, outside CDP and outside the application window. `adb_doc` finds the dialog, presses the save button and waits for the file to appear.

Search: press save in android system dialog, handle documentsui save button, confirm save as pdf on android, wait for the saved file on the device

## 1. Purpose

`adb_doc` handles the last step of printing from a WebView: the system save dialog. CDP cannot reach it, vision gives approximate coordinates, and a tap on the dialog background cancels it. The module finds the clickable save node in the UI dump, clicks it and detects the result by a directory snapshot shift.

Use it after the application has opened the “Save as PDF” dialog and before checking the produced file.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_doc save --dir Download --timeout 30
```

`--dir` is the device directory under `/sdcard/`; `--timeout` is the ceiling for the whole cycle (default 40 seconds). The call returns the path of the file that appeared.

From Python:

```python
from clacoto_tools.adb_.adb_doc import adb_doc_save

saved = adb_doc_save(save_dir='Download', timeout=30)
```

## 3. How it works

The app raises a `CREATE_DOCUMENT` intent, and the screen is taken by `com.google.android.documentsui`, a foreign window with its own labels (the save label is localized, for example “Save” in English and a Ukrainian translation) and its own layout. The module takes a snapshot of the target directory, waits until `documentsui` owns the focus, searches the UI dump for the save button and taps its clickable node. It then polls the directory until a new or updated file appears. The file is found by the snapshot difference, not by assuming that the dialog worked or that it opened at all.

A file appears in `Download` with zero length before the write is finished: `MediaStore` registers the row before the bytes are ready. The module accepts a file only when two consecutive polls show the same non-zero `(size, mtime)`. A name collision opens the replace prompt (the localized “Replace” label); the same loop presses it. A tap past the dialog's buttons is a cancel: it closes silently, and the app may not send another `CREATE_DOCUMENT`.

## 4. Known problems

- **The dialog may not open.** A failed print or a permission refusal leaves the application on its own screen; the call then fails instead of returning a path.
- **The dialog language changes the button text.** The module looks for the localized save label; on a device with another language the button may not be found.
- **The dialog background cancels.** Do not tap a coordinate from a screenshot; only the clickable node from the dump is safe.
- **The directory may be outside `/sdcard/`.** `--dir` is relative to the shared storage root; a private application directory is not visible this way.
- **A file with the same name may exist.** The result is the first file in the directory listing whose size or mtime changed since the snapshot, not “the file called report.pdf”.
- **A picker left after a cancelled save holds the screen.** It covers the WebView, breaks the page's loading and stops `adb_app_start`; stop `com.google.android.documentsui` before the scenario.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          dc811ff4
adb_doc       0512f00d
-->
