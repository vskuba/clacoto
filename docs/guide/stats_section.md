# Report section — one plugin file of one shape

> How the sections of the statistics report are built: the shape of a section file, the list that
> orders them, the shared inputs of one pass, and how to add a section.

Search: add a report section, stats section plugin, section file shape, section order, StatsRun.

## 1. The shape

A base section is one file of one shape: `src/clacoto/tool_/section_/tool_stats_{section}_section.py`
carries exactly two public functions — `tool_stats_{section}_section_define(show_queries)` (the
definition, moved unchanged from the old `_tool_stats_sections` list) and
`tool_stats_{section}_section_collect(run)` (writes its numbers into `run.data`/`run.items` from
the present collectors). A section never imports another section; day-only behaviour is decided
inside it from `run.hourly`. `TOOL_STATS_SECTIONS` in `tool_stats_section_order.py` is the one list
naming every section in report order; `tool_stats.py` prepares the inputs, runs the shared row
preparation once, walks the list twice (day pass, then the rolling-hour pass over the same
collectors with `bucket_key` set), merges the hour buckets, caps the items and adds the extension
sections — it knows no section by name. A new section is a new file plus one line in the list.
The shared inputs of one pass are the `StatsRun` dataclass in `tool_stats_section.py` (fields
only); the shared event and journal bucketing in `tool_stats_section_rows.py` runs once per pass,
before the list (overview, tools, search, hooks and deploy read those buckets; the tokens feed
follows, before the list). Section-owned finishing steps (tool use meta, retro decisions, the
slots state, the lint note) run after the merge, the extension sections and `data_first`, through
`run.finishers`. The `.lekalo14/stats.yaml` patterns pin the shape under the `stats_sections`
design pattern of kind `plugin`.

## 2. The files

| File | What it holds |
|---|---|
| `tool_stats_overview_section` | the section `overview` |
| `tool_stats_tools_section` | the section `tools` |
| `tool_stats_search_section` | the section `search` |
| `tool_stats_recipes_section` | the section `recipes` |
| `tool_stats_time_section` | the section `time` |
| `tool_stats_retro_section` | the section `retro` |
| `tool_stats_clacoto_section` | the section `clacoto` |
| `tool_stats_code_lint_section` | the section `code_lint` |
| `tool_stats_lekalo14_section` | the section `lekalo14` |
| `tool_stats_hooks_section` | the section `hooks` |
| `tool_stats_events_section` | the section `events` |
| `tool_stats_deploy_section` | the section `deploy` |
| `tool_stats_section_order` | the list of the sections in report order |
| `tool_stats_section_rows` | the shared rows of one pass, prepared once |
| `tool_stats_section` | `StatsRun`, the inputs every section reads |
| `tool_stats_section_test` | made-up inputs through every section, by day and by hour |

What each section shows and where its numbers come from: [tool_stats_sections.md](../tool/tool_stats_sections.md).

## 3. Steps to add a section

1. Copy the smallest section, `tool_stats_events_section.py`, to `tool_stats_<id>_section.py` in the
   same folder and rename its two functions.
2. Describe the widgets in `…_define` and write the numbers in `…_collect`.
3. Add `<id>` to `TOOL_STATS_SECTIONS` in `tool_stats_section_order.py`, where the section stands.

```bash
cd src/clacoto/tool_/section_
cp tool_stats_events_section.py tool_stats_<id>_section.py
```

## 4. Check the result

```bash
lekalo14 check .
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/section_/tool_stats_section_test.py -q
```

## 5. If a step fails

`lekalo14` names the line a section file misses: add that line. A test that fails on the order means
that the id in the list and the `id` of `…_define` differ: make them equal. A section that shows
nothing writes under another id: write into `run.data['<id>']`.
