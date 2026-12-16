# Tool Report — data → HTML by a single layout; the first consumer is the tools' statistics

> `src/clacoto/tool_/tool_report.py` assembles a ready HTML page from a data dictionary and the common layout
> `src/clacoto/project/report/tool_report.html`: the layout lives in one file, only the
> filling comes from Python. The first consumer is `src/clacoto/tool_/tool_stats.py`: the `usage.jsonl` journals (searches and
> launches), `recipes.jsonl` (what was shown) and `missing.jsonl` (what was not found) plus the inventory
> are summed into one report — the inventory against the launches, a search funnel, recipes, misses, a breakdown
> by days. The formats — markdown to the terminal, standalone HTML, and PDF through a hook-command; the hook
> answers a human without a single token of the model.

## 1. When to call it

When you need to see the whole picture: what from the inventory is actually launched, which searches are weak,
what was shown and not launched, what was searched repeatedly. Not for one question — for it there are
neighboring CLIs (the `tool_usage.md` line in `tool_find.md` §6.6, `tool_missing` §6.7); `tool_stats`
— for a general overview.

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_stats                      # 7 days, the project from cwd
PYTHONPATH=. python3 -m clacoto.tool_.tool_stats --days 30            # a window of a month
PYTHONPATH=. python3 -m clacoto.tool_.tool_stats --project /path      # someone else's project by an explicit root
PYTHONPATH=. python3 -m clacoto.tool_.tool_stats --json               # a dictionary for your own code
PYTHONPATH=. python3 -m clacoto.tool_.tool_stats --html out.html      # a standalone page
PYTHONPATH=. python3 -m clacoto.tool_.tool_stats --pdf out.pdf        # HTML → PDF (Chrome is needed)
```

A hook-command — the very same right in a Claude Code session, without tokens: the message
`/tool-stats`, `stats`, or «статистика инструментов» (the Russian phrase "tool statistics" — a live trigger) (a number of days and a format are allowed:
`/tool-stats 30 pdf`) is printed to a human in full through stderr, the input being thereby consumed
(exit 2), the model is not called. A report for 7 days — the first move before a retrospective
(`retrospective.md`, §2).

## 2. What is in the report

| Section | Lines | What fills it |
|--------|--------|-------------|
| Statistics for N days | the inventory, launched %; searches, empty, weak, brought to a launch %; launches, sessions; recipes; misses | `tool_usage_stats` + the inventory + three journals |
| Tools | a top-25 by launches: launches, shown in a search, shown but not launched, the last launch | `shown` from the journals against the launch names |
| Weak and empty searches | times, query, what the lexic suggested | the `find` journal's weak records |
| Recipes | a query, shown, saved, launched, the last one, why, and a **chain of tools** nearby: a "step" → a choice ✓, in the hook's coloring (the arrow orange, the first choice yellow on a reranker's change, the result green); the signs are taken by `claude_hook_recipe_show_step_parts`, the markdown — the same signs without color | `recipes.jsonl` + launches by name |
| Not found | times, project, query, sessions, the last one, context | `missing.jsonl`, a grouping as in `tool_missing_report` |
| By days | a date, searches, launches, misses; zero days are added | all three journals by date |

"Shown but not launched" is the main signal for docstrings: a tool was found and not called
(or another one was called). A "weak search" — something was shown, but it was not brought to a launch within the
`TOOL_USAGE_WINDOW_MIN` minutes' window.

## 3. The scope: whose events

Historically the journal's records carry no `cwd`: a search is written with a sub-package's label (`tool_find_steps`
— not a project), a launch — with an owner's label. Therefore the scope is built in three layers:

1. **The new records** carry a `cwd` (`tool_usage_log` writes it for `find` and `run`) — an event
   belongs to a project if the `cwd` is under the root or its basename equals the short name.
2. **A map of sessions**: `session → cwd` from `recipes.jsonl` plus `claude_session_transcript_cwd`
   (a slug match, without reading the content — a hook is obliged to be fast). Covers searches without a `cwd`.
3. **A label**: for launches the label is the `cwd`'s owner at the moment of launch, we believe it first; for searches
   the label is unreliable and stays as the last layer.

The project's root: an explicit `--root`/`--project`, else the git top from cwd; a worktree
`…/<project>/.claude/worktrees/<name>` is raised to `…/<project>` so that sessions from a worktree
are counted into the main project.

## 4. Files and formats

| What | Where | Notes |
|-----|-----|------------|
| markdown | the CLI's stdout; a hook's stderr | the header `# Tools — <project> — over N d.` (built by `tool_stats_text`) |
| HTML | `--html FILE`; a hook's `html` | standalone: inline CSS, a dark/light theme through `prefers-color-scheme`, bar lines by days — divs, without external libraries and a CDN. **The layout — the `src/clacoto/project/report/tool_report.html` layout**: the KPI tiles, the menu-buttons, the section cards, the header and the print rules live there; `tool_stats_html` prepares the filling, the engine assembles the HTML (§ 7), view edits — only in the layout |
| The "data → HTML" engine | `src/clacoto/tool_/tool_report.py` | `tool_report_html(data, layout='')` — a page from any dictionary by the same layout; `tool_report_fill(page, tokens)` — a `{{NAME}}` substitution with a leftover check; chains of tools — `tool_report_chain_html/plain`; the CLI with `--example` (§ 7) |
| PDF | `--pdf FILE`; a hook's `pdf` | `pdf_.pdf_.pdf_print_html` (a lazy import inside the function); the hook puts the file into `<the project's root>/.clacoto/report/tool-stats-<stamp>.<fmt>` and prints the path as the last line. The directory is overridden by the `TOOL_STATS_REPORTS_DIR` variable (the environment, then `.env.local` and the `.env` of the project's root; a relative value — from the root). In a project the directory is visible deliberately: snap browsers (Firefox) do not open files from a hidden `~/.cache` — "Access to the file was denied". In a repository without a `.clacoto` (and in the layer's own checkout) the layout folder is not started: reports go into `~/.cache/clacoto/report/<project>` |

On a file write failure the hook still prints the report: a file is an addition, not a condition.

## 5. Registration

| Place | What it does |
|-------|------------|
| `PROJECT_SETUP_HOOKS` in `src/clacoto/project/project_setup.py` | the `UserPromptSubmit` target of the hook dispatcher `src/clacoto/clacoto/clacoto_hook.py` — its `CLACOTO_HOOK_EVENTS` row lists `tool_stats` next to the stray-file baseline; optional |
| `project_.project_setup setup --claude-hooks` | appends the hook to a project's `.claude/settings.local.json` or, with `--claude-hooks=user`, into `~/.claude/settings.json`; a merge without duplicates, with a copy of the file |
| `~/.claude/settings.json` | a manual global registration: the command — an absolute path to the hook; ⚠ outside the repository, moved only together with the host |

## 6. Code

```python
from tool_.tool_stats import tool_stats_collect, tool_stats_report, tool_stats_html

