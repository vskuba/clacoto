# Repository prose — docstrings, comments, markdown and page text as addressed rows

> The splitter behind the typo checker and the Russian dictionary check: one implementation that
> cuts backticked code, fenced blocks and URLs out of the text and keeps real line addresses.

Search: repository prose rows, docstring and comment extraction, prose for proofreading, file line text triples

## 1. Purpose

`text_prose_rows` returns `(file, line, text)` triples for a checker; `text_prose_lines` returns the
whole prose as one `file:line\ttext` stream for a human or a model. The rules of what counts as
prose live here once, so two checkers do not drift apart.

## 2. How to run

```python
from clacoto_tools.text_.text_prose import text_prose_rows, text_prose_lines

rows = text_prose_rows('clacoto-tools')
stream = text_prose_lines('clacoto-tools')
```

There is no CLI; the functions are imported by `tool_.tool_typo` and
`dictionary_.dictionary_spell_check_ru`.

## 3. How it works

Prose is: docstrings and `#` comments of `*.py`; `/* */` blocks and `//` lines of the JS family
(with a quote guard); text of `*.md`; and visible text of `*.html`, where scripts and styles are
cut out first and newlines are kept so line numbers stay real. In Python a hash inside a string is
not a comment (comments are taken from Python's own tokenizer). Backticked code, fenced blocks
and URLs are removed from the text, because they keep their own spelling. A docstring's text may
span several lines under the definition line of its owner (module, class or function), as AST gives
it. Without `root` the layer this file lives in is used.

## 4. Known problems

1. **The volume is hundreds of kilobytes.** `text_prose_lines` will not fit a prompt whole; split
   it or narrow `root`.
2. **Line numbers point at the source**, but a multi-line docstring is reported under its owner's
   definition line (module, class or function).
3. **HTML line numbers stay real** because cut scripts leave blank lines, not a collapsed block.
4. **A URL is not prose** and is removed before checking, so a typo in an address is not reported.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0e095f33
text_prose    e3b786c0
-->
