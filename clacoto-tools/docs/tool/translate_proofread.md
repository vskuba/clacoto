# Translation proofreading — spelling, false friends, meaning

> A translation is checked in four passes: grammar, false friends, model review and a merge of
> their fixes.

Search: proofread a translation, fix rusisms in ukrainian, merge translation fix lists, semantic review of a translation, false friends dictionary scan

<!-- pattern_lint: allow cyrillic — the cited Ukrainian letters are spelling data -->

## 1. Purpose

A site's translation from Russian into Ukrainian goes through four modules: three find different
classes of errors, one merges their fixes. Each pass catches what the previous one misses; no
single tool copes alone.

## 2. Commands

```bash
cd clacoto; export PYTHONPATH=.
python3 -m clacoto_tools.text_.text_grammar check site/index.html --json lt.json
python3 -m clacoto_tools.translate_.translate_falsefriend scan site/index.html --fixes ff.json
set -a; . .clacoto/.env; set +a
.venv/bin/python3 -m clacoto_tools.translate_.translate_review site/index.html --out rv.json
python3 -m clacoto_tools.translate_.translate_fixes merge ff.json rv.json agent*.json --file site/index.html --out ok.json
python3 -m clacoto_tools.text_.text_grammar apply site/index.html --fixes ok.json
```

## 3. How it works

| Step | Module | What it catches | What it does not catch |
|-----|--------|-----------|---------------|
| 1 | `clacoto_tools/text_/text_grammar.py check` | words not from the dictionary, agreement, u/v alternation, і/й | a word that exists in Ukrainian but means something else |
| 2 | `clacoto_tools/translate_/translate_falsefriend.py scan` | false friends and calques by a dictionary | something new not in the dictionary |
| 3 | `clacoto_tools/translate_/translate_review.py` | meaning: nonsense, botched gender, inverted phrase, under a guard | nothing reliably; these are candidates, the list is read |
| 4 | `clacoto_tools/translate_/translate_fixes.py merge` | merges the edits of all hands | — |
| 5 | `clacoto_tools/text_/text_grammar.py apply` | applies only to visible text | — |

The machine translation these passes then check comes from `translate_engine`: its
`translate_text` sends text up to 4500 characters to Google, splits longer text along lines
and sends it through `translate_batch`, and the library behind it is imported lazily, so a
module that never translates does not pay for it.

## 4. Known problems

- **A straight apostrophe in a JS literal** closes the string and drops the whole map script.
  `apply` escapes the replacement in place; `merge` turns a `'` between Cyrillic letters into `’`.
- **A short edit before a long one** gives many misses; `merge` sorts from a long `from` to a
  short one.
- **LanguageTool suggests the nearest by letters**, not by meaning; a human picks the hint.
- **After LanguageTool reports clean, false friends remain.** A human proofread is mandatory; a
  new type of error is entered as a rule into `translate_falsefriend_ru_uk.json`.
- **Quotes of sources are Russian deliberately.** Neither the dictionary nor a model tells a
  quote from the author's text.
- **A check after apply is mandatory:** compare the markup skeleton byte for byte with the
  original and parse JS with `node -e "new Function(…)"`.
- **To a sub-agent send a piece of about 600 lines**, not 1500.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          33c02a6b
translate_engine 70bb4547
translate_falsefriend de1dbc5d
translate_fixes 58aecf55
translate_review 01161c90
-->
