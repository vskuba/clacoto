# Project alphabet — Cyrillic only in comments, no foreign letters

> Where foreign letters settled in: Cyrillic — only in comments and docstrings,
> ideographs — nowhere. One pass over the tree instead of a manual scan for each
> "added a file — check the language".

Search: check project alphabet, cyrillic only in comments, foreign characters in a file, cjk in code

## 1. Purpose

Check a project tree for Cyrillic only in comments and no foreign letters.

## 2. Commands

```bash
python3 -m clacoto_tools.text_.text_charset [root]            # finds; exit 1 — there are finds
python3 -m clacoto_tools.text_.text_charset --no-strings      # a project with Russian text as a product
```

## 3. How it works

### 3.1 What it judges and how it differs from the neighbors

| Tool | What it sees | What it does not see |
|---|---|---|
| `src/clacoto/code_/code_cyrillic.py` | Cyrillic in **names** | strings and html |
| `src/clacoto/tool_/tool_typo.py --kind cjk` | ideographs in **prose** (docstrings, comments, md) | strings outside prose, html entirely |
| `clacoto_tools/text_/text_charset.py` | **the alphabet by file role**: py-strings outside docstrings, html entirely, sql syntax, ideographs anywhere | spelling, style, the texts themselves |

The rules by roles:

- `.py`: strings outside docstrings — pure Latin; comments and docstrings —
  Cyrillic is the norm, an ideograph is a find.
- `.html` — the whole file is judged clean, down to an inline comment in `<style>`.
- `.sql`: syntax (after `sql_split_masked`) — Latin; `COMMENT '...'` and
  comments — Russian is allowed; an ideograph — a find everywhere.
- `.md`, `.js`, `.css`, `.json`, `.yml` — ideographs (a trace of an insert).

### 3.2 The measure is a foreign alphabet, not "any byte above 0x7F"

An em dash, guillemets, `°`, `×` are typography: a filter for any sign above
ASCII would chase them all out of every English text. What is judged is the Cyrillic block
`U+0400–U+04FF` (the whole of it, with `ё`) and kana/hangul/hanja with CJK punctuation and fullwidth ASCII.

### 3.3 CLI

```bash
python3 -m clacoto_tools.text_.text_charset [root]            # finds; exit 1 — there are finds
python3 -m clacoto_tools.text_.text_charset --no-strings      # a project with Russian text as a product
python3 -m clacoto_tools.text_.text_charset --json            # for parsing
```

## 4. Known problems

1. **A string that is a class of letters is not a violation** — a regex assembled entirely
   from ranges is an alphabet's definition, not a text; strings consisting entirely
   of foreign letters and hyphens are taken off the judgment.
2. **`docs/*.md` describing ideographs do not violate them** — code in backquotes
   and md fenced blocks are cut out before the search, as in `tool_typo`.
3. **Cyrillic in strings is not always judged** — in panel projects it is a
   violation, in a bot with Russian text it is the norm; the `--no-strings` flag.
4. **An unparsable `.py` is silence**, not a find: a tree cannot be built, and there is nothing
   to shout about; the file is not imported anyway.
5. **Submodules and minified vendor are not judged**: branch names are taken from
   the root's `.gitmodules`, `.min.js`/`.min.css` are cut by name — someone else's code
   is fixed at its own place, and in a glued file you cannot sort it out by eye.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          795e6511
text_charset  17c3a052
-->
