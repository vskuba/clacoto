# A "key→value" table snapshot and a diff against the previous visit — compare a flat table over time and report what moved

> Save a flat key-value table to a file and compare the next visit against it, reporting changed, added, removed, and same.

Search: key value table snapshot, diff against previous visit, save flat table json, changed added removed same, first visit flag

## 1. What it is for

Observation lives on comparisons: a SOA serial yesterday and today, a set of PTR names, page
hashes. Keeping the past in memory mixes things up; here memory is a file. One call lays the
snapshot down, the next takes it and answers with a diff.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_snap show intel/soa.json
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_snap diff intel/soa.json --json new.json
```

`show` prints the stored table. `diff` compares the stored table with a new table from `--json`.
Without `--json`, `diff` uses an empty table; it does not read stdin.

## 3. How

```python
from clacoto_tools.file_.file_snap import file_snap_diff, file_snap_load, file_snap_save

file_snap_save('intel/soa.json', {'example': '2026102201'})
d = file_snap_diff('intel/soa.json', {'example': '2026102202'})
d['changed']   # {'example': {'was': '2026102201', 'now': '2026102202'}}
d['added']; d['removed']; d['same']
d['first']     # True: no previous snapshot, first visit, not a breakage
d['prev_saved_at']
```

The table is flat, `str` to `str`. For nested state use `setting_state`, not this module. The new
snapshot is written via a temp file and `os.replace`; an existing previous file is moved to `.bak`
first, so the move and replace are not one atomic step.

## 4. Worked example

Compare a serial from two visits and inspect the result:

```python
from clacoto_tools.file_.file_snap import file_snap_diff, file_snap_save

file_snap_save('intel/soa.json', {'example': '2026102201'})
diff = file_snap_diff('intel/soa.json', {'example': '2026102202'})
print(diff['changed']['example']['was'], diff['changed']['example']['now'])
```

The second call writes the new snapshot after computing the diff. `first` is true only for a
missing snapshot — the ordinary first visit. An existing file that cannot be read or parsed
returns `ok: False` with `error` and is left untouched; a failed save also returns `ok: False`
with `error`.

## 5. Pitfalls

- A vanished key is `removed`, not "changed to empty". Tell them apart: with hosters that sweep
  their traces, a serial does not vanish, it stops answering.
- The table is flat. A nested dictionary needs `setting_state`.
- `first` means a missing snapshot only. A damaged previous snapshot is `ok: False` with `error`
  and is not overwritten; a failed save is also `ok: False` with `error`.
- The `.bak` file is the previous snapshot, not a second source of truth. The current file wins.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          ab87832c
file_snap     0614c08e
-->
