# Project usage — read the journal, find missing tools, settle decisions

> Every `cct` launch and search is appended to one machine-wide journal. `cct usage` folds it for
> this project, groups weak searches into missing-tool candidates, and produces the unified tool
> decisions. The JSON shapes and the contributed-signal contract are in
> [`project_usage_contract.md`](../reference/project_usage_contract.md).

Search: tool usage journal, weak search clusters, unified tool decisions, settle a decision, noise filters in usage

## 1. What the journal records

`cct` writes a `run` record with the project label, return code, seconds, session id, and cwd;
command arguments are not written. Every search writes a `find` with its query and its finds. The
journal code is `src/clacoto/tool_/tool_usage.py`. The file is `~/.cache/tool_usage/usage.jsonl` (override with `TOOL_USAGE_FILE`); each record
carries its `project` (`CLACOTO_NAME`, or the root directory's name) and its `cwd`. `TOOL_USAGE_OFF=1`
turns the journal off. The `claude_hook_tool_usage` hook skips `bin/*` commands and the dispatcher's
own `cct` launches: the dispatcher already recorded the run, so it is not counted twice.

Searches from agent consoles and subagent cards land in the same file. The search writes its own
record through `ToolFindProject.search`, `tool_find`, and `tool_find_steps`; the session number
comes from `DSH_SESSION_ID`, exactly as Claude Code's comes from `CLAUDE_CODE_SESSION_ID`.
Synthetic events — bench probes, measurement runs, card probes — are marked at the source or
recognized at read time and are excluded unless `--with-synthetic` is given. `--decide`
settles any row the stats page shows, whatever project it came from. `cct find --probe` (or `CLACOTO_USAGE_PROBE=1`) marks a
search as synthetic.

## 2. Steps

1. Read the journal summary: `cct usage [--days N]`.
2. Inspect the weak clusters: `cct usage --weak`.
3. Open the unified decisions: `cct usage --decisions`.
4. Settle one row: `cct usage --decide <id> accept|reject|later|done`.

```bash
cct usage [--days N] [--top N] [--weak] [--probe] [--file FILE]
cct usage --decisions [--json] [--with-synthetic]
cct usage --all-projects [--roots DIR ...] [--jaccard X]
cct tool_.tool_usage --decisions --shown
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
- `--all-projects` aggregates the machine journal; `--roots` narrows it by event `cwd`. There is
  no project registry: the journal's `project` labels and `cwd` are the source of projects; an old
  record without `cwd` cannot be placed and does not pass `--roots`.
- `--jaccard` sets the token-overlap threshold for grouping near-duplicate queries (default 0.6).
- `--decide` settles one row; `--apply` applies a memory `improve_description` proposal and edits
  the `Search:` line; `--pending` prints the one-line hook summary.
- `--signals-check` prints the contributed-signal feed: sources, counts, import failures.

## 3. Missing-tool candidates

Weak searches are normalized by the search's own folding (case, punctuation, stop words, stemming
through `_stem`, synonyms from `tool_find_synonyms.txt` plus the learned cache, and the
Russian-to-English map `tool_find_ru_en.txt`), grouped by token overlap, and ranked by
`count × max(sessions, 1) × 2^(−age_days / 14)` (`src/clacoto/tool_/tool_usage_weak.py`). Each cluster shows times, days, sessions, projects,
first/last seen, up to three example phrasings, and the best hit the search ever offered. A search
is weak when the shared verdict `tool_find_score` does not trust it — below `search.found_min_percent`
(default 80) and the coverage/lead rules.

The class says what to do: `no_tool` — the best score stays below 0.3 or nothing was shown; write
a new tool. `described_with_other_words` — a decent hit exists but nobody ran it; fix that tool's
docstring or `Search:` line. A `followed` mark means a shown hit was run within the outcome window;
such a cluster is not a gap. The phrases in examples are people's words: do not quote them outside
the project; counts and cluster sizes are safe.

## 4. Unified decisions

`--decisions` folds weak clusters, crashes, untouched tools, and contributed signals into one
ranked list (`src/clacoto/tool_/tool_usage_decisions.py`). Four kinds, each a different remedy:

| Kind | Evidence | Remedy |
|------|----------|--------|
| `create` | a weak cluster with no same-project target; contributed `searched_not_found`/`hand_written`/`gate_block`/`suggestion` | write a new tool |
| `improve_description` | a weak cluster whose best hit is the same project's tool; a tool the search offered first but nobody ran, whose siblings do not convert; a `create` that names an existing same-project tool | fix the docstring/`Search:` line or extend the tool |
| `fix` | a crash: return code 70, a signal, or a declared crash code | fix the crash |
| `remove_merge` | a tool never shown and never run for `--remove-days` (default 60), older than that window, not a bench/test/fixture | retire or merge, low priority |

Each row carries a stable 12-hex `id`, a `weight` (`occurrences × max(sessions, 1) ×
(1 + project_bonus × max(projects − 1, 0)) × 2^(−age_days / half_life) + minutes_weight × minutes_lost`;
defaults `half_life 14`, `project_bonus 0.5`, `minutes_weight 0.1`), grouped `evidence`
(`search_journal`, `run_journal`, `inventory`, `contributed`), `nearest` tools, and a `suggest`
name and place when the naming rules can form one. A `search_journal` item carries
`search_queries` — distinct search texts, newest first, each with its best hit and score, the
`offered` tools (up to three, in order, each once, with their percent when recorded), and the
`outcome` in the Search Needs-table shape (the tool that ran first in the window among the
hits, or empty).

`improve_description` rows carry `reason`: `misdescription` (the search offered the
tool and it was not taken) or `ranking` (another tool ran instead, named by `instead`). Active rows of one tool join into one row whose `members` list the parts, whose
evidence, searches, marks, and notes are merged without repeats, and whose counts and weight
come from the joined evidence; its id is the tool-level `_decision_id(improve_description,
module)` (a single create reclassified as improve keeps the create id). Counts split improve
rows by reason in `improve_reasons` and `new_improve_reasons`.
`nearest` comes from running the layer search on the cluster's representative query with
`TOOL_USAGE_OFF=1`, so the lookup writes nothing; each row has `key`, `summary`, `weight`, and
`confidence`. `--weights` overrides the formula knobs.

`create` → `improve_description` reclassification keeps the original id, so an owner answer still
reaches it; the row keeps `improve_from_create`, `improve_tool`, `missing`, and `intent_key`, and
an `improve_tool` names the target of a `described_with_other_words` cluster that passes the
same-project and topic-affinity check. A suggestion drops action verbs and keeps an object chain
of up to three words; the file starts with the folder word, no object word means no suggestion,
and a name never repeats a word
(`task_task`) or truncates a stem (`count_error_issu`). The suggested place is a project tool
when the intent is seen in one project, and a universal layer tool only when it spans two or more
and maintainer mode is active; otherwise it stays a project tool.

## 5. Settling decisions

State lives in `~/.cache/clacoto/usage/decisions.json` (`TOOL_USAGE_DECISIONS_STATE` overrides):

```bash
cct usage --decide <id> accept --note 'owner accepted'
cct usage --decide <id> reject --note 'not needed'
cct usage --decide <id> later
cct usage --decide <id> done --note 'commit abc123'
```

An accepted or done row leaves the active list; evidence after the settle time re-opens it (only
post-settle evidence counts). An accepted improve/fix with no new evidence becomes
`ready_to_close`; an accepted create becomes done when a tool of the suggested name appears.
Settling a joined improve row (by its row id or any old member id) settles the row id and all
members in one atomic write; an already settled member does not come back inside the active
row.
Rejected and `later` rows are hidden; `later` returns after `loop.answer_later_days` days (default
7, bounds 1..365) or when the weight grows by at least 50%. An answer is remembered for
`loop.answer_keep_days` days (default 90, bounds 1..3650): inside that time a rejected proposal
does not come back even when the need is searched again; after it the answer is forgotten, the
next state write drops it from disk, and a new search may propose the need again. Only
`done` and `reject` take a `--note`, the record of what happened. Answered rows linger in
the dashboard tables for `badges.candidate_processed_days` days when the row is a create,
otherwise `badges.proposal_processed_days` days (both default 7, bounds 1..90, counted
from the answer day), then drop out of view. `accept` prints a
ready English subagent task text; `done` works even for an id whose evidence has left the report
window. The Stop nudge can answer the same state with `cct-loop-answer <id> yes|later|never`
(module `clacoto.tool_.tool_loop_answer`).

The state file is schema-versioned (`_schema: 2`). A legacy file is migrated on the next write,
keeping ids, actions, and notes; the pre-migration original is backed up to `decisions.json.bak`
first. A read never rewrites the state. Writes go through `clacoto.tool_.tool_usage_decisions_store`:
one `fcntl` side-file lock and an atomic 0600 replace, so concurrent answers both land, a
broken file answers an error and keeps its bytes, and a failed save answers `ok: False`.
`--pending` prints one cheap line — `N new tool decisions
(create X, improve Y, fix Z)` — for a hook; it counts only new `create`/`improve`/`fix` (never
`remove`), always exits 0, and is cached in `~/.cache/clacoto/usage/pending.json`
(`TOOL_USAGE_DECISIONS_PENDING` overrides the path) keyed by the journal and state mtimes,
the project root, the inventory stamp, and the signals fingerprint. `--pending --json` answers
`{line, key, cached}`. The `--decide`, `--json`, `--pending`, `--apply`, and default top-list
paths pass the real tool catalog as the inventory (`tool_usage_decisions_inventory`). The
attribution rule is in
[`../reference/project_usage_contract.md`](../reference/project_usage_contract.md) §2.

## 6. Noise filters

1. Synthetic events are not evidence; `--with-synthetic` shows them. `tool_usage_log` writes
   `synthetic: true`; `tool_usage_synthetic_scope` marks a measurement's own records (used by
   `tool_find_bench`), `tool_find_semantic_measure` sets `TOOL_USAGE_SYNTHETIC=1` for its probes,
   `tool_usage_synthetic_origin` judges old
   unmarked records, and `tool_usage_journal_event_actor` names who did the work — `agent`, `subagent`
   (a card), or neither (a probe, a bench, a smoke check). `tool_usage_event_live` is the
   `agent` half of that rule: it drops card work and probes, but keeps the agent's own session
   inside a `.claude/worktrees/dsh-*` copy (origin `dsh-worktree`). The origin names are
   `dsh-subagent` (`DSH_SHELL=1` with no Claude console), `dsh-session` (a `continuous-…` session
   id), and `dsh-worktree` (`.claude/worktrees/dsh-*`); `TOOL_USAGE_SYNTHETIC=1` marks a scope
   explicitly. The statistics Search and Tools sections count both actors apart; decisions, the
   weak clusters, Retro proposals and recipes stay agent-only. A session-less event is not
   blanket-dropped: probe-like ones fall to the junk filter and the topic check.
2. A query with fewer than `TOOL_USAGE_DECISIONS_MIN_TOKENS` (2) concept tokens is junk and never
   becomes a decision. `TOOL_USAGE_DECISIONS_GENERIC_WORDS` (for example `page`, `file`, `open`,
   `log`, `token`, `once`, `local`, `modul`) carries no project signal.
3. A weak cluster or new contributed signal must share a concept token with the project's
   inventory vocabulary (module names and summaries, minus generic words); without an inventory
   the check is skipped. A standalone contributed intent needs at least
   `TOOL_USAGE_DECISIONS_SIGNAL_INTENTS_MIN` (2) repeats or must come from the project's own card.
4. A shown-but-never-run tool is flagged only when its package siblings do not convert shows to
   runs (`sibling_runs ≥ sibling_shown × TOOL_USAGE_DECISIONS_SIBLING_RATIO`, ratio `1.0`), or
   the tool declares `Rare: <reason>`. The journal's `release_` siblings (166 runs / 134 shows)
   were suppressed (for example `release_branch`); `deposit_` (22 / 97) was kept.
5. A bench, test, or fixture module is never a retire candidate. The check matches underscore
   words of the short name against `TOOL_USAGE_DECISIONS_NON_TOOL_WORDS` (`bench`, `test`, `tests`,
   `fixture`, `fixtures`), so `latest_news` is not mistaken for a test.
6. A crash is return code 70 (`tool_run`'s unhandled exception), a signal, or a code declared
   with `Crash codes:`; other non-zero
   codes are working refusals. `Refusal codes:` documents the expected ones; for example
   `project_logs` exit `1` (no hits) and `2` (bad declaration/arguments), and `circleci_release`'s
   declared refusal codes `1` and `2`, are refusals, not crashes. The shared
   `tool_usage_stats` and `tool_usage_is_crash` decide the same verdict for the report and the
   journal.
7. A suggested name follows the naming grammar (`docs/rule/code.md` §2.1, `docs/rule/naming.md`) or
   is omitted; no valid object name, no suggestion.
   A suggestion never repeats a word or truncates a stem (`task_task`, `count_error_issu`).

## 7. Check

Run `cct usage --json` and check that `version` is present and `decisions` carries the expected
rows. `cct usage --signals-check` must list each contributed source with its mode and count;
`cct usage --pending` must print the one-line hook summary. Run from the project root so the
project inventory is used.

## 8. If it fails

- `usage` reads the journal, never writes it; only `--decide` and `--apply` may write state or
  a docstring.
- A report shown to a human outside the project must not quote queries, titles, notes, or
  contributed `what`; counts, ids, and weights are safe.
- An empty inventory skips the topic check in the layer CLI but not in the project CLI; run from
  the project root so the real catalog is used.
- `--all-projects` treats no project as "own", so contributed signals appear only when their
  intent repeats.
- A short `--days` window suppresses retire candidates: the "never" proof needs `days == 0` or at
  least `remove_days`.
- A tool younger than `remove_days` (first git commit, or file mtime when untracked) is not a
  retire candidate yet.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          557edfe2
-->
