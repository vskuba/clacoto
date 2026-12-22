# Bounded text — one line with an ellipsis, or whole lines up to a limit

> `text_short` folds whitespace first and keeps the result within the limit, counting the mark;
> `text_trim_lines` drops whole lines from the tail, never cuts a line mid-word.

Search: shorten text to one line, truncate with an ellipsis, trim text by whole lines, bounded label for a table row

## 1. Purpose

`text_short(text, limit, ellipsis='…')` turns text into one bounded line for a table row, status or
label. `text_trim_lines(text, limit)` keeps whole lines from the start and drops the tail, for text
sent to a language model where a cut mid-word invites the model to invent the rest.

## 2. How to run

```python
from clacoto_tools.text_.text_short import text_short
from clacoto_tools.text_.text_trim_lines import text_trim_lines

text_short('a\nlong   value', 10)       # 'a long…'
text_trim_lines('first line\nsecond line', 12)   # 'first line'
```

There is no CLI; both are library helpers.

## 3. How it works

`text_short` folds all whitespace to single spaces before measuring, so a limit too small for the
multi-line source may be right for its one-line form. If the text fits, it is returned trimmed; if
not, the first `limit - len(ellipsis)` characters are kept, right-stripped, and the mark is
appended. A limit that leaves no room for a character gives an empty string, or the mark truncated
to the limit. `None` is empty text; a number is its `str`.

`text_trim_lines` walks lines from the start, charging each line plus the newline that glues it to
the previous one. The first line that does not fit stops the walk. If not even the first line fits,
the result is empty.

## 4. Known problems

1. **`text_short` folds before cutting**; a newline in the source never survives.
2. **The ellipsis counts against the limit**; a longer mark shortens the kept text, not the answer.
3. **`text_trim_lines` can return empty** when the first line is longer than the limit; pass a list
   of lines or trim only a block you can afford to lose.
4. **A line cut mid-word is never produced** by `text_trim_lines`; that is the point, not a
   limitation to work around.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          edb3c414
text_short    126da38e  unverified
text_trim_lines 2b00b3c7  unverified
-->
