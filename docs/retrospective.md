# Retrospective — a tools analysis after a task

> After a task a session raises its journal and transcript and answers the questions: what it did by hand,
> although a tool was there; what it searched and did not find; what it repeated and what broke. Each find
> turns into an action in the layer: an edit of a docstring, a synonym, a parameter, a new tool or a record
> about rakes. The analysis goes by the journal's facts, not by memory: memory remembers luck, the journal — misses.

## 1. When to analyze

- **A task is closed**, and along the way code, a script or a compound command was written. A short answer does not
  require an analysis.
- **A person asked**: "retrospective", "what was wrong with the tools".
- **A Goal's plan is exhausted**: `next` returned `RETRO`, and the analysis is written by the `retro` command (§6).
- **Before a context compression** in a long session: after a compression the details of calls can no longer be restored
  by memory, only the journal and the transcript remain.

Only what a task touched is analyzed. A retrospective is not a reason to rewrite neighboring modules.

## 2. Where to take the facts

A session's number — the `CLAUDE_CODE_SESSION_ID` variable; the same one a hook on `Bash` writes into the journal.

| Question | Command | What it gives |
|----------|---------|---------------|
| The whole picture over a week | `PYTHONPATH=. python3 -m tool_.tool_stats --days 7` | one report over all three journals and the inventory: the summary, tools, weak searches, recipes, misses, by days (`tool_report.md`); the hook-command `/tool-stats` — the same in a session without tokens |
| What a session launched | `PYTHONPATH=. python3 -m tool_.tool_usage_session <sid>` | launches, searches, falls, a count by tools and projects |
| How the search worked | `PYTHONPATH=. python3 -m tool_.tool_usage --days 1 [--project …]` | a funnel: total, empty, weak, brought to a launch; weak queries; tools that were shown but not launched |
| What the recipe and the reranker showed | `claude_hook_recipe_show_load(session='<sid>')` over `~/.cache/claude_recipe_show/recipes.jsonl` | per step: a choice by words, a reranker's choice, its estimate, whether the saved recipe matched |
| What was searched and not found | `PYTHONPATH=. python3 -m tool_.tool_missing --days 7 [--project …]` | search misses with a context: what a person said before a query, in how many sessions it repeated, what the lexicon and the reranker offered (`tool_find.md`, §6.7) |
| The exact sequence of calls | `claude_session_transcript_path(sid)`, then `claude_hook_transcript_rows` and `claude_hook_tool_calls` | all calls with a time, including file edits and `Bash` which are not in the journal |
| What background subagents did | a harness adapter's CLI (each has its own; a plugin add-on depending on clacoto) | cards, tokens, a dialogue of a lap, savings |
| Whether the search finds itself | `python3 -m tool_.tool_usage --probe-catalog`, `python3 -m tool_.tool_catalog --typos` | tools that are not found by their own description; broken "Search:" lines |
| Whether the search broke its own edit | `python3 -m tool_.tool_find_bench` | a regression measurement of the search, exit code 1 at a miss |

The journal — `~/.cache/tool_usage/usage.jsonl`, the events `find`, `run`, `recipe`. The device of the journal and
of the search — `tool_find.md`, a summary report — `tool_report.md`, of hooks — `claude/hook/claude_hook.md`.

## 3. The questions of the analysis

To answer by each item, with a link to a fact from §2:

1. **What was written by hand.** Scripts in a scratchpad, heredocs, `sed -i`, long compound commands.
   For each: was it already a tool? The check — `tool_find` by words and `tool_instead file.py`
   by the code itself.
2. **Which searches missed.** A query, what it gave and what fit in the end. An empty output
   with an existing tool — a search's defect, and not a reason to write one's own.
3. **What repeated.** The same sequence of actions twice in a session or in different
   sessions of the journal — a candidate for a tool.
4. **What broke.** A fall, a wrong result, a bypass by hand, a flag that was missing.
5. **What subagents did.** How many of their finds had to be rejected at a check and why.
6. **How the gates worked.** Fired in vain, missed what it was obliged to hold.
7. **What a person corrected.** Each correction — a candidate into memory or a rule (§4).

## 4. What to do with a find

| Find | Action | Where |
|------|--------|-------|
| A tool was there, the search did not find it | rewrite a docstring's first line with a task's words; add a "Search:"; a synonym — through `tool_find_grow`, accepted only after `tool_find_bench` | a docstring, `tools/dev/tool_/tool_find_synonyms.txt` |
| A tool almost fit | a parameter with a default, and not a second function nearby | the same module |
| A tool fell or was bypassed | a fix, a test for this case, a `⚠` block into the docstring | a module, `*_test.py` |
| A self-written thing will be useful again | a new tool: a docstring, a CLI, tests, a `docs/` page, a line in `docs/readme.md` and in the CLI table of `CLAUDE.md` (`docs_rules.md`, §7) | the layer, if universal; a project, if it knows its tables (`tool_rules.md`, §1) |
| A search does not assemble a chain of several tools itself | a recipe with a `why` reason: `python3 -m tool_.recipe.tool_recipe_save …` | `<project root>/.recipe/` |
| Rakes you stepped on | a "Rakes" section of a module's page; a comment in code with a date: `(retrospective DD.MM)` | `docs/<namespace>.md`, a place in code |
| A person's correction about a behavior | a `feedback` record into memory | a project's `memory/` |
| A rule memory already failed to hold twice | a gate instead of a reminder | `hooks/claude_hook/gate/` |
| A one-off script | leave in a scratchpad; in the result, in one line — why not a tool | the analysis' result |

