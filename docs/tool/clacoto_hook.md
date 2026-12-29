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
| the newest printed text of every registered hook | `clacoto_hook_widgets_shown()` |
| the approved looks of every registered hook | `clacoto_hook_widgets_looks()` |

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
the exact `<hook id>_<state>.ans`, and one `<hook id>_silent.json` with an empty `.ans`; the key
`about` of a speaking `.json` names the example in plain words, as the dashboard shows it;
`widget_proof(folder, widgets)` proves those samples. An add-on declares its looks the same
way, by file name in the package that owns the hook, and proves them with `widget_proof` in
its own tests; there is no `hook_widgets.json` declaration and no runtime comparison of
declared samples against installed renderers. `CLACOTO_HOOK_WIDGETS_BLESS=1` regenerates a
speaking `.ans` after an approved change; the real output record lives under
`~/.cache/clacoto/hook_widgets/` and is skipped for probes/tests.

A hook without its own approved look gets the one common widget, filled from its
record: `hook_widget_common` in `clacoto/hook_/hook_widget.py` draws the hook's name
in capitals with the badge of its role (`gate` — `STOPPED`, `show` — `TOLD AGENT`,
`record` — `NO ANSWER`), what the hook does, and one line of what happened now. The
dispatcher adds it just before the message is recorded, only when the widget is on,
the check answered without a `systemMessage`, and there is a line of what happened:
a show's first agent sentence, a gate's first reason sentence, or a line a record
hook staged with `clacoto_hook_widget_stage` when it really wrote something. Only
`systemMessage` is set; the agent fields stay byte for byte. The switch is one rule,
`clacoto_hook_widget_on`: the setting `hooks.widgets_off` wins, then `hooks.widgets_on`,
then the record's `widget_on` (default off, empty lists by default). A person-only `systemMessage` goes out
of such an answer; `decision`, `permissionDecisionReason`, `additionalContext` and
`updatedInput` stay. A `decision: block` with a `reason` on `Stop`, `SubagentStop` or
`PostToolUse` turns quiet: the agent's own full text (`additionalContext` of the common answer), or the
full original reason when the answer brings none, goes without colour codes into
`hookSpecificOutput.additionalContext` of that event. On `Stop` and `SubagentStop` this context alone
continues the turn, so `decision` and `reason` go away: Claude Code prints the context as one gray message
("Stop hook says: …"), which no answer can hide, and would print a second, yellow one for the reason. That is
why the text of a `Stop` hook for the agent must be short. On `PostToolUse` the `reason` stays as one short
line — the look's first line, or the first sentence of a plain reason cut at a word to 100. A
`UserPromptSubmit` block does not deliver the context, so its answer stays as it is. A failure message always
stays, and a hidden message is not recorded as printed.
The hook still works for the agent. `clacoto_hook_widgets_shown()` returns the newest
printed text of every registered hook and `clacoto_hook_widgets_looks()` the approved
looks from the package's own `widgets` folders (longest registered name first,
`silent`, `failure` and empty looks left out); both rows carry `on`, whether the widget
is on, the looks rows also carry `off_text` (what the person sees when the hook is off:
`''` for a hidden message, the short line for a shortened block, the look itself where
the answer stays). Three neutral samples of the common widget, one per role, close the
list; their `package` is empty and they are no hook. The statistics model carries both as the hooks section's
`hook_widgets` and `hook_looks` items.

The agent's side has its own row. The dispatcher records `clacoto_hook_widgets_agent_fields` —
`permissionDecisionReason` of a deny, `reason` of a block and `additionalContext`, plain and colour-free, nothing for a refused prompt —
beside the person's text, even when the person sees nothing; the store keeps the last three entries with
`texts` and the last three with `agent`, so a run of agent-only entries never pushes a printed one out.
`clacoto_hook_widgets_agent_texts()` returns, per registered hook, the newest recorded entry per variant
(`at` > 0) and then the examples drawn by the hook's own `<function>_agent`, else `<function>_format`, from its samples (`at` == 0);
the statistics model carries it as the hooks section's `hook_agent_texts` item. Each row also carries
`prompt` — the constant text of this state from the sample's `prompt` key (the hook's own words, the
run-time places written as `<snake_case>` gaps, lines joined with `\n`); the example row and the real
rows of a state carry the same prompt, a run which named no state joins the sample whose prompt its text
follows, and a hook without a sample of its own gets `''`. The page shows
the prompt beside the last text really sent, and no longer shows the made-up examples.

## 4. Known problems

1. **A hook looks silent although it ran** — unknown target, unparsable stdin, a non-object
   payload or no matching row all exit `0` in silence, by design. Check the target spelling
   against `-h` and validate the JSON.
2. **The matcher in `settings.json` and the table disagree** — the matcher lives only in
   `CLACOTO_HOOK_EVENTS`; `hooks.json` and project settings are generated from it. Change the
   table, regenerate, do not hand-edit the wiring.
3. **A gate did not deny** — a check that crashed writes one stderr line and lets the event
   continue; a released valve (`claude_hook_policy_off`) is checked before the import. Look for
   the line and the valve, not for a silent pass.
4. **A record answer was dropped** — records are cut at `CLACOTO_HOOK_RECORD_CAP_MS`; the loss
   is journaled even with timing off. Gates keep waiting.
5. **The merged output loses context** — only one form is emitted; a hand-written flat
   `additionalContext` next to `hookSpecificOutput` is not the dispatcher's shape. Let the
   checks answer through their contract.
6. **A sample breaks in `widget_proof`** — the problem names the hook and the state: the
   `<hook id>_<state>.json` does not draw to its `.ans`, or a speaking or silent sample is
   missing. Approve the new look and bless it, or fix the widget.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c03f251b
clacoto_hook  af02dca7
clacoto_hook_event 6af93b9e  unverified
clacoto_hook_widgets f2ca73b0
hook_widget   d051b473  unverified
-->
