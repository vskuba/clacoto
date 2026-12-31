# Retrospective — a tools review after a task

> After a task the session lifts its own log and transcript and answers the questions: what it did
> by hand although a tool existed; what it searched and did not find; what it repeated and what broke. Every find
> turns into an action in the layer: a docstring edit, a synonym, a parameter, a new tool, or a
> pitfalls entry. The review goes by the log's facts, not by memory: memory remembers the lucky
> parts, the log — the misses.

Search: tools review after task, retrospective checklist, what was searched and not found, tool usage review, next tool to build, hand written code check

## 1. When to review

- **The task is closed**, and code, a script, or a compound command was written along the way. A short answer
  does not need a review.
- **A human asked**: "retrospective", "what was wrong with the tools".
- **The Goal's plan is exhausted**: `next` returned `RETRO`, and the review is written by the `retro` command (§6).
- **Before context compaction** in a long session: after compaction the call details cannot be restored
  from memory, only the log and the transcript remain.

Only what the task touched gets reviewed. A retrospective is not a reason to rewrite neighboring modules.

## 2. Where to take the facts

The session number — the `CLAUDE_CODE_SESSION_ID` variable; the `Bash` hook writes the same into the log.

| Question | Command | What it gives |
|--------|---------|----------|
| The whole picture for the week | `PYTHONPATH=. python3 -m clacoto.tool_.tool_stats --days 7` | one report over all three logs and the inventory: the summary, the tools, weak searches, recipes, misses, by days (`tool/tool_report.md`); the hook-command `/tool-stats` — the same in a session without tokens |
| What the session launched | `PYTHONPATH=. python3 -m clacoto.tool_.tool_usage_session <sid>` | launches, searches, falls, a tally by tools and projects (the live sessions table graduated with the session machinery — `rule/ecosystem.md`) |
| How the search worked | `PYTHONPATH=. python3 -m clacoto.tool_.tool_usage --days 1 [--project …]` | the funnel: total, empty, weak, brought to a launch; missing-tool candidates; tools that were shown but not launched |
| What to build next | `cct usage --decisions` / `--json` (`--all-projects` for the whole machine) | the unified tool decisions: every signal weighed together — weak clusters, crashes, untouched tools, contributed `usage_signals` — ranked into create / improve description / fix / remove-merge, each with a stable id, a weight, evidence by source, nearest tools and a suggested name (`guide/project_usage.md`, §4); `--weak` — the candidate clusters alone |
| Settling a decision | `cct usage --decide <id> accept\|reject\|later\|done [--note …]`; `cct usage --pending` | accept prints a ready subagent task text; reject stays hidden for `loop.answer_keep_days` days (default 90); later resurfaces after 7 days or a ≥50% weight growth; state outside any repo (`~/.cache/clacoto/usage/decisions.json`); `--pending` — one cheap line for a hook |
| What the recipe and the agent choice showed | `claude_hook_recipe_show_load(session='<sid>')` over `~/.cache/claude_recipe_show/recipes.jsonl` | per step: the choice by words, the numbered choices and their `chosen:<tool>` / `used_after_pick` / `none_fit` outcomes, whether a saved recipe matched |
| What was searched and not found | `PYTHONPATH=. python3 -m clacoto.tool_.tool_missing --days 7 [--project …]` | search misses with context: what the human said before the query, in how many sessions it repeated, what the lexics proposed and which choices got `none_fit` (`tool/tool_find.md`, §7) |
| The exact sequence of calls | `claude_session_transcript_path(sid)`, then `claude_hook_transcript_rows` and `claude_hook_tool_calls` | all calls with time, including file edits and `Bash` that are not in the log |
| What background sub-agents did | the harness adapter's CLI (each has its own; a plugin extension depending on clacoto) | cards, tokens, the round's dialogue, saving |
| Whether the search finds itself | `python3 -m clacoto.tool_.tool_usage --probe-catalog`, `python3 -m clacoto.tool_.tool_catalog --typos` | tools that are not found by their own description; broken "Search:" lines |
| Whether a search edit did not break the search | `python3 -m clacoto.tool_.tool_find_bench` | the search's regression measurement, exit code 1 on a miss |

The log — `~/.cache/tool_usage/usage.jsonl`, the events `find`, `run`, `recipe`. The log's and the
search's arrangement — `tool/tool_find.md`, the summary report — `tool/tool_report.md`, the hooks' — `tool/claude_hook_protocol.md`.

## 3. The review questions

Answer every point, referencing a fact from §2:

1. **What was written by hand.** Scripts in the scratchpad, heredocs, `sed -i`, long compound commands.
   For each: was this already a tool? The check — `tool_find` in words and `tool_instead file.py`
   over the code itself.
2. **Which searches missed.** The query, what it gave, and what actually fit. An empty output
   with an existing tool — a search defect, not a reason to write your own.
3. **What repeated.** The same sequence of actions twice in a session or in different
   sessions of the log — a candidate for a tool.
4. **What broke.** A fall, a wrong result, a manual workaround, a flag that was missing.
5. **What the sub-agents did.** How many of their finds had to be rejected on checking and why.
6. **How the hooks performed.** Fired in vain, missed what it was supposed to hold.
7. **What the human corrected.** Every correction — a candidate for memory or a rule (§4).

## 4. What to do with a find

