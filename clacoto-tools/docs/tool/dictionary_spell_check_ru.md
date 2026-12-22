# Dictionary Spell Check RU — typos in prose via the system dictionary

> `clacoto_tools/dictionary_/dictionary_spell_check_ru.py`: a Russian word the **dictionary does
> not know**, while its own suggestion is a **frequent word of our corpus one letter
> away**. Four conditions at once; alone none works, and each of them is
> measured, not invented.

Search: russian spell check of repository prose, unknown words against the system dictionary, aspell suggestions for prose, spelling in docs

<!-- pattern_lint: allow cyrillic — Russian dictionary words and probe pairs are the tool's data -->

    PYTHONPATH=.clacoto/core python3 -m clacoto_tools.dictionary_.dictionary_spell_check_ru
    PYTHONPATH=.clacoto/core python3 -m clacoto_tools.dictionary_.dictionary_spell_check_ru --distance 2
    PYTHONPATH=.clacoto/core python3 -m clacoto_tools.dictionary_.dictionary_spell_check_ru --root clacoto

## 1. Purpose

Find Russian typos where the system dictionary rejects a word and a frequent corpus word is one letter away.

## 2. Commands

```bash
PYTHONPATH=.clacoto/core python3 -m clacoto_tools.dictionary_.dictionary_spell_check_ru
PYTHONPATH=.clacoto/core python3 -m clacoto_tools.dictionary_.dictionary_spell_check_ru --distance 2
```

## 3. How it works

    PYTHONPATH=.clacoto/core python3 -m clacoto_tools.dictionary_.dictionary_spell_check_ru
    PYTHONPATH=.clacoto/core python3 -m clacoto_tools.dictionary_.dictionary_spell_check_ru --distance 2
    PYTHONPATH=.clacoto/core python3 -m clacoto_tools.dictionary_.dictionary_spell_check_ru --root clacoto

### 3.1 Why separate from `tool_typo`

`tool_typo` hunts **edit traces**: letters from two alphabets, glued words, repeats
in a row. It has no spelling, and that is written in its header as a boundary, not as a
gap: the system dictionary did not exist, and a "by similarity" heuristic failed — in an
inflected language legitimate forms are more alike (`сериалу`/`сериал` — 0.92) than a
typo into a real word (`пояснем`/`пояснение` — 0.75).

The dictionary removes exactly this trouble: the question is no longer "is it similar" but "does such a word exist in
the language or not".

### 3.2 Why a dictionary alone is little

Measurement on a live repository: 578 thousand words, 28,405 distinct, the dictionary declared unknown
**1758**. Among them the project's whole professional vocabulary — «докстринг», «воркфлоу»,
«инвайт», «кронджоб». Such a list gets switched off by day two.

What tells a typo from a term is **not the dictionary but its suggestions**:

| Word | What the dictionary suggested | Letters to the suggestion | Suggestion in the corpus |
|-------|----------------------|----------------|------------------|
| `кавышки` | `кавычки` | 1 | ×74 |
| `заголошки` | `заголовки` | 1 | ×73 |
| `докстринг` | `декстрин` | 3 | none |
| `кронджоб` | `корундом` | 5 | none |

A term has no way to resemble a frequent Russian word — it has no correct version in
the language. A typo does, and that same version sits nearby in our own text.

### 3.3 Four filters and the price of each

| Filter | Was → became | What it removes |
|-------|--------------|-------------|
| the dictionary does not know the word | 28405 → 1758 | Russian speech |
| rare in the corpus (`--rare 2`) | — | terms people actually use |
| the suggestion is one letter off (`--distance 1`) | 1758 → 696 | `докстринг` → `декстрин` |
| the suggestion exists in the corpus | 696 → 321 | hints from a foreign language |
| the word is at least six letters | 321 → 193 | `дет` → `нет`, `кам` → `как`, `нод` → `под` |
| the difference is **not in the tail** | 193 → **98** | `габарити` → `габарит`, `сервисам` → `сервиса` |

