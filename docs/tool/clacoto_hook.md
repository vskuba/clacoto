# clacoto_hook — one process per event, one merged answer for all checks

> The dispatcher behind the layer's Claude Code hooks: one event target and one parsed stdin
> object run the checks registered for that event, merge their answers into one JSON, and
> always exit `0`. The checks are data tables; the matcher lives only in the table.

Search: hook event dispatcher, merged hook JSON answer, hook check table, hook timing journal, approved hook terminal sample

## 1. What it is for

Take this when you **debug why a hook did not fire or printed something**, or when an
**extension ships its own hook tables** and calls `clacoto_hook_main` with them. The pattern
and the check kinds are in [../rule/pattern_hook.md](../rule/pattern_hook.md). The approved
terminal looks of the hooks and the bounded record of what they really printed are the
`clacoto_hook_widgets` half of this page.

## 2. Commands

| Task | Command |
|---|---|
| run one event | `echo '<event json>' \| PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_hook UserPromptSubmit` |
| run a tool event with a matcher | `echo '<event json>' \| PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_hook 'PostToolUse:Write\|Edit\|MultiEdit'` |
| run a whole event, all add-ons included | `echo '<event json>' \| PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_hook every:PreToolUse` |
| the same with add-ons of your choice | `CLACOTO_HOOK_PLUGINS=/path/one:/path/two …` |
| show the registered targets | `python -m clacoto.clacoto.clacoto_hook -h` |
| per-check milliseconds on stderr | `CLACOTO_HOOK_TIMING=1 …` (off: `=0`) |
| the approved widgets catalog | `clacoto_hook_widgets_catalog()` |
| the newest printed text of every registered hook | `clacoto_hook_widgets_shown()` |

`clacoto_hook_main(argv=None, checks=None, events=None, target_env='', timeouts=None)` is the
public entry an extension calls with its own tables; `clacoto_hook_run(event, matcher, data,
…)` is the in-process loop. A target is `Event` or `Event:matcher`; without an argument the
payload's `hook_event_name` and `tool_name` pick the row. `CLACOTO_HOOK_CHECKS` holds each
check's file, module, entry, tools, kind and budget; `CLACOTO_HOOK_EVENTS` holds the wiring.

```bash
echo '{}' | PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_hook UserPromptSubmit
```

## 3. How it works

A check is a `gate` (may deny), a `record` (side effect only, never skipped) or a `show`
(speaks after the records and gates). Records and gates run in table order, shows last; the
first deny wins and later gates are ignored, while records after it still run. A check's own
stumble is one stderr line and the event goes on. One merged JSON goes to stdout:
`additionalContext` and `systemMessage` pieces are joined with newlines, the first deny/block
reason is kept, and event-specific fields sit inside `hookSpecificOutput`; the flat form is
never emitted. The exit code is always `0`. With `CLACOTO_HOOK_TIMING=1` one stderr line lists
the timings; `hook.timing` events are written to the journal by default (except a dropped
record, which always leaves one). `every:<Event>` is what `hooks/hooks.json` starts: `clacoto_hook_event` runs all rows the call
fits, then the tables of every switched-on add-on with a `hooks/registry.json`, each under its
own time limit, and joins the answers; all stop reasons are shown together. The core's own
approved looks are declared by file name beside its widgets: `<hook id>_<state>.json` with
the exact `<hook id>_<state>.ans`, and one `<hook id>_silent.json` with an empty `.ans`;
`widget_proof(folder, widgets)` proves those samples. An add-on still declares its looks in
`hooks/**/hook_widgets.json`; the widgets reader discovers that declaration, renders the
fixed input with the current renderer and compares it with the golden output: `match`,
`differs`, `never shown yet` or `no approved sample`. `CLACOTO_HOOK_WIDGETS_BLESS=1`
regenerates a speaking golden after an approved change; the real output record lives under
`~/.cache/clacoto/hook_widgets/` and is skipped for probes/tests.

## 4. Known problems

1. **A hook looks silent although it ran** — unknown target, unparsable stdin, a non-object
   payload or no matching row all exit `0` in silence, by design. Check the target spelling
   against `-h` and validate the JSON.
2. **The matcher in `settings.json` and the table disagree** — the matcher lives only in
   `CLACOTO_HOOK_EVENTS`; `hooks.json` and project settings are generated from it. Change the
   table, regenerate, do not hand-edit the wiring.
3. **A gate did not deny** — a check that crashed writes one stderr line and lets the event
   continue; a released valve (`claude_hook_gate_off`) is checked before the import. Look for
   the line and the valve, not for a silent pass.
4. **A record answer was dropped** — records are cut at `CLACOTO_HOOK_RECORD_CAP_MS`; the loss
   is journaled even with timing off. Gates keep waiting.
5. **The merged output loses context** — only one form is emitted; a hand-written flat
   `additionalContext` next to `hookSpecificOutput` is not the dispatcher's shape. Let the
   checks answer through their contract.
6. **A widget shows "no approved sample"** — an add-on has no `hook_widgets.json`, or its
   hook tables could not be read without importing; add the declaration and a golden sample.
   A core sample that breaks is a `widget_proof` problem naming the hook and state. A
   `differs` result names the differing lines; approve and bless, or fix the renderer.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          683dbd12
clacoto_hook  f0395ada
clacoto_hook_event 6af93b9e  unverified
clacoto_hook_widgets 683f5ab6
-->