| Find | Action | Where |
|---------|----------|------|
| The tool existed, the search did not find it | rewrite the docstring's first line with the task's words; add a "Search:" line; a synonym — through `tool_find_grow`, accepted only after `tool_find_bench` | the docstring, `src/clacoto/tool_/tool_find_synonyms.txt` |
| The tool almost fit | a parameter with a default, not a second function next door | the same module |
| The tool fell or was worked around | the fix, a test for this case, an `⚠` block into the docstring | the module, `*_test.py` |
| The hand-made thing will be useful again | a new tool: a docstring, CLI, tests, a `docs/` page, a line in `docs/readme.md` (`rule/pattern_docs.md`, §3) — no table rows to maintain: CLIs live in the machine inventory (`cct list`, `tool_catalog --cli`) | the layer, if universal; the project, if it knows its tables (`rule/llm_tool.md`, §1) |
| The search does not assemble a chain of several tools itself | a recipe with a `why` reason: `python3 -m clacoto.tool_.recipe.tool_recipe_save …` (`tool/tool_recipe.md`) | `<project>/.clacoto/memory/<intent>.json` |
| Rakes you stepped on | the "If it fails" section of the module's page; a comment in the code with a date: `(retrospective DD.MM)` | the tool page under `docs/tool/`, the place in the code |
| A human's correction about behavior | a `feedback` record into memory | the project's `memory/` |
| A rule memory already failed to hold twice | a hook instead of a reminder | `src/clacoto/hook_/claude_hook/` |
| A one-off script | leave in the scratchpad; in the summary, one line — why it is not a tool | the review's summary |

**The session itself decides:** a docstring edit, a tested synonym, a parameter with a default, a fix with
a test. **The human decides:** a new namespace, a new hook, an edit of someone else's behavior. To them — a list
with a recommendation, not a fait accompli.

The rule from `~/.claude/CLAUDE.md` applies here too: a tool needed right now is made right away,
pausing the main work, not postponed until the review.

## 5. How to apply

1. Commit one find into `clacoto` with the module and the reason:
   ```bash
   git commit -m "module: what changed and why"
   ```
2. Move the submodule pointer in the project with a separate deliberate commit. Push only at the
   human's request.
3. Measure a search edit before and after on a set the editor has not seen (§9, 3).
4. Keep project knowledge out of the layer in every form (`guide/clacoto.md`).
5. Run the typo check before the commit:
   ```bash
   PYTHONPATH=. python3 -m clacoto.tool_.tool_typo
   ```

## 6. The review's summary

The summary is written to the human shortly, by sections:

| Section | Content |
|--------|-----------|
| Task | what was done, how it ended |
| Tools | what was launched (from the log), what was searched and not found |
| Finds | the §3 points with facts |
| Done | commits with hashes |
| To decide | the candidates a human decides (§4), with a recommendation |
| Lessons | where they are recorded: memory, "If it fails", a comment in the code |

In a session with a Goal the same text goes into the plan and into the common lessons memory.
The Goal/Loop machinery (the plan tree, the lessons memory, the `g …`/`l …` hooks) graduated
with the session machinery: its CLI addresses ship with the session extension plugin
(`docs/rule/ecosystem.md`); the retro step itself is unchanged — `retro <sid> "…"` archives the
plan, `add - lesson "…" --tags retro` records the lesson.

## 7. Example: an Academy of Sciences research paper formatting, 06.12.2026

The session formatted a `.docx`: numbering from the third page, A4, headings, the table of contents, tables, proofreading,
a map, the source list. The log: 50 launches, 21 searches. The searches for "docx to pdf", "map with points",
"heading page numbers in pdf" found nothing suitable, and this is a confirmed gap, not a search
miss. Everything was done with one-off scripts in the scratchpad.

| Find | Candidate |
|---------|----------|
| Editing `.docx` without lxml: paragraph properties in schema order, sections, a footer with a number, the numbering start | `docx_`: styles, sections, page numbering |
| The headings' page numbers for the table of contents — only by rendering to PDF and text search | `docx_toc` over `pdf_` |
| A static map of points over OSM tiles with captions and a scale | `geo_osm_map` next to `geo_osm_address` |
| Checking the author's data by re-downloading the Open-Meteo archive | `weather_open_meteo` |
| Checking the bibliography through Crossref | `biblio_crossref` |
| The sub-agent proofreader gave about 10 false finds out of 50 | the rule: check a proofreader's finds against the original (§9, 4) |

The decision on the candidates is the human's: these are new namespaces.

## 8. Check

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo
PYTHONPATH=. python3 -m clacoto.tool_.tool_usage --days 1
PYTHONPATH=. python3 -m clacoto.tool_.tool_find_bench
```

## 9. If it fails

1. **A review by memory.** The session remembers what worked out and does not remember what it searched in vain.
   Over a three-day log sample about 4 % of searches reached a launch. Without the log this is invisible.
2. **A synonym useful for one query breaks the neighbors.** A synonym group that mixed screenshot and screen fixed one
   step and broke two: "wake the screen" went to screen recording. Every line of synonyms is checked with a
   full `tool_find_bench`, not with the query it was written for.
3. **A measurement on your own wordings is inflated.** Thirteen steps formulated by someone who knows
   the docstrings' vocabulary gave 12/13; fifty blind steps — 18/50. The measurement set is written by someone who has not
   seen the descriptions, and before the edit.
4. **A sub-agent's answer accepted without checking.** In the proofreading an "edit" matched the source verbatim,
   and a quote that is not in the text was enough to call it an error. Every find is checked against
   the original before being applied.
5. **The retrospective sprawls.** The task's review turns into redoing everything that came under the eye.
   The boundary — what the task touched; the rest goes as a "to decide" line.
6. **The log has no session.** A command launched by hand from the terminal is written without the `session` field.
   Such launches are visible only in the common `tool_usage` statistics, but not in a session's review.
7. **A recipe as a static list.** There is no reason to store a chain the search assembles itself: it
   will go stale, and the search will not. `tool_recipe_save` refuses if the search already finds the chain, and
   requires a `why` reason.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          008f491b
-->
