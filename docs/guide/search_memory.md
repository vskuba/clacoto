# Search Memory — how a search learns its outcome

> After each `cct find` the layer watches what actually solved the task, drafts an outcome, and
> promotes it to a trusted record by confirmation, by the solver's own statement, or by repetition.
> The record is the OUTCOME pattern ([pattern_outcome.md](../rule/pattern_outcome.md)), stored per
> project. The next search of the same intent prints it first. Module-level detail is in
> [tool_outcome.md](../tool/tool_outcome.md).

Search: how search remembers, learned outcome after search, confirm outcome draft, search memory lifecycle, memory similarity wording, outcome draft gate, forget learned outcome, shared memory pool

## 1. The intent

A search intent is the normalized words of a need, hashed to an intent id. `outcome_query_norm`
lowercases, folds Russian `ё` to `е`, drops filler and short words and strips endings; the stable
hash is `outcome_intent_id`. The same normalized words hit the same record for free. A repeated
need in different words is matched by meaning (§7). The memory is advice: the search still ranks
the live catalog and never executes anything.

## 2. What is stored

A trusted record is one file per intent in `<project>/.clacoto/memory/<intent-id>.json`, committed
with the project. It has the six OUTCOME fields — `Outcome / Kind / Do / Look / Avoid / Guard` —
plus the wordings that led to it. Values are masked to `<snake_case>` placeholders before the
write. The machine-local half — drafts, counters, evidence and timestamps — sits in
`<project>/.clacoto/memory/local/`, a folder that ignores itself. The project root is the main checkout; a worktree shares the repository's store.
No `.clacoto/` is a no-op.

## 3. Steps — the lifecycle

1. Each find starts a window. It ends on the next find, when a new user prompt arrives, or after
   the classifier gap (default 15 minutes, `TOOL_FIND_OUTCOME_GAP_MIN`).
2. `tool_find_outcome` classifies what solved the task: the found tool ran (`used`), a related
   different tool ran (`other`, inferred), no tool (`own_code`, `shell`, `web`, `subagent`,
   `answer`, `nothing`).
3. The Stop-hook record check calls `outcome_draft_refresh` from a per-session watermark, masks
   the run argv into Do, records Look and `worked`, and writes a DRAFT to the local store.
4. A draft becomes trusted when the solver confirms it, when two identical successful drafts
   repeat, or when a stated main-session outcome finalizes once.
5. If the last three finalized drafts disagree with a trusted record, the record is demoted.

Only `used` is a verified outcome; `other` stays grey. A retro entry is a signal, not a
confirmation: it never promotes by itself. A claim with only an answer, only own code, or an identifier-shaped query does not commit. The trust bars and journal events are in
[tool_outcome.md](../tool/tool_outcome.md) §3.

## 4. Confirmation and the hook

```bash
cct find --note "send a payment receipt" "Outcome: tool" "Kind: tool" \
  "Do: tool_payment_send" "Look: payment id" "Avoid: reading the whole ledger"
```

The note is the explicit path: it writes the stated outcome and settles it at once. The Stop
confirmation hook holds a turn once when a draft is unconfirmed and the session has not settled
it. The hook, its silent conditions and its valve are in [tool_outcome.md](../tool/tool_outcome.md) §3.
A failed hook write releases the turn rather than blocking it. `TOOL_USAGE_OFF=1` turns the
automatic bookkeeping off; an explicit `--note` still writes.

## 5. The retro bridge

A card's RETRO block is recorded with the `signal` mark. Its `searched_not_found` and
`hand_written` items feed the create decisions; a `time_sink` adds lost minutes. The trusted store
takes the intent only by a confirmation, a main-session statement or real-search repeats. A retro
record never promotes by itself. The bridge and the producer seam are in
[tool_outcome.md](../tool/tool_outcome.md) §3.

## 6. The read side

Per project (`rule/pattern_outcome.md` §3): trusted records committed in `.clacoto/memory/`, machine-local
drafts/counters gitignored in `.clacoto/memory/local/`. The root is the MAIN checkout — a worktree
writes the main store. No `.clacoto/` — a no-op. Writes are atomic; the local counters ride under an
exclusive file lock (parallel subagents share one store); every write is failure-soft.

On a search, the query becomes an intent id and any trusted record appears before the normal
results. A tool or other-tool record prints as `from memory: <tool> ✓`; an own-code or shell
record prints as `solved by hand before: <do>`. The pattern fields Do, Look, Avoid and Guard rank above ordinary
hits. A draft earns one dimmed `prior attempt (draft): …` line and never counts as answered.
Fresh ranking is still computed underneath.

When the Do tool of a trusted record is gone, the record is not shown as learned; a normal
search forgets it at once through `tool_usage_memory_forget` (its local state and universal pool
mirror included) and names the missing modules in the answer. An explicit `--root` search, a
`--probe` search and a bench never forget anything. A new or changed tool that ranks confident above
the learned one is announced first with `new since last time`. The cache of results is kept under
`<project>/.clacoto/memory/local/find-cache/`; its key combines normalized query, project root,
inventory fingerprint, find code version and options. `TOOL_FIND_CACHE_MAX` bounds it (default
500), `TOOL_FIND_CACHE_DIR` moves it, `TOOL_FIND_MEMORY=0` turns the read side off. `--probe` and
benches bypass the cache. A cache fault changes speed, never the answer.

