# Widget — what a hook shows, before how it looks

> A hook says WHAT to show as a widget of ready parts, without any colour. One common place
> decides HOW it looks. The two steps never mix: the parts carry meaning, the draw carries colour.

Search: widget two step view, hook widget parts, what to show before how it looks, widget terminal plain draw

## 1. Purpose and command

The hook widgets used to paint their own text: two painters kept their own escape sequences
and their own tone tables, and a new look meant re-writing the words. The base splits the
work into two steps, so a hook says what to show once, as parts, and one common draw decides
the colour. All twelve core hooks build their widget and decide their own state there.

The proof is one call of `widget_proof` over the twelve core hooks; the helper has its own
test with invented hooks for every failure rule:

```bash
python -m pytest -q src/clacoto/hook_/claude_hook/tests/claude_hook_widgets_test.py
python -m pytest -q src/clacoto/widget_/widget_proof_test.py
```

## 2. The two steps

**Step 1 — the widget.** A hook builds a `Widget` from ready parts (`widget.py`): a `Title`
with its step marker and label badge, a `Topic` quoted phrase, a `Bar` candidate row with
percent, name and note, `Span` fragments of a line, `Note`, `Command`, `Text`, `Gap` for a
blank line and `Break` for a line break. No part carries a colour: `tone` is a word of
meaning — `good`, `warn`, `bad`, `quiet`, `accent`. A widget without parts prints nothing,
whatever its state.

**Step 2 — the draw.** `widget_terminal(widget, color=None)` is the only file with escape
sequences and with the tone → colour table; it draws the same words the painters drew, in
the two looks they kept (reset-first segments for headers and candidate rows, base-blue
restores for fragment lines). `color=None` follows the rule the two painters followed:
`CLAUDE_RECIPE_SHOW_COLOR=0` or a non-empty `NO_COLOR` means no colours. `widget_plain`
draws the same words without colours, for the agent.

## 3. One example

A search hint with one candidate, as a widget and as its draw:

```python
from clacoto.widget_.widget import Bar, Title, Topic, Widget
from clacoto.widget_.widget_terminal import widget_terminal

widget = Widget(state='found', parts=[
    Title(text='TOOL SEARCH', label='FOUND', tone='good'),
    Topic(text='find tools'),
    Bar(percent=92.0, name='web_shot', note='Take a screenshot of a page.', tone='good',
        group='universal', group_colour='violet'),
])
print(widget_terminal(widget))  # the coloured search hint, byte for byte
```

The hook decides the verdict, the percent and the wording; the parts say what to show; the
widget's `state` records the approved speaking state or `silent`; the draw decides the colour.

