# Outcome — what a search remembers after the task

> One learned answer to a search intent is an OUTCOME record: `Outcome / Kind / Do / Look /
> Avoid / Guard` plus the wordings that led to it. A find drafts what solved the task; a
> confirmation or a repeated success promotes the draft to a trusted record. The next search
> prints the trusted record first. The user-level story is in
> [search_memory.md](../guide/search_memory.md); the format contract is in
> [pattern_outcome.md](../rule/pattern_outcome.md).

Search: search memory record, learned outcome block, outcome draft, confirm an outcome, outcome store, memory similarity, learned outcomes report

## 1. Purpose and commands — record shape and lint

`outcome_base` owns the primitives: the six pattern fields, the note parser, placeholder masking,
the intent id from a normalized query, the validator and the atomic store. `outcome` is the public
face that rebinds those names (`outcome_lint`, `outcome_from_retro`, `outcome_render`). A trusted
record is written only through the `outcome_store` module (`outcome_store_trusted_save`); a draft
through the lifecycle in `outcome_draft`.

```bash
cct find "send a payment receipt"
cct find --note "send a payment receipt" "Outcome: tool" "Kind: tool"
```

A query is normalized by `tool_find`'s own rules (`outcome_query_norm`): lowercase, Russian `ё`
folded to `е`, filler and short words dropped, endings stripped. The stable hash is
`outcome_intent_id`. The record keeps every wording as a `queries` match key; the normalized id is
level 1, a stored wording is level 2.

Values become `<snake_case>` placeholders before anything is stored: the layer masker runs
first, then value patterns (uuid, url, email, ip, date, long hex, numbers, tokens). The record is
English; a Cyrillic query is folded through the word kernel. A STOP lint failure never writes. A
Do step is never executed; an inferred outcome is never shown as a verified green check.

## 2. The store

Trusted records live in `<project>/.clacoto/memory/<intent-id>.json` and are committed. Drafts,
counters, evidence and timestamps live in `<project>/.clacoto/memory/local/`, which ignores
itself. The project root is the main checkout of the git repository; a linked worktree writes
the main repo's store. Writes are atomic under an `fcntl` lock and failure-soft. `TOOL_USAGE_OFF=1`
turns automatic bookkeeping off; an explicit `--note` still writes. No `.clacoto/` is a no-op.

The trusted record is one project's knowledge. A universal-tool outcome is mirrored into the
machine pool (`~/.cache/clacoto/memory/universal/`, override `CLACOTO_MEMORY_POOL_DIR`) so
another project can answer a repeat need; a project-tool outcome never leaves its project.
Scratch, sandbox and probe roots are rejected in both sync and load. Forgetting removes the
mirror. A pool answer prints `shared wording: '<wording>'`.

## 3. Draft lifecycle and confirmation

After each find the window closes at the next find, a new user prompt or the classifier gap
(`TOOL_FIND_OUTCOME_GAP_MIN`, default 15 minutes). A run of a found tool counts for
`TOOL_FIND_OUTCOME_FOUND_MIN` (60 minutes), again only until the next find. The Stop-hook record check calls
`outcome_draft_refresh` incrementally from a per-session watermark. It classifies through
`tool_find_outcome` (one source of truth), masks the run argv into Do, records Look and a
`worked` flag, and writes the draft to the local store.

A draft becomes trusted in three ways: the solver confirms it with `cct find --note`; two
identical successful drafts repeat for one intent (`OUTCOME_DRAFT_PROMOTE`); or a stated
main-session outcome finalizes once (`OUTCOME_DRAFT_PROMOTE_STATED`). A `--note` merges fields
over the draft, lints, and writes; a STOP prints why and writes nothing. `--note ... skip` marks
the draft seen and never trusts it. A card's retro statement is not the statement bar. Every
retro-sourced entry, `searched_not_found` and `hand_written` alike, records with the `signal` mark
and never promotes by itself. Empty answer-only or own-code claims and identifier-shaped queries
(`OUTCOME_NEED_CODE_SHAPED`) never commit. A trusted record is demoted when the last three
finalized drafts all differ from it. Journal events: `memory.draft`, `memory.trusted`,
`memory.demoted`.

```bash
cct find --note "send a payment receipt" "Outcome: tool" "Kind: tool" \
  "Do: tool_payment_send" "Look: payment id" "Avoid: reading the whole ledger"
```

The Stop check is a gate (`claude_hook_outcome`, kind `gate`, valve
`CLAUDE_HOOK_OUTCOME_PASS`). With new unconfirmed drafts it answers
`{'decision': 'block', 'reason': ...}`; `outcome_draft_block` carries one line per new search plus
the exact `--note` command, never more than three per Stop. The block is a widget
(`outcome_draft_widget`) drawn plain by `widget_plain`. A shown draft is marked before the
reason returns, so each draft blocks once. The gate stays silent on `stop_hook_active`, in a DSH
card or subagent session, outside `.clacoto/`, under `TOOL_USAGE_OFF=1`, and when the valve is
off. A draft with no session is project-wide and eligible. A failed gate write releases the turn
rather than blocking it.

