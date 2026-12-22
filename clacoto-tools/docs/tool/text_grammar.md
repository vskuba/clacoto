# Grammar and spelling check — LanguageTool findings, fixes only in visible text

> LanguageTool checks Ukrainian or another language; a fix from `apply` lands only in visible HTML
> text, attributes and JS literals, never in tags, URLs, class names or code.

Search: grammar spelling check with LanguageTool, rusisms in Ukrainian text, fix text without touching markup, proofread an html file from cli

## 1. Purpose

A Russian-to-Ukrainian translation leaves rusisms that the eye misses on a long page, and asking a
model to "fix the language" rewrites the meaning and the markup. `text_grammar` checks the text
with LanguageTool rules and applies a targeted replacement only where a reader sees it.

## 2. How to run

```bash
python3 -m clacoto_tools.text_.text_grammar server
python3 -m clacoto_tools.text_.text_grammar check site/*.html --json out.json
python3 -m clacoto_tools.text_.text_grammar check --text 'Кликни по ...' --lang uk
python3 -m clacoto_tools.text_.text_grammar apply site/index.html --fixes fixes.json --dry-run
```

```python
from clacoto_tools.text_.text_grammar import (
    text_grammar_check, text_grammar_file, text_grammar_apply)

findings = text_grammar_check('Кликни по ...', lang='uk')
findings = text_grammar_file('site/index.html', lang='uk')
counts = text_grammar_apply('site/index.html', [{'from': 'вопрос', 'to': 'питання'}])
```

## 3. How it works

- **What counts as text.** In `.html`: text nodes outside `style`, `code`, `pre`, `kbd`, `samp`, `textarea`;
  values of `title`, `alt`, `aria-label`, `placeholder`, `content` when they contain Cyrillic; and
  string literals inside `script` with Cyrillic. JS comments are skipped. Inline tags do not break a
  phrase; block tags do. Other files are checked paragraph by paragraph.
- **Check.** `text_grammar_check` splits the text on paragraph boundaries so offsets stay exact,
  asks LanguageTool and returns `offset`, `length`, `word`, `message`, `rule`, `category` and up
  to five `replacements`. `--disable` drops a rule id, `--json` writes every finding.
- **Apply.** `fixes` is a list of `{"from", "to", "word"}`; `word` defaults to true and respects
  Cyrillic word boundaries. Each replacement is escaped for its location: in a JS literal its
  backslash and quote (and `${` in a template), in an attribute `&`, `<` and the attribute quote, in
  HTML text `&`, `<` and `>`. A phrase torn by a tag is not found; split it into parts. Each fix
  prints its hit count, and zero hits exits with code 1.
- **Server.** `server` starts the `languagetool` docker container on port 8010
  (`LANGUAGETOOL_URL` overrides) if it is not answering. The public API works with `--url` but
  allows 20 requests per minute and 20 KB per request, and the text leaves the machine.

## 4. Known problems

1. **The module does not choose the right suggestion.** LanguageTool's first replacement for a
   rusism is often off; a human picks `to` from the report.
2. **Not every rusism is caught.** One that is itself a Ukrainian word with another meaning has no
   rule; re-reading after `apply` is mandatory.
3. **Zero hits exits nonzero** so a silent miss cannot slip through.
4. **A phrase split by an inline tag** needs separate fixes; one replacement will not find it.
5. **The public API sends the text off the machine** and rate-limits; use the local container.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          7ffda869
text_grammar  d89ddf4d
-->
