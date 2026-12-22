# Search Memory — how a search learns its outcome

> After each `cct find` the layer watches what actually solved the task, drafts an outcome, and
> promotes it to a trusted record by confirmation, by the solver's own statement, or by repetition.
> The record is the OUTCOME pattern (`rule/outcome_pattern.md`), stored per project. The next search of
> the same intent reads it back and prints the learned Outcome block first; a result cache reuses
> the ranking while the inventory holds.

This is the owner-approved design in short. M1 (the record, its render and lint, the per-project
store), M2 (the draft lifecycle, the Stop-hook capture and confirmation gate, promotion/demotion,
`--note`/`skip`, the retro bridge), M3 (the read side: the learned block in the `find` output,
staleness, the result cache, the journal flags and the Search-section KPIs), M4 (wording variants
through the same corpus) and M5 (learned outcomes improve the tools: the decisions feed, the Avoid
penalty, the one-command apply) are implemented. The read side never auto-executes a Do step — the
block is advice above a ranking that is still computed fresh; the only ranking change M5 makes is the
small bounded Avoid penalty (§9), which demotes a wrongly offered tool but never hides it. Deeper
memory pages are M6.

## 1. The intent

A search intent is the query normalized by `tool_find`'s own rules (`outcome_query_norm`: lowercase,
fold the Russian yo to ye, drop filler and short words, strip endings). Its stable hash is the intent id
(`outcome_intent_id`). Many wordings of one task — "Resend callbacks", "resend callback" — land on
one record. The record keeps the wordings as `queries` match keys (level 2 of the match); the
normalized id is level 1.
Matching by meaning (§8) is the level that survives a rewording neither the id nor the corpus
tokens connect.

## 2. The window