`outcome_from_retro(project, retro_dict)` records SIGNAL drafts: `searched_not_found` becomes an
`own-code` draft (or `answer-only` when nothing was done), `hand_written` becomes an `own-code`
draft with the helper's place as a Look reference. Both lists carry the `signal` mark.
`outcome_confirm(intent, tool)` is the producer seam for a later real tool run; a confirmed draft
becomes kind `tool`, spends its signal, and settles through the normal lint/trusted-save path
with `source: confirmed`. The retro reader in the agent host is a later card.

## 4. Read side and result cache

`tool_find_memory` is the read side of the search. It normalizes the query to the intent id and
prints a trusted record FIRST: a tool or other-tool record as `from memory: <tool> ✓`, an
own-code or shell record honestly as `solved by hand before: <do>`. Do, Look, Avoid and Guard sit
above the normal ranking. A draft earns one dimmed `prior attempt (draft): …` line and never
counts as answered. The search never executes anything; the ranking below is still computed
fresh.

A trusted record whose Do tool is missing is not shown as learned; the gone modules are
named and the intent is marked for re-learning. When a new or changed tool ranks confident above
the learned one, it is announced first with `new since last time`. A wording variant that matches
a trusted record becomes a virtual catalog entry.

The result cache lives in `<project>/.clacoto/memory/local/find-cache/`, keyed by the normalized
query, project root, inventory fingerprint (`tool_find_memory_inventory_fingerprint`: a per-root
content hash of the catalog ranking slice — names, docstring first lines, Search lines), find code
version (a hash of `tool_find.py`) and options (limit, tests). A hit reuses the ranking and the
verdict; a tool added, renamed, moved or reworded in its indexed lines misses, while a body edit
or a checkout that only rewrites mtimes leaves cached answers whole. `TOOL_FIND_CACHE_MAX` bounds
the LRU (default 500), `TOOL_FIND_CACHE_DIR` moves it, and `TOOL_FIND_MEMORY=0` turns the read
side off. The store is written atomically (temp sibling + `os.replace`) and failure-soft.
`--probe` and benches bypass the cache, read and write (`tool_usage_is_probe`). A cache fault
changes speed, never the answer. Below the result cache, the store reads themselves repeat
in-process while their stamps hold: the store dirs on the `.clacoto/` stamp, the trusted
load on each memory file's mtime+size, and the stale-tools module set on the scanned
record lists — so a second query in one process re-reads nothing.

`find.show` carries `cache: hit|miss` and `memory: trusted|similar|draft|none`; a chain's cache is
a hit only when every step hit, and its memory is the strongest step read (`similar` outranks
`draft`). The Search section shows memory hit rate by exact intent and by similar wording, and
the result cache hit rate, over the merged show stream (legacy `recipes.jsonl` plus the unified
journal, deduped by time, session and query). Empty denominators read as a dash. The rates sit in
a compact `memory_kpis` kpilist beside the search funnel; the tile row is unchanged.

## 5. Matching by meaning

The intent id is the fast exact path. `outcome_match` answers a repeated need in different
words: the query and the stored wordings are embedded through the one machine-wide encoder
(`tool_semantic_encoder`), and a record whose closest wording reaches `memory.similarity`
(default 0.70, `CLACOTO_MEMORY_SIMILARITY`) is the match. `outcome_match_best` embeds the query
and the stored wordings of every fresh, non-redundant trusted record (the Outcome phrase plus the
query keys — the same lines the corpus indexes); the closest-wording score that reaches the
setting answers with the learned block (`score`, `pool` and `fallback` flags ride along).
Trusted hand-solved records (`own-code`/`shell`) are candidates too; drafts are not. When the
cosine misses, `outcome_match_subset` lets a one-two word need contained in a longer stored
wording answer (for example `precheck` inside `precheck stops before merge`). The setting is read
through `outcome_match_similarity()`: `CLACOTO_MEMORY_SIMILARITY` over the default 0.70; `<= 0`
switches the channel off.

