# text_humanize — a report's AI text in living language, with a local model

> Humanize ai text / rewrite a neural network's text clearly: reports written
> by AI are full of officialese and padding; here a local model rewrites them in the same
> language, while numbers, code, links, and markup are reconciled against the original.

Search: rewrite ai text into plain language, humanize a report, remove officialese from text, before and after humanized report

## 1. Purpose

Rewrite a report's AI text in living language with a local model while keeping numbers, code, links and markup.

## 2. Commands

```bash
python3 -m clacoto_tools.text_.text_humanize report.md [--tone friendly --keep Name]
python3 -m clacoto_tools.text_.text_humanize_diff source.html rewritten.html --out diff.html
```

## 3. How it works

### 3.1 What this is and what it is not

There is no separate database or downloadable model "for humanizing": commercial
humanizers are a language model with a prompt. Ours already stands (the local model wrapper picked by
`ai_local_bin()`: `LLM_LOCAL_BIN`/config first, then the newest matching executable in
`~/.claude/bin`); the quality is determined by the **system prompt and the reconciliation after
the edit**. This is a style fix **in the same language**; translation is the job of
`html_translate`, a tool that graduated into an extension plugin (`docs/rule/ecosystem.md`).

`text_humanize(text, tone='plain')` → `{'text','fmt','chunks','retried'}` (html adds `changed`
and `kept`); `text_humanize_file(src, out)` — a file nearby `<name>.human<ext>`; for `.html` and
`.htm` the extension forces `fmt='html'` (an explicit `fmt` is ignored, not passed twice); the CLI —
`python3 -m clacoto_tools.text_.text_humanize report.md [--tone friendly --keep Name]`.

### 3.2 The guard

- text/md: code blocks, `inline` code, and URLs hide into `§N§` stubs and return
  into place; the stubs, numbers, PASS/FAIL, the count of headings and items are reconciled.
- html: **only the text** of paragraphs, items, and cells leaves to the model (as a numbered
  list `@@N@@`), the page's markup is untouched. An element did not pass the reconciliation of tags, links, `<code>`, numbers,
  PASS/FAIL — one retry, then it stays as it was (in the `kept` count), the page does not fall.
- text/md: no match — one retry, then a `RuntimeError`.

### 3.3 Protection against losing meaning

A count of tags and numbers does not see a dropped thought, so for each element there are two more checks
(the first only when the source element is at least 80 characters after tags): the edit's length
(shorter than 60% or longer than 160% of the original — a suspicion) and **a turn of phrase without
a single common word** (a phrase of 2+ significant words, none of whose roots survived into the edit).
Filler phrases-padding ("it is worth noting that", "in conclusion") are excluded from the check:
cutting them out is the very goal. Did not pass — a retry **with a remark on exactly what was
lost** leaves to the model; on a real report this is how "through their license and responsibility" came back.
Did not pass even the second time — in html mode the element stays as it was; in text/md mode the
chunk raises `RuntimeError`.
⚠ The heuristic gives false flags on synonyms ("they extend the payment" → "they charge money"): the price is
an element staying the original, not a lost meaning. A checking model voting "OK/LOST" does not do:
it called a real loss OK.

### 3.4 Parallelism

`workers=4` by default (`--workers N`): the batches are independent, the order and reconciliation are the same.
A measurement on the local model: 4 queries — 3.9 s against 10.0 s in turn (×2.6); a report of 193 blocks —
3 min 7 s against 7 min 12 s. ⚠ This works only if the server holds several queries
at once; otherwise they will stand in a queue — check by a measurement, not by faith.

### 3.5 Language packs

The language is told by the script of the text (`TEXT_HUMANIZE_SCRIPTS`: Cyrillic — Russian, unless
the letters і, ї, є, ґ give Ukrainian; Latin — English), and every language has a pack of its own
(`TEXT_HUMANIZE_PACKS`): the filler idioms that may be cut without loss of meaning and the wording
of the retry request. A filler list is filled from the real texts of that language, never invented:
the Ukrainian pack has none yet, so every Ukrainian clause is checked for a lost idea. A language
outside the table gets the default pack — fewer exemptions, nothing breaks. Adding a language is one
entry in the pack table plus one row in the script list; an explicit `lang='uk'` wins over the guess.

### 3.6 The "was / became" page

`python3 -m clacoto_tools.text_.text_humanize_diff source.html rewritten.html --out diff.html` — two
columns, word-by-word highlighting, only the changed blocks by sections. Elements are matched
by number, therefore the markup of both files must match (this is how `text_humanize` gives it).
⚠ The page is needed because a count of numbers and tags **does not catch losing a phrase's semantic part**:
on the "Niches for AI Agents" report the model dropped "through their license and their responsibility".
Before handing to people, the edit is looked over by eye.

## 4. Known problems

- ⚠ Temperature 0.5, not 0.2: at a low one the model rewrites officialese with the same words.
- ⚠ It fixes style, not facts: an error in the source will remain; a human reads the conclusions themselves.
- ⚠ A URL at the end of a phrase: a period and a comma do not enter the link (otherwise "acme..").
- ⚠ The check is only what a count can see; semantic drift and dropped parts of a phrase are caught by an eye (§3.6), not by code.
- ⚠ Blocks shorter than 40 characters are not rewritten in html; text straight in an `<li>` next to a nested list is not rewritten either.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b9c47f9f
text_humanize bd442db3
text_humanize_diff accc6388
-->