The outcome of a find is what solved the task NEXT in the same session, from the find until the
window closes. The window closes at the next find of the session, a new user prompt, or 15 minutes
(`tool_find_outcome`, the classifier's own gap). The classifier is the one source of truth for the
kind. The numbered-choice path has its own bounded link window (`docs/tool/tool_find.md` §6.5): a
`none_fit` choice stays linkable for `search.choice_link_minutes` (default 15) or
`search.choice_link_calls` (default 5) observed tool calls before the next find, and a later
offered run links as `used_after_pick` — a `chosen`-provenance outcome that overrides the miss.

| Classifier kind | Record kind | Verified? |
|-----------------|-------------|-----------|
| `used` (a found tool ran) | `tool` | yes — the run is journaled |
| `other` (a different same-namespace tool ran soon) | `other-tool` | inferred — never a green check |
| `own_code` / `shell` / `web` / `subagent` / `answer` | the matching words kind | from the transcript |
| `unclear` / `nothing` | — | no draft |

`tool_find_outcome_actions` reads the window's tool_use actions (name + input) in memory only — the
raw material the draft masks into Do (the run argv) and Look (paths read). It seeks the tool_use line
byte offsets saved in the parse cache instead of re-reading the transcript from the start; the cache
keeps timestamps and offsets only, so nothing raw is persisted.

## 3. The draft lifecycle

The cheap Stop-hook record check (`claude_hook_outcome_draft`, kind `record`) calls
`outcome_draft_refresh` incrementally from a per-session watermark: heavy transcript parsing only
for the finds the watermark has not closed. It builds a DRAFT — Do (argv masked to placeholders),
Look (paths read), worked (rc 0) — and writes it to the project's local store. A new find of the same
intent resets the open window but keeps the repetition count.

Trust (design P2):

- **confirmation** — `cct find --note "<query>" "<Field>: ..."` (a bare text is `Outcome:`) merges
  the fields over the draft, lints, and writes the trusted record; a STOP prints why, writes nothing.
  `cct find --note "<query>" skip` dismisses a draft: marked seen, never trusted;
- **statement** — an outcome the solver SAID **in the main session** (`source: stated`, the
  explicit recorder's own default) is trusted at its first finalization
  (`OUTCOME_DRAFT_PROMOTE_STATED`): a person's quiet project may produce no repeats, and here the
  trust is one person's assertion they can heal — the lint gates the write, and a restated
  correction, `--note`, drift (§ below) or the dashboard forget are the ways back. A card's RETRO
  statement is NOT this bar (lead's law 21.12.2026, after a card's retro committed stray records —
  three that stated only failed searches, then a `hand_written` entry whose query was a code
  identifier): every retro-sourced entry, `searched_not_found` AND `hand_written` alike, records
  with the **signal** mark (local `state['signal']`) and never promotes to a committed record by
  itself, however clean it lints and however often it repeats — its repeats still count for the
  create feed. Two floors stand under every automatic bar besides: an empty claim —
  `answer-only`/`own-code` with no Do and no Look lines, the query re-cased — and a query that is
  not a natural-language need (`OUTCOME_NEED_CODE_SHAPED`: an identifier, a module address or a
  path — the shape of an answer pasted into the query slot). A human `--note` confirmation is the
  solver's own word and commits through its own path, over all of them;
- **repetition** — two identical successful drafts of one intent (`OUTCOME_DRAFT_PROMOTE`) promote
  automatically — this bar stays for INFERRED drafts from real searches: what the classifier read
  must be seen twice. Both bars promote only after the lint passes.

Demotion (design P3): a trusted record is dropped when the last three finalized drafts all differ
from it (drift); a restated main-session correction replaces it at once, a `--note` overwrites it.
The lifecycle journals `memory.draft` / `memory.trusted` / `memory.demoted`.

## 4. The confirmation gate

A Stop hook's `systemMessage` reaches the HUMAN only — the agent never sees it, so a show cannot close
the confirmation loop (design §8.3, "asked to the agent"). The Stop check is therefore a GATE
(`claude_hook_gate_outcome`, kind `gate`, valve `CLAUDE_GATE_OUTCOME_PASS`): with new unconfirmed
drafts it answers `{'decision': 'block', 'reason': ...}`, and Claude Code hands the reason to the agent
as an instruction. The reason (`outcome_draft_block`) carries ONE line per new search whose draft is
neither a used tool nor nothing and not yet trusted — the draft summary plus the exact `--note`
command — never more than three per Stop, then: confirm or correct each in one line, or answer `skip`
— then stop. A shown draft is marked before the reason returns, so each draft blocks once only.

Silent (the turn ends): on `stop_hook_active` (the gate can never re-trigger itself); in a DSH
subagent/card session, where the retro block already carries the outcome — detected the same way the
journal marks DSH shells (`tool_usage`'s synthetic origin: a `continuous-` board session, a
`.claude/worktrees/dsh-*` worktree, or `DSH_SHELL=1` without a Claude Code console); outside a
`.clacoto/` project; under `TOOL_USAGE_OFF=1`; and under its valve. An explicit draft with no session
(a retro statement) is project-wide and always eligible.

## 5. The retro bridge

A subagent answer carries a `retro` block (`searched_not_found`, `hand_written`).
`outcome_from_retro(project, retro_dict)` records SIGNAL drafts from it: a searched-not-found
entry becomes an `own-code` draft (or `answer-only` when nothing was done instead), a hand-written
entry becomes an `own-code` draft with the helper's place as a Look reference — and BOTH lists
record with the `signal` mark (lead's law 21.12.2026, second half: the stray `bf3733ce` came
through the `hand_written` line, a code identifier promoted by the old statement bar). A
retro-sourced entry feeds the decisions' create proposals with its repeats and never becomes a
trusted committed record by itself: the paths that commit an intent are a `--note` confirmation, a
main-session statement, two identical repeats from real searches, or `outcome_confirm(intent, tool)`
— the producer seam for a later real tool run that confirms the need (and a retro line that already
names the solving tool calls it directly). A confirmed draft becomes kind `tool`, spends its signal,
and settles at the stated bar through the normal lint/trusted-save path, with provenance
`source: confirmed`; no human note is needed. Wiring the retro reader into the agent host is a later
card; this is the function it will call.

## 6. Storage and safety

Per project (`rule/outcome_pattern.md` §5): trusted records committed in `.clacoto/memory/`, machine-local
drafts/counters gitignored in `.clacoto/memory/local/`. The root is the MAIN checkout — a worktree
writes the main store. No `.clacoto/` — a no-op. Writes are atomic; the local counters ride under an
exclusive file lock (parallel subagents share one store); every write is failure-soft.

Safety (design P6): values are placeholders, the masker runs before storage, a Do step is never
executed, and an inferred outcome is never shown as a verified green check. `TOOL_USAGE_OFF=1` turns
the automatic capture and the confirmation gate off (the usage journal's own switch); an explicit
`--note` or retro statement still writes.

## 7. The read side (M3)

`tool_find_memory` is the read side. A search normalizes its query to the intent id (§1) and reads
the project's memory (`tool_find_memory_read`):

- **trusted** — a record whose Do tools all still exist in the catalog: the Outcome block is printed
  FIRST, labelled by kind — a tool/other-tool answer as `from memory: <tool> ✓`, a trusted
  own-code/shell answer honestly as `solved by hand before: <do>` — with `outcome_render`
  (Outcome/Kind/Do/Look/Avoid/Guard), above the recipes and the ranking. The ranking below is still
  computed fresh; nothing auto-runs.
- **draft only** — one dimmed grey line `prior attempt (draft): <Outcome> (<kind>)` above the
  ranking, never counted as answered (`memory_answered` counts trusted + similar only).
- **none** — no `.clacoto/`, the off switch, or no record: the output is exactly what it was before
  memory existed.

The same read runs per step of a chain (`tool_find_steps`): each step's intent prints its own block
above its chosen finding. The flat layer body (`tool_find`), the project body (`ToolFindProject.show`)
and the chain text all share the one render (`tool_find_memory_lines`).

**Staleness (design P3).** A trusted record whose Do tool was removed or renamed is not shown as
learned: `outcome_stale_tools` names the gone modules (a LOOK on read, unlike the write-side
`do_unknown` STOP), the record is demoted and the intent is marked `relearn` in `local/`. The
inventory fingerprint changing since learning does not suppress the block; but when a NEW or CHANGED
tool ranks confident above the learned one, it is announced first with `new since last time: <name>`.
The learning fingerprint is baselined in `local/` on the first read of a trusted record.

**The result cache** lives in `<project>/.clacoto/memory/local/find-cache/`, keyed by the normalized
query + the project root + the inventory fingerprint (`tool_find_memory_inventory_fingerprint`: a
per-root content hash of the `tool_catalog` ranking slice — the tool names, the docstring first lines,
the Search lines; no file stamps, no body code, no topics index outside its Contents rows) + the find
code version (a hash of `tool_find.py`) + the options (limit, tests). A hit reuses the ranking, the
verdict riding along; a tool added, renamed, moved or reworded in its indexed lines changes the
fingerprint and misses, while a body edit or a checkout that only rewrites mtimes leaves the cached
answers of every project whole — the churn measured on the live machine (24 distinct digests over 96
entries in ~32 h) was stamps and bodies, not ranking. `--probe` and the benches bypass the cache, read
AND write (`tool_usage_is_probe`). The
store is a bounded LRU (`TOOL_FIND_CACHE_MAX`, 500), written atomically (temp sibling + `os.replace`)
and failure-soft. Linked worktrees use the main repo's local dir, as the M1 store does.
`TOOL_FIND_CACHE_DIR` points the cache elsewhere (tests, measurement); `TOOL_FIND_MEMORY=0` turns the
whole read side off.

**Journal and stats.** `find.show` carries `cache: hit|miss` and `memory: trusted|similar|draft|none` — per
step, and record-level (a chain's cache is `hit` only when every step hit; its memory is the strongest any
step read, where `similar` (M4) outranks `draft`: a real learned record reached by other words beats an
unproven draft). The Search section shows the rates — memory hit rate by exact intent and by similar wording,
and the result cache hit rate — over the records that carry the flags (`tool_stats`). The denominators ride
the **merged** show stream — the never-rotating legacy `recipes.jsonl` plus the unified journal's `find.show`,
deduped by `(t, session, query)` — so journal rotation does not truncate them (model 17; the journal's own
count cap is sized so its raw trail covers the page's 90-day window as well). They ride in the
right-column stack as a compact `memory_kpis` kpilist beside the search funnel, not as extra top tiles: a
kpilist row carries the same `data-kpi`/`data-value` as a tile, so the DOM-vs-JSON acceptance reads them
identically and the eleven-tile row is unchanged. An empty denominator reads as the dash, never a bare
`0.0 %` — silence is not a measurement of a priority mechanism — and each rate names what it covers: the
`since` marker of the first flag-carrying day, the raw "N of M" in the tooltip.

## 8. Wording variants (M4)

The same outcome must answer when it is asked in other words. There is no second search: every TRUSTED
record becomes a **virtual entry of the same ranking corpus** (`tool_find_memory_entries`) — its `Outcome:`
phrase and every stored query that led to it act as the entry's Search lines, judged by the normal scorer
and the normal verdict rules. Drafts are not indexed (unproven), stale records are not indexed either (the
search must not remember a tool that no longer exists), and records are per project, so the entries come
from the project's own store only.

- **Confident top** for a query with no exact record: the learned block prints first, with the
  kind label (`from memory: <tool> ✓` / `solved by hand before: <do>`) and a `matched wording:
  '<the stored query>'` note + the Outcome block (`memory: similar`).
- **Ranked, not confident**: one row among the tools, `learned: <Outcome>`, placed by weight — never above
  a real tool the verdict calls confident.
- **No shared word**: the row scores nothing and stays out; the tools list is the list it always was (a
  hair of idf drift from the extra corpus document, no order change).

The merged list (tools + learned rows) rides a context variable (`tool_find_memory_rank`) to the read side
in the same call; `tool_find` itself returns tools only, so its consumers are untouched. Learned rows
survive the tool-limit cut — the limit trims tools, not voices — but never take the first line from a
confident real tool. The trusted store is part of the result-cache fingerprint, so learning and forgetting
invalidate cached rankings (the `mem` component; the find code version went to 2).

### Matching by meaning (card 2, 21.12.2026)

Words alone miss the reword that changes them all — a Russian ask, a synonym, a shorter line. When no
exact intent and no confident lexical variant answers, the read side asks the machine's ONE search
encoder: `outcome_match_best` embeds the new query and the stored wordings of every fresh,
non-redundant trusted record (the Outcome phrase plus the query keys — the same lines the corpus
indexes) and the closest-wording score that reaches `memory.similarity` answers with the learned
block (the `score`, `pool` and `fallback` flags ride along). Trusted hand-solved records
(`own-code`/`shell`) are candidates too; drafts are not. When the cosine misses, a separate
short-query lexical/subset fallback (`outcome_match_subset`) lets a one-two word need contained in
a longer stored wording answer (for example `precheck` inside `precheck stops before merge`).

- **The setting.** `memory.similarity` is read through ONE accessor — `outcome_match_similarity()`:
  env `CLACOTO_MEMORY_SIMILARITY` over the calibrated default **0.70**; ≤ 0 switches the channel off.
  The shared settings store (a later card) plugs into this single accessor, nowhere else.
- **The calibration** (read-only, bge-m3 int8 through the shared service):
  - Retro-miss set: 176 `searched_not_found` entries from 106 retro records + 358 distinct later
    `find` wordings after their timestamps (18,728 item×query pairs). The label proxy treats a
    later search as a repeat when it shares at least half of the shorter query's non-generic stem
    tokens (124 positive pairs, 18,604 negatives):

    | threshold | precision | recall |
    |---|---|---|
    | 0.65 | 0.909 | 0.323 |
    | 0.70 | 0.950 | 0.153 |
    | 0.75 | 1.000 | 0.048 |
    | 0.80 | 1.000 | 0.032 |

    The owner chose **0.70** (precision 0.950 / recall 0.153 on this proxy) and keeps the separate
    short-query subset fallback for the partial repeats below the floor (11 of 24 strict-subset
    pairs, including `precheck` vs `precheck stops before merge` at cosine 0.708).
  - Prior paraphrase study (148 same-session reworded `find` pairs against 50,906 cross-session
    low-overlap negatives): 0.70 → 0.51/0.93, 0.80 → 0.90/0.66, 0.88 → 0.98/0.28.
- **The cache.** Vectors are kept per wording, keyed by (model tag, text hash) under
  `~/.cache/clacoto/memory-match/` — a changed wording hashes apart and re-encodes; invalidation is
  by content, never by stamps. A test-pinned encoder never touches the disk. Cold cost measured on
  this machine (the layer's own store: 23 records, 42 unique wordings, 21.12.2026): a fresh daemon —
  spawn + model load + the whole first batch — **2.6 s**; a warm batch of the same store 0.95 s; a
  warm read encodes the query alone in ~15 ms. The service stays up
  `TOOL_SEMANTIC_SERVICE_IDLE_MIN` (15) minutes, so a working session pays the cold path once.
- **The owner laws** (design §2 + lead 22.12.2026) ride inside the channel, not around it: a
  TRUSTED hand-solved outcome (`own-code`, `shell`) answers a repeat search too, labelled honestly
  `solved by hand before: <do>`, counted as answered, and kept as create-proposal material (§9);
  drafts never answer. Memory stays per project — the meaning match sees the project's own trusted
  store plus the **universal pool** (`~/.cache/clacoto/memory/universal/`, override
  `CLACOTO_MEMORY_POOL_DIR`), mirrored at trusted-save with outcomes whose Do steps name layer
  tools only; a project-tool record never leaves its project, and `/tmp`, `~/.dsh/tmp`,
  sandbox/probe roots are rejected in both sync and load. Forgetting removes a record's mirror.
  A pool answer prints honestly with a `shared wording: '<wording>'` note.
- **The same matcher groups the decisions' signals.** `tool_usage_decisions._merge_signals` folds a
  contributed signal whose tokens find no home into the nearest CREATE row through the very
  `outcome_match_best` when the report is not the light pending path — one need asked in different
  words becomes one decision wherever Jaccard misses.
- **No encoder, no change.** When the client answers None (no service, no deps — a consumer without
  the plugin venv), the meaning channel is silent and everything above this section stands exactly
  as it was.

## 9. Learned outcomes improve the tools (M5)

Memory must not become a crutch that hides a bad ranking (design P5). Each trusted outcome feeds the
`cct usage` decisions report (`tool_usage_memory`, folded into `tool_usage_decisions`) as a PROPOSAL —
nothing is auto-applied. Three feeds:

- **other-tool → `improve_description` for the used tool.** The solver used tool T but the search did
  not put T confident on top: the report proposes the exact English words to add to T's `Search:` line,
  taken from the queries that led to the outcome (`tool_usage_memory_words_search`: RU→EN, values masked
  to placeholders and dropped, deduped against the tool's current phrases, at most
  `TOOL_USAGE_MEMORY_WORDS_MAX`). Applying it is ONE command — `cct usage --apply <id>`
  (`tool_usage_memory_apply`): it appends the words to T's `Search:` line, invalidates the search caches
  and runs the probe check (`tool_usage_memory_tool_confident`, memory read off, probe scope). Once T
  ranks confident for those queries BY ITSELF, the record is marked **redundant** in `local/`
  (`tool_find_memory_redundant_mark`): the read side stops showing it first and stops indexing it, so the
  memory entry fades while the improved tool answers alone. The full report runs this probe lazily and
  drops the proposal for an already-redundant record; the trusted pattern is never rewritten.
- **own-code / shell repeated → `create`.** A hand-solved intent repeated for the same intent proposes a
  new tool with the record's Do/Look as the draft task. The threshold is 2+ trusted (a trusted record is
  proven by confirmation or two successful repeats — the M2 law, `TOOL_USAGE_MEMORY_CREATE_TRUSTED`) or
  3+ identical successful drafts (`TOOL_USAGE_MEMORY_CREATE_DRAFTS`). The place follows the tool-new
  skill rule (`tool_usage_memory_place`, skills/tool-new §1): a record tied to project addresses (a Look
  project file or a Do project tool) lives in the project (`.clacoto/tools/`); a clearly generic one in
  the layer (`src/clacoto/`); in doubt — project.
- **Avoid → a bounded (intent, tool) penalty + `improve_description` to clarify.** A trusted record whose
  Avoid names a catalog tool W (`outcome_avoid_tool`, gated by `outcome_avoid_tool_keys` on a real module)
  feeds two things: a small ranking penalty for W on THAT intent, and a clarify proposal for W (narrow its
  Search line / summary so it stops being offered for this intent). The penalty
  (`TOOL_FIND_AVOID_PENALTY = 0.8`) multiplies W's weight in `_tool_find_rank` — it demotes W but keeps
  weight > 0, so W is never hidden entirely. It is intent-scoped (L1 exact, `tool_find_memory_penalties`),
  trusted-only, gated by `TOOL_FIND_MEMORY`, and read from the same single store pass as the corpus
  (`tool_find_memory_corpus`); a redundant record still penalizes its Avoid tool (the wrong-tool claim
  stands even after the entry fades). The generic scorer `tool_find_score` carries no penalty. The
  redundant marks ride the result-cache `mem` digest, so marking invalidates cached rankings.

The decisions flow through the standard report contract (version 1): each carries its `memory` evidence
(intent, source, kind, Do/Look/Avoid, repeats), weight, nearest tools and — for create — the suggested
name/place. `tool_usage_decisions_task` prints the apply command for an other-tool improve, the clarify
note for an Avoid improve, and the Do/Look draft task for a create. The layer and consumer benches are
unchanged without memory (no store / `TOOL_FIND_MEMORY=0` → no entries, no penalty); the memory bench
(`tool_find_memory_bench`) adds two rows proving the penalty demotes but never removes, and a redundant
record stops being shown first.

## 10. The learned-outcome card (M6)

The dashboard shows what the machine learned on the Search page: the `memory` widget rides in the
`search` section (owner 19.12 — the separate `search_memory` page was removed, its "How to read this"
moved onto the card as `help`), one row per trusted record of every project the report knows. The base
ships no renderer — it hands the model out (report model version **14**, what
`clacoto_report_schema_version` answers), and the plugin's layout draws it. The old `#search_memory`
link lands on `#search`, scrolled to the card.

- **The rows are a snapshot, not a flow.** A record says what the project learned and keeps saying
  until a person fixes it or forgets it, so it is listed as it stands instead of bucketed by day:
  `tool_stats_memory_collect` walks `tool_usage_memory_records` of each store and fills
  `items['search']['memory']`. Which stores: the same discovery the Recipes section
  uses (the window's search cwds and the collection root) plus the development roots — the collection
  root's main checkout, the layer checkout and the extensions — each resolved by
  `tool_recipe_store_root_of`, so ten worktrees of one repository give one store. A project without a
  `.clacoto/` contributes nothing; the collector never writes.
- **How often a record is read** is the read side's own evidence. `_mark_read` (in
  `tool_find_memory_read`) counts one read per search that answered from a record, into the record's
  `local/` state under the store lock: `reads`, `reads_exact` (L1, the record's own intent),
  `reads_similar` (L2, another wording that ranked to it), `reads_draft` (the grey unconfirmed line —
  a demoted record speaks, so it is counted as a draft, not as learned) and `last_read`. A `--probe`
  search (`tool_usage_is_probe`, the marker the result cache and the journal already obey) counts
  nothing. The counters are machine-local by design: the committed pattern ships none, so a record
  pulled from a teammate's commit shows zero reads on this machine, and reads never cause a merge
  conflict.
- **Fix** edits the record's Outcome phrase through `clacoto_report_memory_edit(intent, outcome, root)`
  → `tool_usage_memory_edit`: the base lints the result (`outcome_lint`, the same law as every trusted
  write) and refuses an edit that does not lint; the id and the local state stay, so the record keeps
  its reads. **Forget** goes through `clacoto_report_memory_forget(intent, root)` →
  `tool_usage_memory_forget` and drops the pattern and its local state. Both `root`s come from the row:
  a record of another project is edited in ITS store, never in the one the page's server sits in. The
  dashboard's `/action/memory` route is gated (Origin + token) and is the only way the page acts — a
  downloaded HTML file changes nothing.
- **Empty is said, not faked.** No store anywhere → zero rows → the card's own note: what a record is
  and how one gets learned. The widget declares `map`, which is the layout's standing permission to
  render a snapshot widget over its own empty state instead of the generic "no data" line.
- **The marks are the store's, not the page's guess.** `redundant` and `relearn` are read from
  `local/` — evidence a search wrote — so the page does no catalog walk and no second opinion.
  Unconfirmed drafts are not listed: they are not learned yet (`tool_usage_memory_drafts` stays on the
  CLI side).

## 11. What is not here yet

- the retro reader wired into the agent host (the bridge function exists, the caller is a later card);
- wiring `outcome_lint` into the deploy precheck as a gate (the lint exists and guards every trusted
  write; a repo-wide gate is a later step).

## Rakes

1. **Learning from a single success** — one lucky run becomes a trusted rule. Trust needs a
   confirmation or two identical successes, and drift demotes; an inference is never a green check.
2. **A heavy Stop hook** — parsing every transcript on every Stop holds the turn. The record check is
   incremental from a watermark, within the record budget, and failure-soft; the gate blocks with ≤ 3
   draft lines and is never budget-cut (a gate is not cut).
3. **A confirmation the agent never sees** — a Stop hook's `systemMessage` reaches the human only, so
   a show leaves the loop open: nobody answers `--note`. The check is a gate (`decision: block`), whose
   reason Claude Code hands to the agent as an instruction.
4. **A confirmation that re-triggers itself** — the block fires another Stop, which blocks again.
   `stop_hook_active` silence and the once-only shown mark break the loop; a DSH card stays silent
   (its retro block already carries the outcome).
5. **Raw values or command bodies in the store** — a secret in git, a command body mistaken for a
   words step. The masker plus placeholders run before storage; the lint stops what slips through.
6. **Memory fragmented per worktree or per session** — the knowledge does not compound. One store at
   the main checkout, one intent id across wordings, parallel writers under one lock.
7. **A second similarity engine** — a parallel ranker or a tuned threshold arguing with the main one. The
   learned records are virtual entries of the SAME corpus; the normal scorer and verdict rules decide, no
   new threshold exists.
8. **Memory as a crutch hiding a bad ranking** — a learned entry keeps answering for a tool the search
   should find alone, so the description never improves. The other-tool feed proposes the Search-line
   words, the one-command apply edits and probes, and a tool that ranks confident alone marks the record
   redundant so it fades; the Avoid penalty only demotes a wrongly offered tool, never hides it.