⚠⚠ **The last filter is the main one after the dictionary.** The dictionary does not know inflected
forms of terms and suggests the same term in another case: `рестарты` → `рестарт`,
`ширинам` → `ширина`, `анимаций` → `анимации`. A typo looks different — a letter breaks
**inside** the word: `кавышки`, `заголошки`, `оригнал`, `обьект`. The common-stem threshold is five
letters: `времям` → `время` has four in common and does not stop being a typo, while `ширинам`
→ `ширина` with six in common is an honest inflected form.

The output is sorted by the suggestion's frequency descending: the indisputable on top (`страснице` →
`странице` ×657), the debatable at the bottom.

### 3.4 Your own words — `.spell-allow`

A term met once will become a find — and that is the right behavior the one
time the word is introduced. Acknowledged as ours — a line in `.spell-allow` in the
**root of the checked repository** (one word per line, `#` — comment). The file is
project-level, not common: each trade has its own vocabulary.

⚠ Only what **was looked at by eye** gets in there. A line silences the word forever and in
the whole repository: that is a decision about the project's language, not a way to shorten the output.

### 3.5 What we ask with

There are two engines, the first live one is taken:

| Engine | Command | Package |
|--------|---------|-------|
| `aspell` | `aspell --encoding=utf-8 -d ru -a` | `aspell-ru` (plain `aspell` is usually already installed) |
| `hunspell` | `hunspell -d ru_RU -a` | `hunspell-ru` **and** `hunspell` |

```bash
sudo apt install -y aspell-ru
```

⚠⚠ **`hunspell-ru` is data without a binary.** The package drops `.dic`/`.aff` and does not drop
`hunspell`; "the package is installed" does not yet mean "there is something to ask with". Therefore the dictionary's presence
is checked by **invoking it**.

⚠⚠ The probe is **a pair of words**, a real and a broken one («проверка» and «провреказьх»), and the
dictionary counts as live only if it returned the second and did not return the first. One word is
not enough, and this was caught by the smoke check: a foreign dictionary does **not declare Cyrillic unknown, it
passes it** — `aspell -d en` answers "проверка" with emptiness exactly like Russian does. That is,
a one-word probe took the English dictionary for a working Russian one.

⚠ Mode `-a` (pipe), not `-l`: we need not the fact of not-knowing but the **suggestions** — the
whole selection rests on them. The input's first line is `!`, tolerance mode: without it the engine
parses a long word list as commands the moment a `*` or `+` starts a line.

### 3.6 No dictionary — the check skips

An empty find list and the line "no Russian dictionary on the system — check skipped." Not an
exception and not a nonzero exit code: the check is hung as a gate before a commit, and a gate
on its own breakage passes, not holds (`docs/tool/claude_hook_gate.md`).

## 4. Known problems

⚠⚠ **Agreement and government it does not catch and cannot.** «по непустоте вопроса» instead of
«по непустому вопросу» — the words are spelled right, the case is wrong; to the dictionary the text is clean.
Only proofreading sees that — by a person or a model (`tool_typo --prose`).

⚠⚠ **The imperative in a conditional sense looks like a typo.** «Порвись связь
— ручка брала бы умолчание», «Заведись однажды круг», «Пересекись они» — legitimate
turns, and the dictionary does not know them. Check in place, then into `.spell-allow`.

⚠ **A typo multiplied by copy-paste passes.** Three identical typos in three files
are `count = 3`, i.e. a "term" at a threshold of 2. The filter's price is stated plainly; it is cured
with `--rare 3` on a one-off run, not by raising the default.

⚠ **Latin letters are never shown to the dictionary.** `workflow`, `INSERT`, `uid` — it knows
none of them. A mixed word (`косинуc` with a Latin `c`) — `tool_typo --kind
mixed`'s business, it has a separate check for it.

⚠ **The root defaults to the current directory**, not the common layer's root. This differs from
`tool_typo` and differs deliberately: spelling is asked about the repository you stand
in, and a "layer" default would mean finds from foreign code in answer to a question about your own.
The common layer's prose is checked with `--root Clacoto`.

⚠ **The word's case is preserved when asking the dictionary.** Had we lowercased everything, proper
names would have become finds; and the dictionary tolerates a capital at a sentence's start
by itself.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          29e20320
dictionary_spell_check_ru 8ca74cd4
-->