`widget_proof(folder, widgets)` declares samples by file name: `<hook id>_<state>.json`
beside `<hook id>_<state>.ans`, and one `<hook id>_silent.json` with an empty `.ans`. It checks
that every speaking `.json` has `about`, the plain words for the example,
the widget state matches the file name, the drawn text matches `.ans` byte for byte, every
`.json` has its `.ans` and every `.ans` its `.json`, every file belongs to a hook of the map,
and every hook has at least one speaking sample and exactly one silent sample without parts.
`CLACOTO_HOOK_WIDGETS_BLESS=1` rewrites the speaking `.ans` files; the silent payload is a
hook decision, not a look. A speaking `.json` may also carry `prompt`: the constant text the
hook gives the agent, a list of lines whose run-time places stand as `<snake_case>` gaps;
`widget_proof_prompt_matches(prompt, text)` answers whether such a prompt skeletons a text —
literal words exact and in order, a gap any text of at least one character over any number of
lines, a mismatch naming its first line not found. The proof runs it against the agent text the
hook builds for that very sample — the `<function>_agent` of the widget's module when the agent reads other
words than the person, else its `<function>_format`, colour-free. A state that tells the agent nothing holds no `prompt`.
A sample without `prompt` never fails the proof (an add-on's older samples keep passing), and a
blessing run never writes or changes `prompt` — it stays the hand-approved word.

## 4. One look for the hook messages

Every core hook shows the person the same three-line message, at most three lines:

```
NAME [BADGE] "subject"
why, one line
→ command            (left out when there is no command)
```

`widget_message(name, badge, tone, subject, why, command='')` builds it from ready parts —
a `Title` + `Topic` header, a `Note` for the why, a base-blue `Span` for the command with
its arrow. The subject is cut to one terminal line, with an ellipsis, and never carries a
line break or an escape sequence from user data. The colours live in `widget_terminal.py`:
the NAME is bold 256-colour 208, the subject is bold white in quotes, the why is dim gray,
the command line with its arrow is base blue, and the `bad` badge is bold black on 211.
Under `NO_COLOR` / `CLAUDE_RECIPE_SHOW_COLOR=0` there are no colours at all.

`claude_hook_answer(event, widget, agent_text, details='')` builds the hook answer out
of the event, the three-line widget and the full text for the agent, by what Claude Code
2.1.354 shows to whom: a `PreToolUse` deny puts the full text in `permissionDecisionReason`
and the three lines in `systemMessage`; a `PostToolUse` puts the full text in
`additionalContext` (no `decision: block`) and the three lines in `systemMessage`; a `Stop`
puts the three lines, a blank line, then the dim details in `reason`, and the full text in
`additionalContext`. The agent text stays complete: every command, valve name and file is
carried word for word. A new hook must use the shared answer function — the
`.lekalo14/widget.yaml` pattern `hook_answer_shared` says so. The dispatcher
may switch a hook's message to the person off (`hooks.widgets_off`): a person-only
`systemMessage` goes out of the answer, the fields the agent needs stay, and a failure
message always shows. A block with a `reason` on `Stop`, `SubagentStop` or `PostToolUse`
keeps the person to one short line — the look header, or the first sentence of a plain
reason shortened on a word boundary to 100 characters — while the agent's full text, or
the full original reason when the answer brings none, moves colour-free first into `hookSpecificOutput.additionalContext`. A `UserPromptSubmit` block does
not deliver that context with the rejected prompt, so its answer stays as it is.

## 5. Hook events: outcomes and badges

`clacoto/hook_/hook_event_guide.py` describes every event of the catalogue below in own words —
when it runs, what the matcher filters, what it receives, what it can answer; `hook_event_guide(name)`
gives the four texts and `clacoto_hook_events()` hands them over as `guide`.

`clacoto/hook_/hook_event.py` holds the catalogue of all 35 Claude Code hook
events: each event's name, one short line of when it fires, and its outcome
ids in a fixed order. `hook_event_outcome(event, answer)` reads an answer —
flat or under `hookSpecificOutput`, with an exit code when the dispatcher
knows it — and gives the first outcome of the event's list that the answer
holds; nothing holds gives `no answer` (except `WorktreeCreate`, whose
missing path is `hook failed`). Equal spellings are one outcome: exit code 2
where it blocks and a top-level `decision: block` on `PreToolUse` or
`PreModelSwitch` count as `permissionDecision: deny`.

`hook_event_badge(event, outcome)` gives the badge in force: a word and a colour
name. The start word is the outcome itself: `DENY`, `BLOCK`, `DECLINE` and
`HOOK FAILED` pink, `ASK` violet, `ALLOW`, `ACCEPT` and `NO ANSWER` green, `DEFER`
and `CANCEL` gray, `RETRY` yellow. Two families share a word: `updatedInput`,
`updatedToolOutput`, `displayContent` and `worktreePath` show `CHANGED` blue,
`additionalContext` shows `TOLD AGENT` yellow. `BLOCK` is yellow on `PostToolUse`
and `PostToolUseFailure`, where it only tells the agent. Colours are a closed list —
pink, yellow, green, blue, violet, orange, gray — and letters are always black on them.
The setting `hooks.badges` overrides word and colour per event and outcome,
for example `{"Stop": {"decision: block": {"word": "HELD", "colour":
"orange"}}}`; a broken entry is ignored and the start badge shows.

The setting `hooks.titles` changes the NAME a message opens with, per hook:
`{"clacoto/recipe_show": "FIND A TOOL"}`, 1-24 capital letters, digits or spaces.
`hook_title.py` reads and checks it; at dispatch `widget_terminal_retitle` puts the name
on every line that opens with the old one. The samples stay as drawn, and
`clacoto_hook_widgets_looks` gives the page both names, `title` and `title_start`, and the colour, `title_colour`.
The setting `hooks.title_colours` paints that NAME, per hook: `{"clacoto/recipe_show": "blue"}`,
one of the badge colours; a hook without an entry keeps orange.
A `BROKEN` message keeps the real name of the hook.

A search names whose a found tool is, `web_shot [universal]`: `project`, `universal`, `plugin` or
`package`. The search writes the owner into its record (`origin`), so the hook looks nothing up;
a tool nobody owns has no group. The setting `hooks.group_colours` paints each group,
`{"project": "blue"}`, one of the badge colours; `hook_tool_group.py` reads and checks it.

`hooks.outcomes_off` lists objects `{"hook": "package/name", "event": "Stop",
"outcome": "decision: block"}`; a listed outcome prints nothing. The
whole-hook rule (`hooks.widgets_off`) stays above it.

A hook without a look of its own takes its common widget's badge from the
outcome, not from its kind. Two hooks keep badges of their own —
`recipe_show` (`FOUND`, `NOT SURE`, `NOT FOUND`) and `loop` (`CREATE`,
`IMPROVE`, `QUESTION`) — declared with `badges=` in the hook registry;
their word and colour change in `hooks.badges` under the badge id and each
switches off in `hooks.outcomes_off` the same way. `clacoto_hook_events()`
(frozen at API level 34) gives every event with its `when`, its outcomes
with the badge in force for each, the registered hooks answering it, the
outcomes seen in each hook's approved looks, and the own badges in a
separate `own` list.

`widget_terminal_rebadge(text, word, colour)` replaces the one badge
segment of a drawn message's first line with a new word on a new colour —
the dispatcher uses it so a word chosen on the `Claude hooks` tab reaches
hooks with their own look too. It works on coloured and on plain text; a
first line without a badge, or with more than one, comes back unchanged.
The approved `.ans` samples keep the hook's own drawing; the page and the
printed message show the badge in force.

## 6. Known problems

* Parts as few as the existing widgets really need; a part only one hook needs is a sign
  to think again and try the common ones first.
* Escape sequences live only in `widget_terminal.py`; `.lekalo14/widget.yaml` lists the
  files that still have them as exceptions, and the list only gets shorter as hooks migrate.
* The package is stdlib only and light at import: hooks import it on every event.
* A new hook migrates by building its widget, deciding its state there and adding its
  `<hook id>_<state>.json` / `.ans` speaking samples and `<hook id>_silent.json`; there is no
  core `hook_widgets.json` or separate states file, and the draw must not change.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c312ef95
hook_event    328253c0  unverified
hook_event_guide 9be34dd1  unverified
hook_title    99525091  unverified
hook_tool_group a9003b9c  unverified
widget        8989f9e1  unverified
widget_message 91868167  unverified
widget_plain  246fec95  unverified
widget_proof  e7165e34  unverified
widget_terminal c5a804d2  unverified
-->
