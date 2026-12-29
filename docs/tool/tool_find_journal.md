# Tool Find Journal — numbered choices, the show journal and the miss registry

> The agent is the reranker. A weak or ambiguous search prints numbered choices, the hook captures
> the pick on the next tool call, and the search writes what it showed. Misses get their own
> registry with the human context.

Search: numbered tool choices, search journal, search miss registry, search outcome journal, tool_instead, tool search results

## 1. Purpose and commands — numbered choices

The agent is the reranker. A weak or ambiguous search prints numbered choices with a one-line
description and a run line, and the instruction to pick one or say that none fits. A confident,
unambiguous answer lists nothing. The universal `ai_/ai_llm_rerank.py` client stays as an optional
accelerator for other callers; nothing in search or its journal imports it. `tool_find_choices`
owns the numbered-choice settings and the pending state.

```bash
cct find "send a payment receipt"
```

| Setting | Default | Meaning |
|---------|---------|---------|
| `search.ambiguous_margin` | `1.5` | lead ratio below which the top is ambiguous: a runner-up exists and `top_weight < margin × runner_up_weight` |
| `search.choices_k` | `3` | how many candidates are listed |
| `search.choice_link_minutes` | `15` | link window after `none_fit`, in minutes |
| `search.choice_link_calls` | `5` | link window after `none_fit`, in tool calls |

The weak band (`50 <= confidence < 80` by default) is the agent's reranking step: the human hint
shows `[NOT SURE]` with candidate rows (never FOUND), while the numbered choices go to the agent in
`hookSpecificOutput.additionalContext` with `hookEventName: "PostToolUse"`. A result below the weak
floor stays `[NOT FOUND]` with no rows and lists no choices. The agent block is compact: number,
tool/function label, one-line description and ready run line (`cct <module>`), followed by one
instruction. The human sees the numbered lines in the `PostToolUse` hook `systemMessage`.

The hook writes a pending choice state for the session beside the show journal
(`pending-<session>.json`, with the search id, query, cwd and choices). The next Bash call's tool
usage reader (`tool_usage_bash.py`) parses the command's runs and imports, including `cct <module>`
lines the normal run parser skips. When one names a listed choice (module, function, or its
where/label), the pending state closes with a `find.choice` event:

```text
payload: search_id, query, outcome: "chosen:<tool>", tool, name, run, cwd,
         rank, picked_from_list, rank_1, run_name, run_t, via
```

The event shares the search's `search_id` with the `find.show` record, so one id threads the
decision. A new search closes an older pending choice as `none_fit`; the Stop hook and
UserPromptSubmit close any still-open pending choice as `none_fit` when no listed tool was used.
The miss registry also gets the searched steps of a chain that ended in `none_fit`, each with its
chain id and index; a flat search keeps its one query step.

A `--probe` search leaves no pending choice, so no miss follows it.

After `none_fit` the search stays open for linking in the same session, until the next find,
`search.choice_link_minutes` minutes, or `search.choice_link_calls` observed tool calls. A later
`tool.run` of one of the offered candidates, or of a tool whose module matches one, writes another
`find.choice` with the same `search_id`:

```text
payload: search_id, query, outcome: "used_after_pick", tool, name, run, cwd,
         rank, picked_from_list, rank_1, run_name, run_t, via, note, overrides: "none_fit"
```

`rank` is the 1-based position in the shown list; `picked_from_list` and `rank_1` feed the rerank
quality counters. The `note` records that this overrides the earlier `none_fit`; readers take the
effective outcome per `search_id`, so the search counts as used rather than missed.

A `chosen` or `used_after_pick` outcome is trusted at once (`outcome_base.py`,
`OUTCOME_DRAFT_STATED_SOURCES`) and stored as an outcome record whose Do is `cct <module>`. The next
similar query reads it from memory; `none_fit` is a miss signal, not a learned answer.

New `find.choice` fields (`rank`, `picked_from_list`, `rank_1`, `run_name`, `run_t`, `via`, `note`,
`overrides`) are optional: legacy `chosen:<tool>` / `none_fit` records without them still parse and
render. `find.show` steps carry `choices` and `ambiguous` (and the record `search_id`, `choices`,
`ambiguous`, `verdict`); no `reranker`, `reranker_score`, or `reranker_none` fields are written.
Old records with those fields parse and render without them; the fields are ignored. Statistics
counts `chosen`, `used_after_pick` and `none_fit` once per effective search id per day and project,
ships the per-search rows with the optional rank fields, and derives the picked-from-list and
rank-1 rates from the public outcome fields. `cct usage` also counts a linked `used_after_pick`
search as followed even when its run landed past the 10-minute usage window.

## 2. Show journal

Search writes the record; the hook shows it to the human. There is no parsing of someone else's
output. Every real search — a chain of steps or a flat output — appends one JSON line to
`~/.cache/claude_recipe_show/recipes.jsonl` (0600). The file is written by
`src/clacoto/tool_/tool_find_journal.py`; `tool_find_journal_load(path=None, session='', since=0.0)`
reads it.

Fields: `t` (unix time), `session`, `cwd`, `kind` (`chain`|`flat`), `query`, `search_id`, `choices`,
`ambiguous`, `verdict`, `steps`. A step carries `text`, `lexical` with raw weight `lexical_score`
and normalized `confidence` percent, `choices`, `shown` (the human hint's candidate rows with their
own `weight`, `confidence`, `perfect_weight` and `origin`, whose the tool is), `ambiguous`, `affinity_moved`, `weak`, `verdict`
(`confident`|`weak`|`none`|`agent` for an agent-work step), and `saved_recipe` (`title` + `similarity`, or `null`). The record is
assembled from what the search already counted: no external reranker is called and the inventory is
not rebuilt. `TOOL_USAGE_OFF=1` stops the writing; a write failure is silent.