Calibration on the retro-miss proxy (176 `searched_not_found` entries, 106 retro records, 358
later `find` wordings, 18,728 item×query pairs; a repeat shares at least half of the shorter
query's non-generic stem tokens): 0.65 0.909/0.323, 0.70 0.950/0.153, 0.75 1.000/0.048, 0.80
1.000/0.032 (precision/recall). The chosen floor is 0.70, with the subset fallback for partial
repeats. Vectors are cached per wording by (model tag, text hash) under
`~/.cache/clacoto/memory-match/`; a changed wording re-encodes, and a test-pinned encoder never
touches disk. The service stays up `TOOL_SEMANTIC_SERVICE_IDLE_MIN` (15) minutes. No encoder
means the channel is silent.

`tool_usage_decisions._merge_signals` folds a contributed signal whose tokens find no home into
the nearest CREATE row through `outcome_match_best` when the report is not the light pending
path; one need asked in different words becomes one decision wherever Jaccard misses.

## 6. Outcome classification

`tool_find_outcome` is read-only and classifies what solved the task after a find. A found tool
that ran is `used` (verified). A different tool that ran within `TOOL_FIND_OUTCOME_OTHER_MIN`
(5 minutes) and shares a namespace with the found tool or the top-3 hits is `other` (inferred,
grey, never green). A different tool outside that test is `unclear`
and is not named: the first run after a search is only a guess. Steps asked in one call do not cut each
other's window, and a run of a tool offered to a neighbour step is not counted for this one. No tool is classified from
the transcript: `own_code`, `shell`, `web`, `subagent`, `answer` or `nothing`.

| Classifier kind | Record kind | Verified? |
|-----------------|-------------|-----------|
| `used` | `tool` | yes — the run is journaled |
| `other` | `other-tool` | inferred — never a green check |
| `own_code` / `shell` / `web` / `subagent` / `answer` | the matching words kind | from the transcript |
| `unclear` | — | the agent is asked: a draft with no record, only the tools that ran |
| `nothing` | — | no draft |

Only `used` is a verified outcome. The module writes one transcript parse cache keyed by
device, inode, mtime and size; it stores categories, tool names, timestamps and line offsets,
never prompts, arguments or a learned record. `tool_find_outcome_actions` reads the window's
tool_use actions (name + input) in memory only for the draft mask; it seeks the tool_use line
byte offsets saved in the parse cache instead of re-reading from the start.
New bytes are read by slices of 16 MB and the cache is saved after each: a hook stopped by its time ceiling
continues from the last slice the next time.

## 7. Report rows and improvement proposals

`tool_stats_memory` lists trusted records machine-wide in the Search section. A filtered report
read is read-only; on the machine-wide refresh, records whose Do tool is gone are deleted first,
each with one info event, and the survivors are listed after them. The rows carry reads, the
exact/similar/draft split and the `redundant` mark. Fix and Forget buttons edit the record in its
own project store.

`tool_usage_memory` turns trusted outcomes into proposals for `cct usage`: add words to a tool's
`Search:` line (other-tool), create a tool from repeated own code, or add a small Avoid penalty
for a wrongly offered tool. `cct usage --apply <id>` appends proposed words and runs the probe
check; `cct usage --decide <id> accept|reject|later|done` settles a decision.

## 8. Rakes

1. **Learning from a single success.** One lucky run must not become a trusted rule; trust needs a
   confirmation or two identical successes, and drift demotes.
2. **A heavy Stop hook.** Parsing every transcript on every Stop holds the turn; the record check
   is incremental from a watermark, within budget and failure-soft. The gate blocks with at most
   three draft lines and is never budget-cut.
3. **A confirmation the agent never sees.** A Stop hook's `systemMessage` reaches the human only;
   the check is a gate whose `decision: block` reason the agent reads as an instruction.
4. **A confirmation that re-triggers itself.** `stop_hook_active` silence and the once-only shown
   mark break the loop; a DSH card stays silent because its retro block already carries the
   outcome.
5. **Raw values or command bodies in the store.** The masker plus placeholders run before storage;
   the lint stops what slips through.
6. **Memory fragmented per worktree or session.** One store at the main checkout, one intent id
   across wordings, parallel writers under one lock.
7. **A second similarity engine.** Learned records are virtual entries of the same corpus; the
   normal scorer and verdict decide, with no second threshold.
8. **Memory as a crutch hiding a bad ranking.** The other-tool feed proposes Search-line words, the
   apply edits and probes, and a tool that ranks confident alone marks the record redundant; the
   Avoid penalty only demotes a wrongly offered tool.

## 9. Known problems

1. **A draft is not an answer.** It is shown dimmed and must be confirmed or repeated.
2. **A project-tool outcome does not travel.** Only universal-tool records enter the pool.
3. **A renamed Do tool makes the record stale.** The read side marks it for re-learning.
4. **The meaning branch needs the encoder.** Without it the exact intent path still works.
5. **A retro entry is not a confirmation.** Its repeats feed decisions, not the trusted store.
6. **The record is committed.** Review `git diff .clacoto/memory/` before committing.

## 10. Check

```bash
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/outcome/outcome_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/outcome/outcome_draft_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/outcome/outcome_match_test.py src/clacoto/tool_/outcome/outcome_store_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_memory_test.py src/clacoto/tool_/tool_find_outcome_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/hook_/claude_hook/claude_hook_outcome_draft_test.py -q
```

<!-- docs_lint:synced — written by docs_lint, do not edit
page          84a038d7
outcome       fb37dc95
outcome_base  940ccb80
outcome_draft 71519874
outcome_match 9b2bfcb6
outcome_store f7683933
tool_find_memory a4df45e4
tool_find_outcome 3088ef83
-->
