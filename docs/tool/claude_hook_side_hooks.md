# Side hooks — stats refresh, outcome drafts, retro intake, usage and search show

> Six small `UserPromptSubmit`, `PostToolUse` and `Stop` hooks that record and show around
> the hooks: they refresh the stats cache, build outcome drafts, ingest retro blocks, log
> Bash tool launches, answer `/tool-stats`, and show search recipes to the human.

Search: side hooks, stats refresh hook, outcome draft record, retro intake hook, tool usage bash hook, search recipe show

## 1. Purpose

These modules keep the journals and the human display current without blocking the turn.
`claude_hook_stats_refresh.py` refreshes the cached stats report.
`claude_hook_outcome_draft.py` builds outcome drafts after a search.
`claude_hook_retro_in.py` stores a retro block from a configured channel response.
`claude_hook_tool_usage.py` records tool launches parsed from a Bash command.
`claude_hook_tool_stats.py` implements the `/tool-stats` prompt command.
`claude_hook_recipe_show.py` shows new search recipes to the human. All of them are
failure-soft and answer an empty dict except the two that speak to the human or the agent.

## 2. Commands

```bash
echo '{"hook_event_name":"UserPromptSubmit","prompt":"hello","cwd":"."}' | PYTHONPATH=src:hooks:. python3 src/clacoto/hook_/claude_hook/claude_hook_stats_refresh.py
echo '{"prompt":"/tool-stats 30 html","cwd":"."}' | PYTHONPATH=src:hooks:. python3 src/clacoto/hook_/claude_hook/claude_hook_tool_stats.py
echo '{"session_id":"s","tool_name":"Bash","tool_input":{"command":"python3 -m code_.code_import a.py"}}' | PYTHONPATH=src:hooks:. python3 src/clacoto/hook_/claude_hook/claude_hook_tool_usage.py
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/claude_hook_recipe_show_test.py
```

Each module has the same `__main__` shim and is normally called by the dispatcher, not by
hand.

## 3. How it works

### 3.1 `claude_hook_stats_refresh.py`

The `UserPromptSubmit` hook calls `clacoto_stats_cache_tick` and always returns `{}`. The
tick is a `stat` of `~/.cache/clacoto/report/stats.json` and one of the release mark when the report is fresh; when
it is older than an hour and no refresh lock stands, it spawns a detached low-priority
`python -m clacoto.tool_.tool_stats --refresh --quiet` and answers at once. Probe runs,
pytest and `CLACOTO_STATS_REFRESH=0` skip the spawn. The hook card says `show`, while the
dispatcher registers the check as `record`.

### 3.2 `claude_hook_outcome_draft.py`

The `Stop` and `UserPromptSubmit` hooks call `outcome_draft_refresh`, incrementally from
a per-session watermark, and close this session's open search-choice windows with
`tool_find_choices_close` on both events. A `UserPromptSubmit` also passes `prompt=True`
to `outcome_draft_refresh`, which closes the open windows of that session.
`TOOL_USAGE_OFF=1` and a missing `.clacoto/` project make the refresh a no-op. It always
returns `{}`. The hook card says `show`, while the dispatcher registers it as `record`.

### 3.3 `claude_hook_retro_in.py`

The `PostToolUse` hook scans configured `retro.channels` IN patterns. The subject is the
command head for a Bash call or the file path for a file tool; the tool name is matched
case-insensitively. It walks string values of `tool_response` to depth 8, skipping id
fields, removes the contract text, parses a fenced `retro` block with
`clacoto_retro_parse`, ignores the contract's own example block, and stores each parsed
signal through `tool_retro_signal_add`, attributed to the session's project. Dedupe by
content hash happens in the signal store. It always returns `{}`; any error is silent.

### 3.4 `claude_hook_tool_usage.py`

The `PostToolUse` hook on `Bash` parses the command through `tool_usage_bash.py`. It asks
`tool_usage_bash_detached(event)` for a detached journal write; when the core declines, it
falls back to `tool_usage_bash_log(event)` in this process. The answer is always `{}`.
The hook card budget is 400 ms; the dispatcher registers it as `record`, so a slow call is
cut by the record ceiling instead of holding the event.