The `PostToolUse` hook (`src/clacoto/hook_/claude_hook/claude_hook_recipe_show.py`) reads records of its own
session fresher than the cursor `~/.cache/claude_recipe_show/cursor-<session>`, in one
`systemMessage` (up to 8 recipes, then `… N more`; a block up to 15 lines, then `…`). One
`TOOL SEARCH` block per search step, a blank line between blocks; a flat search is one block
without the step marker. `TOOL SEARCH` is dim; the label is a filled badge — `[FOUND]` green,
`[NOT SURE]` yellow, `[NOT FOUND]` red/orange with no rows under it; the phrase is bold white in
quotes. Every candidate row shows its own confidence percent and a ten-cell bar, the tool name and
description, aligned and shortened to the terminal width (`COLUMNS` or a tty size; otherwise about
100 columns). A row without a weight has no bar and no percent. A chain step carries `step n/N`
after the title; the 📒 line after the last step is the found saved recipe. A numeric confidence
below the current weak floor turns the step NOT FOUND and removes its rows. A weak or ambiguous
search still sends the numbered choices and instruction to the agent, byte-identically; the human
block never prints paths, run commands, or the instruction. `CLAUDE_RECIPE_SHOW_COLOR=0` or a
non-empty `NO_COLOR` turns ANSI off and keeps the bracketed labels; every styled segment resets
first and after. The show is one-shot: after the show the cursor is at the time of the last shown
record; the next call is silent; the exit code is always `0`; its own error is a silent skip. The
color does not get into the journal.

Records are written only by the points that print the result to the human: `tool_find`,
`tool_find_steps` and the `ToolFindProject` printing; library calls, hooks and benches do not
multiply journal records. A broken journal line is
skipped and does not drop the reading; a cursor write failure is silent, so the show repeats.

## 3. Miss registry

A miss (a step with verdict `none`, or a closed choice with `none_fit`) lands in
`~/.cache/tool_usage/missing.jsonl`, the same directory as the usage journal, under the same
`TOOL_USAGE_OFF` switch; `TOOL_MISSING_FILE` changes the path. `src/clacoto/tool_/tool_missing.py`
owns it.

| Field | What is in it |
|-------|---------------|
| `t`, `session`, `cwd` | the same as in the show-journal record |
| `project` | the project basename: git toplevel from cwd; no git — the cwd basename |
| `query`, `step` | the whole query and the text of the miss step |
| `chain_id`, `step_index` | the chain identity and the 1-based searched step index; absent on a flat miss |
| `lexical`, `lexical_score`, `confidence` | the lexical peak, its raw weight and normalized confidence percent — if there were (an empty output — null) |
| `context` | the last human utterance before the search, at most 400 characters, in one line |

A chain closed as `none_fit` records its weak (not confident) searched steps with the chain id and
index; its `none` steps were already recorded by the show journal, and agent-work steps are never
misses. Rows from the older format that concatenated a chain's steps into one query are skipped. Legacy
rows with `reranker` / `reranker_score` still read; those fields are ignored and no new row writes
them.

`tool_find_journal_add` calls `tool_missing_add` only when the record has a miss. The transcript is
read by the tail (`claude_hook_transcript_rows`); without a miss it is not opened at all; any read
failure leaves a line without context. The summary is `tool_missing_report` and the CLI:

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_missing --days 7 [--project X] [--limit N] [--json]
PYTHONPATH=. python3 -m clacoto.tool_.tool_missing --backfill
```

Grouping is by `(project, step text)`; the table is `Times | Project | Query | Sessions | Last time
| Context`, repeats first. `--backfill` is idempotent: the pair `(session, time, step)` already in
the registry is skipped; the context is the last utterance before the record's time. The context
is an anchor, not the intention of the query; between it and the step a whole agent turn could have
lain. The grouping is textual (case, spaces, trailing punctuation): synonyms are different strings,
so repeats are honestly understated. Background subagent sessions lie outside
`~/.claude/projects`; their misses get a line without context. In a long session the context can
also stay empty because the transcript is read by the tail (2 MB); the registry does not read
deeper and never holds the search.

## 4. Related checks

`tool_instead` checks finished code by craft marks (commands, imports, calls), not by intent. It
reads a file or stdin and prints candidate tools; it does not decide duplication:

```bash
PYTHONPATH=. python3 -m tool_.tool_instead scratchpad/shot.py
```

`tool_search_results` is the reference model of every search display the terminal can show. The
search-hook pages are [claude_hook_find_first.md](claude_hook_find_first.md),
[claude_hook_tool_exists_check.md](claude_hook_tool_exists_check.md) and
[claude_hook_tool_shadow.md](claude_hook_tool_shadow.md).

## 5. Check and known problems

```bash
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_find_journal_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_missing_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/hook_/claude_hook/claude_hook_recipe_show_test.py -q
```

Known problems: a broken journal line is skipped; a cursor write failure repeats the show; the miss
registry understates synonyms and can lack context in long sessions.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          10703553
tool_find_choices f9e0f101
tool_find_journal 95e4bdb3
tool_instead  79a9e703
tool_missing  030406d0
tool_search_results ec609f64
-->
