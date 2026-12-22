# clacoto_settings — the journalled way to read and change machine settings

> The store is universal; this core facade is the entrance that writes one `setting.set`
> journal event per real change. The dashboard's settings page and `cct settings` both go
> through it, so "who changed this knob" has one answer.

Search: cct settings command, change machine setting, settings journal event, settings guard real file, read setting with source

## 1. What it is for

Take `cct settings` to **look up** a knob and where its value came from, or to **change** one
on this machine. Take the Python facade when a page or a tool must read the whole state with
its etag and save a batch atomically. Values live outside the repository in
`~/.config/clacoto/settings.json` (or the `CLACOTO_SETTINGS_FILE` override); the rule for
machine settings is in [../rule/env_config.md](../rule/env_config.md).

## 2. Commands

| Task | Command |
|---|---|
| the whole table | `cct settings` |
| one tab | `cct settings list --tab memory` |
| one value and its source | `cct settings get memory.similarity` |
| change one value | `cct settings set memory.similarity 0.85` |
| reset one knob to default | `cct settings reset memory.similarity` |
| the same without the project launcher | `python -m clacoto.clacoto.clacoto_settings [--tab TAB] [list\|get\|set\|reset] …` |

From Python: `clacoto_settings_state(tab='', env=None)` returns `{etag, rows, tabs, orphaned}`
with each row's value, source, bounds and metadata; `clacoto_settings_set(changes, who='',
etag='', env=None)` stores a batch and journals each real change;
`clacoto_settings_reset(key, who='', etag='', env=None)` resets one. A `None` value in the batch
is a reset. A stale `etag` refuses the batch as a conflict.

```bash
cct settings get memory.similarity
```

## 3. How it works

The universal store owns the registry, precedence, sparse file and locks; this facade adds the
core's journal and threshold handling. A write is validated and all-or-nothing, and only the
keys that actually changed get one `setting.set` event (`key`, effective old/new, who asked —
`cli` or `dashboard`). Journaling is failure-soft: a journal that cannot be written never
cancels a stored change, and under pytest the journal guard keeps the real journal silent.
The settings guard (`clacoto_settings_guard.py`) wraps the store's single writer and refuses
only the **real** file when the process is under pytest, in the test sandbox or with
`CLACOTO_TEST` set; scratch files and temporary homes stay writable. `clacoto_settings_path`
and `clacoto_settings_real_file` tell those two apart.

The declarations themselves live once per package in `settings_/settings.py`:
`src/clacoto/settings_/settings.py` for the core and
`clacoto-tools/clacoto_tools/settings_/settings.py` for the universal tools. The store reads the
universal tools' `SETTINGS` directly from its own package through a lazy import, so those rows
work alone; the core and add-ons register through the `clacoto.settings` entry point.

## 4. Known problems

1. **A test changes the owner's real settings** — the guard is supposed to refuse it; if a
   test writes through a path that is not the real home, it is a scratch file and allowed.
   Check `CLACOTO_SETTINGS_FILE` and that the guard is installed in the test process.
2. **A save answers a conflict** — the `etag` is stale; read the state again and retry the
   batch. Do not drop the etag to force it.
3. **A value shows a source that is not the file** — precedence is the real environment over
   the stored file; a shell variable wins and the file row is marked shadowed. Change the
   environment or the file, not both blindly.
4. **A batch is refused with errors** — one key failed validation or bounds; nothing was
   stored (all-or-nothing). Fix the key and retry.
5. **No `setting.set` event appears** — the value did not actually change, the journal is off,
   or the write happened under the pytest guard. The store answer still says what changed;
   journaling never cancels a change.
6. **`--tab` filters nothing** — the tab name must match the registry's tab; an unknown tab
   yields an empty `rows` map, not an error. Use `list` without `--tab` to see the tabs.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          ae971288
clacoto_settings 504d5d73  unverified
clacoto_settings_guard deebef82  unverified
settings      cbdd4962  unverified
-->
