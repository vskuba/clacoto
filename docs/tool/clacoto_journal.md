# clacoto_journal — one append-only event stream for the layer

> Every tool run, search, recipe and decision lands in one JSONL journal under
> `~/.cache/clacoto/journal/`. It is bounded by rotation, read by windows without parsing the
> whole file, and failure-soft: a journal that cannot be written never breaks the caller
> (only `CLACOTO_JOURNAL_STRICT=1`, meant for tests, raises on a record mismatch).

Search: unified event journal, append event to journal, read journal by session, rotate journal segments, journal envelope and kinds

## 1. What it is for

Take the journal when you need **one stream with a session and a time** across kinds (tool
runs, searches, hooks, tests), or when you diagnose what the report reads. Legacy streams
still exist during the transition; the journal is the substrate, and the readers project its
envelopes back into the legacy shapes. A plugin or tool should append through
`clacoto_journal_append`, never by opening the file itself.

## 2. Commands

| Task | Command |
|---|---|
| list base-owned kinds | `python -m clacoto.clacoto.clacoto_journal --kinds` |
| rotate and clean up | `python -m clacoto.clacoto.clacoto_journal --rotate` |
| rotate a specific segment | `python -m clacoto.clacoto.clacoto_journal --rotate --path FILE` |
| the default files | `python -c "from clacoto.clacoto.clacoto_journal import CLACOTO_JOURNAL_FILE; print(CLACOTO_JOURNAL_FILE)"` |
| a windowed read from Python | `clacoto_journal_load(days=7, kind='tool.run', session='…', project='…')` |

`clacoto_journal_append(kind, payload, *, session='', project='', cwd='', ts=None, path='')` adds
one event and returns whether it was written. `clacoto_journal_load(path='', days=0, kind='',
session='', project='', prefix='')` returns envelopes oldest first; `clacoto_journal_tail` and
`clacoto_journal_window_text` are the cheap window readers; `clacoto_journal_rotate` enforces
the cap and retention; `clacoto_journal_legacy` and `clacoto_journal_merge` bridge the old
files. The file is `events.jsonl`; rotated segments are `events-<stamp>.jsonl`.

```bash
python -m clacoto.clacoto.clacoto_journal --kinds
```

## 3. How it works

The envelope is the only validated part: `v`, float `t`, `kind`, `session`, `project`, `cwd`,
`payload`, and optional `synthetic`/`origin` or `refused`. Payload strings are secret-scrubbed
and capped; prompt/answer/transcript/run arguments are refused and listed, and an over-cap line
becomes a truncation marker. Append is one bounded `O_APPEND` write; rotation runs under a
`flock` sidecar and keeps the newest `CLACOTO_JOURNAL_KEEP` segments (default 40), dropping
older than `CLACOTO_JOURNAL_DAYS` (default 90); the live cap is `CLACOTO_JOURNAL_MAX_BYTES`
(8 MiB). `CLACOTO_JOURNAL_DIR`/`CLACOTO_JOURNAL_FILE` override the target, `TOOL_USAGE_OFF=1`
turns appends off, and `CLACOTO_JOURNAL_READ=0` makes the readers answer from the legacy files
alone. Unknown kinds are appendable; registration is policy, not permission.

The maintenance kinds the Events page reads: `tests.home_write` — one row per pytest session
that wrote into the real home (the total count, the first five `~`-relative paths, the caller
and the repository); `deploy.release` — one row per package of a finished release action
(`release` from a bump or a `--no-bump` tag, `switch` and `rollback` from a ship, with the
version from, the version to and the result); `machine.disk` — the temp volume dropped below
its warning line before a heavy step (the repo, the free gigabytes and the line).

## 4. Known problems

1. **Nothing is written under pytest** — without an explicit `path`, the journal refuses the
   real home journal under pytest. Pass a temporary `path` in tests, or set
   `CLACOTO_JOURNAL_FILE`.
2. **The journal grows although rotation is on** — rotation happens on append when the live
   segment passes the cap, and `--rotate` is the manual sweep; a read-only home or a full disk
   makes rotation failure-soft, so the file stays. Check free space and the directory mode.
3. **A field is missing from the payload** — it was refused (prompt/answer/transcript/args) or
   scrubbed. That is deliberate; do not put people's words in a journal payload.
4. **A legacy reader shows a record the journal lacks** — during dual-write the legacy file
   wins a dedupe tie and is the fallback; the journal is authoritative only for events that
   reached it. A failed legacy write is journal-only, not the other way around.
5. **`--rotate --path` prints one JSON result, not a progress report** — `--kinds` and
   `--rotate` are the only actions, and no arguments prints help.
6. **A rotation timestamp collides** — two rotations in one second get a `-2` suffix; that name
   sorts before the plain one, but readers re-sort by the event's `t`, so nothing shifts out of
   time order. Do not rename segments by hand.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e6de109c
clacoto_journal 93698750
event         a4a418fa  unverified
-->
