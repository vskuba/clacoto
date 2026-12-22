# adb_file — push, pull and find files on the device

> A file reaches the device by `push`, comes back by `pull`, and is found by `latest`. `adb_file` wraps those three steps so a downloaded report does not have to be guessed by name.

Search: copy file to android device, pull file from android device, list files on device, find newest downloaded file on phone

## 1. Purpose

`adb_file` moves files between the machine and `/sdcard/` (or another device path) and answers “did the download finish, and what is it called”. It is the transport used by capture and recording helpers, and it is also the quick way to bring an APK or a log out of the device.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_file push ./report.pdf /sdcard/Download/
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_file pull /sdcard/Download/report.pdf /tmp
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_file ls /sdcard/Download --pattern '*.pdf'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_file latest /sdcard/Download --pattern '*.pdf'
```

`--serial` selects the device.

## 3. How it works

`adb_file_push` sends the local file to the remote path; `adb_file_pull` copies the remote file into a local directory, creates that directory and returns the resulting path. The push and pull default to a 60-second timeout. After a pull the module checks that the file really appeared on the host, because bare adb is not always honest about that.

`adb_file_ls` runs a directory listing on the device and filters it by a shell pattern; each entry is `{'name', 'size', 'mtime', 'dir'}`. It parses the toybox format: the date has minute precision, a name with spaces runs to the end of the line, and `total` or other junk must not become an entry. `adb_file_latest` sorts the matching entries by modification time and returns the freshest one with its size and path; its pattern defaults to `*`.

`latest` is the answer to “the dialog saved something, what is it called”: the name is chosen by the system dialog and may contain a timestamp.

## 4. Known problems

- **The remote directory must exist.** `push` does not create a missing parent; create it with `adb shell mkdir -p` first.
- **The pattern is a shell glob, not a regex.** `*.pdf` works; `.*\.pdf` does not.
- **A pull destination is a directory.** The file keeps its remote name inside it.
- **Permissions follow the device.** Files under `/sdcard/` are shared storage; `/data/local/tmp/` is visible to the shell user but not to every application.
- **A large file can outlast the command ceiling.** The helper waits for `adb`; a transfer cut by the caller leaves a partial file behind, so remove it before retrying.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          eaa7d084
adb_file      7796f7c2  unverified
-->
