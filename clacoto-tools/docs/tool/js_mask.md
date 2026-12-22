# JS mask — suite text without strings, comments and regexes, positions intact

> Searching anything in JS text with a naive `grep` is not allowed: the same `.skip` occurs in
> a test title, in a comment after a call turned off a year ago, and in a regex literal.
> This module gives a copy of the text where all the noise is turned into spaces — and the same
> copy with the length preserved, so the position of a find in it is the position in the source.

## 1. Why a separate module

`js_test_skip` (`tool/js_test_skip.md`) knows what `it.skip` is but does not know JS lexics;
 lexics is this file's responsibility. GRASP: the one whose rules are text knows how to parse text,
 not the one whose thing is a list of markers.

Why one cannot take a ready one: `tests_guard_text` strikes comments out blindly — for
it a `//` inside `'https://…'` is the start of a comment, and together with the "comment" the rest
of the line disappears. `sql_split_masked` covers quotes, but it is SQL: neither template strings, nor
`/* */`, nor regex literals.

## 2. API

| Function | Returns |
|---------|-----------|
| `js_mask_text(text)` | `(text of the same length, [{'at': position, 'text': content}] — comments in order)` |

Constants: `JS_MASK_QUOTES` (literal quotes), `JS_MASK_BEFORE_REGEX` (after which
characters a `/` is the start of a regex, not a division).

## 3. What is extinguished and what stays

| Noise | What is done with it |
|-----|-----------|
| `'…'`, `"…"`, `` `…` `` | content into spaces, quotes in place; newlines inside a template preserved |
| `// …`, `/* … */` | extinguished, the content goes into the comments list |
| `/re/`, class `[...]` | extinguished within the line's bounds |
| code, brackets, names | untouched — it is by them that one counts |

⚠ A slash is recognized by the last significant character on the left: after a value it is a division,
after an operator or at the start — a literal. A mistake here is safe: an extra "regex" is simply
extinguished, and in a division `total / 2` there are no markers.

⚠ `…${expression}…` inside a template string is not parsed: the whole literal is extinguished, and the code
inside `${}` is not visible. For searching by code this is right (there is no code in a template), for searching by
an expression — not.