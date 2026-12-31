# Usage contracts — weak clusters, decisions, and contributed signals

> `cct usage --json` emits the whole unified decisions report, not the weak-cluster list alone.
> Both shapes are versioned; a reader checks `version` before trusting fields. A plugin contributes
> signals through the `usage_signals` extension seam or a sidecar file. This page is the field
> reference; the workflow is in [`project_usage.md`](../guide/project_usage.md).

Search: weak cluster json contract, tool decisions report fields, contributed usage signals schema, usage_signals provider, signals check feed

## 1. The weak-cluster contract (version 1)

`tool_usage_weak_contract` returns this shape; `cct usage --json` returns the decisions report of
section 2 instead. Top-level fields: `version` (1), `generated` (unix time), `days` (window; `0` is
all time), `scope` (`project` or `all-projects`), `jaccard` (grouping threshold), `finds`
(`{total, weak, zero}`), `projects` (distinct labels), and `clusters` (ranked rows; `[]` for an
empty journal).

| Cluster field | Meaning |
|---------------|---------|
| `key` | canonical tokens sorted and joined; `raw:<text>` for stop-word-only queries |
| `count`, `days`, `sessions` | times; distinct local dates; distinct non-empty session ids |
| `projects` | sorted distinct project labels (cwd basename when absent) |
| `first_t`, `last_t`, `first`, `last` | unix times and local `YYYY-MM-DD` dates |
| `examples` | up to three most frequent phrasings (ties: freshest) |
| `marks` | one `[t, project, who]` per event (`who` 0 — journal, 1 — contributed signal) |
| `session_ids` | up to 256 distinct ids behind `sessions` |
| `best` | the best-covered search's top hit and coverage score |
| `class` | `no_tool` or `described_with_other_words` |
| `followed` | a shown hit was run inside the outcome window |
| `rank` | `count × max(sessions, 1) × 2^(−age_days / 14)`, rounded to two decimals |

`examples` are people's queries. A report shown outside the project must not quote them; counts
and cluster sizes are safe.

## 2. The decisions report (version 1)

Top-level fields: `version`, `generated`, `days`, `scope`, `jaccard`, `remove_days`, `weights`
(`half_life`, `project_bonus`, `minutes_weight`), `finds`, `counts`, `decisions` (active rows),
`ready_to_close`, and `settled`. `counts` carries `create`, `improve_description`, `fix`,
`remove_merge`, `active`, `new`, `new_create`, `new_improve_description`, `new_fix`,
`ready_to_close`, `accepted`, `done`, and `settled`; `improve_reasons` and
`new_improve_reasons` split improve rows into `misdescription` and `ranking`.

A decision row carries `id` (stable 12-hex hash of kind plus normalized key), `kind`, `key`,
`title`, `status` (`new`, or reopened with `reopened: true`), `weight`, `occurrences`, `sessions`,
`projects`, `days`, `first_t`/`last_t`, `first`/`last`, `minutes`, `marks`, `evidence`, `nearest`,
and `suggest` (`{name, place, scope, rule}` or `{}`). Evidence groups by `search_journal`,
`run_journal`, `inventory`, and `contributed`; a search item carries `search_queries` (newest
first, each with its best hit and score, `offered` rows, and `outcome` rows), and a contributed
item names its source, card/session id, and date. `nearest` rows carry `key`, `summary`,
`weight`, and `confidence`.

An improve row carries `reason` — `misdescription` or `ranking`, explained in the
[usage guide](../guide/project_usage.md); a `ranking` row names the other tool in `instead`; a row that is not improve has no `reason`. Active improve rows of one tool are joined
into one row: `members` lists the part ids, `evidence`, `search_queries`, `marks`, and notes are
merged without repeats, and occurrences, sessions, projects, days, minutes, and weight are
recounted from the joined evidence, not summed. The joined id is the tool-level
`_decision_id(improve_description, module)`; a single create reclassified as improve keeps its
original id (and keeps `improve_from_create`). Settling a joined id (or an old member id, which
resolves the same row) writes the row id and every member id in one atomic state change; an
earlier settled member is not part of a later active row. Memory applies keep one
`cct usage --apply <member id>` per member in `applies`.

