# Project usage — read the journal, find missing tools, settle decisions

> Every `cct` launch and search is appended to one machine-wide journal. `cct usage` folds it for
> this project, groups weak searches into missing-tool candidates, and produces the unified tool
> decisions. The JSON shapes and the contributed-signal contract are in
> [`project_usage_contract.md`](project_usage_contract.md).

Search: tool usage journal, missing tool candidates, unified tool decisions, settle a decision, noise filters in usage

## 1. What the journal records

`cct` writes a `run` record with the project label, return code, seconds, session id, and cwd;
command arguments are not written. Every search writes a `find` with its query and its finds. The file is `~/.cache/tool_usage/usage.jsonl` (override with `TOOL_USAGE_FILE`); each record
carries its `project` (`CLACOTO_NAME`, or the root directory's name) and its `cwd`. `TOOL_USAGE_OFF=1`
turns the journal off.

Searches from agent consoles and subagent cards land in the same file. Synthetic events — bench
probes, measurement runs, card probes — are marked at the source or recognized at read time and are
excluded unless `--with-synthetic` is given. `cct find --probe` (or `CLACOTO_USAGE_PROBE=1`) marks a
search as synthetic.

## 2. Commands

```bash
cct usage [--days N] [--top N] [--weak] [--probe] [--file FILE]
cct usage --decisions [--json] [--with-synthetic]
cct usage --all-projects [--roots DIR ...] [--jaccard X]
cct usage --decide <id> accept|reject|later|done [--note TEXT]
cct usage --apply <id>
cct usage --pending [--json]
cct usage --signals-check
cct usage --remove-days N [--weights '{"half_life": 14}']
```

- `--days` is the window; `0` means all time. `--top` caps the tables (default 10).
- `--weak` shows every missing-tool cluster; `--probe` asks each tool a question from its own
  description and marks the ones it cannot find.
- `--decisions` prints the full report; `--json` prints the versioned whole report.
- `--all-projects` aggregates the machine journal; `--roots` narrows it by event `cwd`.
- `--jaccard` sets the token-overlap threshold for grouping near-duplicate queries (default 0.6).
- `--decide` settles one row; `--apply` applies a memory `improve_description` proposal and edits
  the `Search:` line; `--pending` prints the one-line hook summary.
- `--signals-check` prints the contributed-signal feed: sources, counts, import failures.

## 3. Missing-tool candidates

Weak searches are normalized by the search's own folding (case, punctuation, stop words, stemming,
synonyms, and the Russian-to-English map), grouped by token overlap, and ranked by
`count × max(sessions, 1) × 2^(−age_days / 14)`. Each cluster shows times, days, sessions, projects,
first/last seen, up to three example phrasings, and the best hit the search ever offered.

The class says what to do: `no_tool` — the best score stays below 0.3 or nothing was shown; write
a new tool. `described_with_other_words` — a decent hit exists but nobody ran it; fix that tool's
docstring or `Search:` line. A `followed` mark means a shown hit was run within the outcome window;
such a cluster is not a gap. The phrases in examples are people's words: do not quote them outside
the project; counts and cluster sizes are safe.

## 4. Unified decisions

`--decisions` folds weak clusters, crashes, untouched tools, and contributed signals into one
ranked list. Four kinds, each a different remedy:

| Kind | Evidence | Remedy |
|------|----------|--------|
| `create` | a weak cluster with no same-project target; contributed `searched_not_found`/`hand_written`/`gate_block`/`suggestion` | write a new tool |
| `improve_description` | a weak cluster whose best hit is the same project's tool; a tool shown but never run whose siblings do not convert; a `create` that names an existing same-project tool | fix the docstring/`Search:` line or extend the tool |
| `fix` | a crash: return code 70, a signal, or a declared crash code | fix the crash |
| `remove_merge` | a tool never shown and never run for `--remove-days` (default 60), older than that window, not a bench/test/fixture | retire or merge, low priority |

Each row carries a stable 12-hex `id`, a `weight` (`occurrences × max(sessions, 1) ×
(1 + project_bonus × max(projects − 1, 0)) × 2^(−age_days / half_life) + minutes_weight × minutes_lost`;
defaults `half_life 14`, `project_bonus 0.5`, `minutes_weight 0.1`), grouped `evidence`
(`search_journal`, `run_journal`, `inventory`, `contributed`), `nearest` tools, and a `suggest`
name and place when the naming rules can form one. `--weights` overrides the formula knobs.
`create` → `improve_description` reclassification keeps the original id, so an owner answer still
reaches it.

## 5. Settling decisions

State lives in `~/.cache/clacoto/usage/decisions.json` (`TOOL_USAGE_DECISIONS_STATE` overrides):

```bash
cct usage --decide <id> accept --note 'owner accepted'
cct usage --decide <id> reject
cct usage --decide <id> later
cct usage --decide <id> done --note 'commit abc123'
```

An accepted or done row leaves the active list; evidence after the settle time re-opens it (only
post-settle evidence counts). An accepted improve/fix with no new evidence becomes
`ready_to_close`; an accepted create becomes done when a tool of the suggested name appears.
Rejected and `later` rows are hidden; `later` returns after seven days or when the weight grows by
at least 50%. The Stop nudge can answer the same state with
`cct-loop-answer <id> yes|later|never`.

## 6. Noise filters

1. Synthetic events are not evidence; `--with-synthetic` shows them.
2. A query with fewer than two concept tokens is junk and never becomes a decision.
3. A weak cluster or new contributed signal must share a concept token with the project's
   inventory vocabulary (module names and summaries, minus generic words); without an inventory
   the gate is skipped.
4. A shown-but-never-run tool is flagged only when its package siblings do not convert shows to
   runs, or the tool declares `Rare: <reason>`.
5. A bench, test, or fixture module is never a retire candidate.
6. A crash is return code 70, a signal, or a code declared with `Crash codes:`; other non-zero
   codes are working refusals. `Refusal codes:` documents the expected ones.
7. A suggested name follows the naming grammar (`docs/rule/code.md` §2.1, `docs/rule/naming.md`) or
   is omitted; no valid object name, no suggestion.

## 7. Pitfalls

- `usage` reads the journal, never writes it; only `--decide` and `--apply` may write state or
  a docstring.
- A report shown to a human outside the project must not quote queries, titles, notes, or
  contributed `what`; counts, ids, and weights are safe.
- An empty inventory skips the topic gate in the layer CLI but not in the project CLI; run from
  the project root so the real catalog is used.
- `--all-projects` treats no project as "own", so contributed signals appear only when their
  intent repeats.
- A short `--days` window suppresses retire candidates: the "never" proof needs `days == 0` or at
  least `remove_days`.
- A tool younger than `remove_days` (first git commit, or file mtime when untracked) is not a
  retire candidate yet.