data = tool_stats_collect(days=7, project='clacoto')   # a dictionary: totals/tools/weak/recipes/misses/daily
print(tool_stats_report(data))                             # markdown
open('out.html', 'w').write(tool_stats_html(data))         # a standalone page
```

The `tool_stats_html` line — is only about statistics: the same page from your own data —
`tool_report_html(...)`, § 7.

A hook-command: `claude_hook_tool_stats_command(prompt)` — the input's parse (`None` — not a command,
else `{'days': N, 'fmt': ''|'html'|'pdf'}`); `main()` — a JSON input from stdin, a report to stderr,
exit 2 on a command and 0 on everything else, including failures (a hook does not drop a human's input).

## 7. The data's report tool

`tool_report_html(data, layout='')` gives the same page the statistics print, but from
any data: the layout knows seven tokens (`PROJECT`, `DAYS`, `ROOT`, `GENERATED`, `KPI_TILES`,
`CARDS`, `FOOTER`), and Python assembles only the filling from `data`. Your own report — your own dictionary,
there is no reason to write a second renderer.

The `data`'s form — the `--example` prints it:

| Key | What |
|------|-----|
| `project`, `days`, `root` | the title and the path in the header; `days` — a number or a string |
| `generated` | the "collected" stamp; empty — the current time |
| `kpis` | `[(value, caption), …]` — KPI tiles above the cards |
| `cards` | section cards of three kinds: `{'title', 'head', 'rows'}` — a table, `{'title', 'bars': [{'date', 'value', 'label'}]}` — bars by days, `{'title', 'items': [str]}` — a bulleted list |
| `footer` | a line under a rule; empty — the common caption |

From a card the first non-empty content is taken by the order `rows` → `bars` → `items`; an empty
card does not get into the page, which is why a section without data is the absence of a section, not
an empty table. The bars scale by the maximum `value`: the width — a percent of it,
the `label` — a caption on the right (this is how the statistics' "By days" lives too).

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_report --example > data.json   # the data's form, edit it further
PYTHONPATH=. python3 -m clacoto.tool_.tool_report --data data.json               # the page to stdout
PYTHONPATH=. python3 -m clacoto.tool_.tool_report --data data.json --out report.html
PYTHONPATH=. python3 -m clacoto.tool_.tool_report --data data.json --layout my_layout.html
```

