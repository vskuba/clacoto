# adb_log — the device log, crash buffer and application pid

> The screen shows what happened; the log says why. `adb_log` reads the tail of the device log, the crash buffer and the process id of an application.

Search: read android logcat from adb, android crash buffer, find app pid on device, clear android log before a test

## 1. Purpose

`adb_log` is the diagnostic channel next to the screen. It reads `logcat` for a package or a tag, pulls exception traces from the crash buffer, clears the buffers before a run and returns the pid of a running application.

Use it after a failed step (`adb_step`) or when a launch measurement needs the system `Displayed` boundary.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_log read --package com.example.app --lines 200 --level W
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_log crash --lines 100
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_log pid --package com.example.app
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_log clear
```

`--tag` filters by a log tag; `--serial` selects the device.

## 3. How it works

`adb_log_read` takes the tail of `logcat` and narrows it by package, minimum level and tag. `adb_log_read` and `adb_log_crash` use `logcat -d`; a command without `-d` waits forever. `adb_log_crash` reads the crash buffer (`-b crash`), where uncaught exceptions and process deaths land. `adb_log_clear` runs `logcat -c -b all`, clearing every buffer. `adb_log_pid` resolves the process id through `pidof`.

Filtering by package needs the application to be running: logcat selects lines by process id, and an application that never started has none. A crashed application is filtered through the crash buffer, not by package.

The pid is useful for two things: filtering the log by process and checking that a restart really replaced the old process.

## 4. Known problems

- **A clear removes evidence.** `adb_log_clear` wipes the buffers for every application on the device; do it before the run, not after a failure.
- **Logcat is noisy and buffered.** A line may arrive after the screen has changed; use a time window and a package filter instead of reading the whole buffer.
- **A release build can be silent.** Applications may suppress their own logging; the absence of a line is not proof that the code did not run.
- **The pid changes on restart.** A cached pid is stale after a force-stop or a crash; ask again.
- **The crash buffer is small.** Old traces fall out; pull the crash buffer right after the failure.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e97ba394
adb_log       9ea249b7
-->
