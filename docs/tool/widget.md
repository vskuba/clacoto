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
    Bar(percent=92.0, name='web_shot', note='Take a screenshot of a page.', tone='good'),
])
print(widget_terminal(widget))  # the coloured search hint, byte for byte
```

The hook decides the verdict, the percent and the wording; the parts say what to show; the
widget's `state` records the approved speaking state or `silent`; the draw decides the colour.

`widget_proof(folder, widgets)` declares samples by file name: `<hook id>_<state>.json`
beside `<hook id>_<state>.ans`, and one `<hook id>_silent.json` with an empty `.ans`. It checks
the widget state matches the file name, the drawn text matches `.ans` byte for byte, every
`.json` has its `.ans` and every `.ans` its `.json`, every file belongs to a hook of the map,
and every hook has at least one speaking sample and exactly one silent sample without parts.
`CLACOTO_HOOK_WIDGETS_BLESS=1` rewrites the speaking `.ans` files; the silent payload is a
hook decision, not a look.

## 4. Known problems

* Parts as few as the existing widgets really need; a part only one hook needs is a sign
  to think again and try the common ones first.
* Escape sequences live only in `widget_terminal.py`; `.lekalo14/widget.yaml` lists the
  files that still have them as exceptions, and the list only gets shorter as hooks migrate.
* The package is stdlib only and light at import: hooks import it on every event.
* A new hook migrates by building its widget, deciding its state there and adding its
  `<hook id>_<state>.json` / `.ans` speaking samples and `<hook id>_silent.json`; there is no
  core `hook_widgets.json` or separate states file, and the draw must not change.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4efab6bf
widget        edebaf2e  unverified
widget_plain  246fec95  unverified
widget_proof  8ef4143a  unverified
widget_terminal 5934abfd  unverified
-->