Each search row's `offered` is the list of tools shown for it, in the order shown, each once,
at most three: `{tool, name, percent}`; `percent` is null for an old find row that did not record
it, and the names then come from the event's `hits`. `outcome` has the Search Needs-table shape
`{kind, label, count, tool}` for the tool that ran first within the window among the hits, or an
empty list. A usage-journal find row carries `offered` as `[tool, percent]` pairs for the same
shown choices.

A `create` reclassified as `improve_description` keeps its id and adds `improve_from_create`,
`improve_tool`, `missing`, and `intent_key`. A settled row in `settled` carries `settled_t`,
`settled`, and `settle_note`. `ready_to_close` holds accepted improve/fix rows quiet since the
settle. Rejected and `later` rows are not in the report.

`marks` is one `[t, project, who]` per piece of evidence (`who` 0 — journal, 1 — contributed
signal); the same grouping feeds the report, the pending line, and the page. `projects` counts real
projects only: the attribution rule `tool_usage_event_project` prefers the record's `cwd` folded
to its repository root over a stale inherited label, and treats a bench/probe label naming the
writer module as no project.

## 3. Contributed signals (version 1)

A provider returns records of this shape; each is normalized to the schema below.

| Field | Meaning |
|-------|---------|
| `source` | contributing plugin's name (free text) |
| `ts` | unix time of the signal |
| `session` | session id (optional) |
| `project` | project label or path (optional) |
| `kind` | `searched_not_found`, `hand_written`, `gate_block`, `time_sink`, or `suggestion` |
| `query` / `what` | the intent text: a search query, or what was hand-written or lost time on |
| `minutes` | minutes lost; meaningful for `time_sink` (float, default 0) |
| `card` | card or task id linking back to the source (optional) |
| `note` | free note; for a crash it may carry the last error line |
| `proposed` | optional `{name, namespace, scope}`; validated against naming rules and live inventories |

Only `searched_not_found` and a reusable `hand_written` open a `create` decision of their own; a
matching decision takes them in by intent overlap. `gate_block` and `suggestion` add weight to a
matching decision, `time_sink` adds its minutes; none of the three opens a row by itself. A record with an unknown `kind`, or with no intent text
except `time_sink`, is dropped.

## 4. Discovery

A plugin declares a provider through the one extension resolver
([extension_contract.md](../rule/extension_contract.md) §4): the `usage_signals = "module:func"` field of a
`clacoto.extensions` registration (pip mode), or a `usage_signals` row in an installed plugin's
`.clacoto/stats_sections.json` sidecar (plugin mode). The checkout fallback (`claude_hook_ext_*`
on `sys.path`, walked by `claude_plugin_ext`) runs only when the resolver names no provider.
`tool_usage_decisions_signals` calls every provider failure-soft: a provider that throws is
skipped, a malformed record dropped, and identical rows from two addresses counted once. With no
extension, nothing is contributed.

## 5. Attribution and the topic check

In a project-scoped report, a signal whose `project` names this project stands on its own; a signal
naming another project, or with no project, opens a candidate only when its intent is repeated in
at least `TOOL_USAGE_DECISIONS_SIGNAL_INTENTS_MIN` (2) records. `--all-projects` treats nothing as
own, so only recurring intents appear. A standalone candidate must also share a concept token with
the real inventory vocabulary, as a weak cluster does; a junk query is dropped first. The report
gets that catalog through `tool_usage_decisions_inventory` (the project's own roots, installed
extensions' floors, and the shared layer); an empty inventory degrades the topic check to a no-op.

## 6. Check the feed

```bash
cct usage --signals-check
```

Prints one line per source with its mode, row count, and import/call failure, the unique total,
and the count of rows deduplicated. Run it after installing or updating a contributing plugin;
an empty feed with no extension is normal.

## 7. Pitfalls

- Check `version` before trusting a shape; a breaking change raises the number.
- A malformed provider is silent by design; `--signals-check` is the way to see it.
- `time_sink` alone never creates a tool decision; it needs a matching intent.
- A signal with no project must repeat to enter a project-scoped report.
- The topic check needs the real inventory; an empty inventory skips it in the layer CLI.
- Contributed `what`/`note`/`query` are people's words: do not quote them in an external report.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          ada3dcbc
-->
