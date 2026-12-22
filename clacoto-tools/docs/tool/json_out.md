# JSON at the edges of a module — in from the model chatter, out to a human

> `json_from_string` cuts a usable object out of a chatty model answer, `json_out` is
> `json.dumps` with `ensure_ascii=False`, `indent` and `default=str`: the two halves of
> JSON at the boundary of a CLI — one parses, the other prints.

Search: json out to a human, cyrillic strings not escapes, print an object as readable json, extract json from an llm answer, parse a model response with chatter

## 1. Purpose

Every module CLI talks JSON at both ends. On the way in, the model answers «Done,
blah-blah. {…}» wrapped in ```json, and `json_.py` with its one function
`json_from_string` still finds the object there. On the way out, repeating
`json.dumps` with the same arguments drifted between files and sometimes forgot
`ensure_ascii`; `json_out` is the one function for that output.

## 2. How to run

```python
from clacoto_tools.json_.json_ import json_from_string
from clacoto_tools.json_.json_out import json_out

answer = json_from_string(model_text)          # {'plan': ...} or {} — see § 4
print(json_out({'name': 'München', 'path': Path('a.txt')}))
print(json_out([1, 2], indent=0))      # one line
```

There is no CLI; call them at the edges of a module's `__main__`.

## 3. How it works

`json_from_string` cuts everything before the first `{` — the fence goes away with it —
and parses; when a parse fails with «Extra data», the tail is trimmed at the matching
closing `}` by a brace counter that skips strings and escapes. A `dict` handed in instead of text is
returned untouched, and parsing is lenient about control characters, so a raw newline inside a
string value is data, not a broken answer. `json_out(obj,
indent=1)` returns `json.dumps(obj, ensure_ascii=False, indent=indent or None,
default=str)`. Non-ASCII stays as letters, `Path`, `datetime` and other objects go through `str()`
rather than raising, and `indent=0` produces a single line. The function returns the string; it
does not print.

## 4. Known problems

1. **A failed parse is a silent `{}`** unless `raise_on_error` is set — a whole top-level
   array or primitive parses to the same empty dict, so ask for the flag when an empty
   answer would hide a bug. The flag does not cover every quiet exit: a blank text answers `{}`
   either way, a `list` passed in place of text raises `ValueError`, and a JSON array string raises
   `TypeError`.
2. **`indent=0` means one line**, not zero-space indentation; the argument is mapped to `None`.
3. **Objects are stringified, not serialized structurally**; a consumer expecting a nested dict
   gets a string for `Path` and `datetime`.
4. **It does not add a trailing newline**; `print(json_out(...))` does.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b791954f
json          213c5bc9
json_out      fabc03ea
-->
