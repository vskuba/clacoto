# JSON out to a human — Cyrillic as letters, dates by path

> `json_out` is `json.dumps` with `ensure_ascii=False`, `indent` and `default=str`: a CLI prints
> readable JSON with Cyrillic intact instead of `\uXXXX` escapes.

Search: json out to a human, cyrillic strings not escapes, print an object as readable json, CLI JSON output single document

## 1. Purpose

Every module CLI ends the same way: dump an object to stdout. Repeating `json.dumps` with the same
arguments drifted between files and sometimes forgot `ensure_ascii`. `json_out` is the one
function for that output.

## 2. How to run

```python
from clacoto_tools.json_.json_out import json_out

print(json_out({'name': 'Привіт', 'path': Path('a.txt')}))
print(json_out([1, 2], indent=0))      # one line
```

There is no CLI; call it at the end of a module's `__main__`.

## 3. How it works

`json_out(obj, indent=1)` returns `json.dumps(obj, ensure_ascii=False, indent=indent or None,
default=str)`. Cyrillic stays as letters, `Path`, `datetime` and other objects go through `str()`
rather than raising, and `indent=0` produces a single line. The function returns the string; it
does not print.

## 4. Known problems

1. **`indent=0` means one line**, not zero-space indentation; the argument is mapped to `None`.
2. **Objects are stringified, not serialized structurally**; a consumer expecting a nested dict
   gets a string for `Path` and `datetime`.
3. **It does not add a trailing newline**; `print(json_out(...))` does.
