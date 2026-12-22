# js_mask — JavaScript text without strings, comments and regexes

> Searching `.skip` in JavaScript with a plain grep matches a test title, a comment from last year and a regex literal. `js_mask` blanks all noise, keeps the text length and positions, and returns the comments separately.

Search: mask js strings and comments, search javascript code without text noise, keep source positions when masking js, extract comments from js

## 1. Purpose

`js_mask_text(text)` returns a copy of JavaScript with string literals, comments and regex literals replaced by spaces, preserving length and newlines, plus a list of comments (`{'at', 'text'}`) in order. The masked copy is for searches and bracket counts: a position in it is the same position in the source.

Use it before a regex over JavaScript for markers such as `.skip` or `it.only`. It knows the JS lexics; a generic comment stripper does not.

## 2. Commands

```python
from js_.js_mask import js_mask_text

source = open('spec.js', encoding='utf-8').read()
masked, comments = js_mask_text(source)
position = masked.find('.skip')      # a real code marker, not a title or a comment
print(source[position:position + 5])
```

`JS_MASK_QUOTES` lists the quote characters; `JS_MASK_BEFORE_REGEX` lists the characters after which a `/` starts a regex rather than a division. The function takes only text and reads no file.

## 3. How it works

The scanner walks the text once and blanks the interior of `'...'`, `"..."` and `` `...` `` (quotes stay in place, newlines in a template stay), comments `//` and `/* */`, and regex literals including a `[...]` class within the line. The comments are collected in order with their start position and content: `at` is the offset of the
opening slash, `text` is what follows with the delimiters and the edge whitespace cut away, so a
block comment keeps the newlines it had. Code, brackets and names are untouched, so a marker count over the masked text is a count of code.

A `/` is judged by the last significant character on the left: after a value it is a division, after an operator or at the start it begins a regex. The set `JS_MASK_BEFORE_REGEX` is what counts as an operator, so a slash right after a closing parenthesis is read as division — a regex written that way stays in the masked text. A wrong guess is safe for the search: an extra “regex” is blanked, and a division has no marker to hide. The whole template literal is blanked; an expression inside `${...}` is not parsed and is not visible as code.

## 4. Known problems

- **An expression inside `${...}` is hidden.** The whole template literal is blanked; if you search for an expression inside a template, this tool is not enough.
- **A regex/division guess can be wrong.** The result is safe for marker search, but a slash-dependent construct may be misread.
- **The comments list is content, not a parser.** A comment inside a string is not in the list; a comment with nested delimiters is returned as the scanner saw it.
- **Length is preserved, not the text.** Do not use the masked copy as source; slice the original at the same position.
- **A line comment ends at a newline.** A template literal with `//` inside is protected as a string, not a comment.
- **A quote that never closes swallows the rest of the line.** A `'` or `"` literal with no closing
  quote is dimmed up to the newline, and an unclosed backtick takes everything to the end of the file.
- **The module is a lexer, not a syntax checker.** A broken file is still masked; use `js_check` for parse errors.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          89afa73f
js_mask       f957f518
-->