The same read runs per step of a chain; the flat layer body, the project body and the chain text
share `tool_find_memory_lines`. `outcome_stale_tools` names a gone module on read (the write-side
`do_unknown` is a STOP); a normal search forgets the stale trusted record and leaves one info event
in the event journal (`Search memory: "<need>" forgotten, its tool <module> is gone`). The
Search-section rates and their denominators are in
[tool_stats_sections.md](../tool/tool_stats_sections.md) §3.

## 7. Wording variants and meaning

Every trusted record becomes a virtual catalog entry for its wording variants
(`tool_find_memory_entries`), so a reworded query can still land on it. The entry's Outcome phrase
and every stored query act as Search lines, judged by the normal scorer and verdict. Drafts and
stale records are not indexed. A confident virtual entry prints with `matched wording:
'<wording>'` and `memory: similar`; a no-shared-word entry stays out. Learned rows survive the
tool-limit cut but never take the first line from a confident real tool. The result-cache
fingerprint includes the trusted store (`mem`), so learning and forgetting invalidate cached
rankings; the find code version is 2.

The exact intent path is free; the meaning path embeds the query and the stored wordings through
the one machine-wide encoder (`tool_semantic_encoder`) and matches when the closest wording
reaches `memory.similarity` (default 0.70, `CLACOTO_MEMORY_SIMILARITY`). `outcome_match_best`
does the match; `outcome_match_subset` adds a short-query lexical/subset fallback. The setting is
read through `outcome_match_similarity()`; `<= 0` turns the channel off. Calibration, cache and
pool rules are in [tool_outcome.md](../tool/tool_outcome.md) §5.

Trusted hand-solved records (`own-code`/`shell`) answer a repeat search too, labelled
`solved by hand before: <do>`, counted as answered and kept as create-proposal material; drafts
never answer. Memory is per project. Outcomes from universal tools are copied to the machine pool
(`~/.cache/clacoto/memory/universal/`, override `CLACOTO_MEMORY_POOL_DIR`), where another project
can reuse them. A project-tool outcome stays in its own project, and scratch, sandbox and probe
roots never enter the pool; forgetting removes the mirror. A pool answer prints
`shared wording: '<wording>'`. `tool_usage_decisions._merge_signals` uses `outcome_match_best` to
fold a contributed signal into the nearest create row.

## 8. Learned outcomes improve the tools

`tool_usage_memory` turns trusted outcomes into proposals for `cct usage`: add the query's words
to a tool's `Search:` line (other-tool), turn repeated own-code work into a new tool, or add a small
Avoid penalty for a wrongly offered tool (`TOOL_FIND_AVOID_PENALTY`, default 0.8) plus a
clarification proposal. Nothing is auto-applied. `cct usage --apply <id>` appends the proposed
words and runs the probe. Once the tool is confident, the record becomes redundant and fades.
The apply never rewrites the trusted pattern record. `cct usage --decisions` lists
the proposals; `--decide ID accept|reject|later|done` settles them.

The proposal feeds, thresholds, apply path, Avoid penalty and bench are in
[tool_usage.md](../tool/tool_usage.md) §5. Nothing is auto-applied; `cct usage --decisions` lists
the proposals and `--decide ID accept|reject|later|done` settles them.

## 9. The learned-outcome card

`tool_stats_memory` lists trusted records machine-wide in the Search section of the report. Its
filtered read stays read-only. The machine-wide refresh removes any record whose Do tool is gone,
sending one info event per removal, before it lists the survivors. Each row shows its read counts,
the exact/similar/draft split and the `redundant` mark. Fix and Forget edit the record's project store.
A committed pattern carries no counters, so a teammate's record shows zero reads until this
machine reads it.

The card, its store discovery, read counters, edit/forget routes and empty-state rule are in
[tool_stats_sections.md](../tool/tool_stats_sections.md) §3.

## 10. What is not here

This page does not own the ranking kernel (see [tool_find_ranking.md](../tool/tool_find_ranking.md)),
the recipe store (see [tool_recipe.md](../tool/tool_recipe.md)) or the report engine (see
[tool_report.md](../tool/tool_report.md)). `tool_find_memory` is the read side; `tool_find_outcome`
is the classifier; `outcome_base`, `outcome`, `outcome_store`, `outcome_draft` and `outcome_match`
are the record, store, lifecycle and matcher.

Not built yet: the retro reader wired into the agent host (the bridge function exists, the caller
is a later card), and a repo-wide deploy-precheck check for `outcome_lint` (the lint guards every
trusted write; the repo-wide check is a later step).

## 11. Check

```bash
cct find "send a payment receipt" --note "send a payment receipt" "Outcome: tool" \
  "Kind: tool" "Do: tool_payment_send"
cct usage --decisions
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_memory_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/outcome/outcome_draft_test.py -q
```

## 12. If it fails

1. **The memory is advice.** Never skip the live ranking or execute a learned step automatically.
2. **Only `used` is verified.** `other` is an inference and stays grey.
3. **A draft never answers.** It is shown dimmed and must be confirmed or repeated.
4. **A retro entry never promotes itself.** It is signal material for decisions.
5. **A project-tool outcome never leaves its project.** Only universal-tool records enter the pool.
6. **A stale Do tool marks the record for re-learning.** It is not shown as learned.
7. **A failed memory write never breaks the tool or the hook.**
8. **The record is committed.** Review `git diff .clacoto/memory/` before committing.