By code — `tool_report_html({'project': 'acme', 'days': 30, 'root': '/srv/acme', 'kpis': [...],
'cards': [...]})`; `tool_report_fill(page, tokens)` — the same `{{NAME}}` substitution separately:
by it any layout is filled by whoever needs a single token.

`tool_stats` is one of the consumers: `tool_stats_html` only brings the statistics to this
form (the "Totals" list, four tables, the "By days" bars), and the engine assembles the HTML.

## Pitfalls

1. **The old search records have no `cwd`** — the scope holds on the map of sessions;
   a session without a record in `recipes.jsonl` and without a transcript does not get into the scope (a run
   of measurements with an empty session — a deliberate gap, not a breakage).
2. **A search's label is not a project**: `tool_find_steps` is written from a sub-package, not from the root;
   by one label another project's searches are not filtered out — which is why the map of sessions stands above the label.
3. **A miss's context is a human's last line**, not the query's intention: between them
   the agent's whole course could have lain (`tool_find.md` §6.7).
4. **The grouping of misses is textual** (case, spaces, punctuation): synonyms are different
   strings, the number of repeats is honestly understated, as a lower edge.
5. **A PDF requires Chrome** on the host; without it a `--pdf` falls in `pdf_print_html` — the caller
   decides itself (a hook swallows it and prints markdown).
6. **A hook's exit 2** means "the input is consumed": the orchestrator appends
   `Original prompt: <text>` to the stderr block — take this into account when reading the output in logs.
7. **The home may be read-only** (containers, CI): a report's write degrades to
   an empty path, the report is printed in the terminal.
8. **Data enter the page escaped**: a tag that got into a cell or a caption is text,
   not markup. Need an HTML insert — edit the layout (or fill it with `tool_report_fill`
   yourself), do not slip a tag into a data line.
9. **A leftover `{{` after a substitution is a `ValueError`**, not a page with a hole: the layout asks for
   a token that is not in the data; the same is how accidental double brackets in the layout's own CSS are caught.
10. **The header's words ("Tool usage stats for the project over N d.") are not in `data`** — that is the layout's line: a report on
   another subject edits it in the layout or in a copy given by `--layout`.

## Check

```bash
PYTHONPATH=. python3 -m pytest -q src/clacoto/tool_/tool_stats_test.py src/clacoto/tool_/tool_report_test.py hooks/claude_hook/claude_hook_tool_stats_test.py
PYTHONPATH=. python3 -m clacoto.tool_.tool_stats --days 7 | head      # a live run against ~/.cache
PYTHONPATH=. python3 -m clacoto.tool_.tool_report --example | python3 -m json.tool > /dev/null && echo form intact
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo                        # prose before a commit
```