### 3.5 `claude_hook_tool_stats.py`

A `UserPromptSubmit` message starting with `/tool-stats`, `статистика инструментов` or the
word `stats` (case-insensitive) is consumed: the hook prints the report and returns
`{'decision': 'block', 'reason': report}`, which the plumbing turns into stderr text with
code `2`. The rest of the message may carry a day count (1–365, default 7, the last number
wins) and a format (`html` or `pdf`, the first match wins). The report is collected by
`tool_stats_collect`; a requested format renders through the `clacoto.stats_renderer`
extension via `tool_stats_render_legacy_html` and is saved by `tool_stats_reports_dir`:
`TOOL_STATS_REPORTS_DIR` from the environment or the project's `.env.local`/`.env`; without
it, an existing legacy `project_ai/report/` when `.clacoto/report/` is absent, else
`.clacoto/report/` in a project that has `.clacoto`, else
`~/.cache/clacoto/report/<project>`. The path is appended as `Report saved: <path>`. Without
a renderer, the text report is followed by `TOOL_STATS_RENDERER_HINT`. An exception is left
to the hook plumbing: the CLI prints `hook failed, call allowed: <error>` and exits `0`; the
dispatcher records the skipped check. The hook card says `show`, while the dispatcher
registers it as a `gate` with no valve. The report text is a widget
(`claude_hook_tool_stats_widget`) drawn plain by `widget_plain`.

### 3.6 `claude_hook_recipe_show.py`

The `PostToolUse` hook on `Bash` reads the search journal through `tool_find_journal_load`:
unified `find.show` events are merged with `~/.cache/claude_recipe_show/recipes.jsonl` (or the
path in `TOOL_FIND_JOURNAL_FILE`) unless `CLACOTO_JOURNAL_READ=0`; it also keeps a per-session
cursor `~/.cache/claude_recipe_show/cursor-<sanitized session>`, one hour back at most
(`RECIPE_SHOW_BACK_S`), so its work does not grow with the journal. It shows new
recipes only, up to `RECIPE_SHOW_MAX_RECIPES` (8), in blocks of up to
`MESSAGE_MAX_LINES` (15) lines. The human
message is a `systemMessage` (the agent reads the numbered choices instead, `claude_hook_recipe_show_agent`),
built as a widget (`claude_hook_recipe_show_widget`) and drawn
by the common `widget_terminal`, so the hint carries no escape sequences of its own. It is
`TOOL SEARCH step n/N [FOUND|NOT SURE|NOT FOUND] "<query>"` (a step marked `agent:` was not
searched: it is neither shown nor counted, and one search left has no `step n/N`)
with ten-brick bars and per-candidate percent; `[FOUND]` is green, `[NOT SURE]` yellow,
`[NOT FOUND]` red/orange. `CLAUDE_RECIPE_SHOW_COLOR=0` or a non-empty `NO_COLOR` removes
ANSI. When a search showed numbered choices, the agent gets the same choices as
`hookSpecificOutput.additionalContext`; paths, run commands and the instruction never
appear in the human text. No new recipe returns `{}`. The hook card says `show`; the
dispatcher also registers it as `show`.

## 4. Known problems

- Several hook cards declare `show` while the dispatcher registers `record` or `gate`; the
  dispatcher table decides the actual kind and skip rule.
- Most side hooks catch their own errors and return `{}`; an exception that escapes reaches
  the hook plumbing, which prints `hook failed, call allowed: <error>` and exits `0`, or the
  dispatcher, which records the skipped check. Neither breaks the turn.
- `tool_stats` consumes the prompt before the model sees it; the original prompt stays in
  the session history.
- The recipe cursor is per session, always under the default cache directory even when
  `TOOL_FIND_JOURNAL_FILE` moves the journal; deleting the cursor replays the recipes of the last hour.
- The shared valve rules for gate hooks are in [`claude_hook_policy.md`](claude_hook_policy.md).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          d687f4c8
claude_hook_outcome_draft 182e3a52
claude_hook_recipe_show 8e3587f7
claude_hook_retro_in 6d56748b
claude_hook_stats_refresh 61cf7841
claude_hook_tool_stats b5a2d850
claude_hook_tool_usage 44cedd9b
-->