**The session itself decides:** an edit of a docstring, a tested synonym, a parameter with a default, a fix with
a test. **A person decides:** a new namespace, a new gate, an edit of someone else's behavior. To them — a list
with a recommendation, and not a finished fact.

A rule from `~/.claude/CLAUDE.md` acts here too: a tool needed right now is made at once,
putting the main work on a pause, and not put off until the analysis.

## 5. How to bring it in

- One find — one commit into `clacoto`: `module: what changed and why`. A submodule's pointer
  in a project is moved by a separate deliberate commit. A push — only on a person's request.
- A search's edit is measured before and after on a set which the editor has not seen (Rakes, 3).
- Knowledge about a project does not get into the layer in any form (`clacoto.md`).
- Before a commit — `PYTHONPATH=. python3 -m tool_.tool_typo`.

## 6. The analysis' result

The result is written to a person shortly, by sections:

| Section | Content |
|---------|---------|
| Task | what they did, with what it ended |
| Tools | what was launched (from the journal), what was searched and not found |
| Finds | items of §3 with facts |
| Done | commits with hashes |
| Onto a decision | candidates a person decides (§4), with a recommendation |
| Lessons | where they are recorded: memory, "Rakes", a comment in code |

In a session with a Goal the same text rides into a plan and into the common memory of lessons:

```bash
M="python3 -m claude_.session.claude_session_goal_plan"
$M retro <sid> "what worked, dead ends and why, conclusions"     # the plan into an archive, cycle N+1
M2="python3 -m claude_.session.claude_session_goal_memory"
$M2 add - lesson "one phrase of a lesson" --tags retro           # kinds: lesson, dead_end, works…
```

## 7. An example: the formatting of an НДР МАН, 06.12.2026

A session formatted a `.docx`: numbering from the third page, A4, headings, ЗМІСТ, tables, a proofreading,
a map, a list of джерел. The journal: 50 launches, 21 searches. The searches for «docx в pdf», «карта с точками»,
«номера страниц заголовков в pdf» found nothing fitting, and that is a confirmed gap, and not
a search's miss. Everything was done by one-off scripts in a scratchpad.

| Find | Candidate |
|------|-----------|
| An edit of a `.docx` without lxml: paragraph properties in a schema's order, sections, a footer with a number, a start of numbering | `docx_`: styles, sections, page numbering |
| Headings' page numbers for a ЗМІСТ — only by a render into a PDF and a search of text | `docx_toc` on top of `pdf_` |
| A static map of points over OSM tiles with captions and a scale | `geo_osm_map` next to `geo_osm_address` |
| A check of author data by a re-dump of an Open-Meteo archive | `weather_open_meteo` |
| A check of a bibliography list through Crossref | `biblio_crossref` |
| A subagent proofreader gave ~10 false finds out of 50 | a rule: a proofreader's finds are compared with the original (Rakes, 4) |

The decision on candidates — onto a person: these are new namespaces.

## 8. Rakes

1. **An analysis by memory.** A session remembers what worked out, and does not remember what it searched in vain. Over
   a three-day journal sample ~4% of searches reached a launch. Without a journal this is not visible.
2. **A synonym useful to one query breaks the neighbors.** The group «скриншот; …; экран» fixed one
   step and broke two: «разбудить экран» rode off into screen recording. Every line of synonyms is checked
   by a full `tool_find_bench`, and not by that query for which it was written.
3. **A measurement on one's own wordings is inflated.** Thirteen steps, formulated by one who knows
   the docstrings' dictionary, gave 12/13; fifty blind steps — 18/50. A set for a measurement is written by one who has not
   seen the descriptions, and before an edit.
4. **A subagent's answer taken without a check.** In a proofreading a "fix" matched the source verbatim,
   and a quote that is absent in the text was enough to call it an error. Every find is compared with
   the original before being brought in.
5. **A retrospective grows over.** An analysis of a task turns into a redoing of everything that fell under the eye.
   The border — what the task touched; the rest rides off as a line "onto a decision".
6. **A journal has no session.** A command launched by hand from a terminal is written without a `session` field.
   Such launches are visible only in the common `tool_usage` statistics, but not in an analysis of a session.
7. **A recipe as a static list.** A chain a search assembles itself is not worth storing: it
   will grow stale, and a search will not. `tool_recipe_save` refuses if a search already finds the chain, and
   demands a `why` reason.