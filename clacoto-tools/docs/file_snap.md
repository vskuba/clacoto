# A "key→value" table snapshot and a diff against the previous visit

> Observation lives on comparisons: a SOA serial yesterday and today, a set of PTR names,
> page hashes. Keeping the past in memory — mixes things up; here memory is a file: one
> call lays the snapshot down, the second takes it and answers with a diff.

## How

```python
from file_.file_snap import file_snap_diff, file_snap_save, file_snap_load

file_snap_save('intel/soa.json', {'tovarioptom': '2026102201'})
d = file_snap_diff('intel/soa.json', {'tovarioptom': '2026102202'})
d['changed']   # {'tovarioptom': {'was': '2026102201', 'now': '2026102202'}}
d['added']; d['removed']; d['same']
d['first']     # True — no previous snapshot (first visit, not a breakage)
d['prev_saved_at']
```

The table is flat (`str → str`); nested — `clacoto_tools/setting_/setting_state.py`,
not here. The write is atomic, the previous copy — next door as `.bak`.

```bash
PYTHONPATH=. python3 -m clacoto_tools.file_.file_snap show  intel/soa.json
PYTHONPATH=. python3 -m clacoto_tools.file_.file_snap diff  intel/soa.json --json new.json
```

⚠ A vanished key is `removed`, not "changed to empty": tell them apart — with
hosters that sweep their traces the serial does not "vanish", it stops answering.