# adb_step — one action, one measurement, one report

> A miss near a button looks exactly like a hit: the command returns successfully in both cases. `adb_step` performs the action, waits for the screen to settle, compares the measurement with the previous one and reports what changed.

Search: verify an android tap worked, compare phone screens before and after, wait for android screen to settle, step report for mobile automation

## 1. Purpose

`adb_step` is the checking layer above `adb_control`. It combines an input action with `adb_state`: take the screen map and a fingerprint, wait until the screen stops changing, diff against the previous measurement and print a report.

Use it for every action that is supposed to change the screen. If the report says nothing changed, the tap missed or the control is inert; retrying blindly costs the same round again.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_step tap 'Menu' --shot /tmp/after.jpg
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_step tap 540 1200 --shot /tmp/after.jpg
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_step scroll down
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_step key BACK
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_step text hello
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_step look --shot /tmp/now.jpg
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_state settle --timeout 10
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.adb_.adb_state last
```

`--exact` makes a label tap require the full text. `--shot` saves the post-action frame. `adb_state read` takes and remembers a measurement without an action; `adb_state last` reads the last one.

## 3. How it works

A state is the foreground application, the map of targets and a fingerprint of the screen: `{'time', 'package', 'activity', 'map', 'labels', 'fingerprint', 'settled'}`. `adb_state_read` takes it; `adb_state_settle` polls until two fingerprints match, then returns the state (default `timeout=8`, `step=0.4`). `settled=False` means the screen never settled in the given time — a spinner, a video or an animation is alive; the map is still valid but grows stale. `adb_state_diff` compares two states and reports `same`, `app_changed` with `from`/`to`, `appeared`/`gone`, and `moved` when the labels stay but their coordinates change (the end of a list looks like this). `adb_state_diff_text` prints those words; `adb_state_save` and `adb_state_last` persist one measurement per serial so a later process can compare against it; `adb_state_last` returns `{}` when no measurement exists.

`adb_step_tap`, `adb_step_scroll`, `adb_step_key` and `adb_step_text` perform the action, wait for rest and return `{'action', 'before', 'after', 'diff', 'shot', 'note'}`. `adb_step_look` does no action: it waits for rest and diffs against the remembered state. `adb_step_report` formats the result in words. A label tap uses the dump's tap point, not the label center: for “Menu” with bounds `[930,2240][1010,2290]` the tap point is `[540,2265]`, the center of the clickable wrapper row. A missing label is a refusal that prints the current map; the step does not guess a coordinate. The optional screenshot is evidence, and a failed screenshot goes into `note` without losing the report.

## 4. Known problems

- **“Nothing changed” can be the right answer.** Some taps open a control in place; a disabled switch or a button that leads to the same screen also gives `same`. Read the target map and the target's `enabled` state, not only the changed flag.
- **A measurement right after a tap measures a departing screen.** `uiautomator dump` can hand the tree in the middle of an animation; `adb_state_settle` waits for two identical fingerprints, and a long swipe can flip the whole screen instead of scrolling the list.
- **`adb_crop_on` refuses an element with no own bounds.** Bottom-tab captions have `[0,0][0,0]`, their coordinate comes from the ancestor; cut by area or by the tap point, as the error says.
- **A transition can settle twice.** A short animation can pause long enough to look stable; raise `--timeout` when the screen is slow.
- **The remembered state is per serial and per process-independent file.** A fresh process sees the last measurement of an earlier run; call `adb_state read` when the baseline is unknown.
- **A label that is absent is a refusal.** `adb_step_tap` by label waits and fails rather than tapping a guessed coordinate; use `adb_ui_find` to see what is actually on the screen.
- **A screenshot after the step is not the measurement.** `--shot` is evidence for a human; the diff comes from the UI dump.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          7ae4f6d8
adb_state     b408066f  unverified
adb_step      6ef186d1  unverified
-->
